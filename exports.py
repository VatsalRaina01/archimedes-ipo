"""Revision-specific review packs. Numeric cells link to the input register."""

import csv
import io
import re

from docx import Document
from docx.oxml import OxmlElement
from docx.shared import Inches, Pt, RGBColor
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.hyperlink import Hyperlink

import mapping
from controls import discrepancies, quality, severity
from engine import analyse


def safe(value):
    if not isinstance(value, str):
        return value
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", " ", value)
    return (
        "'" + value
        if value.lstrip().startswith(("=", "+", "-", "@"))
        or value.startswith(("\t", "\r", "\n"))
        else value
    )


def audit_rows(s):
    yield [
        "Version",
        "Timestamp UTC",
        "Reviewer",
        "Action",
        "Field",
        "Before",
        "After",
        "Reason",
        "Reference",
        "Unit",
        "Checksum",
    ]
    for e in s["audit"]:
        yield [
            e[k]
            for k in (
                "version",
                "time",
                "reviewer",
                "action",
                "field",
                "before",
                "after",
                "reason",
                "reference",
            )
        ] + [e.get("unit", ""), e.get("source", "")]
        if e["action"] == "Document added":
            doc = next((d for d in s["docs"] if d["hash"] == e["after"]), None)
            if not doc:
                continue
            for f in doc.get("observations", []):
                yield [
                    e["version"],
                    e["time"],
                    e["reviewer"],
                    "Original observation",
                    f["key"],
                    "",
                    f["value"],
                    "",
                    doc["name"] + " · " + str(f["page"]),
                    f["unit"],
                    doc["hash"],
                ]


def evidence(s, check, invalid, detailed=False):
    doc_ids = {d["hash"]: "D" + str(i) for i, d in enumerate(s["docs"], 1)}
    parts = []
    source = check.get("policy_source")
    if source in doc_ids:
        parts.append("Rule " + doc_ids[source])
    for k in check["inputs"]:
        f = s["facts"].get(k)
        if k in s["conflicts"]:
            ref = "Disputed"
        elif not f:
            ref = "Missing"
        else:
            ref = doc_ids[f["source"]] + " · " + str(f["page"])
            if k in invalid:
                ref += " (check basis)"
        parts.append(k + " → " + ref if detailed else ref)
    return " / ".join(dict.fromkeys(parts)) or "Evidence pending"


