"""Extract cited passages and reconcile annual amounts on structured filing pages."""

import re
from decimal import Decimal as D


def passage(key, body, count=1):
    """Return continuous source text. Never punctuate a clipped sentence."""
    body = " ".join(body.split())
    if key == "Objects of issue":
        # Keep numbered use-of-funds rows together with the amount heading.
        table = re.search(
            r"\b(?:s(?:r)?\.?\s*no\.?|particulars)\s+.{1,240}?\b1[.)]\s+.{10,900}?\btotal(?: net proceeds)?\s+[^\s]+(?:\s+(?:100(?:\.0+)?%?|\[.\]))?",
            body[:1550],
            re.I,
        )
        if (
            table
            and not table[0].lower().startswith("particulars")
            and re.search(r"proceeds|objects|utili[sz]ation", body[: table.end()], re.I)
        ):
            return body[: table.end()]
        unnumbered = re.search(
            r"\bparticulars\s+.{10,1050}?\b(?:total(?: net proceeds)?|net proceeds)(?:\(\d+\))*\s+(?:\[[^\]]{1,3}\]|[\d,]+(?:\.\d+)?)",
            body[:1400],
            re.I,
        )
        if unnumbered and "net proceeds" in body[:200].lower():
            return body[: unnumbered.end()]
        if re.search(r"\b(?:s(?:r)?\.?\s*no\.?|particulars)\s+", body[:300], re.I):
            return ""
    ends = []
    for match in re.finditer(r"[.?!](?=\s|$)", body[:1201]):
        stop = match.end()
        if re.search(
            r"(?:\b(?:no|mr|mrs|dr|rs|sr|ltd|inc|e\.g|i\.e)|\b[A-Z]|(?:^|\s)\d{1,2})\.$",
            body[:stop],
            re.I,
        ):
            continue
        if stop >= 25 and len(body[:stop].split()) >= 5:
            ends.append(stop)
            if len(ends) == count:
                break
    return body[: ends[-1]] if ends else ""


def excerpt_candidates(flat, previous, put, original=""):
    """Require a section heading and preserve the original sentences."""
    head = re.sub(r"^\d{1,4} ", "", flat)

    def take(key, body, count=1):
        value = passage(key, body, count)
        if value:
            put(key, value, "text", value)

    risk = re.search(
        r"\binternal risk factors (?:risks (?:relating|related) to (?:our |the )?business )?1[.)] (.+)",
        head,
        re.I,
    )
    if risk:
        take("Risks", re.split(r" 2[.)] [A-Z]", risk[1], 1)[0], 2)
    profile = re.search(
        r"\b(?:summary of our (?:primary )?business|primary business of our company) ((?:we |our company ).+)",
        head,
        re.I,
    )
    if profile:
        take("Issuer profile", profile[1], 2)
    strengths = re.search(
        r"^\s*our (?:competitive )?strengths\s*$", original, re.I | re.M
    )
    if strengths:
        body = " ".join(original[strengths.end() :].split())
        take("Strengths", body, 2)
        if 45 <= len(body) <= 240 and not re.search(r"[.!?:]", body):
            # A heading at the foot of a page is only an issuer claim.
            put("Strengths", body, "text", body)
    if (
        re.match(r"Overview We (are|design|manufacture|provide) ", head)
        and "OUR BUSINESS" in previous[:90]
    ):
        take("Issuer profile", head[9:], 2)
    if "INDUSTRY OVERVIEW" in head[:100]:
        title = re.search(
            r'(?:industry report|report) titled [“"]([^”"]{12,180})[”"]', head
        )
        if title:
            put("Industry", "Industry report scope: " + title[1], "text", title[0])
    if previous.rstrip().endswith(("OUR STRENGTHS", "OUR COMPETITIVE STRENGTHS")):
        take("Strengths", head)
    if head.startswith("OUR MANAGEMENT "):
        take("Promoter and board", head[15:], 2)
    if head.startswith(("OBJECTS OF THE OFFER ", "OBJECTS OF THE ISSUE ")):
        sentence = re.search(
            r"(?:Our Company|We) will not receive [^.]{3,240}(?:Offer|sale|Sale)[^.]{0,110}\.",
            head,
        )
        take("Objects of issue", sentence[0] if sentence else head[21:])


