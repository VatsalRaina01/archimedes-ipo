import csv
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import boto3
from flask import (
    Flask,
    abort,
    g,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

import accounts
import mapping
import review_control
from briefing import local_rank, validate_selection
from controls import GRADES, issuer_key, quality, severity
from engine import D, analyse, extract, now, observation
from exports import export
from intake import evidence_list, find_passages

app = Flask(__name__)
app.jinja_env.globals.update(quality=quality, severity=severity)


def clean(text, limit=4000):
    if (
        not isinstance(text, str)
        or len(text) > limit
        or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", text)
    ):
        raise ValueError(
            "Invalid text or length. Use up to " + str(limit) + " characters."
        )
    return text.strip()


def field_unit(k):
    if k in TEXT_FIELDS:
        return "text"
    m = re.fullmatch(
        r"(Revenue|Income|PAT|PAT attributable to equity shareholders|EPS|Diluted EPS|Net worth|Borrowings|Total Assets|Total Equity|Total Liabilities|Cash and equivalents|Operating cash flow|EBITDA|NAV per share) FY20\d{2}",
        k,
    )
    if m:
        return "INR" if m[1] in ("EPS", "Diluted EPS", "NAV per share") else "INR Mn"
    if k not in UNITS:
        raise ValueError("Unsupported field " + k)
    return UNITS[k]


def field_value(k, v, unit):
    v = clean(v)
    if not v:
        raise ValueError("Supply a value for " + k)
    if unit != "text":
        return numeric_value(k, v, unit)
    if k in ("Open date", "Close date"):
        return datetime.strptime(v, "%Y-%m-%d").date().isoformat()
    if k == "Tech-led classification" and v.casefold() not in ("yes", "no"):
        raise ValueError("Choose Yes or No for tech-led classification.")
    return v


def unique_object(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return dict(pairs)


@app.errorhandler(ValueError)
def invalid(error):
    return render_template(
        "error.html", message=str(error), cid=(request.view_args or {}).get("cid")
    ), 400


@app.errorhandler(HTTPException)
def problem(error):
    return render_template(
        "error.html",
        message=error.description,
        cid=(request.view_args or {}).get("cid"),
    ), error.code


ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("ARCHIMEDES_DATA", str(ROOT / "data")))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / "cases.sqlite"
BUCKET = os.environ.get("CASE_BUCKET")


def storage():
    return boto3.client("s3")


app.config.update(
    SESSION_COOKIE_SECURE=bool(BUCKET),
    SECRET_KEY=os.environ.get("SESSION_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=32 * 1024 * 1024,
    SESSION_COOKIE_SAMESITE="Strict",
)
with sqlite3.connect(DB) as db:
    db.execute(
        "create table if not exists revisions (id text, version integer, body text, primary key(id,version))"
    )


def workspace(actor):
    if actor == "owner":
        return ""
    if not re.fullmatch(r"[a-z][a-z0-9_-]{2,39}", actor or ""):
        abort(403)
    return f"reviewers/{actor}/"


def case_prefix():
    return workspace(session.get("actor")) + "cases/"


def hosted_stamp(actor):
    # Session binding is separate from the access code verifier.
    import hmac

    if actor == "owner":
        verifier = hashlib.sha256(os.environ["REVIEW_PASSWORD"].encode()).hexdigest()
    else:
        codes = dict(
            pair.split(":", 1)
            for pair in os.getenv("REVIEWER_CODES", "").split(";")
            if pair
        )
        verifier = codes.get(actor)
    if not verifier:
        return None, None
    stamp = hmac.new(
        app.secret_key.encode(), (actor + ":" + verifier).encode(), "sha256"
    ).hexdigest()
    return verifier, stamp


def save(s):
    rev = s["version"] + 1
    if BUCKET:
        from botocore.exceptions import ClientError

        try:
            storage().put_object(
                Bucket=BUCKET,
                Key=f"{case_prefix()}{s['id']}/{rev:08}.json",
                Body=json.dumps(dict(s, version=rev)).encode(),
                IfNoneMatch="*",
            )
        except ClientError as err:
            if err.response["ResponseMetadata"]["HTTPStatusCode"] in (409, 412):
                abort(409, "Reload the current revision.")
            raise
        s["version"] = rev
        return
    with sqlite3.connect(DB) as db:
        try:
            db.execute(
                "insert into revisions values(?,?,?)",
                (s["id"], rev, json.dumps(dict(s, version=rev))),
            )
        except sqlite3.IntegrityError:
            abort(409, "This case changed. Reload before saving.")
    s["version"] = rev


def load(cid, version=None):
    if version is not None and not 1 <= version <= 2147483647:
        abort(404)
    if BUCKET:
        if not re_id(cid):
            abort(404)
        keys = cloud_keys(case_prefix() + cid + "/")
        key = (
            f"{case_prefix()}{cid}/{version:08}.json"
            if version
            else max(keys, default="")
        )
        if key not in keys:
            abort(404)
        return json.loads(storage().get_object(Bucket=BUCKET, Key=key)["Body"].read())
    with sqlite3.connect(DB) as db:
        row = db.execute(
            "select body from revisions where id=? and (? is null or version=?) order by version desc limit 1",
            (cid, version, version),
        ).fetchone()
    if not row:
        abort(404)
    return json.loads(row[0])


def re_id(cid):
    return len(cid) == 32 and all(c in "0123456789abcdef" for c in cid)


def cloud_keys(prefix):
    pages = (
        storage()
        .get_paginator("list_objects_v2")
        .paginate(Bucket=BUCKET, Prefix=prefix)
    )
    return [o["Key"] for p in pages for o in p.get("Contents", [])]


def new(name, kind):
    if kind not in ("Mainboard", "SME") or not clean(name, 120):
        raise ValueError("Supply an issuer and a supported segment.")
    return dict(
        id=uuid.uuid4().hex,
        name=name,
        kind=kind,
        version=0,
        docs=[],
        facts={},
        conflicts={},
        audit=[],
        approved=False,
    )


def log(s, action, field="", before="", after="", reason="", reference=""):
    s["approved"] = False
    if action not in ["Draft reviewed", "Briefing generated"]:
        s.pop("briefing", None)
        s.pop("briefing_mode", None)
    s["audit"].append(
        dict(
            version=s["version"] + 1,
            time=now(),
            reviewer=session.get("actor", "Local analyst") if request else "System",
            action=action,
            field=field,
            before=before,
            after=after,
            reason=reason,
            reference=reference,
        )
    )


UNITS = {
    "Scenario premium per share": "INR",
    "Upper band": "INR",
    "Lower band": "INR",
    "Acquisition price": "INR",
    "Verified free float": "%",
    "Bank holding": "%",
    "Group allotment": "INR Cr",
    **{
        k + " " + v: "INR Cr"
        for k in ["Issuer", "Annual", "Exposure"]
        for v in ["limit", "utilisation"]
    },
}
UNITS.update(
    {
        "Fresh issue amount": "INR Mn",
        "Pre issue shares": "shares",
        "Post issue shares": "shares",
        "OFS shares": "shares",
        "Market lot": "shares",
        "Employee reserved shares": "shares",
        "Face value": "INR",
        "Employee discount": "INR",
        "Anchor allocation price": "INR",
    }
)

TEXT_FIELDS = {
    "Credit rating",
    "Rating outlook",
    "Issuer profile",
    "Industry",
    "Strengths",
    "Risks",
    "Objects of issue",
    "Anchor assessment",
    "Policy version",
    "Lot size terms",
    "Peer comparison",
    "Promoter and board",
    "Legal and default review",
    "Conflict of interest review",
    "Exchange listing",
    "Exposure scope and date",
    "Deviation assessment",
    "Lead manager and market maker",
    "Tech-led classification",
    "Contingent liabilities",
    "Instrument eligibility",
    "Approval authority",
    "Track record",
    "Issue type",
    "Issuer name",
    "Lead managers",
    "Registrar",
    "Open date",
    "Close date",
    "Promoters",
    "Symbol",
    "Subscription evidence",
    "Market indicator caveat",
}
UNITS.update(
    {
        "Last audited capital and reserves": "INR Cr",
        "Latest quarter capital and reserves": "INR Cr",
        "Single entity in-scope equity exposure": "INR Cr",
        "Aggregate equity in-scope equity exposure": "INR Cr",
        "Proposed equity investment": "INR Cr",
        "Previous audited net worth": "INR Cr",
        "Single issue subscription outstanding": "INR Cr",
        "Portfolio subscription outstanding": "INR Cr",
        "Industry allotment": "INR Cr",
        "Proposed application": "INR Cr",
        "Subscription multiple": "x",
        "Annual funding rate": "%",
        "Funding days": "days",
        "Largest anchor shares": "shares",
        "Total anchor shares": "shares",
        "Total debt": "INR Mn",
        "Total equity": "INR Mn",
        "Annual net profit": "INR Mn",
        "Average equity": "INR Mn",
    }
)
UNITS.update(
    {
        "Maximum QIB bid shares": "shares",
        "Domestic mutual fund shares": "shares",
        "QIB ex-anchor shares": "shares",
        "Retail shares": "shares",
        "Non-institutional shares": "shares",
        "Post-anchor offer shares": "shares",
    }
)


def numeric_value(field, raw, unit):
    if not re.fullmatch(
        r"[+-]?(?:[0-9]{1,18}(?:\.[0-9]{1,10})?|\.[0-9]{1,10})", str(raw).strip()
    ):
        raise ValueError(
            "Use a plain decimal number with up to ten fractional digits for " + field
        )
    try:
        value = D(raw)
    except ArithmeticError as err:
        raise ValueError("Expected a number for " + field) from err
    signed = field.startswith(
        (
            "PAT ",
            "EPS ",
            "Diluted EPS ",
            "EBITDA ",
            "Operating cash flow ",
            "NAV per share ",
            "Net worth ",
            "Total Equity ",
        )
    ) or field in (
        "Scenario premium per share",
        "Annual net profit",
        "Total equity",
        "Average equity",
    )
    if not value.is_finite() or abs(value) > D("1e18") or (value < 0 and not signed):
        raise ValueError("Invalid amount for " + field)
    if (
        len(value.as_tuple().digits) > 15
        and len(value.normalize().as_tuple().digits) > 15
    ):
        raise ValueError(
            "More than 15 significant digits cannot be preserved in Excel for " + field
        )
    if unit == "%" and value > 100:
        raise ValueError("Percentage exceeds 100 for " + field)
    if unit in ("shares", "days", "count") and value != value.to_integral_value():
        raise ValueError("Expected a whole number for " + field)
    if (
        field
        in (
            "Upper band",
            "Lower band",
            "Acquisition price",
            "Face value",
            "Anchor allocation price",
            "Market lot",
            "Pre issue shares",
            "Post issue shares",
            "Subscription multiple",
            "Proposed application",
            "Maximum QIB bid shares",
        )
        and value <= 0
    ):
        raise ValueError("Expected a positive value for " + field)
    return value


def csv_input(row):
    """Normalize only explicit financial units and unambiguous period labels."""
    import table_reader

    key = clean(row["field"], 120)
    year = clean(row.get("fy", ""), 8)
    if year:
        match = re.fullmatch(r"(?:FY\s*)?(20[0-9]{2})", year, re.I)
        if not match or " FY" in key:
            raise ValueError("Supply a single four-digit fiscal end year.")
        key += " FY" + match[1]
    expected = field_unit(key)
    raw = clean(row["value"])
    given = clean(row.get("unit", ""), 32) or expected
    evidence = clean(row["evidence"])
    if not evidence:
        raise ValueError("Evidence required for " + key)
    if expected == "text":
        if given.casefold() != "text":
            raise ValueError("Expected text for " + key)
        return key, field_value(key, raw, expected), expected, evidence
    value = raw
    if "," in raw or raw.startswith("(") or "−" in raw:
        if not re.fullmatch(r"(?:\([\d,.]+\)|[−-]?[\d,.]+)", raw, re.ASCII):
            raise ValueError("Invalid number for " + key)
        value = format(table_reader.amount(raw), "f")
    scales = {
        "inr mn": D(1),
        "inr million": D(1),
        "inr cr": D(10),
        "inr crore": D(10),
        "inr lakh": D("0.1"),
        "inr": D("0.000001"),
    }
    if given.casefold() != expected.casefold():
        if expected not in ("INR Mn", "INR Cr") or given.casefold() not in scales:
            raise ValueError("Expected " + expected + " for " + key)
        # Validate the literal before arithmetic so exponents cannot expand.
        numeric_value(key, value, expected)
        value = format(
            D(value) * scales[given.casefold()] / scales[expected.casefold()], "f"
        )
        evidence = clean(f"{raw} {given} converted to {expected} | {evidence}")
    return key, field_value(key, value, expected), expected, evidence


def ingest(s, name, body, metadata=None):
    key = hashlib.sha256(body).hexdigest()
    if any(d["hash"] == key for d in s["docs"]):
        if not BUCKET:
            path = DATA / key
            if (
                not path.exists()
                or hashlib.sha256(path.read_bytes()).hexdigest() != key
            ):
                with tempfile.NamedTemporaryFile(dir=DATA, delete=False) as temp:
                    temp.write(body)
                os.replace(temp.name, path)
                log(
                    s,
                    "Source restored",
                    name,
                    after=key,
                    reason="Identical bytes verified against the original SHA-256.",
                )
                return True
        return False
    if not body or len(body) > 32 * 1024 * 1024:
        raise ValueError("Select a nonempty file of at most 32 MiB.")
    name = clean(name, 255)
    metadata = {k: clean(v, 255) for k, v in (metadata or {}).items()}
    metadata["classification"] = metadata.get("classification") or "Public"
    if metadata["classification"] not in ("Public", "Synthetic"):
        if (
            metadata["classification"] not in ("Internal", "Confidential", "Restricted")
            or not s.get("access")
            or BUCKET
        ):
            raise ValueError(
                "Create an assigned case in local team mode for non-public inputs."
            )
    metadata["source_type"] = metadata.get("source_type") or "Reference"
    is_template = name.lower().endswith((".docx", ".xlsx"))
    if metadata["source_type"] == "Template only" and not is_template:
        raise ValueError("Use an XLSX or DOCX template.")
    if is_template:
        metadata["source_type"] = "Template only"
    if name.lower().startswith("synthetic_"):
        metadata["classification"] = "Synthetic"
    if name.lower().endswith(".json"):
        metadata["source_type"] = "Policy"
    path = DATA / key
    if is_template:
        kind, layout = mapping.parse(name, body)
        s.setdefault("layouts", {})[kind] = dict(layout, source=key)
        observations, scanned = [], []
    elif name.lower().endswith(".json"):
        spec = json.loads(body, object_pairs_hook=unique_object)
        if (
            not isinstance(spec, dict)
            or not set(spec) <= {"version", "rules", "segment"}
            or not clean(spec.get("version"), 100)
            or not isinstance(spec.get("rules"), dict)
            or not spec["rules"]
        ):
            raise ValueError(
                "Policy configuration requires a version and nonempty rules."
            )
        segment = spec.get("segment", "Mainboard")
        if segment != s["kind"]:
            raise ValueError(
                "Policy segment does not match this case. Supply segment-specific rules."
            )
        allowed = {"Free float": (">=", ">"), "Bank holding": ("<=", "<")}
        if segment == "Mainboard":
            allowed.update(
                {
                    "Market cap": (">=", ">"),
                    "Group concentration": ("<=", "<"),
                    "Industry concentration": ("<=", "<"),
                }
            )
        for k, v in spec["rules"].items():
            if not isinstance(v, dict) or not clean(v.get("clause"), 350):
                raise ValueError("Every configured rule requires a clause.")
            if k == "Profitability":
                if set(v) != {"years", "tech_years", "clause"} or any(
                    type(v[i]) is not int or not 1 <= v[i] <= 10
                    for i in ("years", "tech_years")
                ):
                    raise ValueError(
                        "Specify whole-year profitability windows from 1 to 10."
                    )
                continue
            if k == "Rating" and segment == "Mainboard":
                if (
                    set(v) != {"minimum", "outlook", "clause"}
                    or v["minimum"] not in GRADES
                    or v["outlook"] != "Stable"
                ):
                    raise ValueError(
                        "Supply a recognized minimum issuer grade and Stable outlook."
                    )
                continue
            if k == "Stop loss":
                if (
                    set(v) != {"percent", "clause"}
                    or not 0 < numeric_value(k, str(v["percent"]), "%") < 100
                ):
                    raise ValueError("Enter a stop loss above 0% and below 100%.")
                continue
            if (
                k not in allowed
                or not isinstance(v, dict)
                or set(v) != {"op", "threshold", "clause"}
                or v["op"] not in allowed[k]
                or not clean(v["clause"], 350)
            ):
                raise ValueError("Invalid rule configuration for " + k)
            numeric_value(
                k,
                str(v["threshold"]),
                "%" if k in ("Free float", "Bank holding") else "INR Cr",
            )
        if (
            s.get("policy", {}).get("version") == spec["version"]
            and s["policy"]["rules"] != spec["rules"]
        ):
            raise ValueError(
                "Rules changed under an existing version. Use a distinct policy version."
            )
        review_control.register(s, spec, key, metadata)
        observations = []
        scanned = []
    elif name.lower().endswith(".pptx"):
        from xml.etree import ElementTree as ET
        from zipfile import ZipFile

        observations = []
        scanned = []
        with ZipFile(io.BytesIO(body)) as archive:
            if (
                len(archive.infolist()) > 5000
                or sum(i.file_size for i in archive.infolist()) > 100_000_000
            ):
                raise ValueError("Presentation exceeds size limit.")
            for info in archive.infolist():
                number = re.fullmatch(r"ppt/slides/slide(\d+)\.xml", info.filename)
                if not number:
                    continue
                if info.file_size > 2000000:
                    raise ValueError("Slide exceeds parser size limit")
                root = ET.fromstring(archive.read(info))
                text = " ".join(node.text or "" for node in root.findall(".//{*}t"))
                text = " ".join(text.split())
                if "Capital Market Exposure" not in text:
                    continue
                match = re.search(
                    r"Exposure as on (\w+ \d+, \d{4})\s+([\d,.]+) Crore", text, re.I
                )
                if not match:
                    continue
                page = int(number[1])
                observations.append(
                    observation(
                        "Exposure scope and date",
                        "Capital market exposure as of " + match[1],
                        "text",
                        key,
                        page,
                        match[0],
                    )
                )
                observations.append(
                    observation(
                        "Capital market exposure snapshot",
                        match[2].replace(",", ""),
                        "INR Cr",
                        key,
                        page,
                        match[0],
                    )
                )
                for row in root.findall(".//{*}tr"):
                    cells = [
                        " ".join(n.text or "" for n in cell.findall(".//{*}t")).strip()
                        for cell in row.findall("{*}tc")
                    ]
                    if len(cells) != 5 or cells[1] != "Capital Market Exposure":
                        continue
                    for field, raw in zip(
                        [
                            "Capital market regulatory limit",
                            "Capital market internal limit",
                            "Capital market utilisation",
                        ],
                        cells[2:],
                    ):
                        percent = re.fullmatch(r"([\d.]+)% of net worth", raw, re.I)
                        if percent:
                            observations.append(
                                observation(
                                    field, percent[1], "%", key, page, " | ".join(cells)
                                )
                            )
        if not observations:
            raise ValueError("No dated capital-market exposure slide found")
    elif name.lower().endswith(".pdf"):
        observations, scanned = extract(
            body,
            key,
            bilingual=metadata.get("ocr") == "bilingual" and not BUCKET,
            private=bool(s.get("access")),
        )
    elif name.lower().endswith(".csv"):
        observations = []
        scanned = []
        rows = csv.reader(io.StringIO(body.decode("utf-8-sig")), strict=True)
        aliases = {
            "metric": "field",
            "amount": "value",
            "source": "evidence",
            "fiscal_year": "fy",
            "units": "unit",
        }
        headers = [h.strip().casefold().replace(" ", "_") for h in next(rows, [])]
        headers = [aliases.get(h, h) for h in headers]
        unknown = set(headers) - {
            "field",
            "value",
            "evidence",
            "unit",
            "fy",
            "requested_from",
            "status",
            "request_status",
            "issuer",
        }
        if unknown:
            raise ValueError(
                "Map unsupported CSV columns before upload: "
                + ", ".join(sorted(unknown))[:150]
            )
        if not {"field", "value", "evidence"} <= set(headers) or len(
            set(headers)
        ) != len(headers):
            raise ValueError("CSV requires unique field, value and evidence columns.")
        existing = s["facts"].get("Issuer name", {}).get("value")
        issuer = issuer_key(existing) if existing else None
        for i, cells in enumerate(rows, 2):
            if not cells:
                continue
            if i > 2001 or len(cells) != len(headers):
                raise ValueError(
                    f"Check the column count on row {i}. Limit 2,000 data rows."
                )
            row = dict(zip(headers, cells))
            try:
                status = clean(row.get("status", ""), 80).casefold()
                if status not in ("", "confirmed", "verified", "approved"):
                    raise ValueError(
                        "Use only confirmed rows. Download a new evidence request for responses."
                    )
                if "issuer" in row:
                    label = issuer_key(clean(row["issuer"], 255))
                    if (
                        not label
                        or label != issuer_key(s["name"])
                        or (issuer and issuer != label)
                    ):
                        raise ValueError(
                            "Issuer must match the case and filing. Split issuers into separate cases."
                        )
                    issuer = label
                k, v, unit, excerpt = csv_input(row)
                if k == "Issuer name":
                    label = issuer_key(v)
                    if not label or (issuer and label != issuer):
                        raise ValueError(
                            "Issuer differs from another record. Use a separate case."
                        )
                    issuer = label
            except ValueError as err:
                raise ValueError(f"CSV row {i}: {err}") from err
            observations.append(observation(k, v, unit, key, i, excerpt))
        if not observations:
            raise ValueError("CSV contains no observations")
    else:
        raise ValueError("Upload a PDF, exposure PPTX, evidence CSV or policy JSON")
    doc = dict(
        name=name,
        hash=key,
        time=now(),
        scanned=scanned,
        count=len(observations),
        metadata=metadata,
        version=s["version"] + 1,
    )
    for f in observations:
        f["method"] = name.rsplit(".", 1)[-1].upper()
        if f["unit"] != "text":
            numeric_value(f["key"], f["value"], f["unit"])
        if len(f["excerpt"]) > 30000:
            f["excerpt"] = f["excerpt"][:29950] + "… See the original file."
        if len(f["value"]) > 30000:
            raise ValueError("Field too long for a workbook cell.")
        if (
            f["key"] == "Issuer CIN"
            and "Issuer CIN" in s["facts"]
            and s["facts"]["Issuer CIN"]["value"] != f["value"]
        ):
            raise ValueError(
                "This filing has a different issuer CIN. Create a separate case."
            )
        if f.get("allocations"):
            rows = f["allocations"]
            doc["anchor_validation"] = {
                "Total anchor shares": str(sum(r["shares"] for r in rows)),
                "Largest anchor shares": str(max(r["shares"] for r in rows)),
                "Anchor allocation price": rows[0]["price"],
            }
    if BUCKET:
        storage().put_object(Bucket=BUCKET, Key="documents/" + key, Body=body)
    elif not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != key:
        with tempfile.NamedTemporaryFile(dir=DATA, delete=False) as temp:
            temp.write(body)
        os.replace(temp.name, path)
    s["docs"].append(doc)
    doc["observations"] = [
        {k: f[k] for k in ("key", "value", "unit", "page")} for f in observations
    ]
    for f in observations:
        k = f["key"]
        if k in s["conflicts"]:
            s["conflicts"][k].append(f)
        elif k in s["facts"] and (
            f["unit"] != s["facts"][k]["unit"]
            or (
                D(f["value"]) != D(s["facts"][k]["value"])
                if f["unit"] != "text"
                else f["value"] != s["facts"][k]["value"]
            )
        ):
            s["conflicts"][k] = [s["facts"].pop(k), f]
        elif k not in s["facts"]:
            s["facts"][k] = f
        elif s["facts"][k]["source"] != key:
            review_control.prefer(s, f)
    log(s, "Document added", name, after=key, reference=name)
    return True


TEAM = not BUCKET and accounts.database().exists()


def permitted(s):
    if not s.get("access"):
        return True
    return bool(
        g.team
        and g.role in ("analyst", "reviewer")
        and s["access"].get(g.role) == session.get("actor")
    )


def can(action):
    if (
        getattr(g, "private_case", False)
        and action == "export"
        and g.role != "reviewer"
    ):
        return False
    role = getattr(g, "role", "guest")
    return role == "local" or action in {
        "analyst": {
            "create",
            "upload",
            "correct",
            "add",
            "align",
            "brief",
            "comment",
            "export",
            "source",
        },
        "reviewer": {
            "select_policy",
            "resolve",
            "approve",
            "comment",
            "export",
            "source",
        },
        "viewer": set(),
    }.get(role, set())


app.jinja_env.globals.update(can=can)
app.jinja_env.tests.update(
    pdf_name=lambda name: name.lower().endswith(".pdf"),
    match_ocr=lambda key: key.startswith("OCR excerpt"),
)


@app.before_request
def protect():
    g.team = TEAM or (not BUCKET and accounts.database().exists())
    g.role = "local"
    g.hosted = bool(BUCKET)
    if BUCKET and session.get("actor"):
        if (
            not os.environ.get("REVIEW_PASSWORD")
            or not session.get("stamp")
            or hosted_stamp(session["actor"])[1] != session["stamp"]
        ):
            session.clear()
    if g.team:
        g.role = "guest"
        if session.get("actor"):
            row = accounts.account(session["actor"])
            if row and row[0] in accounts.ROLES and row[2] == session.get("stamp"):
                g.role = row[0]
            else:
                session.clear()
    if request.endpoint not in ("login", "static"):
        if (g.team and g.role == "guest") or (
            os.environ.get("REVIEW_PASSWORD") and not session.get("actor")
        ):
            return redirect("/login")
        if BUCKET and not os.environ.get("REVIEW_PASSWORD"):
            abort(503, "Configure access before hosting this desk.")
        if request.view_args and request.view_args.get("cid") and not BUCKET:
            latest_case = load(request.view_args["cid"])
            if not permitted(latest_case):
                abort(403, "This case is limited to its assigned team.")
            g.private_case = bool(latest_case.get("access"))
        if g.team:
            op = {
                "create": "create",
                "reference": "create",
                "chunk": "upload",
                "queue": "upload",
                "download": "export",
                "document": "source",
                "evidence": "source",
                "evidence_request": "export",
            }.get(request.endpoint)
            if request.endpoint == "change":
                op = request.view_args["action"]
            if op and not can(op):
                abort(403, "Your role does not permit this action.")
            if request.method == "POST" and not op and request.endpoint != "logout":
                abort(403)
    session.setdefault("token", secrets.token_urlsafe(24))
    if request.method == "POST" and request.form.get("token") != session["token"]:
        abort(403, "Session expired. Open the case again.")


@app.after_request
def private_response(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/case/<cid>/chunk/<job>/<int:index>")
def chunk(cid, job, index):
    if not BUCKET or not re_id(cid) or not re_id(job) or index >= 32:
        abort(400)
    load(cid)
    buf = request.files["part"].read(1048577)
    if len(buf) > 1048576:
        abort(400)
    storage().put_object(
        Bucket=BUCKET, Key=f"staging/{session['actor']}/{cid}/{job}/{index}", Body=buf
    )
    return "", 204


@app.post("/case/<cid>/queue/<job>")
def queue(cid, job):
    if not BUCKET or not re_id(job):
        abort(400)
    if request.form.get("version", type=int) != load(cid)["version"]:
        abort(409, "Open the latest revision before uploading.")
    count = request.form.get("parts", type=int)
    name = secure_filename(request.form["name"])
    if (
        not count
        or not 1 <= count <= 32
        or not name.lower().endswith(
            (".csv", ".pdf", ".json", ".pptx", ".xlsx", ".docx")
        )
    ):
        abort(400)
    storage().put_object(
        Bucket=BUCKET,
        Key=workspace(session["actor"]) + "jobs/" + job,
        Body=b"Queued for processing",
    )
    metadata = {
        k: request.form.get(k, "")
        for k in ["source_type", "asof", "classification", "owner"]
    }
    boto3.client("sqs").send_message(
        QueueUrl=os.environ["QUEUE_URL"],
        MessageBody=json.dumps(
            dict(
                case=cid,
                job=job,
                actor=session["actor"],
                name=name,
                parts=count,
                metadata=metadata,
                version=request.form.get("version", type=int),
            )
        ),
    )
    return "", 204


@app.get("/job/<job>")
def job_status(job):
    if not BUCKET or not re_id(job):
        abort(404)
    client = storage()
    try:
        key = workspace(session["actor"]) + "jobs/" + job
        return client.get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()
    except client.exceptions.NoSuchKey:
        abort(404)


@app.route("/login", methods=["GET", "POST"])
def login():
    if BUCKET and not os.environ.get("REVIEW_PASSWORD"):
        abort(503)
    if not g.team and not os.environ.get("REVIEW_PASSWORD"):
        return redirect("/")
    if request.method == "POST":
        password = request.form.get("password", "")
        name = (
            request.form.get("username", "").strip().lower()
            if g.team or BUCKET
            else "Demo reviewer"
        )
        if BUCKET:
            expected, stamp = hosted_stamp(name)
            if not secrets.compare_digest(
                hashlib.sha256(password.encode()).hexdigest(), expected or "0" * 64
            ):
                stamp = None
        elif g.team:
            stamp = accounts.authenticate(name, password)
        else:
            stamp = secrets.compare_digest(
                password.encode(), os.environ["REVIEW_PASSWORD"].encode()
            )
        if not stamp:
            return render_template("login.html", failed=True), 403
        session.clear()
        session.update(actor=name, stamp=stamp, token=secrets.token_urlsafe(24))
        return redirect("/")
    return render_template("login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@app.get("/")
def home():
    if BUCKET:
        ids = {k.split("/")[-2] for k in cloud_keys(case_prefix())}
        return render_template(
            "desk.html",
            cloud=bool(BUCKET),
            cases=[load(cid) for cid in sorted(ids)],
            s=None,
        )
    with sqlite3.connect(DB) as db:
        rows = db.execute(
            "select body from revisions r where version=(select max(version) from revisions where id=r.id) order by rowid desc"
        ).fetchall()
    return render_template(
        "desk.html",
        cloud=bool(BUCKET),
        cases=[entry for r in rows if permitted(entry := json.loads(r[0]))],
        s=None,
    )


@app.post("/new")
def create():
    s = new(clean(request.form["name"], 120), request.form["kind"])
    reviewer = clean(request.form.get("assigned_reviewer", ""), 120)
    if reviewer:
        if not g.team or BUCKET or g.role != "analyst":
            abort(403)
        account = accounts.account(reviewer)
        if not account or account[0] != "reviewer" or reviewer == session["actor"]:
            raise ValueError("Enter the username of an active independent reviewer.")
        s["access"] = {"analyst": session["actor"], "reviewer": reviewer}
    log(s, "Case opened")
    save(s)
    return redirect("/case/" + s["id"])


BLOCKING_STATUSES = {
    "Source conflict",
    "Inconsistent inputs",
    "Policy conflict",
    "Mismatch",
    "Identity mismatch",
}


def draft_coverage(state):
    """Fixed checklist, including missing and disputed fields. No accuracy claim."""
    from controls import discrepancies

    facts = state["facts"]
    held = set(state["conflicts"])
    held.update(key for keys, _ in discrepancies(state) for key in keys)
    years = [key[-4:] for key in set(facts) | held if re.search(r" FY20[0-9]{2}$", key)]
    period = " FY" + max(years) if years else " (annual)"
    groups = {
        "Offer": [
            "Issuer name",
            "Issue type",
            "Face value",
            "Lower band",
            "Upper band",
            "Market lot",
            "Pre issue shares",
            "Post issue shares",
            "Open date",
            "Close date",
            "Registrar",
            "Lead managers",
            "Promoters",
        ],
        ("Annual figures" + period if years else "Annual figures"): [
            item + period
            for item in (
                "Revenue",
                "PAT",
                "EPS",
                "Diluted EPS",
                "Operating cash flow",
                "Borrowings",
                "Net worth",
            )
        ],
        "Note": [
            "Issuer profile",
            "Industry",
            "Strengths",
            "Risks",
            "Objects of issue",
            "Promoter and board",
        ],
    }
    for title, keys in groups.items():
        missing = [k for k in keys if k not in facts and k not in held]
        disputed = [k for k in keys if k in held]
        yield (
            title,
            len(keys) - len(missing) - len(disputed),
            len(keys),
            missing,
            disputed,
        )


def active_blocks(issues):
    return [row for row in issues if row[1] in BLOCKING_STATUSES]


@app.get("/case/<cid>")
def case(cid):
    if "v" in request.args and request.args.get("v", type=int) is None:
        abort(404)
    s = load(cid, request.args.get("v", type=int))
    metrics, checks, issues = analyse(s)
    previous = load(cid, s["version"] - 1) if s["version"] > 1 else None
    changes = []
    if previous:
        for k in sorted(previous["facts"].keys() | s["facts"].keys()):
            a = previous["facts"].get(k, {}).get("value")
            b = s["facts"].get(k, {}).get("value")
            if a != b:
                changes.append((k, a, b))
    blockers = active_blocks(issues)
    changes_by_metric = []
    if previous:
        earlier = {item["key"]: item["value"] for item in analyse(previous)[0]}
        for item in metrics:
            value = earlier.get(item["key"])
            if value != item["value"]:
                changes_by_metric.append(
                    (item["key"], value, item["value"], item["unit"])
                )
    query = " ".join(clean(request.args.get("find", ""), 100).split())
    search_doc = request.args.get("pdf", "")
    passages = []
    if query:
        if len(query) < 3:
            abort(400, "Enter at least three characters.")
        if not can("source") or not any(
            d["hash"] == search_doc and d["name"].lower().endswith(".pdf")
            for d in s["docs"]
        ):
            abort(403)
        passages = find_passages(
            verified_source(search_doc), search_doc, s["facts"], query
        )
    selected = {m["key"]: m for m in metrics}
    counts = {
        level: sum(severity(e[1]) == level for e in issues)
        for level in ("High", "Review", "Advisory")
    }
    return render_template(
        "desk.html",
        s=s,
        selected=selected,
        coverage=list(draft_coverage(s)),
        requests=list(evidence_list(s)),
        passages=passages,
        query=query,
        search_doc=search_doc,
        counts=counts,
        synthetic=any(
            d.get("metadata", {}).get("classification") == "Synthetic"
            for d in s["docs"]
        ),
        blockers=blockers,
        metric_changes=changes_by_metric,
        mismatch=any(x[1] == "Identity mismatch" for x in blockers),
        fields=sorted(TEXT_FIELDS | set(UNITS)),
        metrics=metrics,
        checks=checks,
        issues=issues,
        changes=changes,
        latest=load(cid)["version"],
        cloud=bool(BUCKET),
        tab=request.args.get("tab", "Overview"),
    )


@app.post("/case/<cid>/<action>")
def change(cid, action):
    s = load(cid)
    if request.form.get("version", type=int) != s["version"]:
        abort(409, "Reload the current revision.")
    if action in ("brief", "approve") and not BUCKET:
        for source in s["docs"]:
            verified_source(source["hash"])
    if action == "upload":
        file = request.files["file"]
        try:
            changed = ingest(
                s,
                Path(file.filename.replace("\\", "/")).name,
                file.read(),
                {
                    k: request.form.get(k, "")
                    for k in ["source_type", "owner", "asof", "classification", "ocr"]
                },
            )
        except ValueError:
            raise
        except Exception:
            abort(
                400,
                "Cannot read this document. Check the file type, encryption and table layout.",
            )
        finally:
            file.close()
        if not changed:
            return redirect(url_for("case", cid=cid, tab="Documents", duplicate="1"))
    elif action in ("correct", "add"):
        k = clean(request.form["key"], 120)
        reason = clean(request.form["reason"])
        if not reason or k in s["conflicts"]:
            abort(400, "Resolve any disagreement and supply a reason.")
        old = s["facts"].get(k)
        if (action == "correct") != bool(old):
            abort(
                400,
                "Use a correction for existing facts and add evidence for missing fields.",
            )
        unit = old["unit"] if old else field_unit(k)
        value = str(field_value(k, request.form["value"], unit))
        doc = next((d for d in s["docs"] if d["hash"] == request.form["source"]), None)
        page = request.form.get("page", type=int)
        excerpt = clean(request.form["excerpt"])
        if not doc or not page or page < 1 or not value or not excerpt:
            abort(400)
        if doc["name"].lower().endswith((".pdf", ".csv", ".pptx")):
            raw = verified_source(doc["hash"])
            if doc["name"].lower().endswith(".pdf"):
                import pypdfium2 as pdf

                with pdf.PdfDocument(raw) as source_pdf:
                    if page > len(source_pdf):
                        abort(400, "Page exceeds document length.")
            elif doc["name"].lower().endswith(".csv"):
                rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
                if not 2 <= page <= len(rows) or not rows[page - 1]:
                    abort(400, "Select an existing CSV data row.")
            else:
                from zipfile import ZipFile

                with ZipFile(io.BytesIO(raw)) as slides:
                    if f"ppt/slides/slide{page}.xml" not in slides.namelist():
                        abort(400, "Slide does not exist.")
        else:
            abort(400, "Select a source with a page, slide or data row.")
        if old and (
            k.startswith(("Top 5 anchor", "Top 10 anchor", "Peer P/E "))
            or old.get("allocations")
        ):
            abort(400, "Calculated table fields require a revised filing.")
        s["facts"][k] = dict(
            observation(k, value, unit, doc["hash"], page, excerpt), reviewed=True
        )
        log(
            s,
            "Reviewer adjustment" if old else "Cited addition",
            k,
            old["value"] if old else "",
            value,
            reason,
            doc["name"] + " p/row " + str(page),
        )
        s["audit"][-1].update(unit=unit, source=doc["hash"])
    elif action == "align":
        issuer = s["facts"].get("Issuer name")
        reason = clean(request.form.get("reason", ""))
        if (
            not issuer
            or not reason
            or not any(e[1] == "Identity mismatch" for e in analyse(s)[2])
        ):
            abort(400, "Verify the issuer on the filing and supply a reason.")
        old_name = s["name"]
        s["name"] = clean(issuer["value"], 120)
        log(
            s,
            "Case label corrected",
            "Issuer name",
            old_name,
            s["name"],
            reason,
            issuer["source"] + " · " + str(issuer["page"]),
        )
    elif action == "comment":
        note = clean(request.form["reason"])
        if not note:
            abort(400, "Enter a comment.")
        log(
            s,
            "Reviewer comment",
            clean(request.form.get("key", "Case"), 120),
            reason=note,
        )
    elif action == "select_policy":
        before = s["policy"]["version"]
        reason = clean(request.form.get("reason", ""))
        chosen = review_control.select(s, request.form.get("source"), reason)
        log(
            s,
            "Policy selected",
            "Policy version",
            before,
            chosen["version"],
            reason,
            chosen["source"],
        )
        s["audit"][-1]["source"] = chosen["source"]
    elif action == "resolve":
        k = request.form["key"]
        reason = clean(request.form["reason"])
        if not reason or k not in s["conflicts"]:
            abort(400)
        options = s["conflicts"][k]
        i = request.form.get("choice", type=int)
        if i is None or not 0 <= i < len(options):
            abort(400)
        f = options[i]
        f["reviewed"] = True
        s["facts"][k] = f
        del s["conflicts"][k]
        log(
            s,
            "Conflict resolved",
            k,
            " / ".join(v["value"] for v in options),
            f["value"],
            reason,
            next(d["name"] for d in s["docs"] if d["hash"] == f["source"])
            + " p/row "
            + str(f["page"]),
        )
        s["audit"][-1].update(unit=f["unit"], source=f["source"])
    elif action == "brief":
        metrics, _checks, issues = analyse(s)
        if active_blocks(issues):
            abort(409, "Resolve blocking evidence issues before drafting a briefing.")
        candidates = [
            f"{m['key']} is {m['value']} {m['unit']} (calculated from {', '.join(m['inputs'])})."
            for m in metrics
            if m["value"] is not None
        ]
        if not candidates:
            abort(400, "Provide input evidence first.")
        model = None if s.get("access") else os.environ.get("BEDROCK_MODEL_ID")
        shortlist = [
            "Market cap at upper band",
            "Upper band P/E (PAT per pre-issue share)",
            "Top 5 anchor lines concentration",
            "Expected allotment (scenario)",
        ]
        chosen = [
            i
            for k in shortlist
            for i, item in enumerate(candidates)
            if item.startswith(k + " is ")
        ]
        chosen = (chosen + [i for i in range(len(candidates)) if i not in chosen])[:4]
        mode = "Template selection"
        local = os.environ.get("ARCHIMEDES_OLLAMA_MODEL") if not BUCKET else None
        if local:
            try:
                chosen = validate_selection(
                    local_rank(local, candidates), len(candidates)
                )
                mode = (
                    "Local Ollama · " + local + " · selection of calculated statements"
                )
            except Exception as err:
                app.logger.warning("Local briefing fallback (%s)", type(err).__name__)
                mode = (
                    "Template fallback · local model unavailable or invalid selection"
                )
        elif model:
            try:
                reply = boto3.client("bedrock-runtime").converse(
                    modelId=model,
                    messages=[
                        {
                            "role": "user",
                            "content": [
                                {
                                    "text": "Select up to four relevant observations for an IPO committee briefing. Return only a JSON array of unique zero-based indices. "
                                    + json.dumps(candidates)
                                }
                            ],
                        }
                    ],
                    inferenceConfig={"maxTokens": 48, "temperature": 0},
                )
                selected = json.loads(reply["output"]["message"]["content"][0]["text"])
                chosen = validate_selection(selected, len(candidates))
                mode = "Bedrock · selection of calculated statements"
            except Exception:
                mode = "Template fallback"
        s["briefing_mode"] = mode
        s["briefing"] = [candidates[i] for i in chosen]
        log(s, "Briefing generated", reason=mode)
    elif action == "approve":
        if g.team and any(
            entry["reviewer"] == session["actor"]
            and entry["action"]
            in (
                "Document added",
                "Reviewer adjustment",
                "Cited addition",
                "Case label corrected",
            )
            for entry in s["audit"]
        ):
            abort(403, "An independent reviewer must review this case.")

        if (
            s["approved"]
            or not any(f["unit"] != "text" for f in s["facts"].values())
            or active_blocks(analyse(s)[2])
        ):
            abort(
                409,
                "Supply numerical evidence and resolve blocking inconsistencies before marking the draft reviewed.",
            )
        log(
            s,
            "Draft reviewed",
            reason="Acknowledged outstanding policy and evidence exceptions",
        )
        s["approved"] = True
    else:
        abort(404)
    save(s)
    return redirect(
        url_for(
            "case",
            cid=cid,
            tab={
                "upload": "Documents",
                "select_policy": "Review",
                "resolve": "Review",
                "approve": "Outputs",
                "correct": "Working",
                "add": "Working",
                "comment": "Review",
                "align": "Overview",
                "brief": "Outputs",
            }[action],
        )
    )


def verified_source(key):
    if not re.fullmatch("[0-9a-f]{64}", key):
        abort(404)
    try:
        data = (
            storage().get_object(Bucket=BUCKET, Key="documents/" + key)["Body"].read()
            if BUCKET
            else (DATA / key).read_bytes()
        )
    except FileNotFoundError:
        abort(409, "Source file missing. Upload the original file again to restore it.")
    if hashlib.sha256(data).hexdigest() != key:
        abort(
            409,
            "Source checksum changed. Restore the original file before relying on its citations.",
        )
    return data


@app.get("/case/<cid>/doc/<key>")
def document(cid, key):
    doc = next((d for d in load(cid)["docs"] if d["hash"] == key), None)
    if not doc or doc.get("metadata", {}).get("source_type") == "Template only":
        abort(404)
    if BUCKET:
        return redirect(
            storage().generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": BUCKET,
                    "Key": "documents/" + key,
                    "ResponseContentType": "application/pdf"
                    if doc["name"].lower().endswith(".pdf")
                    else "application/octet-stream",
                },
                ExpiresIn=180,
            )
        )
    return send_file(
        io.BytesIO(verified_source(key)),
        download_name=doc["name"],
        as_attachment=not doc["name"].lower().endswith(".pdf"),
    )


@app.get("/case/<cid>/evidence")
def evidence(cid):
    import pypdfium2 as pdf
    from PIL import ImageDraw

    s = load(cid, request.args.get("v", type=int))
    f = s["facts"].get(request.args.get("field", ""))
    if not f:
        abort(404)
    key = f["source"]
    doc = next(d for d in s["docs"] if d["hash"] == key)
    if not doc["name"].lower().endswith(".pdf"):
        abort(404)
    data = verified_source(key)
    with pdf.PdfDocument(data) as document:
        page = document[f["page"] - 1]
        tp = page.get_textpage()
        scale = min(1.5, 3000 / max(page.get_size()))
        img = page.render(scale=scale).to_pil().convert("RGB")
        query = f["excerpt"].splitlines()[0][:55]
        if f.get("cell_box") and f.get("header_box"):
            boxes = [
                (x - 2, y - 2, r + 2, t + 2)
                for x, y, r, t in (f["header_box"], f["cell_box"])
            ]
        else:
            hit = tp.search(query).get_next() if query else None
            boxes = [tp.get_rect(i) for i in range(tp.count_rects(*hit))] if hit else []
        if boxes:
            draw = ImageDraw.Draw(img)
            for left, bottom, right, top in boxes:
                draw.rectangle(
                    (
                        left * scale,
                        (page.get_height() - top) * scale,
                        right * scale,
                        (page.get_height() - bottom) * scale,
                    ),
                    outline="#ba4930",
                    width=3,
                )
        buf = io.BytesIO()
        img.save(buf, "PNG")
        buf.seek(0)
    return send_file(buf, mimetype="image/png")


@app.get("/case/<cid>/requests/<int:version>")
def evidence_request(cid, version):
    s = load(cid, version)
    out = io.StringIO()
    rows = csv.writer(out)
    rows.writerow(
        ["field", "unit", "value", "evidence", "requested_from", "request_status"]
    )
    for key, owner, status, doc in evidence_list(s):
        rows.writerow([key, field_unit(key), "", "", owner, status])
    return send_file(
        io.BytesIO(out.getvalue().encode("utf-8-sig")),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"Evidence_request_v{version}.csv",
    )


@app.get("/case/<cid>/export/<int:version>/<kind>")
def download(cid, version, kind):
    if kind not in ["working", "note", "exceptions", "audit"]:
        abort(404)
    s = load(cid, version)
    if not BUCKET:
        for doc in s["docs"]:
            verified_source(doc["hash"])
    body, ext = export(s, kind)
    return send_file(
        io.BytesIO(body),
        as_attachment=True,
        download_name=f"{secure_filename(s['name'])}_{kind}_v{version}.{ext}",
    )


def reference_case():
    s = new("Synthetic Orchard Limited", "Mainboard")
    for name, role in [
        ("Synthetic_Offer.pdf", "Official filing"),
        ("Synthetic_Accounts.pdf", "RHP"),
        ("Synthetic_Anchor.pdf", "Anchor filing"),
        ("Synthetic_Filing.csv", "Reference"),
    ]:
        ingest(
            s,
            name,
            (ROOT / "samples" / name).read_bytes(),
            dict(source_type=role, classification="Synthetic", owner="Demo issuer"),
        )
    save(s)
    return s


@app.post("/reference")
def reference():
    s = reference_case()
    if request.form.get("exercise") == "training":
        for name in (
            "Synthetic_application.csv",
            "Synthetic_policy.csv",
            "Synthetic_rules.json",
            "Synthetic_conflict.csv",
        ):
            ingest(
                s,
                name,
                (ROOT / "samples" / name).read_bytes(),
                {
                    "owner": "Demo analyst",
                    "classification": "Synthetic",
                    "source_type": "Reference",
                },
            )
            save(s)
        return redirect(url_for("case", cid=s["id"], tab="Review"))
    return redirect("/case/" + s["id"])


def seed():
    if BUCKET:
        return
    with sqlite3.connect(DB) as db:
        if db.execute("select 1 from revisions limit 1").fetchone():
            return
    with app.test_request_context():
        reference_case()


if __name__ == "__main__":
    seed()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8765")), threaded=False)
