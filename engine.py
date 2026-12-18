import io
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, localcontext
from decimal import Decimal as D
from pathlib import Path

import pypdfium2 as pdf

import filing
import table_reader
from controls import GRADES, anchor_rows, discrepancies, extract_more


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def observation(key, value, unit, source, page, excerpt):
    return dict(
        key=key, value=str(value), unit=unit, source=source, page=page, excerpt=excerpt
    )


def extract_selected_financials(flat, add):
    """Read explicitly dated summary columns without treating interim losses as full years."""
    heading = "Summary of selected financial information derived from the Restated Financial Information"
    if heading not in flat:
        heading = "Summary of Restated Consolidated Financial Information"
    if heading not in flat or "in ₹ million" not in flat:
        return
    table = flat.partition(heading)[2].partition("Particulars")[2]
    headers = re.split(r"Equity share capital", table, maxsplit=1, flags=re.I)[0]
    dates = re.findall(
        r"(Financial Year|nine months|six months|three months) ended ([A-Za-z]+) [0-9]{1,2}, (20[0-9]{2})",
        headers,
        re.I,
    )
    months = {"nine months": "9M", "six months": "6M", "three months": "3M"}
    periods = []
    for kind, month, year in dates:
        if kind.lower() == "financial year":
            periods.append("FY" + year)
        else:
            periods.append(f"{months[kind.lower()]} {month[:3]} {year}")
    if not periods or len(set(periods)) != len(periods):
        return
    labels = [
        (r"Revenue from operations", "Revenue", "INR Mn"),
        (r"(?:Loss|Profit) for the (?:period/)?year", "PAT", "INR Mn"),
        (r"Basic earnings per (?:equity )?share \((?:in )?₹\)", "EPS", "INR"),
        (
            r"Diluted earnings per (?:equity )?share (?:\(i\.e\., anti-dilutive\) )?\((?:in )?₹\)",
            "Diluted EPS",
            "INR",
        ),
        (r"Net Asset Value per Equity Share \(in ₹\)", "NAV per share", "INR"),
        (r"Total income", "Income", "INR Mn"),
        (r"Net Worth", "Net worth", "INR Mn"),
        (r"Total borrowings", "Borrowings", "INR Mn"),
    ]
    number = r"([-–—]|\([0-9][0-9,]*(?:\.\d+)?\)|-?[0-9][0-9,]*(?:\.\d+)?)[*^#]*"
    for label, key, unit in labels:
        row = re.search(
            label
            + r"(?:\s+\([A-Z](?:\([ivx]+\))?\))?\s+"
            + r"\s+".join([number] * len(periods))
            + r"(?=\s|$)",
            table,
            re.I,
        )
        if not row or re.match(r"\s+[-(]?\d", table[row.end() :]):
            continue
        for period, raw in zip(periods, row.groups()):
            if raw in ("-", "–", "—"):
                continue
            value = raw.replace(",", "").replace("(", "-").replace(")", "")
            add(key + " " + period, value, unit, row[0])


def annual_columns(text, add):
    """Read annual rows only when every column has its own March date and amount units are explicit."""
    head = re.search(
        r"(?im)^summary of restated (?:consolidated )?statement of (assets and liabilities|profit and loss|cash flows?)\s+\(amounts? in (?:₹|INR|Rs\.?) (million|crores?|lakhs?)\)\s+Particulars\s+",
        text,
    )
    if not head:
        return
    body = text[head.end() :]
    header = re.match(
        r"(?i)(?:(?:as at |for the year ended\s+)?March 31,\s*20\d\d\s+){2,6}", body
    )
    if not header:
        return
    years = re.findall(r"20\d\d", header[0])
    rows = body[header.end() :]
    if len(years) != len(set(years)) or not re.match(
        r"(?i)(?:assets|income|[A-Z]\. cash flow)\b", rows
    ):
        return
    scale = {"million": D(1), "crore": D(10), "lakh": D("0.1")}[
        head[2].lower().rstrip("s")
    ]
    labels = {
        "assets and liabilities": {
            "total assets": "Total Assets",
            "total liabilities": "Total Liabilities",
            "total equity": "Total Equity",
            "cash and cash equivalents": "Cash and equivalents",
        },
        "profit and loss": {
            "revenue from operations": "Revenue",
            "total income": "Income",
            "loss for the year": "PAT",
            "profit for the year": "PAT",
        },
        "cash flow": {
            "net cash used in operating activities": "Operating cash flow",
            "net cash from operating activities": "Operating cash flow",
        },
    }[
        head[1].lower().rstrip("s")
        if head[1].lower().startswith("cash")
        else head[1].lower()
    ]
    for line in rows.splitlines():
        row = re.fullmatch(
            r"(?i)\s*(?:(?:[ivx]+\.|\([ivx]+\)) +)?(" + "|".join(labels) + r") +(.+)",
            line,
        )
        if not row:
            continue
        cells = row[2].split()
        if len(cells) != len(years):
            continue
        for year, cell in zip(years, cells):
            number = r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?"
            if not re.fullmatch(rf"(?:-?{number}|\({number}\))", cell):
                continue
            value = D(cell.replace(",", "").replace("(", "-").replace(")", "")) * scale
            key = labels[row[1].lower()]
            if value < 0 and key not in ("PAT", "Operating cash flow", "Total Equity"):
                continue
            add(
                key + " FY" + year,
                str(value),
                "INR Mn",
                line + " | " + head[2] + " | " + " ".join(years),
            )


def extract_consolidated_totals(text, add):
    """Only ingest rows with one cell per explicit date on the same statement."""
    if (
        "All Amounts in ₹ Million" not in text
        or "Restated Consolidated Statement of Assets and Liabilities" not in text
    ):
        return
    dates = re.findall(
        r"As at\s+([A-Za-z]+) (\d{1,2}), (20\d\d)", text.partition("\nASSETS\n")[0]
    )
    if not dates or len(dates) != len(set(dates)):
        return
    for label, key in (
        ("Total assets", "Total Assets"),
        ("Total equity", "Total Equity"),
        ("Total liabilities", "Total Liabilities"),
        ("Cash and cash equivalents", "Cash and equivalents"),
    ):
        row = re.search("^" + label + r" +([-.,()0-9 ]+)$", text, re.M | re.I)
        if not row:
            continue
        cells = row[1].split()
        if (
            key == "Cash and equivalents"
            and len(cells) == len(dates) + 1
            and cells[0].isdigit()
        ):
            cells = cells[1:]
        if len(cells) != len(dates):
            continue
        for (month, day, year), v in zip(dates, cells):
            if not re.fullmatch(r"\(?[\d,]+\.\d+\)?", v):
                continue
            period = (
                "FY" + year
                if (month, day) == ("March", "31")
                else f"As at {month} {day}, {year}"
            )
            add(
                key + " " + period,
                v.replace(",", "").replace("(", "-").replace(")", ""),
                "INR Mn",
                row[0],
            )


