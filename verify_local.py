"""Opt-in smoke tests. Use --model phi:latest or --ocr or both. Local data only."""

import argparse
import os
import tempfile
import time
from difflib import SequenceMatcher
from io import BytesIO
from pathlib import Path


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--ocr", action="store_true")
    args = parser.parse_args()
    if not (args.model or args.ocr):
        parser.error("Choose --ocr or --model NAME")
    for key in (
        "BEDROCK_MODEL_ID",
        "CASE_BUCKET",
        "ENABLE_TEXTRACT",
        "REVIEW_PASSWORD",
        "ARCHIMEDES_OLLAMA_MODEL",
    ):
        os.environ.pop(key, None)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        os.environ["ARCHIMEDES_DATA"] = temp
        import app as a

        client = a.app.test_client()
        client.get("/")
        with client.session_transaction() as st:
            token = st["token"]
        if args.model:
            os.environ["ARCHIMEDES_OLLAMA_MODEL"] = args.model
            with a.app.test_request_context():
                s = a.reference_case()
            expected = {
                f"{m['key']} is {m['value']} {m['unit']} (calculated from {', '.join(m['inputs'])})."
                for m in a.analyse(s)[0]
                if m["value"] is not None
            }
            start = time.perf_counter()
            url = "/case/" + s["id"]
            r = client.post(url + "/brief", data={"token": token, "version": 1})
            t = a.load(s["id"])
            print(
                "Mode",
                t.get("briefing_mode"),
                "seconds",
                round(time.perf_counter() - start, 2),
                flush=True,
            )
            assert r.status_code == 302 and t["briefing_mode"].startswith(
                "Local Ollama"
            )
            assert (
                1 <= len(t["briefing"]) == len(set(t["briefing"])) <= 4
                and set(t["briefing"]) <= expected
            )
            assert s["facts"] == t["facts"] and a.analyse(s) == a.analyse(t)
            assert client.get(url + "/export/2/note").status_code == 200
            print(
                "Verified statements",
                len(t["briefing"]),
                [line.split(" is ")[0] for line in t["briefing"]],
            )
        if args.ocr:
            b = (Path(__file__).parent / "samples/Synthetic_Hindi.pdf").read_bytes()
            url = client.post(
                "/new", data={"token": token, "name": "Training", "kind": "SME"}
            ).location
            r = client.post(
                url + "/upload",
                data={
                    "token": token,
                    "version": 1,
                    "ocr": "bilingual",
                    "file": (BytesIO(b), "Synthetic_Hindi.pdf"),
                },
            )
            assert r.status_code == 302, r.data[:500]
            s = a.load(url.split("/")[-1])
            assert len(s["facts"]) == 1
            f = next(iter(s["facts"].values()))
            assert (
                f["key"].startswith("OCR excerpt")
                and f["unit"] == "text"
                and f["page"] == 1
            )
            target = "निवेश समिति की बैठक कंपनी की कुल आय और शुद्ध लाभ वित्तीय वर्ष 2025 में बिक्री 500 करोड़ रुपये रही जोखिम की समीक्षा आवश्यक है"
            result = " ".join(f["value"].split())
            print("OCR normalized sample", result)
            print(
                "SequenceMatcher similarity",
                round(SequenceMatcher(None, target, result).ratio(), 4),
            )
            assert "निवेश" in result and "समिति" in result and "लाभ" in result
            assert (
                client.post(
                    url + "/approve", data={"token": token, "version": 2}
                ).status_code
                == 409
            )
            assert any(x[1] == "OCR review" for x in a.analyse(s)[2])
            print("OCR kept separate from numerical inputs.")


if __name__ == "__main__":
    run()