def financials(flat, add):
    # Avoid using the interim or the unpriced post-offer cells for a fiscal year.
    nav = re.search(
        r"Net Asset Value (?:\(.{1,12}\) )?per Equity Share.{0,180}?Amount \(₹\).{0,100}?As (?:on|at) March 31, (20\d\d) ([\d,]+\.\d+)(?: |$)",
        flat,
        re.I,
    )
    if nav:
        add("NAV per share FY" + nav[1], nav[2].replace(",", ""), "INR", nav[0])
    # Reconcile a dash to the published net debt bridge before treating it as nil.
    block = re.search(
        r"Reconciliation for Total Borrowings to Net Debt.{0,200}?₹ million.{0,120}?Fiscal 20\d\d ((?:20\d\d ){3})Non-current borrowings \(I\) (.*?) Current borrowings \(II\) (.*?) Cash and cash equivalents \(III\) (.*?) Bank Balances \(IV\) (.*?) Net Debt .{1,55}?=.{1,60}?\(III \+ IV\)\)? (.*?) EBITDA \(VI\)",
        flat,
    )
    if not block:
        return
    years = block[1].split()
    rows = [s.split() for s in block.groups()[1:]]
    if len(set(years)) != 3 or any(len(row) != 4 for row in rows):
        return
    for year, row in zip(years, list(zip(*rows))[1:]):
        if any(not re.fullmatch(r"\(?[\d,]+\.\d+\)?", s) for s in row[1:]):
            continue
        if row[0] != "-" and not re.fullmatch(r"[\d,]+\.\d+", row[0]):
            continue

        def amount(s):
            return (
                D(s.replace(",", "").replace("(", "-").replace(")", ""))
                if s != "-"
                else D(0)
            )

        long, short, cash, bank, net = map(amount, row)
        if min(long, short, cash, bank) < 0:
            continue
        evidence = block[0]
        add("Current borrowings FY" + year, short, "INR Mn", evidence)
        if abs(long + short - cash - bank - net) > D(".02"):
            continue
        add("Non-current borrowings FY" + year, long, "INR Mn", evidence)
        add(
            "Borrowings FY" + year,
            long + short,
            "INR Mn",
            "Derived from current + non-current, checked against net debt. " + evidence,
        )


