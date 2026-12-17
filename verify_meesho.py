"""Recheck a dated five-column filing. Run with an authorised local copy."""

import hashlib
import os
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

# Physical PDF pages. Values transcribed before the first extraction run.
PERIODS = ("6M Sep 2025", "6M Sep 2024", "FY2025", "FY2024", "FY2023")
ROWS = [
    ("Total Equity", (43, 147), "8503.84 21735.50 14455.18 22296.42 24719.15"),
    ("Revenue", (44, 149), "55775.38 43112.87 93899.03 76151.48 57345.19"),
    ("PAT", (44, 149), "-7007.18 -25128.91 -39417.05 -3276.41 -16719.02"),
    ("EPS", (44,), "-1.65 -6.21 -9.98 -0.87 -4.43"),
    ("Diluted EPS", (44,), "-1.65 -6.21 -9.98 -0.87 -4.43"),
    ("Net worth", (44,), "9688.74 22772.91 15618.77 23016.37 25483.14"),
    ("NAV per share", (44,), "2.28 5.58 3.68 6.10 6.76"),
    ("Borrowings", (44,), "0 148.11 0 0 0"),
    ("Cash and equivalents", (146,), "2555.47 1701.70 1470.58 1403.88 965.46"),
    ("Total Assets", (146,), "66403.88 64993.98 72260.87 41609.93 38533.49"),
    ("Total Liabilities", (148,), "57900.04 43258.48 57805.69 19313.51 13814.34"),
    ("Income", (149,), "58576.93 45448.83 99009.01 78592.42 58976.91"),
    ("Operating cash flow", (153,), "-8506.36 1355.33 5393.70 2202.00 -23081.91"),
]


def evaluate(path):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == "82a545ea4298862b92df484cf78d8f5043dce695cb89c276a4fbec673387ad49"
    for k in (
        "CASE_BUCKET",
        "REVIEW_PASSWORD",
        "BEDROCK_MODEL_ID",
        "ENABLE_TEXTRACT",
        "ARCHIMEDES_OLLAMA_MODEL",
    ):
        os.environ.pop(k, None)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["ARCHIMEDES_DATA"] = tmp
        import app

        s = app.new("Meesho Limited", "Mainboard")
        with app.app.test_request_context():
            app.ingest(
                s,
                path.name,
                raw,
                dict(source_type="RHP", classification="Public", owner="Issuer"),
            )
            app.save(s)
        missing = []
        wrong = []
        matched = 0
        for label, pages, values in ROWS:
            unit = (
                "INR" if label in ("EPS", "Diluted EPS", "NAV per share") else "INR Mn"
            )
            for period, value in zip(PERIODS, values.split(), strict=True):
                k = label + " " + period
                f = s["facts"].get(k)
                if not f:
                    missing.append(k)
                elif (
                    k in s["conflicts"]
                    or D(f["value"]) != D(value)
                    or f["unit"] != unit
                    or f["page"] not in pages
                    or f["source"] != digest
                ):
                    wrong.append(k)
                else:
                    matched += 1
        print(
            "Matched",
            matched,
            "missing",
            len(missing),
            "incorrect or disputed",
            wrong,
            flush=True,
        )
        assert matched == 65, missing[:6]
        results = {x["key"]: x["value"] for x in app.analyse(s)[0]}
        assert results["Market cap at upper band"] is None
        assert D(results["PAT margin FY2025"]) < 0
        for year in (2023, 2024, 2025):
            assert D(results[f"Balance sheet difference FY{year}"]) == 0
        for k in ("working", "note", "audit", "exceptions"):
            assert len(app.export(s, k)[0]) > 100
        print("Balance sheets, losses, unpriced issue and all four exports verified.")


if __name__ == "__main__":
    evaluate(Path(sys.argv[1]))
