"""Evidence requests are a work list. A supplied document never establishes authorization."""

import re
from datetime import datetime, timedelta, timezone

import pypdfium2 as pdf

REQUESTS = {
    "Policy owner": [
        "Policy version",
        "Instrument eligibility",
        "Approval authority",
        "Issuer limit",
        "Annual limit",
        "Exposure limit",
    ],
    "Risk and treasury": [
        "Exposure scope and date",
        "Issuer utilisation",
        "Annual utilisation",
        "Exposure utilisation",
        "Group allotment",
        "Industry allotment",
        "Bank holding",
        "Single entity in-scope equity exposure",
        "Aggregate equity in-scope equity exposure",
        "Single issue subscription outstanding",
        "Portfolio subscription outstanding",
    ],
    "Finance": [
        "Last audited capital and reserves",
        "Latest quarter capital and reserves",
        "Previous audited net worth",
    ],
    "Deal team": [
        "Verified free float",
        "Proposed application",
        "Proposed equity investment",
        "Credit rating",
        "Rating outlook",
    ],
}


def evidence_list(s):
    docs = {d["hash"]: d for d in s["docs"]}
    for owner, fields in REQUESTS.items():
        for k in fields:
            f = s["facts"].get(k)
            if k == "Policy version" and not f and s.get("policy"):
                f = s["policy"]
            source = docs.get(f.get("source")) if f else None
            if k in s["conflicts"]:
                status = "Resolve conflict"
            elif not source:
                status = "Missing"
            else:
                meta = source.get("metadata", {})
                if meta.get("classification") == "Synthetic":
                    status = "Simulation only"
                elif not meta.get("owner") or not meta.get("asof"):
                    status = "Check owner and date"
                else:
                    try:
                        date = datetime.fromisoformat(meta["asof"])
                        if not date.tzinfo:
                            date = date.replace(
                                tzinfo=timezone(timedelta(hours=5, minutes=30))
                            )
                        if date > datetime.fromisoformat(source["time"]) + timedelta(
                            minutes=5
                        ):
                            raise ValueError
                        status = "Confirm scope and authority"
                    except (KeyError, TypeError, ValueError, OverflowError):
                        status = "Check date"
            yield k, owner, status, source


def find_passages(data, key, facts, query):
    """Literal search in verified page text and existing OCR excerpts. No automatic value assignment."""
    excerpts = {
        f["page"]: f["value"]
        for f in facts.values()
        if f["source"] == key and f["key"].startswith("OCR excerpt")
    }
    results = []
    with pdf.PdfDocument(data) as doc:
        for i in range(len(doc)):
            page = doc[i]
            try:
                text = excerpts.get(i + 1) or page.get_textpage().get_text_range()
                flat = " ".join(re.sub(r"[\x00-\x1f]", " ", text).split())
                hit = flat.lower().find(query.lower())
                if hit >= 0:
                    results.append(
                        (
                            i + 1,
                            flat[max(0, hit - 80) : hit + len(query) + 135],
                            i + 1 in excerpts,
                        )
                    )
                    if len(results) >= 20:
                        break
            finally:
                page.close()
    return results
