"""Evidence controls shared by intake, calculations and exports."""

import re
from datetime import datetime
from decimal import Decimal as D

GRADES = "AAA AA+ AA AA- A+ A A- BBB+ BBB BBB- BB+ BB BB- B+ B B- C D".split()


def issuer_key(name):
    name = re.sub(r"\b(?:limited|ltd)\.?$", "", name.casefold().strip())
    return re.sub(r"[\s.]+", "", name)


def quality(f):
    # Ordinal review aid. A score is not a probability of correctness.
    if f.get("reviewed"):
        return "3/3 · reviewer decision"
    if f["key"].startswith("OCR excerpt"):
        return "1/3 · OCR, verify visually"
    if f.get("matches"):
        return "3/3 · matching documents"
    if f.get("reader") == "PDF table":
        return "2/3 \u00b7 PDF column and cell"
    if f.get("method") == "CSV":
        return "2/3 · supplied evidence"
    if f["unit"] == "text" and f["key"] in (
        "Issuer profile",
        "Strengths",
        "Industry",
        "Risks",
        "Objects of issue",
        "Promoter and board",
    ):
        return "1/3 · check passage"
    return "2/3 · structured match"


def extract_more(text, flat, index, add):
    if index == 0:
        name = re.search(
            r"^([A-Z][A-Z &.0-9()'\u2019-]+ LIMITED)\s+(?:\(formerly [^)]{1,160}\)\s+)?CORPORATE IDENTI(?:T?Y|FICATION) NUMBER:\s*([A-Z0-9]{21})",
            text,
            re.M | re.I,
        )
        if name:
            add("Issuer name", name[1].upper(), "text", name[0])
            add("Issuer CIN", name[2], "text", name[0])
        # Only the offer cover identifies the share class. A preference
        # share, historical split or peer table is not a source for this field.
        if name and (
            "HERRING PROSPECTUS" in flat.upper()
            or re.match(r"^PROSPECTUS\s+Dated", flat, re.I)
        ):
            values = {}
            for m in re.finditer(
                r"\bEquity Shares (?:of|bearing) face value (?:of )?₹\s*(\d+(?:\.\d+)?) (?:each\b|(?=aggregating\b))",
                flat,
                re.I,
            ):
                if re.search(
                    r"\b(?:delisting of (?:the )?|sub[- ]?divided from [\d,]+ )$",
                    flat[max(0, m.start() - 72) : m.start()],
                    re.I,
                ):
                    continue
                if D(m[1]) > 0:
                    values.setdefault(D(m[1]), m)
            for m in re.finditer(
                r"\bThe face value of (?:the Equity Shares|each Equity Share) is "
                r"\u20b9\s*(\d+(?:\.\d+)?)(?: each)?(?:\.(?=\s|$)|(?= and the Floor Price\b))",
                flat,
                re.I,
            ):
                if D(m[1]) > 0:
                    values.setdefault(D(m[1]), m)
            for match in values.values():
                add("Face value", match[1], "INR", match[0])
        promoters = re.search(r"^OUR PROMOTERS: (.{3,300})$", text, re.M)
        if promoters:
            add("Promoters", promoters[1], "text", promoters[0])
    if index < 3:
        listing = re.search(
            r"proposed to be listed on the Stock Exchanges, being BSE Limited .{1,30}National Stock Exchange of India Limited",
            flat,
            re.I,
        )
        if listing:
            add("Exchange listing", "Proposed · BSE and NSE", "text", listing[0])
    if (
        "Security Parameters" in flat and "Security symbol" in flat
    ) or "Issue Information - NSE India" in flat:
        for key, pattern, unit in [
            ("Issuer name", r"Company Name (.{3,120}? Limited) Issue size", "text"),
            (
                "Symbol",
                r"(?:Security symbol|Symbol) ([A-Z0-9&-]+) (?:Series|Issue Period)",
                "text",
            ),
            (
                "Registrar",
                r"(?:Registrar to Issue|Name of the Registrar) (.{1,120}? Limited) (?:Important Web Links|Address of)",
                "text",
            ),
            (
                "Lead managers",
                r"Book Running Lead Managers (.{1,250}?) Sponsor Bank",
                "text",
            ),
            ("Market lot", r"(?:Bid Lot|Lot size) ([\d,]+) Equity Shares", "shares"),
            ("OFS shares", r"Offer for Sale of up to ([\d,]+) Equity Shares", "shares"),
            (
                "Employee reserved shares",
                r"Employee Reservation Portion of up to ([\d,]+) Equity Shares",
                "shares",
            ),
            (
                "Total anchor shares",
                r"Anchor reservation portion of ([\d,]+) Equity Shares",
                "shares",
            ),
            ("Face value", r"Face Value Rs\.\s*([\d.]+) per Equity Share", "INR"),
            ("Employee discount", r"Discount Rs\.\s*([\d.]+) per Equity Share", "INR"),
        ]:
            hit = re.search(pattern, flat, re.I)
            if hit:
                v = hit[1].upper() if key == "Issuer name" else hit[1]
                add(key, v if unit == "text" else v.replace(",", ""), unit, hit[0])
        period = re.search(
            r"Issue Period (\d{1,2}-[A-Za-z]{3}-\d{4}) to (\d{1,2}-[A-Za-z]{3}-\d{4})",
            flat,
        )
        if period:
            for j, key in enumerate(["Open date", "Close date"], 1):
                add(
                    key,
                    datetime.strptime(period[j], "%d-%b-%Y").date().isoformat(),
                    "text",
                    period[0],
                )
        if re.search(
            r"Initial Public Offer comprising of Offer for Sale of up to [\d,]+ Equity Shares \(including Employee Reservation Portion",
            flat,
            re.I,
        ):
            passage = flat.partition("Initial Public Offer")[2].partition(
                "Employee Reservation Portion"
            )[0]
            if passage:
                add(
                    "Issue type",
                    "Offer for sale only",
                    "text",
                    "Initial Public Offer" + passage,
                )
        band = re.search(
            r"Price Range Rs\.\s*([\d,.]+) to Rs\.\s*([\d,.]+) per Equity Share",
            flat,
            re.I,
        )
        if band:
            for pos, key in enumerate(["Lower band", "Upper band"], 1):
                add(key, band[pos].replace(",", ""), "INR", band[0])
    if "Max Bid quantity (Post-Anchor)" in flat:
        for name, pattern in [
            ("QIB ex-anchor", r"1 QIB Not more than ([\d,]+) Equity Shares"),
            (
                "Non-institutional",
                r"NIB \(Total\) Not less than ([\d,]+) Equity Shares",
            ),
            ("Retail", r"3 Retail Not less than ([\d,]+) Equity Shares"),
            ("Maximum QIB bid", r"QIB ([\d,]+) Equity shares Rs\."),
            (
                "Post-anchor offer",
                r"Total Issue Size \(1\+2\+3\+4\) ([\d,]+) Equity Shares",
            ),
        ]:
            m = re.search(pattern, flat, re.I)
            if m:
                add(name + " shares", m[1].replace(",", ""), "shares", m[0])
    mf = re.search(
        r"Out of the total allocation of ([\d,]+) Equity Shares to the Anchor Investors, ([\d,]+) Equity Shares .*?were allocated to (\d+) domestic Mutual Funds applied through a total of (\d+) schemes",
        flat,
        re.I,
    )
    if mf:
        for j, k in enumerate(
            [
                "Total anchor shares",
                "Domestic mutual fund shares",
                "Domestic mutual funds",
                "Mutual fund schemes",
            ],
            1,
        ):
            add(k, mf[j].replace(",", ""), "shares" if j <= 2 else "count", mf[0])

    # Period-specific tables only. Exclude the interim column from annual calculations.
    def series(pattern, key, years, unit="INR Mn", stub=None):
        number = r"(\([\d,]+\.\d+\)|-?[\d,]+\.\d+)"
        m = re.search(
            pattern + r" " + r" ".join([number] * 4) + r"(?![\d.]| \(?[\d,]+\.\d+)",
            flat,
            re.I,
        )
        if m and len(set(years)) == 3:
            for label, v in zip([stub] + ["FY" + y for y in years], m.groups()):
                if label:
                    add(
                        key + " " + label,
                        v.replace(",", "").replace("(", "-").replace(")", ""),
                        unit,
                        m[0],
                    )

    hdr = re.search(
        r"For the period ended ([A-Za-z]+ \d+, 20\d\d) For the year ended March 31, (20\d\d) (20\d\d) (20\d\d)",
        flat,
    )
    if (
        hdr
        and "million" in flat
        and "Summary of restated consolidated statement of" in flat
    ):
        years = hdr.groups()[1:]
        stub = "Period ended " + hdr[1]
        for label, k, u in [
            (
                r"Diluted earnings per share \(face value of [^)]*\) \(in ₹\)",
                "Diluted EPS",
                "INR",
            ),
            (
                r"Net Cash from Operating Activities \(A\) = i\+ii\+iii",
                "Operating cash flow",
                "INR Mn",
            ),
            (r"Revenue from Operations", "Revenue", "INR Mn"),
            (r"Restated Profit for the year, net of Tax", "PAT", "INR Mn"),
        ]:
            series(label, k, years, u, stub)
    hdr = re.search(
        r"three months ended [A-Za-z]+ \d+, As of/ For the year ended March 31, 20\d\d (20\d\d) (20\d\d) (20\d\d)",
        flat,
        re.I,
    )
    if hdr:
        series(r"EBITDA \(₹ million\)", "EBITDA", hdr.groups())
        series(r"Net Worth \(in ₹ million\)", "Net worth", hdr.groups())
    hdr = re.search(
        r"Reconciliation for Total Borrowings to Net Debt .*?Particulars Three months ended [A-Za-z]+ \d+, Fiscal 20\d\d (20\d\d) (20\d\d) (20\d\d)",
        flat,
    )
    if hdr and "₹ million" in flat:
        series(
            r"Cash and cash equivalents \(III\)", "Cash and equivalents", hdr.groups()
        )
        series(r"Non-current borrowings \(I\)", "Non-current borrowings", hdr.groups())
        for hit in re.finditer(
            r"Non-current borrowings \(I\) ((?:[-\d.,]+ ){3}[-\d.,]+) Current borrowings \(II\) ((?:[\d.,]+ ){3}[\d.,]+)",
            flat,
        ):
            for year, non, current in zip(
                hdr.groups(), hit[1].split()[1:], hit[2].split()[1:]
            ):
                if non != "-" and D(non.replace(",", "")) > 0:
                    add(
                        "Non-current borrowings FY" + year,
                        non.replace(",", ""),
                        "INR Mn",
                        hit[0],
                    )
                    add(
                        "Current borrowings FY" + year,
                        current.replace(",", ""),
                        "INR Mn",
                        hit[0],
                    )
    hdr = re.search(
        r"three months ended [A-Za-z]+ \d+, 20\d\d "
        + r"As at and for the Fiscal (20\d\d) " * 3,
        flat,
        re.I,
    )
    if hdr and "in ₹ millions, except per share data" in flat:
        for label, k, u in [
            ("Revenue from operations", "Revenue", "INR Mn"),
            ("Restated profit for the year", "PAT", "INR Mn"),
            (r"Net Worth\(\d+\)", "Net worth", "INR Mn"),
            (r"Total borrowings\(\d+\)", "Borrowings", "INR Mn"),
            (r"Net Asset Value Per Equity Share\(\d+\)", "NAV per share", "INR"),
            (r"- Diluted\(in ₹\) \(\d+\)", "Diluted EPS", "INR"),
        ]:
            series(label, k, hdr.groups(), u)


