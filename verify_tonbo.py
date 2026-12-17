"""Opt-in reference replay. Supply four permitted public PDFs in argument order."""

import os
import sys
import tempfile
from decimal import Decimal as D
from io import BytesIO
from pathlib import Path
from time import perf_counter

from docx import Document
from openpyxl import load_workbook


def replay(client, files):
    import app

    client.get("/")
    with client.session_transaction() as ss:
        token = ss["token"]
    url = client.post(
        "/new",
        data=dict(name="Tonbo Imaging India Limited", kind="Mainboard", token=token),
    ).location
    cid = url.split("/")[-1]

    def state():
        return app.load(cid)

    def change(action, expected=302, **kwargs):
        res = client.post(
            url + "/" + action,
            data=dict(token=token, version=state()["version"], **kwargs),
        )
        assert res.status_code == expected, (action, res.status_code)

    def upload(body, name, kind, owner, day, classification="Public"):
        change(
            "upload",
            file=(BytesIO(body), name),
            source_type=kind,
            owner=owner,
            classification=classification,
            asof=day,
        )

    def metrics():
        return {m["key"]: m["value"] for m in app.analyse(state())[0]}

    assert len(files) == 4
    t = perf_counter()
    for (name, body), (kind, owner, date) in zip(
        files,
        [
            ("RHP", "Issuer", ""),
            ("Anchor filing", "Issuer", "2026-10-14"),
            ("Official filing", "Exchange", ""),
            ("Official filing", "Exchange", ""),
        ],
    ):
        upload(body, name, kind, owner, date)
    elapsed = perf_counter() - t
    base = state()
    f = base["facts"]
    assert not base["conflicts"]
    checks = [
        ("PAT FY2026", "508.80", "INR Mn", 94),
        ("EPS FY2026", "9.19", "INR", 94),
        ("Diluted EPS FY2026", "8.88", "INR", 94),
        ("Pre issue shares", "57282100", "shares", 111),
        ("Post issue shares", "57282100", "shares", 111),
        ("NAV per share FY2026", "96.57", "INR", 145),
        ("Borrowings FY2026", "1160.64", "INR Mn", 432),
        ("Borrowings FY2025", "781.35", "INR Mn", 432),
        ("Borrowings FY2024", "963.58", "INR Mn", 432),
        ("Upper band", "700", "INR", 2),
        ("Lower band", "665", "INR", 2),
    ]
    for k, v, u, p in checks:
        item = f[k]
        assert (D(item["value"]), item["unit"], item["page"]) == (D(v), u, p), (
            k,
            item["unit"],
            item["page"],
        )
    for key, pg in {
        "Risks": 27,
        "Industry": 165,
        "Strengths": 258,
        "Objects of issue": 139,
        "Issuer profile": 251,
        "Promoter and board": 305,
    }.items():
        assert f[key]["page"] == pg, key
    anchors = f["Anchor assessment"]["allocations"]
    assert len(anchors) == 43 and sum(r["shares"] for r in anchors) == 3648013
    assert all(D(r["price"]) * r["shares"] == D(r["amount"]) for r in anchors)
    vals = metrics()
    for key, value in {
        "Market cap at upper band": "4009.7470",
        "Upper band P/E": "76.1697",
        "Upper band P/E (diluted EPS)": "78.8288",
        "Upper band P/E (PAT per pre-issue share)": "78.8079",
        "Upper band price / reported NAV": "7.2486",
        "EV / EBITDA FY2026": "39.2823",
        "Top 5 anchor lines concentration": "31.6858",
    }.items():
        assert vals[key] == value, (key, vals.get(key))
    print(
        "Base case",
        len(f),
        "entries,",
        sum(x is not None for x in vals.values()),
        "of",
        len(vals),
        "metrics. Four local uploads took",
        round(elapsed, 2),
        "seconds.",
        flush=True,
    )
    print(
        "11 value/unit/page checks, 6 passage locations, 43 allocation lines and 7 calculated results matched."
    )
    # Use a labelled simulation and retain the clean revision for comparisons.
    samples = Path(__file__).parent / "samples"
    for fn in (
        "Synthetic_rules.json",
        "Synthetic_policy.csv",
        "Synthetic_application.csv",
    ):
        upload(
            (samples / fn).read_bytes(),
            fn,
            "Reference",
            "Training",
            "2026-10-17",
            "Synthetic",
        )
    upload(
        b"field,value,evidence\nUpper band,695,Deliberate test discrepancy for review\nScenario premium per share,20,Fictional sensitivity only\n",
        "Synthetic_snapshot.csv",
        "Market snapshot",
        "Exercise",
        "2026-10-17T12:00",
        "Synthetic",
    )
    conflict = state()
    assert (
        "Upper band" in conflict["conflicts"]
        and metrics()["Market cap at upper band"] is None
    )
    change("approve", 409)
    change(
        "resolve",
        key="Upper band",
        choice=next(
            i
            for i, x in enumerate(conflict["conflicts"]["Upper band"])
            if D(x["value"]) == 700
        ),
        reason="Exchange issue information on page 2 confirms the upper band of INR 700.",
    )
    assert metrics()["Market cap at upper band"] == "4009.7470"
    assert (
        next(x for x in app.analyse(state())[1] if x["name"] == "Group concentration")[
            "status"
        ]
        == "Fail"
    )
    assert app.load(cid, base["version"]) == base
    change("brief")
    change("approve")
    s = state()
    assert s["approved"]
    out = {}
    for k in ("working", "note", "exceptions", "audit"):
        r = client.get(url + "/export/" + str(s["version"]) + "/" + k)
        assert r.status_code == 200 and len(r.data) > 200
        out[k] = r.data
    assert (
        b"Conflict resolved" in out["audit"]
        and b"Group concentration" in out["exceptions"]
    )
    assert "Calculations" in load_workbook(BytesIO(out["working"])).sheetnames
    assert any(
        "Group concentration" in p.text
        for p in Document(BytesIO(out["note"])).paragraphs
    )
    print(
        "Conflict blocked, reviewer choice persisted, simulated breach retained. Four exports verified."
    )
    return url, base, conflict, s, out


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(
            "Supply local PDF paths in order: RHP, anchor letter, NSE issue information, post-anchor parameters."
        )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        os.environ["ARCHIMEDES_DATA"] = directory
        for key in (
            "CASE_BUCKET",
            "REVIEW_PASSWORD",
            "ENABLE_TEXTRACT",
            "BEDROCK_MODEL_ID",
            "ARCHIMEDES_OLLAMA_MODEL",
        ):
            os.environ.pop(key, None)
        import app

        replay(
            app.app.test_client(),
            [(Path(p).name, Path(p).read_bytes()) for p in sys.argv[1:]],
        )
