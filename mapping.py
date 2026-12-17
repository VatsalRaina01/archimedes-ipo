"""Use only an ordered list of known labels from a reference document.
No formulas, sample values, embedded files or external relationships are copied.
"""

import re
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from openpyxl import load_workbook

ALIASES = {
    "executive summary": "Issuer name",
    "background": "Issuer profile",
    "business overview": "Issuer profile",
    "competitive strengths": "Strengths",
    "promoter background": "Promoters",
    "current exposure summary": "Exposure scope and date",
    "proposal": "Proposed application",
    "investment policy guidelines": "Policy version",
    "deviation": "Deviation assessment",
    "post issue p/e": "Upper band P/E (PAT per pre-issue share)",
    "peer comparison": "Peer comparison",
    "company": "Issuer name",
    "issuer": "Issuer name",
    "issue opening day": "Open date",
    "issue closing day": "Close date",
    "listing": "Exchange listing",
    "eps annualized for fy": "EPS (PAT per pre-issue share)",
    "p/e at upper band": "Upper band P/E (PAT per pre-issue share)",
    "p/e at lower band": "Lower band P/E (PAT per pre-issue share)",
    "post issue market cap (in crs)": "Market cap at upper band",
    "lot size": "Market lot",
    "cost of funds": "Funding cost (simple interest)",
    "expected listing premium": "Scenario premium per share",
    "expected listing price": "Scenario listing price",
    "expected return (net of cost)": "Scenario net gain",
    "recommendation": "Committee decision",
}
for key in (
    "Upper band",
    "Lower band",
    "Symbol",
    "Issuer name",
    "Market lot",
    "Industry",
    "Issuer profile",
    "Objects of issue",
    "Risks",
    "Strengths",
    "Promoters",
    "Peer comparison",
    "Anchor assessment",
    "Face value",
    "Market cap at upper band",
    "Upper band P/E (diluted EPS)",
    "Group allotment",
    "Approval authority",
):
    ALIASES[key.lower()] = key


def parse(name, body):
    kind = "note" if name.lower().endswith(".docx") else "working"
    with ZipFile(BytesIO(body)) as z:
        parts = z.infolist()
        if len(parts) > 1500 or sum(i.file_size for i in parts) > 24 * 1024**2:
            raise ValueError("Template too large.")
        if any(
            "vbaproject" in i.filename.lower()
            or "/embeddings/" in i.filename.lower()
            or i.flag_bits & 1
            for i in parts
        ):
            raise ValueError("Remove macros, attachments and encryption.")
    order = []
    broken = 0

    def accept(v):
        label = " ".join(str(v).lower().split()).strip(" :{}")
        key = ALIASES.get(re.sub(r"(eps annualized for fy)\s*\d+$", r"\1", label))
        if key and key not in order:
            order.append(key)

    if kind == "note":
        d = Document(BytesIO(body))
        for p in d.paragraphs:
            accept(p.text)
        for t in d.tables:
            for row in t.rows:
                if row.cells:
                    accept(row.cells[0].text)
    else:
        book = load_workbook(BytesIO(body), read_only=True, keep_links=False)
        try:
            if len(book.sheetnames) > 30:
                raise ValueError("Too many reference sheets.")
            for sheet in book:
                if sheet.sheet_state != "visible":
                    continue
                if (sheet.max_column or 0) > 200 or (sheet.max_row or 0) > 3000:
                    raise ValueError("Use a compact template.")
                for row in sheet.iter_rows(
                    max_col=min(200, sheet.max_column or 200),
                    max_row=sheet.max_row or 3000,
                ):
                    for c in row:
                        if c.data_type == "f":
                            broken += int("#REF!" in str(c.value))
                        elif c.data_type in ("s", "inlineStr"):
                            accept(c.value)
        finally:
            book.close()
    if not order:
        raise ValueError(
            "Template has no supported labels. Try Issuer name, Upper band or Risks."
        )
    return kind, dict(fields=order, broken=broken)


def rows(s, kind, metrics, invalid):
    mapping = s.get("layouts", {}).get(kind, {})
    computed = {m["key"]: m for m in metrics}
    docs = {d["hash"]: d["name"] for d in s["docs"]}
    for k in mapping.get("fields", []):
        f = s["facts"].get(k)
        m = computed.get(k)
        if k in invalid or k in s["conflicts"]:
            yield [k, "On hold", "Review exceptions"]
        elif f:
            unit = "" if f["unit"] == "text" else " " + f["unit"]
            yield [k, f["value"] + unit, docs[f["source"]] + " · " + str(f["page"])]
        elif m and m["value"] is not None:
            yield [
                k,
                m["value"] + " " + m["unit"],
                "Calculated from " + ", ".join(m["inputs"]),
            ]
        else:
            yield [
                k,
                "Pending",
                "Committee only" if k == "Committee decision" else "Evidence required",
            ]