def extract_dated_statements(text, add):
    extract_consolidated_totals(text, add)
    """Match column dates and labelled totals on the same restated statement."""
    if "Amount in millions of INR" not in text:
        return
    if "Restated Statement of Assets and Liabilities" in text:
        header = text.partition("\nASSETS\n")[0]
        date_pattern = r"As at\s+31 (March|December) (20\d\d)"
        labels = {"TOTAL ASSETS": "Total Assets", "TOTAL - EQUITY": "Total Equity"}
    elif "Restated Statement of Profit and Loss" in text:
        header = text.partition("I Revenue from operations")[0]
        date_pattern = (
            r"For the (?:nine months|year)\s+ended\s+31 (March|December) (20\d\d)"
        )
        labels = {"III Total income (I + II)": "Income"}
    else:
        return
    dates = re.findall(date_pattern, header, re.I)
    if not dates or len(set(dates)) != len(dates):
        return
    for label, key in labels.items():
        row = re.search(r"^" + re.escape(label) + r" +([0-9,.() ]+)$", text, re.M)
        if not row:
            continue
        raw_values = row[1].split()
        if len(raw_values) != len(dates):
            continue
        for (month, year), raw in zip(dates, raw_values):
            period = (
                "FY" + year
                if month.lower() == "march"
                else "As at December 31, " + year
            )
            if key == "Income" and month.lower() == "december":
                period = "9M Dec " + year
            value = raw.replace(",", "").replace("(", "-").replace(")", "")
            add(key + " " + period, value, "INR Mn", row[0])


def extract_capital_structure(flat, add):
    fields = [
        (
            "Pre issue shares",
            r"SHARE CAPITAL BEFORE THE OFFER(?: BUT POST CONVERSION OF PREFERENCE SHARES| \(AS ON THE DATE OF THIS RED HERRING PROSPECTUS\))?\s+(?:1\.\s*)?([\d,]+) Equity Shares",
        ),
        (
            "Post issue shares",
            r"SHARE CAPITAL AFTER THE OFFER[*+]?\s+(?:1\.\s*)?([\d,]+) Equity Shares",
        ),
        ("OFS shares", r"Offer for Sale of (?:up to )?([\d,]+) Equity Shares"),
        (
            "Employee reserved shares",
            r"Employee Reservation Portion of up to ([\d,]+) Equity Shares",
        ),
    ]
    for field, pattern in fields:
        match = re.search(pattern, flat, re.I)
        if match:
            add(field, match[1].replace(",", ""), "shares", match[0])
    fresh = re.search(
        r"Fresh Issue of [^₹]{1,100}₹\s*[\d,.]+ each aggregating up to ₹\s*([\d,]+(?:\.\d+)?) million",
        flat,
        re.I,
    )
    if fresh:
        add("Fresh issue amount", fresh[1].replace(",", ""), "INR Mn", fresh[0])
        sale = re.search(fields[2][1], flat, re.I)
        if sale:
            add(
                "Issue type",
                "Fresh issue and offer for sale",
                "text",
                fresh[0] + " / " + sale[0],
            )


