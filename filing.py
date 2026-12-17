"""Extract cited passages and reconcile annual amounts on structured filing pages."""

import re
from decimal import Decimal as D


def excerpt_candidates(flat, previous, put):
    """Require a section heading and preserve the original sentences."""
    head = re.sub(r"^\d{1,4} ", "", flat)

    def take(key, body, count=1):
        sentences = re.split(r"(?<=[.!?]) (?=[A-Z])", body.strip())
        value = " ".join(sentences[:count])
        if 24 < len(value) <= 820 and value[-1] in ".!?":
            put(key, value, "text", value)

    if re.match(r"Internal Risk Factors 1\. ", head, re.I):
        take("Risks", head.split("1. ", 1)[1], 2)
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
