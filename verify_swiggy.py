"""Regression for a mixed offer with quarterly and annual columns and unpriced shares."""

import hashlib
import os
import sys
import tempfile
import time
from io import BytesIO
from pathlib import Path

from docx import Document
from openpyxl import load_workbook


def run(path):
    import app

    raw = path.read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "6084cdde9a52c1f8fa7960becbeba92d68d2a7cb9083bacf5321d2ba720ed0e8"
    ), "Use the 28 October 2024 RHP in README.md"
    client = app.app.test_client()
    client.get("/")
    with client.session_transaction() as session:
        token = session["token"]
    base = client.post(
        "/new", data=dict(token=token, name="Swiggy Limited", kind="Mainboard")
    ).location
    cid = base.split("/")[-1]
    start = time.perf_counter()
    result = client.post(
        base + "/upload",
        data=dict(
            token=token, version=1, source_type="RHP", file=(BytesIO(raw), path.name)
        ),
    )
    assert result.status_code == 302, result.data[:550]
    state = app.load(cid)
    f = state["facts"]
    print(
        "Swiggy fields",
        len(f),
        "seconds",
        round(time.perf_counter() - start, 2),
        "conflicts",
        list(state["conflicts"]),
    )
    assert not state["conflicts"]
    checks = []
    for field, numbers in {
        "Revenue": ["112473.90", "82645.96", "57048.97"],
        "PAT": ["-23502.43", "-41793.05", "-36288.96"],
        "EPS": ["-10.70", "-19.33", "-18.62"],
        "Diluted EPS": ["-10.70", "-19.33", "-18.62"],
        "Net worth": ["77914.61", "90566.12", "122669.12"],
        "Income": ["116343.49", "87144.53", "61197.77"],
        "Total Assets": ["105294.21", "112806.45", "144057.36"],
        "Total Equity": ["77914.61", "90566.12", "122669.12"],
        "Total Liabilities": ["27379.60", "22240.33", "21388.24"],
        "Cash and equivalents": ["8870.51", "8325.21", "10961.31"],
    }.items():
        for year, n in zip([2024, 2023, 2022], numbers):
            checks.append(
                (
                    f"{field} FY{year}",
                    n,
                    292 if field.startswith(("Total ", "Cash ")) else 24,
                    "INR" if field.endswith("EPS") else "INR Mn",
                )
            )
    checks.extend(
        [
            ("Borrowings FY2024", "2111.86", 24, "INR Mn"),
            ("Pre issue shares", "2123066748", 97, "shares"),
            ("OFS shares", "175087863", 97, "shares"),
            ("Fresh issue amount", "44990", 97, "INR Mn"),
            ("Employee reserved shares", "750000", 97, "shares"),
        ]
    )
    for key, value, page, unit in checks:
        assert key in f, (key, list(f))
        assert (f[key]["value"], f[key]["page"], f[key]["unit"], f[key]["source"]) == (
            value,
            page,
            unit,
            state["docs"][0]["hash"],
        ), (key, f[key])
    assert not set(f) & {
        "Borrowings FY2023",
        "Borrowings FY2022",
        "Upper band",
        "Post issue shares",
    }
    assert f["PAT 3M Jun 2024"]["value"] == "-6110.07"
    assert f["Issuer name"]["value"] == "SWIGGY LIMITED"
    assert (
        client.get(base + "/evidence", query_string={"field": "PAT FY2024"}).mimetype
        == "image/png"
    )
    for kind in ["working", "note", "exceptions", "audit"]:
        r = client.get(base + "/export/2/" + kind)
        assert r.status_code == 200 and r.data
        if kind == "working":
            rows = {
                row[0]: row
                for row in load_workbook(BytesIO(r.data))["Calculations"].values
            }
            assert rows["Upper band P/E"][1:3] == (None, None)
            assert rows["Balance sheet difference FY2024"][2] == 0
        if kind == "note":
            assert Document(BytesIO(r.data)).tables
    assert (
        client.post(
            base + "/upload",
            data=dict(
                token=token,
                version=2,
                file=(
                    BytesIO(b"field,value,evidence\nUpper band,100,illustrative only"),
                    "Synthetic_price.csv",
                ),
            ),
        ).status_code
        == 302
    )
    m = {item["key"]: item["value"] for item in app.analyse(app.load(cid))[0]}
    assert m["Upper band gross offer at fresh issue cap"] == "6249.8786"
    assert m["Upper band P/E"] is None and m["Market cap at upper band"] is None
    print(
        len(checks),
        "reference values with units and pages matched. Missing amounts, quarter, loss, scenarios and exports passed.",
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        os.environ["ARCHIMEDES_DATA"] = temp
        for k in (
            "ARCHIMEDES_OLLAMA_MODEL",
            "CASE_BUCKET",
            "REVIEW_PASSWORD",
            "ENABLE_TEXTRACT",
            "BEDROCK_MODEL_ID",
        ):
            os.environ.pop(k, None)
        run(Path(sys.argv[1]))