def anchor_rows(flat, page, allocations, price):
    # Only the first allocation table is in scope. Require contiguous reported line numbers.
    for row in re.finditer(r"([\d,]+)\s+([\d.]+)%\s+([\d,.]+)\s+([\d,]+\.\d{2})", flat):
        quantity, percent, rate, amount = (D(v.replace(",", "")) for v in row.groups())
        start = re.search(
            r"(?:^| )" + str(len(allocations) + 1) + r"\. (.{1,300})$",
            flat[: row.start()].rstrip(),
        )
        allocations.append(
            dict(
                name=start[1] if start else "",
                page=page,
                shares=int(quantity),
                price=str(rate),
                amount=str(amount),
                percent=str(percent),
                excerpt=row[0],
                valid=bool(start)
                and quantity > 0
                and rate == price
                and quantity * rate == amount,
            )
        )


def discrepancies(s):
    f = s["facts"]
    errors = []

    def test(keys, bad, msg):
        if all(k in f for k in keys) and bad(*(D(f[k]["value"]) for k in keys)):
            errors.append((keys, msg))

    test(
        ["Lower band", "Upper band"],
        lambda a, b: a > b,
        "Lower band exceeds the upper band.",
    )
    test(
        ["Pre issue shares", "Post issue shares"],
        lambda a, b: a > b,
        "Post-issue share count is smaller than pre-issue shares.",
    )
    for key in ["Pre issue shares", "Post issue shares"]:
        test(
            ["OFS shares", key],
            lambda a, b: a > b,
            "Shares offered for sale exceed " + key.lower() + ".",
        )
    for key in ["Largest anchor shares", "Domestic mutual fund shares"]:
        test(
            [key, "Total anchor shares"],
            lambda a, b: a > b,
            "Allocation exceeds the total anchor book.",
        )
    for key in ["Lower band", "Upper band"]:
        test(
            ["Face value", key],
            lambda a, b: a > b,
            "The band is below the stated face value. Verify the price and units.",
        )
        test(
            ["Employee discount", key],
            lambda a, b: a >= b,
            "Employee discount must leave a positive price.",
        )
    if "Anchor allocation price" in f:
        test(
            ["Anchor allocation price", "Lower band"],
            lambda a, b: a < b,
            "Anchor price is below the selected band. Verify the filing.",
        )
        test(
            ["Anchor allocation price", "Upper band"],
            lambda a, b: a > b,
            "Anchor price exceeds the selected band. Verify the filing.",
        )
    categories = [
        "QIB ex-anchor shares",
        "Non-institutional shares",
        "Retail shares",
        "Employee reserved shares",
    ]
    known = [key for key in categories if key in f]
    if 0 < len(known) < len(categories):
        test(
            known + ["Post-anchor offer shares"],
            lambda *v: sum(v[:-1]) > v[-1],
            "Reported categories already exceed the post-anchor offer.",
        )
    for key in ["Post-anchor offer shares", "Total anchor shares", *categories]:
        test(
            [key, "Post issue shares"],
            lambda part, total: part > total,
            "Allocation exceeds post-issue shares.",
        )
    if f.get("Issue type", {}).get("value", "").lower() == "offer for sale only":
        test(
            ["Pre issue shares", "Post issue shares"],
            lambda a, b: a != b,
            "An OFS-only issue requires unchanged shares.",
        )
        test(
            ["Fresh issue amount"],
            lambda a: a != 0,
            "Fresh proceeds contradict the OFS-only filing.",
        )
        test(
            ["Total anchor shares", "OFS shares"],
            lambda a, b: a > b,
            "Anchor shares exceed the entire offer.",
        )
        test(
            ["Employee reserved shares", "OFS shares"],
            lambda a, b: a > b,
            "Employee reservation exceeds the offer.",
        )
        test(
            ["Total anchor shares", "Post-anchor offer shares", "OFS shares"],
            lambda a, b, c: a + b != c,
            "Anchor plus post-anchor shares do not match the offer.",
        )
    test(
        categories + ["Post-anchor offer shares"],
        lambda *a: sum(a[:4]) != a[4],
        "Post-anchor category totals do not reconcile.",
    )
    if (
        "Open date" in f
        and "Close date" in f
        and f["Open date"]["value"] > f["Close date"]["value"]
    ):
        errors.append(
            (["Open date", "Close date"], "Opening date follows closing date.")
        )
    for k in f:
        if k.startswith("Current borrowings FY"):
            year = k[-4:]
            test(
                ["Borrowings FY" + year, k, "Non-current borrowings FY" + year],
                lambda a, b, c: abs(a - b - c) > D(".01"),
                "Reported total differs from the current and non-current components. Check scope before using debt.",
            )
    for doc in s["docs"]:
        baseline = doc.get("anchor_validation")
        if baseline and any(
            k not in f or D(f[k]["value"]) != D(v) for k, v in baseline.items()
        ):
            errors.append(
                (
                    list(baseline) + ["Anchor assessment"],
                    "The selected anchor inputs differ from the reconciled allocation table. Recheck the original rows.",
                )
            )
    return errors


def severity(status):
    if status in (
        "Mismatch",
        "Source conflict",
        "Fail",
        "Conditional fail",
        "Inconsistent inputs",
        "Policy conflict",
        "Debt basis review",
        "Identity mismatch",
    ):
        return "High"
    return "Advisory" if status in ("Conditional pass", "Not meaningful") else "Review"
