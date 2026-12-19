"""Geometry-based recovery for issuer summary tables in text PDFs.

Read coordinates only on candidate pages. Never infer a zero from a blank, use
the wrong column for a missing amount or inherit units from an unrelated page.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

import pypdfium2 as pdf

SUMMARY = re.compile(
    r"summary of (?:the |our )?(?:select(?:ed)? |restated |consolidated |financial |summary |audited |standalone |key ){1,6}(?:information|statements|data|financials|details)\b",
    re.I,
)
UNITS = re.compile(
    r"(?:₹|INR|Rs\.?)\s*(?:in\s*)?(million|crore|lakh)s?\b|(?:in\s+)(million|crore|lakh)s?\s+(?:of )?(?:₹|INR|rupees)",
    re.I,
)
MULT = {"million": Decimal(1), "crore": Decimal(10), "lakh": Decimal("0.1")}
YEAR = re.compile(r"(?:FY)?(20\d\d)[*#^]*$", re.I)
TABLE_HEADER = re.compile(r"^(?:(?:sr|s)\.?(?: no\.?)?\s+)?particulars\b", re.I)
NUMBER = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?:\.\d+)?")
BLOCK = re.compile(
    r"(?:subsidiaries|subsidiary|group companies|associate companies|peer group|adjusted figures|pro forma|selling shareholders)\b",
    re.I,
)


@dataclass(frozen=True)
class Word:
    text: str
    x: float
    y: float
    r: float
    top: float

    @property
    def mid(self):
        return (self.x + self.r) / 2

    @property
    def box(self):
        return [round(x, 2) for x in (self.x, self.y, self.r, self.top)]


def lines(tp):
    # Use PDFium character indices directly. Text strings can lose ligatures
    # or insert line breaks, so their offsets need not match glyph positions.
    chars = []
    n = tp.count_chars()
    if n > 24000:
        return []
    for i in range(n):
        code = pdf.raw.FPDFText_GetUnicode(tp, i)
        if code < 33 or code > 0x10FFFF or 0xD800 <= code <= 0xDFFF:
            continue
        ch = chr(code)
        if ch.isspace():
            continue
        x, y, r, t = tp.get_charbox(i, loose=True)
        if t > y and r > x:
            chars.append(Word(ch, x, y, r, t))
    groups = []
    for ch in sorted(chars, key=lambda w: -(w.y + w.top)):
        center = (ch.y + ch.top) / 2
        if not groups or groups[-1][0] - center > 2.8:
            groups.append((center, []))
        groups[-1][1].append(ch)
    result = []
    for _, group in groups:
        row = []
        for c in sorted(group, key=lambda w: w.x):
            if row and c.x - row[-1].r < max(1.25, (c.top - c.y) * 0.18):
                prev = row.pop()
                c = Word(
                    prev.text + c.text,
                    prev.x,
                    min(c.y, prev.y),
                    max(prev.r, c.r),
                    max(prev.top, c.top),
                )
            row.append(c)
        result.append(row)
    return result


def text(words):
    return " ".join(w.text for w in words)


def amount(raw):
    val = raw.replace("−", "-").rstrip("*^#")
    if val.lower() == "nil":
        return Decimal(0)
    if val in ("-", "–", "—"):
        return None
    negative = val.startswith("-") or (val.startswith("(") and val.endswith(")"))
    if negative:
        val = val[1:-1] if val.startswith("(") else val[1:]
    if not NUMBER.fullmatch(val) or len(val) > 25:
        raise ValueError("Not an amount")
    return Decimal(val.replace(",", "")) * (-1 if negative else 1)


def label(raw, eps):
    s = re.sub(r"\((?:\d+|[a-z]|[ivx]+)\)|[₹*#^:]+", " ", raw.lower())
    s = re.sub(r"\((?:in |per )?(?:rs\.?|inr|in)?\s*\)", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" .–—-")
    s = re.sub(r"(?<=[a-z)])\d{1,2}(?:,\d{1,2})*$", "", s)
    s = re.sub(r"^\d{1,2}[.)]\s+", "", s)
    if re.search(
        r"adjusted|attributable to non|before tax|exceptional|discontinued|excluding|percentage|margin|%|\bother than\b",
        s,
    ):
        return None
    if re.match(r"(?:net assets? value|nav) per (?:equity )?share\b", s):
        return None if "diluted" in s else "NAV per share"
    if s in ("eps (basic)", "eps (diluted)"):
        return "EPS" if s == "eps (basic)" else "Diluted EPS"
    if (
        eps
        and re.match(r"^\(?(?:basic|diluted)\b", s)
        or re.search(
            r"earnings?(?:\s*/\s*\(loss\))? per (?:equity )?share|(?:basic|diluted) eps",
            s,
        )
    ):
        if re.search(r"\bbasic\b", s) and "diluted" not in s:
            return "EPS"
        if re.search(r"\bdiluted\b", s) and "basic" not in s:
            return "Diluted EPS"
    for pattern, field in [
        (
            r"(?:restated )?profit after tax attributable to equity shareholders",
            "PAT attributable to equity shareholders",
        ),
        (
            r"(?:restated )?profit\s*/\s*\(loss\) for the period/year attributable to owners of the parent",
            "PAT attributable to equity shareholders",
        ),
        (r"(?:restated )?profit after tax for the (?:period/year|year)", "PAT"),
        (r"net ?worth\d{1,2}", "Net worth"),
        (r"net ?worth/ equity attributable to owners of ?our company", "Net worth"),
        (r"net ?worth\b(?:\s*\(.*\))?", "Net worth"),
        (r"(?:total )?revenue from operations(?: \(.*\))?", "Revenue"),
        (r"total income(?: \(.*\))?", "Income"),
        (
            r"(?:restated |consolidated )*(?:profit(?:\s*/\s*\(loss\))?|loss)(?: after tax(?:ation)?| for the (?:period\s*/\s*)?(?:year|fiscal)(?:\s*/\s*period)?(?: after tax)?)|pat",
            "PAT",
        ),
        (
            r"(?:restated )?profit\s*/\s*\(loss\) after tax for the (?:period|year)(?:\s*/\s*(?:period|year))?",
            "PAT",
        ),
        (r"(?:total )?revenue from contracts? with customers", "Revenue"),
        (r"total (?:outstanding |current and non-current )?borrowings", "Borrowings"),
        (r"total (assets|liabilities|equity)", ""),
    ]:
        match = re.fullmatch(pattern, s)
        if match:
            return field or "Total " + match[1].title()
    return None


@dataclass(frozen=True)
class Table:
    years: tuple
    anchors: tuple
    unit: str
    unit_page: int
    start: int
    headers: tuple
    width: float
    annual_start: int


def locate(rows, unit, page, width, prior=None):
    """Sort staggered year tokens by x, then check them against a full data row."""
    if not unit and not prior:
        return None
    for i, row in enumerate(rows):
        if not TABLE_HEADER.match(text(row)):
            continue
        headers = []
        for j in range(i, min(len(rows), i + 10)):
            line = rows[j]
            if (
                len(line) > 3
                and sum(
                    bool(NUMBER.fullmatch(w.text)) and not YEAR.fullmatch(w.text)
                    for w in line
                )
                >= 2
            ):
                break
            headers.extend(w for w in line if YEAR.fullmatch(w.text))
        else:
            continue
        headers.sort(key=lambda w: w.x)
        count = len(headers)
        if not 3 <= count <= 6 or len(line) <= count:
            continue
        years = tuple(int(YEAR.fullmatch(w.text)[1]) for w in headers)
        annual_start = count - 3
        anchors = tuple(w.r for w in line[-count:])
        try:
            for w in line[-count:]:
                amount(w.text)
        except ValueError:
            continue
        gap = min(b - a for a, b in zip(anchors, anchors[1:]))
        if gap < 32 or any(abs(w.r - a) > gap * 0.52 for w, a in zip(headers, anchors)):
            continue
        heading = " ".join(text(r) for r in rows[i:j]).lower()
        annual = r"\b(?:march|fiscal|year|fy)\b"
        interim = r"\b(?:june|september|december|months?|quarter|interim)\b"
        if not re.search(annual, heading) and not re.search(
            annual, text(rows[i - 1]).lower() if i else ""
        ):
            continue
        if count == 3:
            parent = text(rows[i - 1]).lower() if i else ""
            if re.search(interim, heading) or re.search(
                r"(?:months?|quarter) ended", parent
            ):
                continue
        else:
            # A repeat year may represent a quarter or stub period. Require
            # affirmative annual labels for each of the three annual columns.
            if not re.search(interim, heading):
                continue
            columns = [
                text(
                    w for r in rows[i:j] for w in r if a - gap * 0.94 < w.mid <= a + 3
                ).lower()
                for a in anchors
            ]
            spans = [
                k
                for k in range(count - 2)
                if all(
                    re.search(annual, c) and not re.search(interim, c)
                    for c in columns[k : k + 3]
                )
                and all(re.search(interim, c) for c in columns[:k] + columns[k + 3 :])
            ]
            # Some dates wrap their years onto a second baseline. Bind each
            # printed month/day to the numeric column containing both words.
            dates = []
            for k, right in enumerate(anchors):
                left = anchors[k - 1] + 2 if k else right - gap
                parts = [
                    text(w for w in line if left < w.mid <= right + 2)
                    for line in rows[i:j]
                ]
                dates.append(
                    re.findall(
                        r"\b(march 31|june 30|september 30|december 31)\b",
                        " ".join(parts),
                        re.I,
                    )
                )
            if not spans and all(len(parts) == 1 for parts in dates):
                flags = [parts[0].lower() == "march 31" for parts in dates]
                if sum(flags) == 3:
                    for k in range(count - 2):
                        if not all(flags[k : k + 3]):
                            continue
                        lo = anchors[k - 1] + 2 if k else anchors[0] - gap
                        hi = anchors[k + 2] + 2
                        parents = rows[max(0, i - 4) : j]
                        annual_title = " ".join(
                            text(w for w in r if lo < w.mid <= hi) for r in parents
                        )
                        if re.search(
                            r"\b(?:year ended|fiscal years?)\b", annual_title, re.I
                        ) and not re.search(
                            r"\b(?:half|quarter|months?|interim)\b", annual_title, re.I
                        ):
                            spans.append(k)
            if len(spans) == 1:
                annual_start = spans[0]
            else:
                # Some issuers centre a single period label over each group.
                # Require matching boundaries, never guess from repeated years.
                split = anchors[-4] + 3
                parents = rows[max(0, i - 2) : j - 1]
                earlier = text(
                    w for row in parents for w in row if w.mid <= split
                ).lower()
                later = text(w for row in parents for w in row if w.mid > split).lower()
                if (
                    not re.search(r"\b(?:months?|quarter)\b", earlier)
                    or not re.search(r"financial year|fiscal", later)
                    or re.search(interim, later)
                    or re.search(annual, earlier)
                    or any(re.search(interim, c) for c in columns[-3:])
                ):
                    continue
        first, middle, last = years[annual_start : annual_start + 3]
        if abs(first - middle) != 1 or middle - last != first - middle:
            continue
        if prior and (
            annual_start != prior.annual_start
            or page != prior.unit_page + 1
            or years != prior.years
            or abs(width - prior.width) > 2
            or any(abs(a - b) > 12 for a, b in zip(anchors, prior.anchors))
            or i > 7
            or unit
            and unit != prior.unit
        ):
            continue
        return Table(
            years,
            anchors,
            unit or prior.unit,
            page if unit else prior.unit_page,
            j,
            tuple(headers),
            width,
            annual_start,
        )
    return None


def read_rows(rows, table, unresolved=None):
    count = len(table.years)
    gap = min(b - a for a, b in zip(table.anchors, table.anchors[1:]))
    cutoff = table.anchors[0] - gap * 0.72
    records = []
    eps = False
    prefix = ""
    for row in rows[table.start : table.start + 45]:
        whole = text(row)
        if re.match(
            r"(?i)^(?:notes?\b|\(\d+\) |for further details|qualifications\b)", whole
        ):
            break
        if BLOCK.search(whole):
            break
        left = text(w for w in row if w.mid < cutoff)
        if re.search(
            r"(?i)^(?:net assets?|nav\b|total |return |profit |revenue |dividend |book value)",
            left,
        ):
            eps = False
        if re.search(
            r"(?i)earnings?(?:\s*/\s*\(loss\))? per (?:equity )?share|\beps\b", left
        ):
            eps = True
        if re.search(r"(?i)basic and diluted earnings per$", left):
            eps = True
        if records and not any(w.mid >= cutoff for w in row):
            prev = records[-1][0].lower()
            # Resolve qualifiers before classifying a row. A second line
            # can change net asset value from basic to diluted.
            if (
                re.match(r"(?i)^\((?:basic|diluted)\)", left)
                and re.search(r"net asset value|nav per", prev)
            ) or (
                prev.endswith("for the")
                and re.match(r"(?i)^period/year attributable", left)
                or prev.endswith("to owners of")
                and left.lower() == "the parent"
                or prev.endswith("per equity")
                and re.match(r"(?i)^share - (?:basic|diluted)", left)
            ):
                records[-1][0] += " " + left
                prefix = ""
                continue
            if not label(records[-1][0], records[-1][-1]) and label(
                records[-1][0] + " " + left, records[-1][-1]
            ):
                records[-1][0] += " " + left
                prefix = ""
            else:
                prefix = left
            continue
        cells = row[-count:]
        if len(row) <= count or not left or cells[0].mid < cutoff:
            prefix = left
            continue
        if any(abs(w.r - h) > gap * 0.43 for w, h in zip(cells, table.anchors)):
            prefix = ""
            continue
        try:
            values = [amount(w.text) for w in cells]
        except ValueError:
            prefix = ""
            continue
        # An extra cell, including a missing-value marker, invalidates alignment.
        if row[-count - 1].mid >= cutoff or NUMBER.fullmatch(row[-count - 1].text):
            prefix = ""
            continue
        if eps and prefix.lower() == "continuing and discontinued operations":
            prefix = ""
        if re.search(
            r"(?i)adjusted|discontinued|excluding|before tax|exceptional|other comprehensive",
            prefix,
        ):
            prefix = ""
            continue
        if prefix and not label(left, eps) and label(prefix + " " + left, eps):
            left = prefix + " " + left
        prefix = ""
        if not any(v is not None for v in values):
            continue
        records.append([left, cells, values, eps])
    if len(records) < 2:
        return []
    stops = [median(r[1][i].r for r in records) for i in range(count)]
    result = []
    for left, cells, values, eps in records:
        key = label(left, eps)
        if not key and unresolved is not None and len(unresolved) < 8:
            unresolved.append(left + " | " + " / ".join(w.text for w in cells))
        if not key or any(
            abs(w.r - stop) > gap * 0.23 for w, stop in zip(cells, stops)
        ):
            continue
        per = key in ("EPS", "Diluted EPS", "NAV per share")
        if re.match(r"(?i)^(?:restated )?loss\b", left) and any(
            v and v > 0 for v in values
        ):
            continue
        row_units = unit_names(left)
        if row_units and row_units != {table.unit}:
            continue
        for idx in range(table.annual_start, table.annual_start + 3):
            val = values[idx]
            if val is None:
                continue
            if val < 0 and key not in (
                "PAT",
                "PAT attributable to equity shareholders",
                "EPS",
                "Diluted EPS",
                "Total Equity",
                "Net worth",
                "NAV per share",
            ):
                continue
            if not per:
                val *= MULT[table.unit]
            if abs(val) >= Decimal("1e18") or val.as_tuple().exponent < -10:
                continue
            year = table.years[idx]
            result.append(
                dict(
                    key=f"{key} FY{year}",
                    value=format(val, "f"),
                    unit="INR" if per else "INR Mn",
                    excerpt=f"{left} · FY{year} · {cells[idx].text} "
                    + (
                        "INR per share"
                        if per
                        else f"INR {table.unit} (unit on PDF page {table.unit_page})"
                    ),
                    cell_box=cells[idx].box,
                    header_box=table.headers[idx].box,
                    unit_page=table.unit_page,
                    reader="PDF table",
                )
            )
    # Reject a lone coincidence in a narrative paragraph.
    return result if len({r["key"].split(" FY")[0] for r in result}) >= 2 else []


def unit_names(raw):
    return {(m[1] or m[2]).lower() for m in UNITS.finditer(raw)}


def recover(tp, flat, page, width, prior=None, preceding="", unresolved=None):
    """A continuation must repeat the annual header in the same position."""
    if not re.search(r"\bparticulars\b", flat, re.I):
        return [], None
    # Only use the front-of-filing summary. Later chapters include the
    # accounts of promoters, subsidiaries and peers in identical layouts.
    if page > 60 or re.search(
        r"^(?:\d+ )?(?:our |financial information of )?(?:subsidiar|group compan|promoter\b|peer group)",
        flat,
        re.I,
    ):
        return [], None
    active = None
    for match in re.finditer(r"\bparticulars\b", flat, re.I):
        before = flat[max(0, match.start() - 1300) : match.start()]
        summaries = list(SUMMARY.finditer(before))
        if not summaries:
            anchor = summary_anchor(before)
            summaries = [anchor] if anchor else []
        if summaries:
            before = before[summaries[-1].start() :]
            if BLOCK.search(before):
                continue
            active = None
        elif (
            match.start() < 260
            and SUMMARY.search(preceding[-650:])
            and re.search(
                r"derived from (?:the |our )?restated (?:consolidated )?financial information",
                before,
                re.I,
            )
            and not BLOCK.search(preceding[-650:] + before)
        ):
            active = None
        elif prior and match.start() < 90 and not BLOCK.search(before):
            active = prior
        else:
            continue
        units = unit_names(before[-190:])
        # A scale may be printed directly below the dates, before the
        # first capital row. Never search the body for an unrelated unit.
        following = flat[match.end() : match.end() + 650]
        boundary = re.search(r"\b(?:equity )?share capital\b", following, re.I)
        if boundary and not re.search(r"\d+\.\d+", following[: boundary.start()]):
            units |= unit_names(following[: boundary.start()])
        if len(units) > 1 or not units and not active:
            continue
        unit = next(iter(units), None)
        rows = lines(tp)
        # Bind the text match to the same visual table, even when the
        # page also contains an unrelated use-of-proceeds table.
        starts = [i for i, r in enumerate(rows) if TABLE_HEADER.match(text(r))]
        if len(starts) != len(re.findall(r"\bparticulars\b", flat, re.I)):
            return [], None
        ordinal = len(re.findall(r"\bparticulars\b", flat[: match.start()], re.I))
        if not starts:
            return [], None
        end = starts[ordinal + 1] if ordinal + 1 < len(starts) else len(rows)
        rows = rows[max(0, starts[ordinal] - 4) : end]
        table = locate(rows, unit, page, width, active)
        if table:
            return read_rows(rows, table, unresolved), table
    return [], None


def summary_anchor(flat):
    """Accept a named summary or an explicit reference to the issuer's restated accounts."""
    return SUMMARY.search(flat) or re.search(
        r"(?:derived from|based on) (?:our |the company\x27s |the )restated (?:ind as |consolidated |standalone )?financial (?:information|statements)",
        flat,
        re.I,
    )


