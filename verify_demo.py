"""Run local reviewer checks against an isolated, temporary database."""

import os
import sqlite3
from contextlib import closing
from io import BytesIO
from tempfile import TemporaryDirectory
from time import perf_counter

with TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    os.environ["ARCHIMEDES_DATA"] = temp
    for key in (
        "ARCHIMEDES_OLLAMA_MODEL",
        "CASE_BUCKET",
        "BEDROCK_MODEL_ID",
        "ENABLE_TEXTRACT",
        "REVIEW_PASSWORD",
    ):
        os.environ.pop(key, None)
    import app as a

    start = perf_counter()
    a.seed()
    elapsed = perf_counter() - start
    with closing(sqlite3.connect(a.DB)) as db:
        case_id = db.execute("select id from revisions").fetchone()[0]
    case = a.load(case_id)

    def m(state):
        return {metric["key"]: metric["value"] for metric in a.analyse(state)[0]}

    expected = {
        "Market cap at upper band": "2400.0000",
        "One lot at upper band": "14400.0000",
        "Upper band P/E (PAT per pre-issue share)": "32.0000",
        "Lower band P/E (PAT per pre-issue share)": "30.4000",
    }
    for field, value in expected.items():
        assert m(case)[field] == value, field
    print(
        f"Synthetic Orchard: {len(case['facts'])} inputs in {elapsed:.2f}s, four reference calculations matched"
    )
    with a.app.test_client() as c:
        c.get("/")
        with c.session_transaction() as ses:
            token = ses["token"]
        result = c.post(
            "/new", data=dict(token=token, name="Synthetic second issuer", kind="SME")
        )
        base = result.location
        other = base.rsplit("/", 1)[1]

        def submit(action, **fields):
            return c.post(
                base + "/" + action,
                data=dict(token=token, version=a.load(other)["version"], **fields),
            ).status_code

        def upload(rows):
            raw = ("field,value,unit,evidence\n" + rows).encode()
            return submit("upload", file=(BytesIO(raw), "evidence.csv"))

        assert (
            upload(
                "PAT FY2024,3,INR Mn,fixture\nPAT FY2025,4,INR Mn,fixture\nRevenue FY2026,12,INR Mn,fixture\nPost issue shares,1000000,shares,fixture\nUpper band,25,INR,fixture"
            )
            == 302
        )
        checks = lambda: {x["name"]: x for x in a.analyse(a.load(other))[1]}
        assert checks()["Profitability"]["status"] == "Manual review"
        assert upload("PAT FY2026,-1,INR Mn,fixture") == 302
        assert checks()["Profitability"]["status"] == "Conditional fail"
        assert m(a.load(other))["Market cap at upper band"] == "2.5000"
        assert upload("EPS FY2026,2,INR Cr,fixture") == 400
        assert upload("Post issue shares,0.5,shares,fixture") == 400
        source = a.load(other)["facts"]["PAT FY2026"]["source"]
        fix = dict(
            key="PAT FY2026",
            value="-2",
            source=source,
            reason="Verified transcription",
            excerpt="fixture",
        )
        for row in [1, 3]:
            assert submit("correct", page=row, **fix) == 400
        assert submit("correct", page=2, **fix) == 302
        assert a.load(other)["audit"][-1]["action"] == "Reviewer adjustment"
        assert a.load(other)["facts"]["PAT FY2026"]["value"] == "-2"
        print("Second issuer and reviewer correction tests passed")
