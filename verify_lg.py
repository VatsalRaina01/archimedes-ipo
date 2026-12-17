"""Recheck a dated five-column filing. Run with an authorised local copy."""

import hashlib
import os
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

# Physical PDF pages. Values transcribed before the first extraction run.
PERIODS = ("3M Jun 2025", "3M Jun 2024", "FY2025", "FY2024", "FY2023")
ROWS = [
    ("Total Equity", (108,), "64842.73 44527.65 59701.70 37722.46 43562.45"),
    ("Revenue", (23, 110), "62629.38 64087.97 243666.38 213520.00 198682.39"),
    ("PAT", (23, 110), "5132.55 6796.46 22033.48 15110.68 13449.30"),
    ("EPS", (23,), "7.56 10.01 32.46 22.26 19.81"),
    ("Diluted EPS", (23,), "7.56 10.01 32.46 22.26 19.81"),
    ("Net worth", (23,), "64478.48 44163.40 59337.45 37358.21 43198.20"),
    ("NAV per share", (23,), "94.99 65.06 87.42 55.04 63.64"),
    ("Cash and equivalents", (108,), "45749.25 36060.72 37414.73 22226.05 27625.88"),
    ("Total Assets", (108,), "115164.43 92530.53 115171.45 84984.35 89921.20"),
    ("Total Liabilities", (109,), "50321.70 48002.88 55469.75 47261.89 46358.75"),
    ("Income", (110,), "63373.64 64667.97 246306.28 215571.18 201085.84"),
    ("Operating cash flow", (111,), "9418.90 14046.84 16538.92 16654.61 18708.28"),
]


def evaluate(path):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == "f86a7051dfc63c3d24f75b1285e6246210d50674ab661a0ca333f0cfb5817cd5"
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

        s = app.new("LG Electronics India Limited", "Mainboard")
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
                if k == "Revenue FY2023":
                    choices = s["conflicts"][k]
                    assert f is None
                    assert {
                        (o["page"], D(o["value"]), o["unit"], o["source"])
                        for o in choices
                    } == {
                        (23, D(value), unit, digest),
                        (110, D("198645.93"), unit, digest),
                    }
                    assert any(
                        "discontinued operations" in o["excerpt"] for o in choices
                    )
                    continue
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
        assert matched == 59, missing[:6]
        results = {x["key"]: x["value"] for x in app.analyse(s)[0]}
        assert results["Market cap at upper band"] is None
        assert (
            D(results["PAT margin FY2025"]) > 0 and results["PAT margin FY2023"] is None
        )
        for year in (2023, 2024, 2025):
            assert D(results[f"Balance sheet difference FY{year}"]) == 0
        for k in ("working", "note", "audit", "exceptions"):
            assert len(app.export(s, k)[0]) > 100
        print(
            "FY2023 revenue held for basis review. Balance sheets, profits, unpriced issue and all four exports verified."
        )


if __name__ == "__main__":
    evaluate(Path(sys.argv[1]))
