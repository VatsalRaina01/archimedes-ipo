"""Replay one or more original RHPs against pre-recorded physical PDF pages.

Usage: python verify_layout.py ../Vikram.pdf ../JSW.pdf
Read-only local input. The reference is used to score the upload, never to fill it.
"""

import csv
import hashlib
import io
import json
import os
import sys
import tempfile
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path

from docx import Document
from openpyxl import load_workbook
from PIL import Image


def replay(app, path, references):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest not in references:
        raise ValueError(f"Unrecognised PDF digest for {path.name}")
    case = references[digest]
    client = app.app.test_client()
    client.get("/")
    with client.session_transaction() as session:
        token = session["token"]
    url = client.post(
        "/new", data=dict(token=token, kind="Mainboard", name=case["name"])
    ).location
    upload = client.post(
        url + "/upload",
        data=dict(
            file=(io.BytesIO(raw), "prospectus.pdf"),
            source_type="RHP",
            owner="Issuer",
            classification="Public",
            version=1,
            token=token,
        ),
    )
    assert upload.status_code == 302, upload.status_code

    def state():
        return app.load(url.split("/")[-1])

    s = state()
    results = {}
    for key, (expected, unit, page) in case["refs"].items():
        f = s["facts"].get(key)
        if key in s["conflicts"]:
            flag = "held"
        elif not f:
            flag = "missing"
        elif f["unit"] != unit:
            flag = "unit"
        elif not (
            str(f["value"]).upper() == expected.upper()
            if unit == "text"
            else D(f["value"]) == D(expected)
        ):
            flag = "value"
        elif f["page"] != page or f["source"] != digest:
            flag = "citation"
        else:
            flag = "matched"
        results[key] = flag
    wrong = {k: v for k, v in results.items() if v != "matched"}
    evidence = next(
        (k for k, f in s["facts"].items() if f.get("cell_box") and k in results), None
    )
    if evidence:
        r = client.get(
            url + "/evidence", query_string=dict(field=evidence, v=s["version"])
        )
        assert r.status_code == 200
        img = Image.open(io.BytesIO(r.data)).convert("RGB")
        assert img.tobytes().count(bytes((186, 73, 48))) > 40
    # Independently recompute ratios only for fully matched source fields.
    metrics = {m["key"]: m["value"] for m in app.analyse(s)[0]}
    checked = 0
    for suffix in sorted({k[-6:] for k in results if " FY" in k}):
        for key, base in (
            ("PAT margin", "Revenue"),
            ("PAT / total income", "Income"),
            ("Return on closing net worth", "Net worth"),
        ):
            a, b = "PAT " + suffix, base + " " + suffix
            if results.get(a) != "matched" or results.get(b) != "matched":
                continue
            denominator = D(case["refs"][b][0])
            value = metrics.get(key + " " + suffix)
            if not denominator or value is None:
                continue
            expected = (100 * D(case["refs"][a][0]) / denominator).quantize(
                D("0.0001"), rounding=ROUND_HALF_UP
            )
            assert D(value) == expected, (key, suffix, value, expected)
            checked += 1
    res = client.post(url + "/brief", data=dict(token=token, version=s["version"]))
    version = state()["version"]
    for kind in ("working", "note", "exceptions", "audit"):
        r = client.get(f"{url}/export/{version}/{kind}")
        assert r.status_code == 200
        buf = io.BytesIO(r.data)
        if kind == "working":
            assert load_workbook(buf)["Inputs"].max_row - 1 == len(s["facts"])
        elif kind == "note":
            assert len(Document(buf).tables) > 3
        else:
            assert len(list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))) > 1
    print(
        f"{case['name']} {len(results) - len(wrong)}/{len(results)} exact, {checked} ratio checks, briefing HTTP {res.status_code}, four exports opened. {wrong}",
        flush=True,
    )
    assert wrong == case.get("expected_gaps", {}), wrong
    assert res.status_code == case.get("brief_status", 302)


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Supply one or more original PDF paths. See VALIDATION.md.")
    if not __debug__:
        raise SystemExit("Run without -O to enable checks.")
    for key in (
        "CASE_BUCKET",
        "BEDROCK_MODEL_ID",
        "ENABLE_TEXTRACT",
        "ARCHIMEDES_OLLAMA_MODEL",
        "REVIEW_PASSWORD",
    ):
        os.environ.pop(key, None)
    refs = json.loads(Path(__file__).with_name("layout_checks.json").read_text("utf-8"))
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        os.environ["ARCHIMEDES_DATA"] = tmp
        import app

        for name in sys.argv[1:]:
            replay(app, Path(name), refs)


if __name__ == "__main__":
    main()