def interim_columns(flat, add):
    """Read three annual columns, optionally preceded by interim columns.

    Only read the current page. A row with fewer columns or ambiguous dates
    must not shift an interim loss into an audited year.
    """
    flat = re.sub(r"(?i)(three|six|nine)[\x02-]months", r"\1 months", flat)
    units = r"\((?:₹ ?in millions?,? (?:unless otherwise (?:stated|specified)|except otherwise stated)|in ₹ million(?:, except per share data|, unless otherwise stated)?|₹ millions, except per share data)\)"
    per_row = "Particulars Units As at, or for" in flat
    if not per_row and not re.search(units, flat, re.I):
        return
    for date, months, stub in [
        ("June 30", "three", "3M Jun"),
        ("September 30", "six", "6M Sep"),
        ("December 31", "nine", "9M Dec"),
    ]:
        if date not in flat:
            continue
        interim = rf"(?:As at |(?:As at and )?For (?:the )?{months} months (?:period )?ended ){date}, (20\d\d)(?: ?[*#])?"
        annual = r"(?:As at |(?:As at and )?For the (?:financial )?year ended )?March 31,? (20\d\d)"
        if per_row:
            interim = (
                rf"As at, or for the {months} months (?:period )?ended {date}, (20\d\d)"
            )
            annual = r"As at, or for the Financial Year ended March 31, (20\d\d)"
            pattern = "Particulars Units " + interim + " " + " ".join([annual] * 3)
        else:
            pattern = (
                r"(?:"
                + units
                + r" )?Particulars "
                + " ".join([interim] * 2 + [annual] * 3)
                + r"(?: "
                + units
                + r")?"
            )
        header = re.search(pattern, flat, re.I)
        if (
            not header
            and not per_row
            and "Restated Consolidated Financial Information" in flat
        ):
            # Only accept compact year headings when the parent table names
            # the annual fiscal basis. A missing middle year fails below.
            for annuals in [
                r"As at and for the financial year ended March 31, (20\d\d) (20\d\d) (20\d\d)",
                " ".join([r"As at and for the Fiscal (20\d\d)"] * 3),
            ]:
                header = re.search(
                    units + " Particulars " + interim + " " + interim + " " + annuals,
                    flat,
                    re.I,
                )
                if header:
                    break
        if header and (per_row or re.search(units, header[0], re.I)):
            break
    else:
        if not re.search(
            "Summary of (?:Selected|Restated).*Financial Information", flat, re.I
        ):
            return
        header = re.search(
            units
            + " Particulars "
            + " ".join(
                [r"As at and for the Financial Year ended March 31, (20\d\d)"] * 3
            ),
            flat,
            re.I,
        )
        if not header:
            return
        stub = ""
    # A subsidiary schedule may reuse every date and row label from the
    # issuer summary. Never mix those columns into consolidated results.
    context = flat[max(0, header.start() - 700) : header.start()].casefold()
    # A new consolidated summary can immediately follow the shareholders table.
    start = max(
        context.rfind(label)
        for label in (
            "summary of selected financial information",
            "summary of restated consolidated financial information",
        )
    )
    if start >= 0:
        context = context[start:]
    if "particulars as at and for" in header[0].lower() or per_row:
        if re.search(
            r"our subsidiaries|shareholding pattern|profits or losses of|financial information of (?:our |the )?subsidiar",
            context,
        ):
            return
        if header[0].lower().startswith("(in ₹ million)") and not re.search(
            r"summary of (?:selected|restated)|financial information of our company",
            context,
        ):
            return
    years = [int(n) for n in header.groups()]
    y = years[0]
    if years[:-3] != (
        [] if len(years) == 3 else [y] if per_row else [y, y - 1]
    ) or years[-3:] != [
        y,
        y - 1,
        y - 2,
    ]:
        return
    periods = [f"{stub} {n}" for n in years[:-3]] + [f"FY{n}" for n in years[-3:]]
    body = flat[header.end() :].split("Notes:")[0]
    if re.match(r"\s*(?:March|September|June|December|As at|For the)", body, re.I):
        return
    foot = r"(?: ?\((?:\d+|[ivx]+|[A-E])\)){0,3}(?: ?[*^#])*"

    joint = r"Earnings?/\(loss\) per equity share - Basic and Diluted \(in ₹\)(?: ?\([A-Z]\)){0,3} \(Face value of share - ₹ ?\d+ each\)"

    def eps(kind):
        return (
            joint
            + "|"
            + kind
            + r"\(in ₹\)|"
            + kind
            + r" (?:\((?:in ₹ per equity share ?)\)|"
            r"(?:\(loss\)/ )?earnings(?: ?/\(loss\))? per (?:equity )?share"
            r"(?: \(face value of ₹\d+ each\)| attributable to owners of the Holding Company \(face value of ₹\d+ each\)| of face value of ₹\d+ each)?)"
        )

    labels = [
        ("Total Equity", "Total equity"),
        ("Total Assets", "Total assets"),
        ("Total Liabilities", "Total liabilities"),
        (
            "Cash and equivalents",
            "(?<!other than )(?<!excluding )Cash and cash equivalents",
        ),
        ("Revenue", "Revenue from operations"),
        (
            "PAT",
            r"(?:Restated )?(?:profit/\(loss\)|profit|loss) for the period/ ?year(?: \([IVX =+-]+\))?|Restated profit/\(loss\)(?: after tax)?|Profit After Tax|Profit/ ?\(loss\) for the period ?/ ?year attributable to (?:shareholders|owners) of the company",
        ),
        ("EPS", eps("Basic")),
        ("Diluted EPS", eps("Diluted")),
        ("Net worth", "(?<!Adjusted )Net worth"),
        ("NAV per share", r"Net Assets? Value per (?:Equity )?share"),
        ("Borrowings", "Total borrowings"),
        ("Income", "Total income"),
        (
            "Operating cash flow",
            r"Net cash (?:flows|inflow) (?:\(used in\)/ )?from operating activities \(A\)",
        ),
    ]
    amount = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    token = r"(\(" + amount + r"\)|-?" + amount + r"|Nil|[-–—])\*?"
    for name, pat in labels:
        if (
            name == "Cash and equivalents"
            and "particulars as at " not in header[0].lower()
        ):
            # Cash-flow reconciliation may include overdrafts. Use the balance sheet.
            continue
        share = name in ("EPS", "Diluted EPS", "NAV per share")
        suffix = (
            (r" \(in ₹\)" if share else r" \(in ₹ million\)")
            if per_row
            else (r"(?: ?\((?:in )?₹\)(?: ?\([A-E]\))?)?" if share else "")
        )
        # A dash before a row heading can be a bullet. A sixth numeric
        # cell signals a different layout and invalidates the whole row.
        matches = re.finditer(
            r"(?<!\S)(?:"
            + pat
            + ")"
            + foot
            + suffix
            + " "
            + " ".join([token] * len(periods))
            + r"(?= |$)(?! (?:\(?-?\d|Nil\b|[-–—](?! Diluted(?: |\())(?: |$)))",
            body,
            re.I,
        )
        for m in matches:
            for p, raw in zip(periods, m.groups(), strict=True):
                if raw in ("-", "–", "—"):
                    continue
                value = (
                    "0"
                    if raw.casefold() == "nil"
                    else raw.replace(",", "").replace("(", "-").replace(")", "")
                )
                unit = (
                    "INR"
                    if name in ("EPS", "Diluted EPS", "NAV per share")
                    else "INR Mn"
                )
                if (
                    name == "PAT"
                    and "attributable to" not in m[0].lower()
                    and re.search(
                        "profit after tax.{0,96}attributable to owners of the company",
                        flat,
                        re.I,
                    )
                ):
                    evidence = m[0] + " [profit attributable to owners of the company]"
                else:
                    evidence = m[0]
                excerpt = evidence
                if (
                    name == "Revenue"
                    and "***" in excerpt
                    and re.search(
                        "includes revenue from continuing and discontinued operations",
                        flat,
                        re.I,
                    )
                ):
                    excerpt += " [includes continuing and discontinued operations]"
                add(name + " " + p, value, unit, excerpt)
