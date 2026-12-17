"""Check a local copy of the issuer's April 2025 RHP through the upload workflow."""

import hashlib
import os
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from docx import Document
from openpyxl import load_workbook


def verify(path):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != "3fa567daaf105bc2caf9d4f10c821512f88e680d0c3d8326cd2ec1fd7e6070be":
        raise ValueError("Expected the April 22, 2025 RHP linked in the README")

    import app

    client = app.app.test_client()
    client.get("/")
    with client.session_transaction() as session:
        token = session["token"]
    created = client.post(
        "/new", data=dict(token=token, name="Ather Energy Limited", kind="Mainboard")
    )
    base = created.location
    case_id = base.rsplit("/", 1)[1]
    started = perf_counter()
    response = client.post(
        base + "/upload",
        data={
            "file": (BytesIO(raw), path.name),
            "token": token,
            "version": 1,
            "source_type": "RHP",
            "classification": "Public",
            "asof": "2025-04-22",
        },
    )
    assert response.status_code == 302, response.status_code
    elapsed = perf_counter() - started
    case = app.load(case_id)
    facts = case["facts"]
    assert not case["conflicts"]

    def check(field, expected, unit, page):
        fact = facts[field]
        assert fact["source"] == digest and fact["page"] == page, field
        assert fact["unit"] == unit and fact["value"] == str(expected), field

    # The 19 reference fields were transcribed from PDF pages 30 and 129.
    annual = {
        "Revenue": (17538, 17809, 4089),
        "PAT": (-10597, -8645, -3441),
        "EPS": (-47, -48, -27),
        "Net worth": (5459, 6137, 2249),
        "Borrowings": (3149, 4852, 2984),
    }
    for label, values in annual.items():
        for year, value in zip((2024, 2023, 2022), values):
            check(f"{label} FY{year}", value, "INR" if label == "EPS" else "INR Mn", 30)
    check("Pre issue shares", 290643469, "shares", 129)
    check("OFS shares", 11051746, "shares", 129)
    check("Employee reserved shares", 100000, "shares", 129)
    check("Fresh issue amount", 26260, "INR Mn", 129)

    check("Revenue 9M Dec 2024", 15789, "INR Mn", 30)
    check("PAT 9M Dec 2023", -7764, "INR Mn", 30)
    check("Total Assets FY2024", 19135, "INR Mn", 115)
    check("Total Equity FY2024", 5459, "INR Mn", 115)
    check("Income FY2024", 17891, "INR Mn", 116)
    assert not {"Upper band", "Lower band", "Post issue shares"}.intersection(facts)
    for tab in ["Overview", "Documents", "Working", "Review", "Outputs"]:
        assert client.get(base, query_string={"tab": tab}).status_code == 200
    source = client.get(
        base + "/evidence", query_string={"field": "PAT FY2024", "v": 2}
    )
    assert source.status_code == 200 and source.mimetype == "image/png"
    for kind in ["working", "note", "exceptions", "audit"]:
        download = client.get(f"{base}/export/2/{kind}")
        assert download.status_code == 200 and download.data
        if kind == "working":
            workbook = load_workbook(BytesIO(download.data))
            rows = {row[0]: row for row in workbook["Calculations"].values}
            assert rows["Upper band P/E"][1:3] == (None, None)
            assert rows["Market cap at upper band"][1:3] == (None, None)
        elif kind == "note":
            assert (
                "Ather Energy Limited"
                in Document(BytesIO(download.data)).paragraphs[1].text
            )
        elif kind == "exceptions":
            assert b"Not meaningful" in download.data

    # An added price cannot turn a loss into a meaningful earnings multiple.
    quote = b"field,value,evidence\nUpper band,200,Synthetic test only\n"
    uploaded = client.post(
        base + "/upload",
        data={
            "file": (BytesIO(quote), "synthetic.csv"),
            "token": token,
            "version": 2,
            "classification": "Synthetic",
        },
    )
    assert uploaded.status_code == 302
    metrics, checks, _ = app.analyse(app.load(case_id))
    assert all(m["value"] is None for m in metrics if "P/E" in m["key"])
    assert (
        next(c for c in checks if c["name"] == "Profitability")["status"]
        == "Conditional fail"
    )
    print(
        f"Ather: 19/19 selected values, units and citations matched. Upload took {elapsed:.2f}s."
    )
    print(
        "Interim periods, annual statements, source image, four exports and loss checks passed."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python verify_ather.py path/to/Ather_RHP.pdf")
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
        verify(Path(sys.argv[1]))