def windows_scan(doc, scanned, found, source, bilingual=False):
    """OCR is a transcription aid. The OCR result never sets policy."""
    if not scanned or (
        not bilingual
        and (os.name != "nt" or os.environ.get("ARCHIMEDES_WINDOWS_OCR") == "off")
    ):
        return
    shell = shutil.which("node" if bilingual else "powershell.exe")
    helper = Path(__file__).with_name(
        "read_scans.cjs" if bilingual else "Read-Scans.ps1"
    )
    if not shell or not helper.exists():
        return
    done = {f["page"] for f in found if f["key"].startswith("OCR excerpt")}
    todo = [n for n in scanned[:25] if n not in done]
    if not todo:
        return
    previews = set()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        for num in todo:
            page = doc[num - 1]
            try:
                scale = min(3, (2450 if bilingual else 3000) / max(page.get_size()))
                # A newspaper sheet is far larger than a typical prospectus page.
                # Bound the preview area and make coverage explicit in the citation.
                crop = (0, 0, 0, 0)
                if bilingual and page.get_height() > 1500:
                    crop = (0, page.get_height() * 0.60, 0, 0)
                    previews.add(num)
                page.render(scale=scale, crop=crop).to_pil().convert("L").save(
                    Path(work) / f"page{num}.png"
                )
            finally:
                page.close()
        try:
            subprocess.run(
                [shell, str(helper), work]
                if bilingual
                else [
                    shell,
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(helper),
                    "-ImageDirectory",
                    work,
                ],
                capture_output=True,
                timeout=240 if bilingual else 110,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        for num in todo:
            output = Path(work) / f"page{num}.png.txt"
            if not output.is_file():
                continue
            text = output.read_text(encoding="utf-8-sig", errors="replace").strip()
            if text:
                found.append(
                    ocr_fact(
                        num,
                        text,
                        source,
                        (
                            "Offline Hindi + English OCR · top 40% preview only"
                            if num in previews
                            else "Offline Hindi + English OCR"
                        )
                        if bilingual
                        else "Windows English OCR",
                    )
                )


def ocr_fact(page, text, source, method):
    passage = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", " ", text)[:4000]
    return observation(
        f"OCR excerpt p{page} · {source[:10]}",
        passage,
        "text",
        source,
        page,
        method + " · Verify against the scan. " + passage,
    )


def extract(path, source, bilingual=False, private=False):
    found = []
    scanned = []
    anchor_total = None
    allocations = []
    with pdf.PdfDocument(path if isinstance(path, bytes) else str(path)) as doc:
        balance_pages = set()
        risk_pages = set()
        contingent_date = None
        candidates = {}
        table = None
        previous = ""
        for index in range(len(doc)):
            page = doc[index]
            textpage = page.get_textpage()
            text = re.sub(
                r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]",
                " ",
                textpage.get_text_range().replace("\r", ""),
            )
            if (
                (
                    bilingual
                    and len(text.strip()) < 100
                    and any(
                        (right - left) * (top - bottom)
                        > page.get_width() * page.get_height() / 2
                        for obj in page.get_objects(filter=[pdf.raw.FPDF_PAGEOBJ_IMAGE])
                        for left, bottom, right, top in [obj.get_bounds()]
                    )
                )
                or not text.strip()
                or text.count("\ufffd") > len(text.strip()) / 4
            ):
                text = ""
                scanned.append(index + 1)
                table, previous = None, ""
                if bilingual:
                    textpage.close()
                    page.close()
                    continue
                if shutil.which("tesseract") and len(scanned) <= 25:
                    image = io.BytesIO()
                    page.render(
                        scale=min(2, 3000 / max(page.get_size()))
                    ).to_pil().save(image, "PNG")
                    try:
                        result = subprocess.run(
                            ["tesseract", "stdin", "stdout", "-l", "eng"],
                            input=image.getvalue(),
                            capture_output=True,
                            timeout=90,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        result = None
                    if result and result.returncode == 0:
                        text = result.stdout.decode("utf-8", "replace")
                elif (
                    not private
                    and os.environ.get("ENABLE_TEXTRACT") == "yes"
                    and len(scanned) <= 25
                ):
                    import boto3

                    image = io.BytesIO()
                    page.render(
                        scale=min(1.6, 3000 / max(page.get_size()))
                    ).to_pil().convert("RGB").save(image, "JPEG", quality=85)
                    response = boto3.client("textract").detect_document_text(
                        Document={"Bytes": image.getvalue()}
                    )
                    text = "\n".join(
                        b["Text"]
                        for b in response["Blocks"]
                        if b["BlockType"] == "LINE"
                    )
                if text.strip():
                    add_ocr = ocr_fact(index + 1, text.strip(), source, "OCR")
                    found.append(add_ocr)
                    textpage.close()
                    page.close()
                    continue

            def add(key, value, unit, excerpt):
                found.append(observation(key, value, unit, source, index + 1, excerpt))

            flat = " ".join(text.split())
            extract_more(text, flat, index, add)
            filing.financials(flat, add)
            filing.interim_columns(flat, add)

            def capture(k, v, u, e):
                candidates.setdefault(k, observation(k, v, u, source, index + 1, e))

            filing.excerpt_candidates(flat, previous, capture)
            preceding, previous = previous, flat
            if contingent_date:
                bank = re.search(
                    r"1\. Bank guarantees ([\d,]+\.\d+) Total \1(?:\s|$)", flat
                )
                if bank:
                    add(
                        "Contingent liabilities",
                        "Bank guarantees of INR "
                        + bank[1]
                        + " Mn at "
                        + contingent_date
                        + " (heading on preceding page).",
                        "text",
                        bank[0],
                    )
            heading = re.search(
                r"CONTINGENT LIABILITIES As of ([A-Za-z]+ \d+, 20\d\d), our contingent liabilities",
                flat,
            )
            contingent_date = heading[1] if heading else None
            if (
                "EPS (Diluted)" in flat
                and "Source: All the financial information for listed industry peers"
                in flat
            ):
                block = flat.partition("Our Company Consolidated ")[2].partition(
                    "Source:"
                )[0]
                issuer = re.match(r"(?:[\d.,]+|NA)(?: (?:[\d.,]+|NA)){7} ", block)
                rows = []
                if issuer:
                    body = block[issuer.end() :].strip()
                    pattern = r"(.+?) (Consolidated|Standalone) ((?:[\d,.]+|NA)(?: (?:[\d,.]+|NA)){7})(?: |$)"
                    for row in re.finditer(pattern, body):
                        columns = row[3].split()
                        rows.append(
                            f"{row[1]} ({row[2]}): P/E {columns[3]}x, diluted EPS INR {columns[5]}, NAV INR {columns[7]}."
                        )
                    date = re.search(
                        r"closing market price .*? on ([A-Za-z]+ \d+, 20\d\d)", flat
                    )
                    if rows and date:
                        for j, peer in enumerate(rows, 1):
                            pe = re.search(r"P/E ([0-9.]+)x", peer)
                            if pe:
                                add("Peer P/E " + str(j), pe[1], "x", peer)
                        add(
                            "Peer comparison",
                            "Prices at " + date[1] + ". " + " ".join(rows),
                            "text",
                            body,
                        )
            rating = re.search(
                r"Long Term Rating\s+Crisil\s+([A-D]{1,3}[+-]?)\s*/\s*(Stable|Positive|Negative)\s*\(Assigned\)",
                flat,
                re.I,
            )
            if rating and "Bank Loan Facilities Rated" in flat:
                add(
                    "Bank facility long-term rating",
                    rating[1].upper(),
                    "text",
                    rating[0],
                )
                add("Bank facility outlook", rating[2].title(), "text", rating[0])
            announced = re.search(
                r"finalized the allocation of ([\d,]+) Equity Shares in aggregate, to Anchor Investors at the Anchor Investor Allocation Price of (?:₹|Rs\.?|INR)\s*([\d,.]+)",
                flat,
                re.I,
            )
            if announced:
                allocations = []
                anchor_price = D(announced[2].replace(",", ""))
                anchor_total = int(announced[1].replace(",", ""))
                add("Total anchor shares", anchor_total, "shares", announced[0])
                add(
                    "Anchor allocation price",
                    announced[2].replace(",", ""),
                    "INR",
                    announced[0],
                )
            if anchor_total is not None:
                table, terminator, remainder = flat.partition("TOTAL ")
                anchor_rows(table, index + 1, allocations, anchor_price)
                if terminator:
                    stated = re.match(
                        r"([\d,]+)\s+100(?:\.0+)?%\s+([\d,]+\.\d{2})", remainder
                    )
                    if (
                        stated
                        and int(stated[1].replace(",", "")) == anchor_total
                        and D(stated[2].replace(",", "")) == anchor_total * anchor_price
                        and allocations
                        and all(
                            item["valid"]
                            and abs(
                                D(item["percent"])
                                - D(item["shares"]) * 100 / anchor_total
                            )
                            <= D("0.0051")
                            for item in allocations
                        )
                        and sum(item["shares"] for item in allocations) == anchor_total
                    ):
                        largest = max(allocations, key=lambda item: item["shares"])
                        found.append(
                            observation(
                                "Largest anchor shares",
                                largest["shares"],
                                "shares",
                                source,
                                largest["page"],
                                largest["excerpt"],
                            )
                        )
                        for n in [5, 10]:
                            if len(allocations) >= n:
                                add(
                                    f"Top {n} anchor lines",
                                    sum(
                                        sorted(
                                            (r["shares"] for r in allocations),
                                            reverse=True,
                                        )[:n]
                                    ),
                                    "shares",
                                    "Sum of the largest "
                                    + str(n)
                                    + " reported lines through TOTAL "
                                    + stated[0],
                                )
                        add(
                            "Anchor assessment",
                            f"{len(allocations)} allocation lines reconcile to {anchor_total:,} shares. Each amount, price and reported percentage was checked. Concentration is measured per reported line.",
                            "text",
                            "TOTAL " + stated[0],
                        )
                        found[-1]["allocations"] = allocations
                    anchor_total = None
            if "top 10 internal risk factors" in flat.lower():
                risk_pages.update((index, index + 1))
            for label, header, end in [
                ("Issuer profile", "Summary of the primary business", "a. Products"),
                ("Industry", "Summary of the Industry", "For further details"),
                ("Strengths", "Strengths", "Strategies"),
                ("Objects of issue", "Objects of the Offer", "For further information"),
            ]:
                if re.search(r"^" + re.escape(header) + r"\s*$", text, re.M):
                    passage = flat.partition(header)[2].split(end)[0].strip()
                    sentences = re.split(r"(?<=[a-z)])\.\s+", passage, maxsplit=1)
                    excerpt = sentences[0][:650].rstrip(".") + "."
                    if (
                        label == "Objects of issue"
                        and "Our Company will not receive any proceeds from the Offer"
                        in passage
                    ):
                        excerpt = passage[
                            passage.index(
                                "Our Company will not receive any proceeds from the Offer"
                            ) :
                        ][:620].strip()
                    if len(excerpt) > 30:
                        add(label, excerpt, "text", excerpt)
            if index in risk_pages:
                risk_text = re.split(
                    r"top 10 internal risk factors[^:]*:", text, flags=re.I
                )[-1]
                risk = re.search(r"(?:^|\n)1\.\s+(.+?)(?:\n2\.|$)", risk_text, re.S)
                if risk:
                    excerpt = " ".join(risk[1].split())[:650]
                    add("Risks", excerpt, "text", excerpt)
            if (
                "Summary of restated consolidated statement of assets and liabilities"
                in text
                and "million" in text
            ):
                balance_pages.update([index, index + 1])
            if index in balance_pages:
                header = re.search(r"As at March 31,\s*((?:20\d\d\s*){3})", text)
                if header:
                    periods = ["FY" + y for y in header[1].split()]
                    stub = re.search(r"As at ([A-Za-z]+ \d+,)\s*(20\d\d)", text)
                    for line in text.splitlines():
                        match = re.fullmatch(
                            r"(Total Assets|Total Liabilities|Total Equity)\s+([\d,. ]+)",
                            line.strip(),
                        )
                        if match:
                            values = match[2].split()
                            if (
                                len(values) == 4
                                and stub
                                and stub[1] != "March 31,"
                                and len(set(periods)) == 3
                            ):
                                labels = [
                                    ("As at " + stub[1] + " " + stub[2])
                                    if stub
                                    else "Stub",
                                    *periods,
                                ]
                                for period, v in zip(labels, values):
                                    add(
                                        match[1] + " " + period,
                                        v.replace(",", ""),
                                        "INR Mn",
                                        line,
                                    )
            for match in re.finditer(
                r"(?:price band|floor price)\s*(?:of|is|:)?\s*(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)\s*(?:to|–|-)\s*(?:₹|Rs\.?|INR)\s*([\d,]+(?:\.\d+)?)",
                flat,
                re.I,
            ):
                for j, label in [(1, "Lower band"), (2, "Upper band")]:
                    add(label, match[j].replace(",", ""), "INR", match[0])
            extract_selected_financials(flat, add)
            extract_dated_statements(text, add)
            annual_columns(text, add)
            if "CAPITAL STRUCTURE" in flat and "SHARE CAPITAL AFTER THE OFFER" in flat:
                extract_capital_structure(flat, add)
            if "SUMMARY OF THE OFFER DOCUMENT" in flat:
                for label, field in [
                    ("Summary of Business", "Issuer profile"),
                    ("Summary of Industry", "Industry"),
                ]:
                    paragraph = flat.partition(label)[2]
                    sentence = paragraph.partition(". ")[0]
                    if 30 < len(sentence) < 650:
                        add(field, sentence + ".", "text", sentence + ".")
            if (
                "Summary of restated consolidated statement of profit and loss" in text
                and "million" in text
            ):
                header = re.search(
                    r"For the year ended March 31,\s*((?:20\d\d\s*){3})", text
                )
                if header:
                    years = header[1].split()
                    for label, key, unit in [
                        ("Revenue from Operations", "Revenue", "INR Mn"),
                        ("net of Tax", "PAT", "INR Mn"),
                        ("Total Income", "Income", "INR Mn"),
                        ("Basic earnings per share", "EPS", "INR"),
                    ]:
                        line = next(
                            (
                                line.strip()
                                for line in text.splitlines()
                                if label in line
                            ),
                            "",
                        )
                        nums = re.findall(r"-?\(?[\d,]+\.\d+\)?", line)
                        if len(nums) == 4 and len(set(years)) == 3:
                            for year, num in zip(years, nums[-3:]):
                                add(
                                    key + " FY" + year,
                                    num.replace(",", "")
                                    .replace("(", "-")
                                    .replace(")", ""),
                                    unit,
                                    line,
                                )
            # The second pass reads original glyph coordinates, never OCR text.
            if index + 1 in scanned or page.get_rotation():
                table = None
            else:
                unresolved = []
                extra, table = table_reader.recover(
                    textpage,
                    flat,
                    index + 1,
                    page.get_width(),
                    table,
                    preceding,
                    unresolved,
                )
                summary = table_reader.summary_anchor(flat)
                if summary and index < 60 and not table and not extra:
                    extra, table = table_reader.infer_summary(
                        textpage, flat, index + 1, page.get_width(), unresolved
                    )
                if summary and index < 60:
                    section = flat[summary.end() :]
                    financial_rows = re.search(
                        r"(?i)(?:net worth|total income|revenue from operations).{0,45}\d[,\d]*\.\d+",
                        section,
                    )
                    period_keys = {
                        f["key"].split(" FY")[0]
                        for f in found
                        if f["page"] == index + 1 and " FY" in f["key"]
                    }
                    period_keys.update(f["key"].split(" FY")[0] for f in extra)
                    expected = {
                        "Income": r"total income",
                        "Revenue": r"revenue from operations",
                        "Net worth": r"net ?worth",
                        "EPS": r"\bbasic\b",
                        "Diluted EPS": r"\bdiluted\b",
                        "NAV per share": r"net asset value per|nav per",
                    }
                    table_text = re.split(
                        r"\bnotes?\s*:", section, maxsplit=1, flags=re.I
                    )[0]
                    missing = [
                        k
                        for k, pattern in expected.items()
                        if re.search(pattern, table_text, re.I) and k not in period_keys
                    ]
                    if (
                        re.search(r"profit|loss", table_text, re.I)
                        and not {"PAT", "PAT attributable to equity shareholders"}
                        & period_keys
                    ):
                        missing.append("profit basis")
                    if financial_rows and (missing or len(period_keys) < 3):
                        reason = (
                            "Check the source page for "
                            + (", ".join(missing) or "annual values")
                            + " and confirm periods and units."
                        )
                        add(
                            "Table review p" + str(index + 1) + " " + source[:10],
                            reason,
                            "text",
                            financial_rows.group(),
                        )
                if unresolved:
                    add(
                        "Unmapped table rows p" + str(index + 1) + " " + source[:10],
                        "Confirm the meaning and periods of these printed rows before adding any figures: "
                        + "; ".join(unresolved),
                        "text",
                        unresolved[0].split(" | ")[0],
                    )
                for item in extra:
                    same = next(
                        (
                            f
                            for f in reversed(found)
                            if f["key"] == item["key"]
                            and f["page"] == index + 1
                            and f["unit"] == item["unit"]
                            and D(f["value"]) == D(item["value"])
                        ),
                        None,
                    )
                    if same is None:
                        found.append(dict(item, source=source, page=index + 1))
                    else:
                        # Preserve source text and footnotes on an existing
                        # observation. Add the visual citation separately.
                        for key in ("header_box", "cell_box", "unit_page", "reader"):
                            same[key] = item[key]
            textpage.close()
            page.close()
        found.extend(
            f for k, f in candidates.items() if not any(x["key"] == k for x in found)
        )
        windows_scan(doc, scanned, found, source, bilingual)
        if (
            bilingual
            and scanned
            and not any(f["key"].startswith("OCR excerpt") for f in found)
        ):
            raise ValueError(
                "No scan transcription returned. Check Node.js and run npm ci --ignore-scripts beside app.py, or retry in standard mode."
            )
    return found, scanned


def analyse(state):
    errors = discrepancies(state)
    invalid = {k for keys, _ in errors for k in keys}
    facts = {k: v for k, v in state["facts"].items() if k not in invalid}
    policy = state.get("policy", {})
    policy_conflict = bool(state.get("policy_choices")) or bool(
        policy
        and (
            policy.get("segment") != state["kind"]
            or "Policy version" in state["conflicts"]
            or (
                "Policy version" in facts
                and facts["Policy version"]["value"] != policy["version"]
            )
        )
    )
    overrides = {} if policy_conflict else policy.get("rules", {})
    # Public sandbox assumptions are fictional, including all default percentages.
    stop_percent = D(str(overrides.get("Stop loss", {}).get("percent", 8)))
    multiplier = 1 - stop_percent / 100
    threshold = overrides.get("Rating", {}).get("minimum", "A")
    exact = {}

    def val(k):
        return D(facts[k]["value"]) if k in facts else None

    metrics = []

    def display(value):
        if value is None:
            return None
        if value and abs(value) < D("0.00005"):
            return format(value, "f")
        # Match spreadsheet display at exact midpoints without rounding policy inputs.
        with localcontext() as ctx:
            ctx.rounding = ROUND_HALF_UP
            return format(value, ".4f")

    def metric(label, keys, calc, formula, unit):
        values = [val(k) for k in keys]
        if policy_conflict and "stop loss" in label.lower():
            values = [None]
        value = None
        if all(x is not None for x in values):
            try:
                value = calc(*values)
            except ArithmeticError:
                pass
        exact[label] = value
        metrics.append(
            dict(
                key=label,
                value=display(value),
                unit=unit,
                inputs=keys,
                formula=formula,
            )
        )
        return value

    cap = metric(
        "Market cap at upper band",
        ["Post issue shares", "Upper band"],
        lambda a, b: a * b / 10**7,
        "A*B/10000000",
        "INR Cr",
    )
    metric(
        "Market cap at lower band",
        ["Post issue shares", "Lower band"],
        lambda a, b: a * b / 10**7,
        "A*B/10000000",
        "INR Cr",
    )
    metric(
        "OFS as share of post-issue equity",
        ["OFS shares", "Post issue shares"],
        lambda a, b: a / b * 100 if b > 0 else None,
        "A/B*100",
        "%",
    )
    metric(
        "OFS value at upper band",
        ["OFS shares", "Upper band"],
        lambda a, b: a * b / 10**7,
        "A*B/10000000",
        "INR Cr",
    )
    if facts.get("Issue type", {}).get("value", "").lower() == "offer for sale only":
        metric(
            "Offer at upper band after full employee discount",
            [
                "OFS shares",
                "Upper band",
                "Employee reserved shares",
                "Employee discount",
            ],
            lambda a, b, c, d: (a * b - c * d) / 10**7,
            "(A*B-C*D)/10000000",
            "INR Cr",
        )
        metric(
            "Gross offer at lower band",
            ["OFS shares", "Lower band"],
            lambda a, b: a * b / 10**7,
            "A*B/10000000",
            "INR Cr",
        )
    if "Fresh issue amount" in facts and "OFS shares" in facts:
        for band in ("Lower band", "Upper band"):
            metric(
                band + " gross offer at fresh issue cap",
                ["Fresh issue amount", "OFS shares", band],
                lambda a, b, c: a / 10 + b * c / 10**7,
                "A/10+B*C/10000000",
                "INR Cr",
            )
    if "Maximum QIB bid shares" in facts:
        max_bid = metric(
            "Maximum QIB application at upper band",
            ["Maximum QIB bid shares", "Upper band"],
            lambda a, b: a * b / 10**7,
            "A*B/10000000",
            "INR Cr",
        )
    metric(
        "Stop loss at upper band (scenario)",
        ["Upper band"],
        lambda a: a * multiplier,
        f"A*{multiplier:f}",
        "INR",
    )
    years = sorted(
        {
            k[-4:]
            for k in list(facts) + list(state.get("conflicts", {}))
            if re.fullmatch(
                r"(?:Revenue|Income|PAT|EPS|Diluted EPS|Net worth|EBITDA|Borrowings|Operating cash flow|Total Assets|Total Equity|Total Liabilities) FY20\d\d",
                k,
            )
        }
    )
    for y in years:
        metric(
            "PAT margin FY" + y,
            ["PAT FY" + y, "Revenue FY" + y],
            lambda a, b: a / b * 100 if b > 0 else None,
            "A/B*100",
            "%",
        )
        if "Income FY" + y in facts:
            metric(
                "PAT / total income FY" + y,
                ["PAT FY" + y, "Income FY" + y],
                lambda a, b: a / b * 100 if b > 0 else None,
                "A/B*100",
                "%",
            )
        metric(
            "EBITDA margin FY" + y,
            ["EBITDA FY" + y, "Revenue FY" + y],
            lambda a, b: a / b * 100 if b > 0 else None,
            "A/B*100",
            "%",
        )
        if "Net worth FY" + y in facts:
            metric(
                "Return on closing net worth FY" + y,
                ["PAT FY" + y, "Net worth FY" + y],
                lambda a, b: a / b * 100 if b > 0 else None,
                "A/B*100",
                "%",
            )
        if y == years[0] and len(years) > 1:
            continue
        metric(
            "Revenue growth FY" + y,
            ["Revenue FY" + y, "Revenue FY" + str(int(y) - 1)],
            lambda a, b: (a / b - 1) * 100 if b > 0 else None,
            "(A/B-1)*100",
            "%",
        )
    if years:
        latest = " FY" + years[-1]
        if len(years) > 1:
            span = int(years[-1]) - int(years[0])
            metric(
                f"Revenue CAGR FY{years[0]}–FY{years[-1]}",
                ["Revenue" + latest, "Revenue FY" + years[0]],
                lambda a, b: (
                    ((a / b) ** (D(1) / span) - 1) * 100 if a >= 0 and b > 0 else None
                ),
                f"((A/B)^(1/{span})-1)*100",
                "%",
            )
        for band in ["Lower band", "Upper band"]:
            metric(
                band + " P/E (diluted EPS)",
                [band, "Diluted EPS" + latest],
                lambda a, b: a / b if b > 0 else None,
                "A/B",
                "x",
            )
            metric(
                band + " price / reported NAV",
                [band, "NAV per share" + latest],
                lambda a, b: a / b if b > 0 else None,
                "A/B",
                "x",
            )
        peers = [k for k in facts if re.fullmatch("Peer P/E [0-9]+", k)]
        if peers and not any(k.startswith("Peer P/E ") for k in state["conflicts"]):
            from statistics import median

            refs = ",".join("ABCDEFGHIJKLMNOPQRSTUVWXYZ"[: len(peers)])
            if len(peers) <= 24:
                metric(
                    "Median disclosed peer P/E",
                    peers,
                    lambda *p: median(p) if min(p) > 0 else None,
                    "MEDIAN(" + refs + ")",
                    "x",
                )
                metric(
                    "Upper diluted P/E premium to peer median",
                    ["Upper band", "Diluted EPS" + latest] + peers,
                    lambda a, b, *p: (
                        (a / b / median(p) - 1) * 100 if b > 0 and min(p) > 0 else None
                    ),
                    "(A/B/MEDIAN("
                    + ",".join("CDEFGHIJKLMNOPQRSTUVWXYZ"[: len(peers)])
                    + ")-1)*100",
                    "%",
                )
        ev_keys = [
            "Post issue shares",
            "Upper band",
            "Borrowings" + latest,
            "Cash and equivalents" + latest,
        ]
        metric(
            "Enterprise value at upper band" + latest,
            ev_keys,
            lambda a, b, c, d: a * b / 10**7 + (c - d) / 10,
            "A*B/10000000+(C-D)/10",
            "INR Cr",
        )
        metric(
            "EV / EBITDA" + latest,
            ev_keys + ["EBITDA" + latest],
            lambda a, b, c, d, e: (a * b / 10**6 + c - d) / e if e > 0 else None,
            "(A*B/1000000+C-D)/E",
            "x",
        )
        if "Borrowings" + latest in facts or "Net worth" + latest in facts:
            metric(
                "Borrowings / net worth" + latest,
                ["Borrowings" + latest, "Net worth" + latest],
                lambda a, b: a / b if b > 0 else None,
                "A/B",
                "x",
            )
        metric(
            "Upper band P/E",
            ["Upper band", "EPS FY" + years[-1]],
            lambda a, b: a / b if b > 0 else None,
            "A/B",
            "x",
        )
        for band in ["Lower band", "Upper band"]:
            metric(
                band + " P/E (PAT per pre-issue share)",
                [band, "Pre issue shares", "PAT FY" + years[-1]],
                lambda a, b, c: a * b / (c * 10**6) if c > 0 and b > 0 else None,
                "A*B/(C*1000000)",
                "x",
            )
        metric(
            "EPS (PAT per pre-issue share)",
            ["PAT FY" + years[-1], "Pre issue shares"],
            lambda a, b: a * 10**6 / b if b > 0 else None,
            "A*1000000/B",
            "INR",
        )
    metric(
        "Employee discount at full reservation",
        ["Employee reserved shares", "Employee discount"],
        lambda a, b: a * b / 10**7,
        "A*B/10000000",
        "INR Cr",
    )
    metric(
        "Expected allotment (scenario)",
        ["Proposed application", "Subscription multiple"],
        lambda a, b: a / b if b >= 1 else None,
        "A/B",
        "INR Cr",
    )
    metric(
        "Funding cost (simple interest)",
        ["Proposed application", "Annual funding rate", "Funding days"],
        lambda a, b, c: a * b * c / 36500,
        "A*B*C/36500",
        "INR Cr",
    )
    for scope in ["Issuer", "Annual", "Exposure"]:
        metric(
            scope + " remaining after application",
            [scope + " limit", scope + " utilisation", "Proposed application"],
            lambda a, b, c: a - b - c,
            "A-B-C",
            "INR Cr",
        )
    for k in facts:
        if k.startswith("Total Assets "):
            period = k[len("Total Assets ") :]
            metric(
                "Balance sheet difference " + period,
                [k, "Total Equity " + period, "Total Liabilities " + period],
                lambda a, b, c: a - b - c,
                "A-B-C",
                "INR Mn",
            )
    floor = metric(
        "Acquisition stop loss",
        ["Acquisition price"],
        lambda a: a * multiplier,
        f"A*{multiplier:f}",
        "INR",
    )
    for k in ["Issuer", "Annual", "Exposure"]:
        metric(
            k + " headroom",
            [k + " limit", k + " utilisation"],
            lambda a, b: a - b,
            "A-B",
            "INR Cr",
        )
    metric(
        "Largest anchor allocation",
        ["Largest anchor shares", "Total anchor shares"],
        lambda a, b: a / b * 100 if b > 0 else None,
        "A/B*100",
        "%",
    )
    metric(
        "Anchor book value",
        ["Total anchor shares", "Anchor allocation price"],
        lambda a, b: a * b / 10**7,
        "A*B/10000000",
        "INR Cr",
    )
    metric(
        "One lot at upper band",
        ["Market lot", "Upper band"],
        lambda a, b: a * b,
        "A*B",
        "INR",
    )
    if "Anchor assessment" in facts:
        rows = facts["Anchor assessment"].get("allocations", [])
        for n in [5, 10]:
            key = f"Top {n} anchor lines"
            if key in facts and rows:
                metric(
                    key + " concentration",
                    [key, "Total anchor shares"],
                    lambda a, b: a / b * 100 if b > 0 else None,
                    "A/B*100",
                    "%",
                )
    if (
        "Scenario premium per share" in facts
        or "Scenario premium per share" in state["conflicts"]
    ):
        metric(
            "Scenario listing price",
            ["Upper band", "Scenario premium per share"],
            lambda a, b: a + b if a + b >= 0 else None,
            "A+B",
            "INR",
        )
        drivers = [
            "Proposed application",
            "Annual funding rate",
            "Funding days",
            "Subscription multiple",
            "Upper band",
            "Market lot",
            "Scenario premium per share",
        ]
        gain = "INT(A*10000000/(D*E*F))*F*G/10000000"
        net = "(" + gain + "-A*B*C/36500)"

        def pnl(a, d, e, f, g):
            if d >= 1 and e > 0 and f > 0 and e + g >= 0:
                return (a * 10**7 // (d * e * f)) * f * g / 10**7

        def net_gain(a, b, c, d, e, f, g):
            gross = pnl(a, d, e, f, g)
            return gross - a * b * c / 36500 if gross is not None else None

        metric(
            "Scenario gross gain",
            [drivers[0], *drivers[3:]],
            pnl,
            "INT(A*10000000/(B*C*D))*D*E/10000000",
            "INR Cr",
        )
        metric("Scenario net gain", drivers, net_gain, net, "INR Cr")
        metric(
            "Scenario annualised return on application",
            drivers,
            lambda *v: (
                net_gain(*v) * 36500 / (v[0] * v[2])
                if v[0] > 0 and v[2] > 0 and net_gain(*v) is not None
                else None
            ),
            net + "*36500/(A*C)",
            "%",
        )
    if "Proposed application" in facts:
        metric(
            "Bid quantity in whole lots",
            ["Proposed application", "Upper band", "Market lot"],
            lambda a, b, c: (a * 10**7 // (b * c)) * c,
            "INT(A*10000000/(B*C))*C",
            "shares",
        )
        metric(
            "Amount after rounding down to lots",
            ["Proposed application", "Upper band", "Market lot"],
            lambda a, b, c: (a * 10**7 // (b * c)) * c * b / 10**7,
            "INT(A*10000000/(B*C))*C*B/10000000",
            "INR Cr",
        )
    if "Domestic mutual fund shares" in facts:
        metric(
            "Domestic mutual fund share of anchor book",
            ["Domestic mutual fund shares", "Total anchor shares"],
            lambda a, b: a / b * 100 if b > 0 else None,
            "A/B*100",
            "%",
        )
    if "Total debt" in facts or "Total equity" in facts:
        metric(
            "Debt to equity",
            ["Total debt", "Total equity"],
            lambda a, b: a / b if b > 0 else None,
            "A/B",
            "x",
        )
    if "Annual net profit" in facts or "Average equity" in facts:
        metric(
            "Return on equity",
            ["Annual net profit", "Average equity"],
            lambda a, b: a / b * 100 if b > 0 else None,
            "A/B*100",
            "%",
        )

    def check(name, v, fn, rule):
        unit = {
            "Profitability": "INR Mn",
            "Rating": "",
            "Bank holding": "%",
            "Free float": "%",
            "Stop loss": "INR",
        }.get(name, "INR Cr")
        return dict(
            name=name,
            actual=str(v) if v is not None else "",
            unit=unit,
            status=("Pass" if fn(v) else "Fail") if v is not None else "Manual review",
            rule=rule,
        )

    checks = [
        check("Market cap", cap, lambda x: x >= 1250, ">= 1250 Cr at upper band"),
        check("Profitability", None, lambda x: x > 0, "Verify annual profitability"),
        check(
            "Free float",
            val("Verified free float"),
            lambda x: x >= 14,
            ">= 14% verified ownership",
        ),
        check("Bank holding", val("Bank holding"), lambda x: x < D("2.5"), "< 2.5%"),
        check(
            "Group concentration", val("Group allotment"), lambda x: x <= 44, "<= 44 Cr"
        ),
        check(
            "Rating",
            None,
            lambda x: False,
            threshold + " or better and stable outlook. Verify rationale",
        ),
        check(
            "Stop loss",
            floor,
            lambda x: x > 0,
            f"{stop_percent}% below acquisition price. Calculated floor",
        ),
    ]
    sme = state.get("kind") == "SME"
    tech = facts.get("Tech-led classification", {}).get("value", "").lower() == "yes"
    window = overrides.get("Profitability", {})
    required = window.get(
        "tech_years" if tech and not sme else "years", 1 if sme or tech else 2
    )
    recent = years[-required:]
    profits = [val("PAT FY" + year) for year in recent]
    minimum = (
        min(profits)
        if len(recent) == required
        and int(recent[-1]) - int(recent[0]) == required - 1
        and all(v is not None for v in profits)
        else None
    )
    checks[1] = check(
        "Profitability",
        minimum,
        lambda v: v > 0,
        f"Positive PAT in {required} consecutive financial years",
    )
    if sme:
        checks = [
            checks[1],
            check(
                "Free float",
                val("Verified free float"),
                lambda v: v >= 22,
                ">= 22% post-IPO free float",
            ),
            check(
                "Bank holding",
                val("Bank holding"),
                lambda v: v < 4,
                "< 4% post-IPO holding",
            ),
            checks[-1],
        ]
    else:
        checks.append(
            check(
                "Industry concentration",
                val("Industry allotment"),
                lambda v: v <= 72,
                "<= 72 Cr in terms of allotment",
            )
        )
    for scope in ["Issuer", "Annual", "Exposure"]:
        limit, used, bid = [
            val(k)
            for k in (scope + " limit", scope + " utilisation", "Proposed application")
        ]
        remaining = limit - used - bid if None not in (limit, used, bid) else None
        checks.append(
            check(
                scope + " application capacity",
                remaining,
                lambda v: v >= 0,
                "Limit less same-scope utilisation and proposed application >= 0 Cr",
            )
        )
    if "Maximum QIB bid shares" in facts:
        checks.append(
            check(
                "Maximum QIB bid",
                val("Proposed application") if max_bid is not None else None,
                lambda v: v <= max_bid,
                "Application within the exchange maximum at the upper band in INR Cr. Verify bid lots.",
            )
        )
    if not sme and "Credit rating" in facts and "Rating outlook" in facts:
        grades = GRADES
        grade = facts["Credit rating"]["value"].upper()
        outlook = facts["Rating outlook"]["value"].lower()
        c = next(c for c in checks if c["name"] == "Rating")
        c.update(
            actual=grade + " / " + outlook,
            status=(
                "Pass"
                if grades.index(grade) <= grades.index(threshold)
                and outlook == "stable"
                else "Fail"
            )
            if grade in grades and outlook in ["stable", "negative"]
            else "Manual review",
        )
    for scope, rate in [
        ("Single issue", D("0.025") if sme else D("0.08")),
        ("Portfolio", D("0.045") if sme else D("0.18")),
    ]:
        available = metric(
            scope + " balance after subscription",
            [
                "Previous audited net worth",
                scope + " subscription outstanding",
                "Proposed application",
            ],
            lambda a, b, c: a * rate - b - c if a > 0 else None,
            f"A*{rate}-B-C",
            "INR Cr",
        )
        checks.append(
            check(
                scope + " subscription limit",
                available,
                lambda v: v >= 0,
                "Prior audited net worth × "
                + str(rate * 100)
                + "% less scoped outstanding subscriptions and new application",
            )
        )
    for scope, rate in [("Single entity", D("0.07")), ("Aggregate equity", D("0.24"))]:
        bases = [
            val(k)
            for k in [
                "Last audited capital and reserves",
                "Latest quarter capital and reserves",
            ]
        ]
        used = val(scope + " in-scope equity exposure")
        proposed = val("Proposed equity investment")
        balance = (
            min(bases) * rate - used - proposed
            if all(v is not None and v > 0 for v in bases)
            and used is not None
            and proposed is not None
            else None
        )
        checks.append(
            check(
                scope + " simulated capacity",
                balance,
                lambda v: v >= 0,
                "Lower of audited and latest-quarter capital and reserves × "
                + str(rate * 100)
                + "% less in-scope exposure and proposed equity investment. Verify exclusions.",
            )
        )
    for m in metrics:
        if m["key"].endswith(" headroom"):
            checks.append(
                check(
                    m["key"],
                    exact[m["key"]],
                    lambda x: x >= 0,
                    "Utilisation within supplied limit",
                )
            )
    import operator

    compare = {">=": operator.ge, "<=": operator.le, "<": operator.lt, ">": operator.gt}
    for c in checks:
        override = overrides.get(c["name"])
        if override and c["name"] in ("Rating", "Stop loss", "Profitability"):
            c["rule"] = (
                c["rule"] + " · " + override["clause"] + " · " + policy["version"]
            )
        elif override:
            op = override["op"]
            threshold = D(str(override["threshold"]))
            c["rule"] = (
                f"{op} {threshold} {c['unit']} · {override['clause']} · {state['policy']['version']}"
            )
            if c["actual"]:
                c["status"] = (
                    "Pass" if compare[op](D(c["actual"]), threshold) else "Fail"
                )
    for c in checks:
        if c["name"] not in overrides:
            c["rule"] = "Simulation · " + c["rule"]
        if c["status"] in ("Pass", "Fail") and c["name"] not in overrides:
            c["status"] = "Conditional " + c["status"].lower()
            c["rule"] += " · confirm applicable version and evidence"
        if c["name"] == "Stop loss" and floor is not None:
            c["status"] = "Manual review"
            c["rule"] += " · floor computed; verify execution separately"
    # Keep input names alongside the decision so a reviewer can trace both
    # sides of each comparison, including a missing or contested input.
    inputs = {
        "Market cap": ["Post issue shares", "Upper band"],
        "Profitability": ["PAT FY" + y for y in recent]
        + (["Tech-led classification"] if tech and not sme else []),
        "Free float": ["Verified free float"],
        "Bank holding": ["Bank holding"],
        "Group concentration": ["Group allotment"],
        "Industry concentration": ["Industry allotment"],
        "Stop loss": ["Acquisition price"],
        "Rating": ["Credit rating", "Rating outlook"],
        "Maximum QIB bid": [
            "Proposed application",
            "Maximum QIB bid shares",
            "Upper band",
        ],
    }
    for scope in ("Issuer", "Annual", "Exposure"):
        inputs[scope + " headroom"] = [scope + " limit", scope + " utilisation"]
        inputs[scope + " application capacity"] = inputs[scope + " headroom"] + [
            "Proposed application"
        ]
    for scope in ("Single issue", "Portfolio"):
        inputs[scope + " subscription limit"] = [
            "Previous audited net worth",
            scope + " subscription outstanding",
            "Proposed application",
        ]
    for scope in ("Single entity", "Aggregate equity"):
        inputs[scope + " simulated capacity"] = [
            "Last audited capital and reserves",
            "Latest quarter capital and reserves",
            scope + " in-scope equity exposure",
            "Proposed equity investment",
        ]
    for c in checks:
        c["inputs"] = inputs.get(c["name"], [])
        c["policy_source"] = policy.get("source") if c["name"] in overrides else None
        c["basis"] = (
            "Version disputed"
            if policy_conflict
            else ("Configured" if c["name"] in overrides else "Simulation")
        )
    for c in checks:
        if policy_conflict:
            c.update(
                status="Manual review",
                rule="Resolve the policy version before evaluating limits.",
                actual="",
            )
        c["observed"] = (c["actual"] + " " + c["unit"]).strip() if c["actual"] else ""
    exceptions = [
        (
            c["name"],
            c["status"],
            (
                "Observed " + c["observed"] + " against "
                if c["status"] in ("Fail", "Conditional fail") and c["observed"]
                else ""
            )
            + c["rule"],
        )
        for c in checks
        if c["status"] != "Pass"
    ]
    for key, f in facts.items():
        if key.startswith(("Table review p", "Unmapped table rows p")) and not f.get(
            "reviewed"
        ):
            exceptions.append((key, "Review financial table", f["value"]))
    exceptions.extend(
        (
            ", ".join(keys),
            "Debt basis review"
            if keys[0].startswith("Borrowings FY")
            else "Inconsistent inputs",
            reason,
        )
        for keys, reason in errors
    )
    if policy_conflict:
        exceptions.append(
            (
                "Policy version",
                "Policy conflict",
                "Resolve competing rule sets in Review."
                if state.get("policy_choices")
                else "Segment or version mismatch. Configured conclusions suspended.",
            )
        )
    if "Issuer name" in facts:

        def normalize(x):
            return re.sub(
                "[^0-9a-z]",
                "",
                re.sub(r"\b(?:limited|ltd)\.?$", "", x.casefold().strip()),
            )

        if normalize(state["name"]) != normalize(facts["Issuer name"]["value"]):
            exceptions.append(
                (
                    "Issuer name",
                    "Identity mismatch",
                    "Compare case label and filing legal name before sharing this working.",
                )
            )
    if "Proposed application" in facts and exact.get("Bid quantity in whole lots") == 0:
        exceptions.append(
            (
                "Proposed application",
                "Inconsistent inputs",
                "Application cannot purchase one full lot at the upper band.",
            )
        )
    for field in [
        "Issuer name",
        "Issue type",
        "Open date",
        "Close date",
        "Registrar",
        "Lead managers",
        "Market lot",
        "Pre issue shares",
        "Post issue shares",
        "Promoters",
        "Contingent liabilities",
        "Instrument eligibility",
        "Approval authority",
    ]:
        if field not in facts and field not in state["conflicts"]:
            exceptions.append(
                (field, "Missing evidence", "Supply a dated and cited record.")
            )
    if years:
        for key in [
            "PAT",
            "Revenue",
            "EPS",
            "Diluted EPS",
            "Operating cash flow",
            "Borrowings",
            "Net worth",
        ]:
            k = key + " FY" + years[-1]
            if k not in state["facts"] and k not in state["conflicts"]:
                exceptions.append(
                    (
                        k,
                        "Missing evidence",
                        "Supply the latest annual figure or confirm non-applicability.",
                    )
                )
    if not years:
        exceptions.append(
            (
                "Annual financials",
                "Missing evidence",
                "Supply annual statements and earnings with comparable periods.",
            )
        )
    for field in [
        "Issuer profile",
        "Industry",
        "Strengths",
        "Risks",
        "Objects of issue",
        "Anchor assessment",
        "Policy version",
    ]:
        if field == "Policy version" and state.get("policy", {}).get("version"):
            continue
        if field not in facts and field not in state["conflicts"]:
            exceptions.append(
                (field, "Missing evidence", "Supply a cited record for this section")
            )
    for field in [
        "Peer comparison",
        "Promoter and board",
        "Legal and default review",
        "Conflict of interest review",
        "Exchange listing",
        "Exposure scope and date",
        "Deviation assessment",
    ] + (["Lead manager and market maker"] if sme else []):
        if field not in facts and field not in state["conflicts"]:
            exceptions.append(
                (field, "Manual review", "Supply cited evidence or reviewer assessment")
            )
    for goal in ["Track record", "Legal and default review"]:
        duration = "2" if sme else "5"
        exceptions.append(
            (
                goal + " period",
                "Manual review",
                f"Confirm the {duration}-year review window and any material exceptions.",
            )
        )
    exceptions.extend(
        (k, "Source conflict", "Reviewer selection required")
        for k in state["conflicts"]
    )
    for m in metrics:
        if m["value"] is not None:
            continue
        missing = [k for k in m["inputs"] if k not in facts]
        if "P/E" in m["key"] and any(
            k.startswith(("EPS FY", "PAT FY", "Diluted EPS FY"))
            and val(k) is not None
            and val(k) <= 0
            for k in m["inputs"]
        ):
            exceptions.append(
                (
                    m["key"],
                    "Not meaningful",
                    "Earnings are zero or negative for the selected year",
                )
            )
        elif missing:
            exceptions.append(
                (
                    m["key"],
                    "Unavailable",
                    "Missing or disputed inputs: " + ", ".join(missing),
                )
            )
        else:
            exceptions.append(
                (
                    m["key"],
                    "Unavailable",
                    "Check denominator and calculation assumptions",
                )
            )
    exceptions.extend(
        (
            m["key"],
            "Mismatch",
            "Assets less equity and liabilities exceeds rounding tolerance",
        )
        for m in metrics
        if m["key"].startswith("Balance sheet difference")
        and m["value"] is not None
        and abs(exact[m["key"]]) > D(".01")
    )
    for doc in state["docs"]:
        meta = doc.get("metadata", {})
        if (
            doc.get("count") == 0
            and meta.get("source_type") != "Template only"
            and not doc["name"].lower().endswith(".json")
        ):
            exceptions.append(
                (
                    doc["name"],
                    "No fields extracted",
                    "Check the source format and supply cited fields manually.",
                )
            )
        if meta.get("source_type") == "Market snapshot":
            if not meta.get("owner"):
                exceptions.append(
                    (
                        doc["name"],
                        "Missing owner",
                        "Record the approved market data provider.",
                    )
                )
            if "T" not in meta.get("asof", ""):
                exceptions.append(
                    (
                        doc["name"],
                        "Missing access time",
                        "Provide the access date and time with the market snapshot.",
                    )
                )
            try:
                from datetime import timedelta

                local = timezone(timedelta(hours=5, minutes=30))
                captured = datetime.fromisoformat(meta["asof"])
                if captured.tzinfo is None:
                    captured = captured.replace(tzinfo=local)
                intake = datetime.fromisoformat(doc["time"]).astimezone(local)
                if captured.astimezone(local) > intake + timedelta(minutes=5):
                    exceptions.append(
                        (
                            doc["name"],
                            "Timestamp review",
                            "Capture time is later than the document intake. Check the source time and zone.",
                        )
                    )
                    continue
                age = (
                    datetime.fromisoformat(doc["time"]).astimezone(local).date()
                    - captured.astimezone(local).date()
                ).days
                if age > 1 or age < 0:
                    exceptions.append(
                        (
                            doc["name"],
                            "Timestamp review",
                            f"Snapshot differs from intake date by {age} days; verify against appraisal date",
                        )
                    )
            except (KeyError, ValueError, OverflowError):
                exceptions.append(
                    (
                        doc["name"],
                        "Missing timestamp",
                        "Confirm the market snapshot date",
                    )
                )
        if doc.get("scanned"):
            exceptions.append(
                (
                    doc["name"],
                    "OCR review",
                    str(len(doc["scanned"]))
                    + " scan pages. "
                    + str(
                        sum(
                            1
                            for row in doc.get("observations", [])
                            if row["key"].startswith("OCR excerpt")
                        )
                    )
                    + " saved OCR excerpts. Check all scans against the original.",
                )
            )
    if "Policy version" in state.get("conflicts", {}) and not policy_conflict:
        exceptions.append(
            (
                "Policy rules",
                "Policy conflict",
                "Select the applicable version before evaluating rules.",
            )
        )
    if "Tech-led classification" in state.get("conflicts", {}) and not sme:
        c = next(c for c in checks if c["name"] == "Profitability")
        c.update(
            status="Manual review", rule="Confirm the applicable profitability window."
        )
        exceptions = [e for e in exceptions if e[0] != "Profitability"] + [
            (c["name"], c["status"], c["rule"])
        ]
    for kind, layout in state.get("layouts", {}).items():
        if layout["broken"]:
            exceptions.append(
                (
                    kind.title() + " layout",
                    "Reference only",
                    f"{layout['broken']} invalid formula references excluded. Compare the independent working.",
                )
            )
    owner_basis = sorted(
        k
        for k, f in facts.items()
        if k.startswith("PAT attributable to equity shareholders FY")
        or k.startswith("PAT FY")
        and "attributable to" in f.get("excerpt", "").lower()
    )
    if owner_basis:
        exceptions.append(
            (
                ", ".join(owner_basis),
                "Check passage",
                "The summary uses profit attributable to owners. Check this basis before comparing it with consolidated profit or using the ratios.",
            )
        )
    for k, f in facts.items():
        if k in (
            "Industry",
            "Issuer profile",
            "Risks",
            "Strengths",
            "Objects of issue",
            "Promoter and board",
        ) and not f.get("reviewed"):
            exceptions.append(
                (
                    k,
                    "Check passage",
                    "Validate the cited passage before relying on the draft.",
                )
            )
    return metrics, checks, exceptions