def infer_summary(tp, flat, page, width, unresolved=None):
    """Find a table from consecutive numeric rows and the headings above them."""
    summary = summary_anchor(flat)
    if (
        page > 60
        or not summary
        or BLOCK.search(flat[summary.start() : summary.end() + 250])
    ):
        return [], None
    rows = lines(tp)
    starts = [
        i
        for i in range(len(rows))
        if summary_anchor(" ".join(text(r) for r in rows[i : i + 2]))
    ]
    if not starts:
        return [], None
    region = rows[starts[-1] :]
    if BLOCK.search(text(region[0])) or re.search(
        r"(?i)^(?:\d+ )?(?:our subsidiary|our group companies|peer group)", flat
    ):
        return [], None
    for i, row in enumerate(region):
        tail = []
        for word in reversed(row):
            try:
                amount(word.text)
            except ValueError:
                break
            tail.append(word)
        if not 3 <= len(tail) <= 6 or len(row) == len(tail):
            continue
        if not any(
            label(text(r[: -len(tail)]), False)
            for r in region[i : i + 9]
            if len(r) > len(tail)
        ):
            continue
        heading = region[max(0, i - 10) : i]
        year_rows = [
            j for j, r in enumerate(heading) if any(YEAR.fullmatch(w.text) for w in r)
        ]
        if not year_rows:
            continue
        units = unit_names(" ".join(text(r) for r in heading))
        if len(units) != 1:
            continue
        start = year_rows[0]
        while (
            start
            and not unit_names(text(heading[start - 1]))
            and start > year_rows[0] - 4
        ):
            start -= 1
        proposal = [r[:] for r in heading[start:]] + region[i:]
        if not any(TABLE_HEADER.match(text(r)) for r in proposal[: i + 1]):
            proposal[0].insert(0, Word("Particulars", 0, 0, 1, 1))
        table = locate(proposal, units.pop(), page, width)
        if table:
            values = read_rows(proposal, table, unresolved)
            if values:
                return values, table
    return [], None