def note(s, label, docs, metrics, checks, issues, invalid):
    doc = Document()
    section = doc.sections[0]
    section.page_width = Inches(8.27)
    section.page_height = Inches(11.69)
    section.left_margin = section.right_margin = Inches(0.7)
    section.top_margin = section.bottom_margin = Inches(0.75)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(4)
    for n in ("Title", "Heading 1", "Heading 2"):
        doc.styles[n].font.color.rgb = RGBColor.from_string("154F44")
    section.header.paragraphs[
        0
    ].text = "ARCHIMEDES     /     INVESTMENT OPERATIONS                                      REVIEW COPY"
    section.footer.paragraphs[
        0
    ].text = f"Decision support only     •     {s['kind']}     •     Revision {s['version']}     /     "
    field = OxmlElement("w:fldSimple")
    from docx.oxml.ns import qn

    field.set(qn("w:instr"), "PAGE")
    section.footer.paragraphs[0]._p.append(field)
    facts = s["facts"]
    mm = {m["key"]: m for m in metrics}
    refs = {d["hash"]: "D" + str(i) for i, d in enumerate(s["docs"], 1)}

    def cite(f):
        return f"{refs[f['source']]} · {f['page']}"

    def table(head, rows, widths):
        t = doc.add_table(rows=0, cols=len(head))
        t.style = "Light Shading Accent 1"
        t.autofit = False
        for col, w in zip(t.columns, widths):
            col.width = Inches(w)
        for i, values in enumerate([head, *rows]):
            row = t.add_row()
            props = row._tr.get_or_add_trPr()
            if not i:
                props.append(OxmlElement("w:tblHeader"))
            if max(map(lambda v: len(str(v)), values)) < 800:
                props.append(OxmlElement("w:cantSplit"))
            for c, v, w in zip(row.cells, values, widths):
                c.width = Inches(w)
                c.text = str(v)
                for a in c.paragraphs:
                    a.paragraph_format.space_after = Pt(2)
                    for run in a.runs:
                        run.font.size = Pt(9)

    def sourced(k):
        f = facts.get(k)
        if (
            k == "Fresh issue amount"
            and not f
            and k not in s["conflicts"]
            and facts.get("Issue type", {}).get("value") == "Offer for sale only"
        ):
            return [k, "Not applicable · OFS only", cite(facts["Issue type"])]
        if not f:
            return [k, "Disputed" if k in s["conflicts"] else "Pending", "—"]
        return [
            k,
            f["value"]
            + (" " + f["unit"] if f["unit"] != "text" else "")
            + (" · verify basis" if k in invalid else ""),
            cite(f),
        ]

    def valuation(keys):
        rows = []
        for k in keys:
            v = mm.get(k)
            if not v:
                continue
            available = v["value"] is not None
            rows.append(
                [
                    k,
                    v["value"] + " " + v["unit"] if available else "Pending",
                    ", ".join(
                        dict.fromkeys(cite(facts[i]) for i in v["inputs"] if i in facts)
                    )
                    or "—",
                ]
            )
        if rows:
            table(
                ["Calculation", "Result", "Document · page / row"], rows, [3, 1.4, 2.4]
            )

    def passage(k):
        doc.add_heading(k, 2)
        f = facts.get(k)
        doc.add_paragraph(
            (
                "Filing excerpt for verification · "
                if f.get("method") == "PDF"
                and not f.get("reviewed")
                and k
                in {
                    "Industry",
                    "Risks",
                    "Issuer profile",
                    "Strengths",
                    "Objects of issue",
                    "Promoter and board",
                }
                else ""
            )
            + f["value"]
            + "  ["
            + cite(f)
            + "]"
            if f and k not in invalid
            else "Evidence or reviewer assessment pending."
        )

    doc.add_heading("Investment Committee | Draft", 0)
    doc.add_paragraph(label)
    layout = list(mapping.rows(s, "note", metrics, invalid))
    if layout:
        doc.add_heading("Mapped review fields", 1)
        table(["Reference field", "Current case", "Evidence"], layout, [1.8, 3.2, 1.8])
        doc.add_page_break()
    doc.add_heading("Executive summary", 1)
    high = sum(severity(status) == "High" for _, status, _ in issues)
    doc.add_paragraph(
        f"{len(facts)} sourced fields   /   {high} high-priority {'item' if high == 1 else 'items'}   /   "
        + (
            "Draft reviewed with exceptions disclosed."
            if s["approved"]
            else "Awaiting analyst review."
        )
    )
    doc.add_paragraph(
        "This working records evidence and scenarios. The committee retains the investment decision."
    )
    if s.get("briefing"):
        doc.add_paragraph("Calculated observations selected for review")
    for text in s.get("briefing", []):
        metric = next((m for m in metrics if text.startswith(m["key"] + " is ")), None)
        citations = (
            ", ".join(
                dict.fromkeys(cite(facts[k]) for k in metric["inputs"] if k in facts)
            )
            if metric
            else ""
        )
        doc.add_paragraph(text + (" [" + citations + "]" if citations else ""))
    if s.get("briefing"):
        doc.add_paragraph(
            "Briefing method · " + s.get("briefing_mode", "Calculation selection")
        )
    valuation(
        [
            "Market cap at upper band",
            "Offer at upper band after full employee discount",
            "Upper band P/E (PAT per pre-issue share)",
            "Largest anchor allocation",
        ]
    )
    doc.add_heading("Priority findings", 1)
    findings = [
        f"{k} — {status}. {why}"
        for k, status, why in issues
        if severity(status) == "High"
    ]
    for text in findings[:4] or [
        "Complete the policy and source reviews before relying on this draft."
    ]:
        doc.add_paragraph(text)
    doc.add_heading("Source key", 2)
    for d in s["docs"]:
        doc.add_paragraph(
            refs[d["hash"]]
            + "   "
            + d["name"]
            + "  ·  "
            + d.get("metadata", {}).get("classification", "Verify classification")
            + (
                "  ·  " + d["metadata"]["asof"]
                if d.get("metadata", {}).get("asof")
                else ""
            )
        )
    doc.add_heading("Issuer and offer", 1).paragraph_format.page_break_before = True
    table(
        ["Field", "Extracted or supplied value", "Source"],
        [
            sourced(k)
            for k in (
                "Issuer name",
                "Symbol",
                "Issue type",
                "Fresh issue amount",
                "OFS shares",
                "Pre issue shares",
                "Post issue shares",
                "Lower band",
                "Upper band",
                "Market lot",
                "Employee reserved shares",
                "Employee discount",
                "Open date",
                "Close date",
                "Exchange listing",
                "Lead managers",
                "Registrar",
            )
        ],
        [2, 3.65, 1.15],
    )
    if facts.get("Issue type", {}).get("value") == "Offer for sale only":
        doc.add_paragraph(
            "An OFS-only structure has no fresh issue proceeds. Gross and employee-adjusted amounts use separate bases."
        )
    for k in ["Issuer profile", "Industry", "Objects of issue"]:
        passage(k)
    doc.add_heading(
        "Financial analysis and valuation", 1
    ).paragraph_format.page_break_before = True
    years = sorted(
        set(k[-4:] for k in facts if re.search(r" FY20\d\d$", k)), reverse=True
    )[:3]
    if years:
        rows = []
        for field in (
            "Revenue",
            "Income",
            "PAT",
            "EBITDA",
            "Operating cash flow",
            "Net worth",
            "Borrowings",
            "EPS",
            "Diluted EPS",
            "NAV per share",
        ):
            values = []
            for y in years:
                k = field + " FY" + y
                values.append(
                    facts[k]["value"] + " [" + cite(facts[k]) + "]"
                    if k in facts and k not in invalid
                    else "Review"
                )
            rows.append([field, *values])
        table(
            ["INR Mn except per share", *["FY" + y for y in years]],
            rows,
            [2.1] + [4.7 / len(years)] * len(years),
        )
        doc.add_paragraph(
            "EPS and NAV per share use INR. Annual figures exclude the stub. Unavailable or disputed cells require review."
        )
    valuation(
        [
            k
            for k in mm
            if k.startswith(
                (
                    "Market cap",
                    "OFS value",
                    "Gross offer",
                    "Upper band",
                    "Lower band",
                    "EPS (",
                    "EV /",
                    "Enterprise value",
                    "Median disclosed",
                    "Upper diluted",
                    "Revenue CAGR",
                )
            )
        ]
    )
    doc.add_paragraph(
        "“Upper band P/E” uses reported basic EPS. The alternative earnings bases are labelled separately. Excel contains the input links and formulas."
    )
    passage("Peer comparison")
    doc.add_heading(
        "Application and exposure working", 1
    ).paragraph_format.page_break_before = True
    table(
        ["Field", "Evidence", "Source"],
        [
            sourced(k)
            for k in [
                "Proposed application",
                "Subscription multiple",
                "Annual funding rate",
                "Funding days",
                "Maximum QIB bid shares",
                "Exposure scope and date",
            ]
        ],
        [2.5, 3.2, 1.1],
    )
    valuation(
        [
            k
            for k in mm
            if k.endswith(
                (
                    "after application",
                    "after subscription",
                    "(simple interest)",
                    "allotment (scenario)",
                    "headroom",
                    "whole lots",
                    "down to lots",
                    "at upper band (scenario)",
                )
            )
        ]
    )
    if any(k.startswith("Scenario ") for k in mm):
        doc.add_heading("Listing sensitivity", 2)
        doc.add_paragraph(
            "Illustration only. Gross gain uses whole lots. Net gain deducts simple interest on the full application. Annualisation uses a 365-day year."
        )
        valuation([k for k in mm if k.startswith("Scenario ")])
    passage("Anchor assessment")
    valuation([k for k in mm if "anchor" in k.lower()])
    doc.add_paragraph(
        "The concentration measures use individual filing lines. Related funds and beneficial owners may span several lines."
    )
    doc.add_heading("Issuer review", 1).paragraph_format.page_break_before = True
    for title in [
        "Strengths",
        "Risks",
        "Promoters",
        "Promoter and board",
        "Contingent liabilities",
        "Legal and default review",
        "Conflict of interest review",
        "Deviation assessment",
    ] + (["Lead manager and market maker"] if s["kind"] == "SME" else []):
        passage(title)
    doc.add_heading("Policy review", 1).paragraph_format.page_break_before = True
    doc.add_paragraph(
        "Applicable rule file · "
        + s.get("policy", {}).get("version", "Version pending confirmation")
    )
    table(
        ["Control", "Observed", "Result", "Basis and review instructions"],
        [
            [
                c["name"],
                c["observed"] or "—",
                c["status"],
                c["rule"] + "\n" + evidence(s, c, invalid),
            ]
            for c in checks
        ],
        [1.55, 1.05, 1.12, 3.08],
    )
    doc.add_heading("Committee recommendation", 1)
    doc.add_paragraph(
        "Reserved for the authorized reviewer and competent authority. Check the exception report and approval route."
    )
    for e in s["audit"]:
        if e["action"] == "Reviewer comment":
            doc.add_paragraph(
                e["field"]
                + " · "
                + e["reason"]
                + "  ["
                + e["reviewer"]
                + ", v"
                + str(e["version"])
                + "]"
            )
    table(
        ["Role", "Name / decision", "Date / signature"],
        [
            ["Prepared by", "", ""],
            ["Reviewed by", "", ""],
            ["Authorized decision", "", ""],
        ],
        [2, 2.4, 2.4],
    )
    doc.add_heading(
        "Exceptions and follow-up", 1
    ).paragraph_format.page_break_before = True
    doc.add_paragraph(
        "Conditional results require validation. The accompanying Excel working records source pages, calculations and confidence. The audit CSV identifies changes."
    )
    if issues:
        table(["Field", "Status", "Required review"], issues, [2, 1.32, 3.48])
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), "docx"


