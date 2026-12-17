"""Regression against the public Ola Electric RHP, July 2024."""

import hashlib
import os
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

for key in (
    "BEDROCK_MODEL_ID",
    "ARCHIMEDES_OLLAMA_MODEL",
    "CASE_BUCKET",
    "ENABLE_TEXTRACT",
    "REVIEW_PASSWORD",
):
    os.environ.pop(key, None)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    os.environ["ARCHIMEDES_DATA"] = temp
    import app as a

    raw = Path(sys.argv[1]).read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "eb4803cb9cf93b9da23a6de071f12391893a7999aa0a9cec03a8f3ca5287fd29"
    )
    s = a.new("Ola Electric Mobility Limited", "Mainboard")
    with a.app.test_request_context():
        a.ingest(s, "Ola_RHP.pdf", raw)
        a.save(s)
    f = s["facts"]
    assert not s["conflicts"]
    count = 0
    for key, page, values in [
        ("PAT", 20, "-15844.00 -14720.79 -7841.50"),
        ("EPS", 20, "-4.35 -3.91 -2.23"),
        ("Diluted EPS", 20, "-4.35 -3.91 -2.23"),
        ("NAV per share", 20, "5.54 6.26 10.43"),
        ("Net worth", 20, "20193.39 23564.44 36614.52"),
        ("Borrowings", 20, "23892.10 16457.53 7504.07"),
        ("Income", 20, "52432.70 27826.97 4562.60"),
        ("Total Assets", 86, "77354.09 55731.69 53958.63"),
        ("Total Equity", 86, "20193.39 23564.44 36614.52"),
        ("Total Liabilities", 86, "57160.70 32167.25 17344.11"),
        ("Cash and equivalents", 86, "1071.14 2429.09 12350.01"),
        ("Revenue", 87, "50098.31 26309.27 3734.23"),
        ("Operating cash flow", 88, "-6330.87 -15072.71 -8849.54"),
    ]:
        for year, value in zip([2024, 2023, 2022], values.split()):
            item = f[f"{key} FY{year}"]
            unit = "INR" if key in ("EPS", "Diluted EPS", "NAV per share") else "INR Mn"
            assert (
                D(item["value"]) == D(value)
                and item["unit"] == unit
                and item["page"] == page
            ), (key, item)
            count += 1
    assert "Upper band" not in f and "Post issue shares" not in f
    metrics = {m["key"]: m["value"] for m in a.analyse(s)[0]}
    assert (
        D(metrics["PAT margin FY2024"]) < 0
        and metrics["Market cap at upper band"] is None
    )
    for k in ["working", "note", "exceptions", "audit"]:
        assert len(a.export(s, k)[0]) > 100
    print(
        "Ola RHP",
        len(f),
        "fields.",
        count,
        "annual figures matched including pages and units. Four exports generated.",
    )
