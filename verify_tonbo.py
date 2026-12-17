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


def verify_pack(state, out):
    """Check the actual generated workbook and note against this case revision."""
    import re

    book = load_workbook(BytesIO(out["working"]))
    note = Document(BytesIO(out["note"]))
    docs = {f"D{i}": d for i, d in enumerate(state["docs"], 1)}
    sources = list(book["Sources"].values)[1:]
    assert len(docs) == len(sources)
    for row in sources:
        assert docs[row[7]]["hash"] == row[6] and docs[row[7]]["name"] == row[0]
    inputs = book["Inputs"]
    assert inputs.max_row - 1 == len(state["facts"])
    refs = set()
    for row in list(inputs.rows)[1:]:
        k, val, unit, filename, page, excerpt, _, _, _, period, doc = [
            c.value for c in row
        ]
        fact = state["facts"][k]
        assert docs[doc]["hash"] == fact["source"] and filename == docs[doc]["name"]
        assert row[10].hyperlink.location == f"'Sources'!A{int(doc[1:]) + 1}"
        assert unit == fact["unit"] and page == fact["page"] and excerpt and period
        assert (
            str(val).lstrip("'") == fact["value"]
            if unit == "text"
            else D(str(val)) == D(fact["value"])
        )
        refs.add(f"{doc} · {page}")
    rows = {r[0]: r for r in list(book["Calculations"].values)[1:]}
    import app

    expected = {m["key"]: m["inputs"] for m in app.analyse(state)[0]}
    assert rows.keys() == expected.keys()
    for name, row in rows.items():
        if row[2] is None:
            continue
        deps = [inputs[f"A{i}"].value for i in re.findall(r"Inputs!B(\d+)", row[1])]
        assert (
            deps
            and set(deps) == set(expected[name])
            and row[4] == ", ".join(expected[name])
        ), name
    tables = [[[c.text for c in r.cells] for r in t.rows] for t in note.tables]
    words = [p.text for p in note.paragraphs]

    def passage(name):
        paragraph = words[words.index(name) + 1]
        return len(paragraph) > 32 and any("[" + ref + "]" in paragraph for ref in refs)

    def result(name):
        return any(
            r[0] == name
            and r[1] != "Pending"
            and D(r[1].split()[0]) == D(str(rows[name][2]))
            and r[2] != "—"
            for t in tables
            if t[0][0] == "Calculation"
            for r in t[1:]
        )

    def field(k):
        return any(
            r[0] == k and r[1].startswith(state["facts"][k]["value"]) and r[2] in refs
            for t in tables
            if t[0][0] == "Field"
            for r in t[1:]
        )

    fin = next(t for t in tables if t[0][0].startswith("INR Mn"))
    policy = next(t for t in tables if t[0][0] == "Control")
    assert len(policy) == book["Policy"].max_row
    for p, x in zip(policy[1:], list(book["Policy"].values)[1:], strict=True):
        assert p[:3] == [x[0], x[2] or "—", x[1]], p[0]
        if x[2]:
            assert any(ref in p[3] and ref in x[5] for ref in refs), p[0]
    assert any(p[0] == "Group concentration" and p[2] == "Fail" for p in policy)
    for t in tables:
        if t[0][0] == "Calculation":
            for r in t[1:]:
                if r[1] == "Pending":
                    continue
                assert D(r[1].split()[0]) == D(str(rows[r[0]][2])), r[0]
                assert all(ref in refs for ref in r[2].split(", ")), r[0]
    # Section 5 checklist. Recommendation is deliberately reserved for a person.
    populated = {
        "Executive summary": "Executive summary" in words
        and result("Market cap at upper band")
        and any("Group concentration" in p for p in words),
        "Company and industry": passage("Issuer profile") and passage("Industry"),
        "Issue details": all(
            field(k)
            for k in (
                "Issuer name",
                "Upper band",
                "OFS shares",
                "Open date",
                "Close date",
            )
        ),
        "Financial analysis": len(fin[0]) == 4
        and all(
            any(r[0] == k and all("[" in v for v in r[1:]) for r in fin[1:])
            for k in ("Revenue", "PAT", "EPS")
        ),
        "Strengths": passage("Strengths"),
        "Risks": passage("Risks"),
        "Valuation": result("Upper band P/E (PAT per pre-issue share)"),
        "Anchor assessment": passage("Anchor assessment")
        and result("Largest anchor allocation"),
        "Compliance status": len(policy) > 7 and "Policy review" in words,
        "Recommendation": False,
    }
    signoff = next(t for t in tables if t[0][0] == "Role")
    assert all(not any(r[1:]) for r in signoff[1:])
    assert sum(populated.values()) == 9, populated
    print(
        f"{len(state['facts'])} input links, {len(rows)} calculation rows and {len(policy) - 1} policy rows checked. 9/10 draft content groups populated. Recommendation reserved for committee."
    )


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
    verify_pack(s, out)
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