def period(k, s, f):
    match = re.search(
        r"([369]M [A-Za-z]{3} 20\d\d|FY20\d\d|(?:Period ended|As at) .+)$", k
    )
    if match:
        return match[1]
    return (
        next(
            (
                d.get("metadata", {}).get("asof", "")
                for d in s["docs"]
                if d["hash"] == f["source"]
            ),
            "",
        )
        or "Check filing"
    )


def export(s, kind):
    metrics, checks, issues = analyse(s)
    issues.sort(key=lambda e: ["High", "Review", "Advisory"].index(severity(e[1])))
    docs = {d["hash"]: d["name"] for d in s["docs"]}
    facts = s["facts"]
    label = f"{s['name']} | {s['kind']} | Revision {s['version']}"
    if s.get("access"):
        label += " | ASSIGNED TEAM ONLY"
    if any(row[1] == "Identity mismatch" for row in issues):
        label += " | ISSUER MISMATCH"
    if any(
        d.get("metadata", {}).get("classification") == "Synthetic"
        or d["name"].lower().startswith("synthetic_")
        for d in s["docs"]
    ):
        label += " | SYNTHETIC INPUTS"
    invalid = {k for keys, _ in discrepancies(s) for k in keys}
    if kind in ["exceptions", "audit"]:
        out = io.StringIO()
        writer = csv.writer(out)
        rows = (
            [
                ["Field", "Status", "Reason", "Priority"],
                *[[k, status, msg, severity(status)] for k, status, msg in issues],
            ]
            if kind == "exceptions"
            else audit_rows(s)
        )
        for index, row in enumerate(rows):
            writer.writerow(
                ["Case and revision" if index == 0 else safe(label), *map(safe, row)]
            )
        return out.getvalue().encode("utf-8-sig"), "csv"
    if kind == "note":
        return note(s, label, docs, metrics, checks, issues, invalid)
    wb = Workbook()
    ws = wb.active
    ws.title = "Inputs"
    ws.append(
        [
            "Field",
            "Value",
            "Unit",
            "Source",
            "Page / row",
            "Evidence",
            "Review confidence",
            "Status",
            "Matching sources",
            "Period or date",
            "Document ID",
        ]
    )
    document_ids = {doc["hash"]: "D" + str(i) for i, doc in enumerate(s["docs"], 1)}
    positions = {}
    for k, f in facts.items():
        other = ", ".join(
            docs[m["source"]] + " · " + str(m["page"]) for m in f.get("matches", [])
        )
        ws.append(
            [
                safe(k),
                safe(f["value"]) if f["unit"] == "text" else float(f["value"]),
                f["unit"],
                safe(docs[f["source"]]),
                f["page"],
                safe(f["excerpt"]),
                quality(f),
                "Check basis"
                if k in invalid
                else "Reviewer decision"
                if f.get("reviewed")
                else "Check source",
                safe(other),
                safe(period(k, s, f)),
                document_ids[f["source"]],
            ]
        )
        positions[k] = ws.max_row
    sh = wb.create_sheet("Calculations")
    sh.append(
        [
            "Metric",
            "Excel formula",
            "Evaluated result",
            "Unit",
            "Inputs in formula order",
            "Status",
            "Basis period",
        ]
    )
    for m in metrics:
        formula = None
        if m["value"] is not None:
            refs = dict(
                zip(
                    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                    ["Inputs!B" + str(positions[k]) for k in m["inputs"]],
                )
            )
            formula = "=" + re.sub(r"\b[A-Z]\b", lambda t: refs[t[0]], m["formula"])
        sh.append(
            [
                m["key"],
                formula,
                float(m["value"]) if formula else None,
                m["unit"],
                ", ".join(m["inputs"]),
                "Calculated" if formula else "Review exceptions",
                ", ".join(
                    dict.fromkeys(
                        y for x in m["inputs"] for y in re.findall(r"FY20\d\d", x)
                    )
                )
                or "Case inputs",
            ]
        )
    for name, rows in [
        (
            "Policy",
            [
                [
                    "Rule",
                    "Status",
                    "Actual",
                    "Basis",
                    "Rule type",
                    "Input evidence (document · page or row)",
                    "Reviewer notes",
                ],
                *[
                    [
                        c["name"],
                        c["status"],
                        c["observed"],
                        c["rule"],
                        c["basis"],
                        evidence(s, c, invalid, True),
                        "\n".join(
                            f"v{e['version']} {e['reviewer']} · {e['reason']}"
                            for e in s["audit"]
                            if e["action"] == "Reviewer comment"
                            and e["field"] == c["name"]
                        )
                        or "—",
                    ]
                    for c in checks
                ],
            ],
        ),
        (
            "Exceptions",
            [
                ["Field", "Status", "Reason", "Priority"],
                *[[k, v, w, severity(v)] for k, v, w in issues],
            ],
        ),
        (
            "Revision",
            [
                ["Case", "Revision", "Reviewed", "Policy version"],
                [
                    label,
                    s["version"],
                    s["approved"],
                    s.get("policy", {}).get("version", "Unconfirmed"),
                ],
            ],
        ),
        (
            "Sources",
            [
                [
                    "Name",
                    "Type",
                    "Access / as of",
                    "Owner",
                    "Class",
                    "Intake UTC",
                    "SHA-256",
                    "Document ID",
                ],
                *[
                    [
                        d["name"],
                        *[
                            d.get("metadata", {}).get(k, "")
                            for k in ("source_type", "asof", "owner", "classification")
                        ],
                        d["time"],
                        d["hash"],
                        "D" + str(i),
                    ]
                    for i, d in enumerate(s["docs"], 1)
                ],
            ],
        ),
        ("Audit", audit_rows(s)),
    ]:
        tab = wb.create_sheet(name)
        for row in rows:
            tab.append([safe(x) for x in row])
    for row in list(ws.rows)[1:]:
        doc_id = row[10].value
        link = "#'Sources'!A" + str(int(doc_id[1:]) + 1)
        # Internal locations avoid opening a workbook as an external file.
        row[10].hyperlink = Hyperlink(
            ref=row[10].coordinate, location=link[1:], display=doc_id
        )
        row[10].style = "Hyperlink"
    if s["conflicts"]:
        tab = wb.create_sheet("Disputes")
        tab.append(["Field", "Candidate", "Unit", "Source", "Page / row", "Excerpt"])
        for k, opts in s["conflicts"].items():
            for f in opts:
                tab.append(
                    [
                        safe(x)
                        for x in (
                            k,
                            f["value"],
                            f["unit"],
                            docs[f["source"]],
                            f["page"],
                            f["excerpt"],
                        )
                    ]
                )
    anchor = facts.get("Anchor assessment", {})
    if anchor.get("allocations"):
        tab = wb.create_sheet("Anchor lines")
        tab.append(
            [
                "Reported investor / scheme",
                "Shares",
                "Price INR",
                "Amount INR",
                "Calculated INR",
                "Share of book",
                "Source",
                "Page",
                "Status",
            ]
        )
        for j, row in enumerate(anchor["allocations"], 2):
            tab.append(
                [
                    safe(row["name"]),
                    row["shares"],
                    float(row["price"]),
                    float(row["amount"]),
                    f"=B{j}*C{j}",
                    f"=B{j}/SUM(B$2:B$" + str(len(anchor["allocations"]) + 1) + ")",
                    safe(docs[anchor["source"]]),
                    row["page"],
                    "Review original table"
                    if "Anchor assessment" in invalid
                    else "Amount reconciled",
                ]
            )
            tab[f"F{j}"].number_format = "0.00%"
    scenario = wb.create_sheet("Subscription scenarios")
    scenario.append(
        [
            "Demand multiple",
            "Application INR Cr",
            "Pro rata INR Cr",
            "Upper band INR",
            "Market lot",
            "Whole lots",
            "Rounded shares",
            "Rounded value INR Cr",
            "Basis",
        ]
    )

    def driver(k):
        return (
            "=Inputs!B" + str(positions[k])
            if k in positions and k not in invalid
            else None
        )

    for multiple in [10, 20, 25, 40, 50, 60, 75, 100, 150, 200]:
        i = scenario.max_row + 1
        scenario.append(
            [
                multiple,
                driver("Proposed application"),
                f'=IF(AND(ISNUMBER(B{i}),A{i}>=1),B{i}/A{i},"")',
                driver("Upper band"),
                driver("Market lot"),
                f'=IF(AND(ISNUMBER(C{i}),D{i}>0,E{i}>0),INT(C{i}*10000000/(D{i}*E{i})),"")',
                f'=IF(ISNUMBER(F{i}),F{i}*E{i},"")',
                f'=IF(ISNUMBER(G{i}),G{i}*D{i}/10000000,"")',
                "Indicative only. Confirm final allocation.",
            ]
        )
    layout = list(mapping.rows(s, "working", metrics, invalid))
    if layout:
        overview = wb.create_sheet("Mapped working", 0)
        overview.append(["Reference field", "Current case", "Evidence"])
        for row in layout:
            overview.append(list(map(safe, row)))
    for sheet in wb:
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.print_title_rows = "1:1"
        for col in sheet.columns:
            width = min(
                65,
                max(
                    15,
                    max(
                        len(str(c.value or "")) if c.data_type != "f" else 17
                        for c in col
                    )
                    + 3,
                ),
            )
            sheet.column_dimensions[col[0].column_letter].width = width
        for idx, row in enumerate(sheet.rows, 1):
            lines = 1
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="center")
                if idx == 1:
                    c.fill = PatternFill("solid", fgColor="183A36")
                    c.font = Font(color="FFFFFF", bold=True)
                elif idx % 2 == 0:
                    c.fill = PatternFill("solid", fgColor="EFF5F3")
                if c.data_type == "s":
                    width = sheet.column_dimensions[c.column_letter].width
                    lines = max(
                        lines,
                        1 + int(len(c.value) * 1.16 / width) + c.value.count("\n"),
                    )
                if sheet.title == "Calculations" and c.column in (2, 3) and idx > 1:
                    amount = row[2].value
                    c.number_format = (
                        "0.###############"
                        if amount and abs(amount) < 0.00005
                        else "#,##0.0000"
                    )
                elif c.data_type == "f" and c.number_format == "General":
                    c.number_format = "#,##0.0000"
                if str(c.value) in ("High", "Fail", "Conditional fail"):
                    c.font = Font(bold=True, color="A1301A")
            sheet.row_dimensions[idx].height = min(400, 17 * lines + 10)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), "xlsx"
