"""Isolated review-control and financial regression tests. Run python verify_edges.py."""

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from io import BytesIO

from docx import Document
from openpyxl import load_workbook

sandbox = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["ARCHIMEDES_DATA"] = sandbox.name
for key in (
    "ARCHIMEDES_OLLAMA_MODEL",
    "CASE_BUCKET",
    "REVIEW_PASSWORD",
    "ENABLE_TEXTRACT",
    "BEDROCK_MODEL_ID",
):
    os.environ.pop(key, None)
import app as a
import table_reader as tr


def metrics(s):
    return {m["key"]: m["value"] for m in a.analyse(s)[0]}


def checks(s):
    return {c["name"]: c["status"] for c in a.analyse(s)[1]}


class TableSafety(unittest.TestCase):
    """Artificial layout, independent of the names and values in real PDFs."""

    @staticmethod
    def row(name, *values):
        return [tr.Word(name, 10, 10, 112, 20)] + [
            tr.Word(v, x - 24, 10, x, 20) for v, x in zip(values, (210, 290, 370))
        ]

    def setUp(self):
        self.rows = [
            self.row("Particulars March", "2025", "2024", "2023"),
            self.row("Net worth", "10", "9", "8"),
            self.row("Total income", "6", "5", "4"),
        ]
        self.meta = tr.locate(self.rows, "crore", 11, 600)

    def facts(self, *extra):
        return {f["key"]: f for f in tr.read_rows(self.rows + list(extra), self.meta)}

    def test_previous_unit_page(self):
        self.assertEqual(tr.locate(self.rows, None, 12, 600, self.meta).unit_page, 11)
        self.assertIsNone(tr.locate(self.rows, None, 13, 600, self.meta))
        self.assertIsNone(tr.locate(self.rows, "lakh", 12, 600, self.meta))
        self.assertIsNone(tr.locate(self.rows, None, 12, 610, self.meta))

    def test_wrong_year_set(self):
        changed = [self.row("Particulars March", "2024", "2023", "2022")] + self.rows[
            1:
        ]
        self.assertIsNone(tr.locate(changed, None, 12, 600, self.meta))
        changed[0] = self.row("Particulars March", "2024", "2024", "2022")
        self.assertIsNone(tr.locate(changed, "million", 12, 600))

    def test_stub_dates(self):
        stub = [
            self.row("Particulars nine months ended March", "2025", "2024", "2023")
        ] + self.rows[1:]
        self.assertIsNone(tr.locate(stub, "million", 12, 600))

    def test_cell_and_year_boxes(self):
        f = self.facts()["Income FY2024"]
        self.assertEqual(f["value"], "50")
        self.assertEqual(f["header_box"], self.rows[0][2].box)
        self.assertEqual(f["cell_box"], self.rows[2][2].box)

    def test_losses_and_missing_amount(self):
        facts = self.facts(self.row("Profit after tax", "(1,234.50)", "-", "Nil"))
        self.assertEqual(facts["PAT FY2025"]["value"], "-12345.00")
        self.assertNotIn("PAT FY2024", facts)
        self.assertEqual(facts["PAT FY2023"]["value"], "0")

    def test_no_column_shift(self):
        for amounts in (("20", "30"), ("20", "1,2", "30"), ("20", "USD", "30")):
            facts = self.facts(self.row("Profit after tax", *amounts))
            self.assertFalse(any(k.startswith("PAT") for k in facts))

    def test_nav_dilution_is_not_eps(self):
        facts = self.facts(
            self.row("Earnings per share"),
            self.row("Basic", "2", "3", "4"),
            self.row("Net asset value per share (Basic)", "10", "20", "30"),
            self.row("Net asset value per share (Diluted)", "9", "19", "29"),
        )
        self.assertEqual(facts["EPS FY2025"]["value"], "2")
        self.assertEqual(facts["NAV per share FY2025"]["value"], "10")
        self.assertNotIn("Diluted EPS FY2025", facts)

    def test_block_wrong_basis(self):
        for label in (
            "Profit before tax",
            "Adjusted PAT",
            "PAT margin (%)",
            "Net worth excluding reserves",
            "Other income",
        ):
            self.assertIsNone(tr.label(label, False))
        self.assertNotIn(
            "Revenue FY2025",
            self.facts(self.row("Revenue from operations (INR lakh)", "1", "2", "3")),
        )

    def test_subsidiary_summary(self):
        heading = "Summary of selected financial information (INR million) Particulars"
        for page, flat in ((15, "OUR SUBSIDIARY " + heading), (125, heading)):
            self.assertEqual(tr.recover(None, flat, page, 600), ([], None))

    def test_owner_profit_is_separate(self):
        facts = self.facts(
            self.row(
                "Profit after tax attributable to equity shareholders", "12", "11", "10"
            )
        )
        self.assertIn("PAT attributable to equity shareholders FY2025", facts)
        self.assertNotIn("PAT FY2025", facts)

    def test_old_delisting_price(self):
        from controls import extract_more

        text = "RED HERRING PROSPECTUS\nEXAMPLE\u2019S LIMITED\nCORPORATE IDENTITY NUMBER: U12345DL2019PLC123456\nEquity shares of face value of \u20b91 aggregating to the offer. Voluntary delisting of the equity shares of face value of \u20b92 each."
        results = []
        extract_more(text, " ".join(text.split()), 0, lambda *x: results.append(x))
        self.assertEqual([r[1] for r in results if r[0] == "Face value"], ["1"])

    def test_trailing_interim_columns(self):
        def line(name, values):
            return [tr.Word(name, 10, 10, 110, 20)] + [
                tr.Word(s, x - 26, 10, x, 20)
                for x, s in zip(range(210, 611, 100), values, strict=True)
            ]

        rows = [
            line("Particulars", ["March"] * 3 + ["December"] * 2),
            line("Year", ["2021", "2022", "2023", "2022", "2023"]),
            line("Total income", ["10", "11", "12", "7", "9"]),
            line("Net worth", ["8", "9", "10", "5", "7"]),
        ]
        table = tr.locate(rows, "million", 12, 640)
        facts = {f["key"]: f["value"] for f in tr.read_rows(rows, table)}
        self.assertEqual(facts["Income FY2023"], "12")
        self.assertEqual(facts["Net worth FY2022"], "9")
        self.assertEqual(len(facts), 6)

    def test_stop_at_notes(self):
        self.assertNotIn(
            "PAT FY2025", self.facts(self.row("Notes:"), self.row("PAT", "1", "2", "3"))
        )


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a.seed()
        with closing(sqlite3.connect(a.DB)) as db:
            cls.original = a.load(
                db.execute("select id from revisions limit 1").fetchone()[0]
            )

    def setUp(self):
        self.client = a.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as se:
            self.token = se["token"]
        self.s = deepcopy(self.original)
        self.open("Mainboard")

    def open(self, kind):
        r = self.client.post(
            "/new", data=dict(token=self.token, name="Synthetic issuer", kind=kind)
        )
        self.assertEqual(r.status_code, 302)
        self.url = r.location
        self.id = self.url.split("/")[-1]

    def action(self, op, expected=302, **kwargs):
        data = {"token": self.token, "version": a.load(self.id)["version"], **kwargs}
        r = self.client.post(self.url + "/" + op, data=data)
        self.assertEqual(r.status_code, expected, (op, r.status_code, r.data[:420]))

    def file(self, body, name="data.csv", expected=302, **kwargs):
        self.action("upload", expected, file=(BytesIO(body), name), **kwargs)

    def csv(self, rows, expected=302, **meta):
        self.file(("field,value,evidence\n" + rows).encode(), expected=expected, **meta)

    def state(self):
        return a.load(self.id)

    def sample(self, name, expected=302):
        self.file((a.ROOT / "samples" / name).read_bytes(), name, expected)

    def test_interim_dates_and_cash_scope(self):
        from exports import period
        from filing import interim_columns

        def parse(t):
            found = []
            interim_columns(t, lambda k, v, *_: found.append((k, v)))
            return found

        heading = "(₹ in millions except otherwise stated) Particulars As at June 30, 2025 As at June 30, 2024 As at March 31, 2025 As at March 31, 2024 As at March 31, 2023 "
        cash = "Cash and cash equivalents 10 20 30 40 50 Bank balances other than cash and cash equivalents 1 2 3 4 5"
        self.assertEqual(len(parse(heading + cash)), 5)
        self.assertIn(("Cash and equivalents 3M Jun 2024", "20"), parse(heading + cash))
        self.assertEqual(
            period("Cash and equivalents 3M Jun 2024", {}, {}), "3M Jun 2024"
        )
        self.assertFalse(
            parse(heading.replace("June 30, 2024", "June 30, 2025") + cash)
        )
        self.assertFalse(parse(heading.replace("millions", "crore") + cash))
        self.assertFalse(parse(heading + "Revenue from operations 1 2 3 4"))
        self.assertFalse(parse(heading + "Total assets 1 2 3 4 5 6"))
        self.assertFalse(parse(heading + "Total borrowings Nil Net worth 10"))
        self.assertFalse(
            parse(
                heading.replace("As at June", "For the three months period ended June")
                + cash
            )
        )

    def test_gross_gain_without_funding(self):
        self.csv(
            "Upper band,100,test\nProposed application,10,test\nSubscription multiple,5,test\nMarket lot,100,test\nScenario premium per share,-10,test"
        )
        vals = metrics(self.state())
        self.assertEqual(vals["Scenario gross gain"], "-0.2000")
        self.assertIsNone(vals["Scenario net gain"])
        self.assertIsNone(vals["Scenario annualised return on application"])

    def test_no_duplicate_passages(self):
        self.csv(
            "Risks,Illustrative risk,review\nStrengths,Illustrative strength,review"
        )
        rows = [k for k, v, _ in a.analyse(self.state())[2] if v == "Check passage"]
        self.assertEqual(sorted(rows), ["Risks", "Strengths"])

    def test_policy_source_links(self):
        self.csv("Group allotment,48,test")
        self.rules("v1", "2025-01-01", 44)
        s = self.state()
        wb = load_workbook(BytesIO(a.export(s, "working")[0]))
        self.assertEqual(wb["Inputs"]["K2"].hyperlink.location, "'Sources'!A2")
        rules = {r[0]: r for r in wb["Policy"].values}
        self.assertEqual(rules["Group concentration"][4], "Configured")
        self.assertIn("Rule D2", rules["Group concentration"][5])
        self.assertIn("Group allotment → D1 · 2", rules["Group concentration"][5])
        self.assertIn("Missing", rules["Market cap"][5])
        self.assertEqual(wb["Sources"]["H3"].value, "D2")

    def test_paired_trials(self):
        from study import HEADER, compare

        def row(k, t, accepted="yes"):
            return dict(
                zip(
                    HEADER,
                    [k, "A", "B", "Task", "100", t, accepted, "yes"],
                    strict=True,
                )
            )

        self.assertEqual(compare([row("one", "40"), row("two", "1", "no")]), (2, 1, 60))
        with self.assertRaises(ValueError):
            compare([row("one", "nan")])
        with self.assertRaises(ValueError):
            compare([dict(row("one", "4"), reviewer="a")])
        with self.assertRaises(ValueError):
            compare([row("one", "5"), row("ONE", "10")])

    def test_issuer_scope_and_compact_years(self):
        from filing import interim_columns

        def parse(t):
            found = {}
            interim_columns(t, lambda k, v, *_: found.setdefault(k, v))
            return found

        dates = "As at and for the three months ended June 30, 2025 As at and for the three months ended June 30, 2024 "
        annual = " ".join(
            f"As at and for the year ended March 31, {i}" for i in (2025, 2024, 2023)
        )
        row = " Revenue from operations 2 4 50 40 30"
        t = "(in ₹ million) Particulars " + dates + annual + row
        self.assertFalse(parse("Profits or losses of a subsidiary. " + t))
        self.assertEqual(
            parse(
                "Shareholding pattern. Summary of selected financial information " + t
            )["Revenue FY2023"],
            "30",
        )
        compact = (
            "Summary of selected financial information. Restated Consolidated Financial Information (₹ in million, unless otherwise stated) Particulars "
            + dates
            + "As at and for the financial year ended March 31, 2025 2024 2023"
        )
        self.assertEqual(parse(compact + row)["Revenue FY2025"], "50")
        self.assertFalse(parse(compact.replace("2024 2023", "2024 2022") + row))
        values = parse(
            compact
            + " Net Worth (D) 50 51 (12) (13) (14) Adjusted Net Worth (E) 10 12 42 43 44"
        )
        self.assertEqual(values["Net worth FY2025"], "-12")
        self.assertFalse(parse(compact + " Adjusted Net Worth (E) 10 12 42 43 44"))

    def test_cover_and_comparative_units(self):
        from controls import extract_more
        from filing import interim_columns

        t = "RED HERRING PROSPECTUS\nEXAMPLE LIMITED\n(Formerly known as Old Example Limited)\nCORPORATE IDENTITY NUMBER: U12345XX2000PLC123456\nEquity Shares bearing face value of ₹2 each"
        out = {}

        def add(k, v, *args):
            out[k] = v

        extract_more(t, " ".join(t.split()), 0, add)
        self.assertEqual(out["Face value"], "2")
        self.assertEqual(out["Issuer name"], "EXAMPLE LIMITED")
        out.clear()
        extract_more(t, " ".join(t.split()), 1, add)
        self.assertNotIn("Face value", out)
        header = (
            "Particulars Units As at, or for the three months period ended June 30, 2025 "
            + " ".join(
                f"As at, or for the Financial Year ended March 31, {i}"
                for i in (2025, 2024, 2023)
            )
        )
        interim_columns(
            header
            + " Total Income (in ₹ million) 4 15 14 13 Net worth (in ₹ crore) 10 50 40 30",
            add,
        )
        self.assertEqual(out["Income FY2025"], "15")
        self.assertNotIn("Net worth FY2025", out)

    def test_reference_fields(self):
        self.assertFalse(self.s["conflicts"])
        for k, v in {
            "Revenue FY2026": "6000.00",
            "PAT FY2026": "750.00",
            "Revenue FY2024": "4500.00",
            "Income FY2025": "5100.00",
            "Operating cash flow FY2026": "640.00",
            "Diluted EPS FY2026": "7.20",
            "Open date": "2026-05-04",
            "Close date": "2026-05-06",
            "Maximum QIB bid shares": "4300000",
            "Mutual fund schemes": "6",
            "Total anchor shares": "3000000",
            "Domestic mutual fund shares": "1380000",
        }.items():
            self.assertEqual(self.s["facts"][k]["value"], v, k)
        self.assertTrue(self.s["facts"]["PAT FY2026"]["matches"])
        self.assertEqual(len(self.s["facts"]["Anchor assessment"]["allocations"]), 12)

    def test_reference_calculations(self):
        results = metrics(self.s)
        for k, val in {
            "Offer at upper band after full employee discount": "287.8800",
            "OFS value at upper band": "288.0000",
            "Employee discount at full reservation": "0.1200",
            "Upper band P/E (diluted EPS)": "33.3333",
            "Upper band P/E": "32.0000",
            "Top 5 anchor lines concentration": "63.0000",
            "Top 10 anchor lines concentration": "97.0000",
            "Domestic mutual fund share of anchor book": "46.0000",
            "PAT margin FY2026": "12.5000",
            "PAT / total income FY2026": "12.0000",
            "Revenue growth FY2026": "20.0000",
            "Maximum QIB application at upper band": "103.2000",
            "Balance sheet difference FY2026": "0.0000",
        }.items():
            self.assertEqual(results[k], val, k)
        # Isolate the midpoint from the synthetic offer and anchor pricing.
        values = {"Post issue shares": "57282100", "Lower band": "665"}
        self.s["facts"] = {
            k: dict(self.s["facts"][k], value=v) for k, v in values.items()
        }
        self.assertEqual(metrics(self.s)["Market cap at lower band"], "3809.2597")

    def test_anchor_edit(self):
        self.s["facts"]["Total anchor shares"]["value"] = "200000"
        results = metrics(self.s)
        for k in [
            "Largest anchor allocation",
            "Top 5 anchor lines concentration",
            "Anchor book value",
        ]:
            self.assertIsNone(results.get(k))
        self.assertTrue(
            any(t == "Inconsistent inputs" for _, t, _ in a.analyse(self.s)[2])
        )

    def test_bad_amounts(self):
        for value in [
            "-1",
            "0",
            "NaN",
            "1e15",
            "Infinity",
            "1_000",
            "0e-9999999",
            "1e-999",
            "2.15.2",
            "0.00000000001",
        ]:
            self.csv("Upper band," + value + ",test", 400)
        for row in [
            "Post issue shares,2.5,a",
            "Bank holding,101,b",
            "Unknown,2,c",
            "EPS FY2026,2, ",
            "Upper band,,bad",
            "Upper band,2,xyz,abc",
            "Upper band,20",
            "PAT FY2026,2,\x0b",
        ]:
            self.csv(row, 400)
        self.assertEqual(self.state()["version"], 1)

    def test_bad_documents(self):
        before = set(a.DATA.iterdir())
        for ext, b in [
            ("pdf", b"bad"),
            ("pptx", b"xxx"),
            ("csv", b"\xff"),
            ("csv", b"field,value,value,evidence\n"),
            ("json", b"[]"),
            ("json", b"{}"),
            ("zip", b"xyz"),
            ("csv", b""),
        ]:
            self.file(b, "bad." + ext, 400)
        self.assertEqual(set(a.DATA.iterdir()), before)

    def rules(self, version, day, amount):
        payload = {
            "version": version,
            "rules": {
                "Group concentration": {
                    "op": "<=",
                    "threshold": amount,
                    "clause": "Exercise A",
                }
            },
        }
        self.file(
            json.dumps(payload).encode(),
            version + ".json",
            owner="Test desk",
            classification="Synthetic",
            asof=day,
        )

    def test_older_policy_requires_choice(self):
        self.csv("Group allotment,48,test")
        self.rules("v2", "2025-03-01", 44)
        self.rules("v1", "2025-02-01", 55)
        self.assertEqual(checks(self.state())["Group concentration"], "Manual review")
        self.action("approve", 409)
        self.action("brief", 409)
        choices = self.state()["policy_choices"]
        self.action("select_policy", 400, source=choices[1]["source"], reason="Stale")
        self.action("select_policy", 400, source=choices[0]["source"], reason="")
        self.action(
            "select_policy", source=choices[0]["source"], reason="Latest dated rule"
        )
        self.assertEqual(checks(self.state())["Group concentration"], "Fail")
        self.assertEqual(self.state()["audit"][-1]["before"], "v2")

    def test_policy_newer_and_tied_dates(self):
        for effective in ("2025-02-01", "2025-01-01"):
            self.open("Mainboard")
            self.csv("Group allotment,48,test")
            self.rules("v1", "2025-01-01", 44)
            self.rules("v2", effective, 55)
            choice = self.state()["policy_choices"][-1]
            self.action(
                "select_policy",
                source=choice["source"],
                reason="Verified latest clause",
            )
            self.assertEqual(checks(self.state())["Group concentration"], "Pass")

    def test_source_precedence(self):
        for order in [(0, 1), (1, 0)]:
            self.open("Mainboard")
            for i in order:
                kind = ["Market snapshot", "RHP"][i]
                self.csv("Upper band,240," + kind, source_type=kind)
            s = self.state()
            f = s["facts"]["Upper band"]
            self.assertEqual(
                f["source"],
                next(
                    d["hash"]
                    for d in s["docs"]
                    if d["metadata"]["source_type"] == "RHP"
                ),
            )
            self.assertEqual(len(f["matches"]), 1)
            self.csv("Upper band,245,Amended", source_type="Official filing")
            self.assertIn("Upper band", self.state()["conflicts"])

    def test_mapping_not_evidence(self):
        from openpyxl import Workbook

        wb = Workbook()
        wb.active.append(["Upper band", 11111, "=#REF!"])
        wb.active.append(["Issuer name", "Private example"])
        raw = BytesIO()
        wb.save(raw)
        self.file(raw.getvalue(), "reference.xlsx", source_type="Template only")
        doc = Document()
        doc.add_paragraph("Executive Summary")
        doc.add_paragraph("Data that should not transfer")
        doc.add_paragraph("Risks")
        raw = BytesIO()
        doc.save(raw)
        self.file(raw.getvalue(), "reference.docx")
        s = self.state()
        self.assertEqual(s["facts"], {})
        self.assertEqual(s["layouts"]["working"]["broken"], 1)
        self.csv("Upper band,80,test")
        s = self.state()
        out = load_workbook(BytesIO(a.export(s, "working")[0]))
        self.assertEqual(out["Mapped working"]["B2"].value, "80 INR")
        note = Document(BytesIO(a.export(s, "note")[0]))
        self.assertTrue(any("Mapped review fields" in p.text for p in note.paragraphs))
        self.assertFalse(any("should not transfer" in p.text for p in note.paragraphs))
        self.action(
            "add",
            400,
            key="Issuer name",
            value="test",
            source=s["docs"][0]["hash"],
            page=1,
            excerpt="test",
            reason="test",
        )

    def test_missing_policy_metadata(self):
        self.file(
            json.dumps(
                {
                    "version": "draft",
                    "rules": {
                        "Bank holding": {"op": "<", "threshold": 2, "clause": "test"}
                    },
                }
            ).encode(),
            "rules.json",
            400,
        )

    def test_debt_bridge_and_nav(self):
        from filing import financials

        result = {}

        def record(k, v, *rest):
            result[k] = str(v)

        sample = "Reconciliation for Total Borrowings to Net Debt ₹ million Fiscal 2025 2025 2024 2023 Non-current borrowings (I) - - 4.00 - Current borrowings (II) 11.00 10.00 8.00 3.00 Cash and cash equivalents (III) 1.00 2.00 3.00 3.00 Bank Balances (IV) 0.00 2.00 1.00 4.00 Net Debt (V = (I + II) – (III + IV)) 10.00 6.00 8.00 (4.00) EBITDA (VI)"
        financials(sample, record)
        self.assertEqual(result["Borrowings FY2025"], "10.00")
        self.assertEqual(result["Borrowings FY2024"], "12.00")
        result.clear()
        financials(sample.replace("6.00", "5.00"), record)
        self.assertNotIn("Borrowings FY2025", result)
        financials(
            "Net Asset Value per Equity Share Amount (₹) As on June 30, 2025 20.00 As on March 31, 2025 15.20 ",
            record,
        )
        self.assertEqual(result["NAV per share FY2025"], "15.20")

    def test_economics_and_losses(self):
        self.csv(
            "Upper band,100,test\nAnnual funding rate,3.65,test\nFunding days,10,test\nProposed application,10,test\nSubscription multiple,5,test\nMarket lot,100,test\nScenario premium per share,-10,test"
        )
        values = metrics(self.state())
        self.assertEqual(values["Scenario listing price"], "90.0000")
        self.assertEqual(values["Scenario net gain"], "-0.2100")
        self.assertEqual(
            values["Scenario annualised return on application"], "-76.6500"
        )

    def test_invalid_policy(self):
        for rules in [
            {},
            [],
            {"Free float": {}},
            {"Free float": {"clause": "x", "threshold": 120, "op": ">="}},
            {"Bank holding": {"clause": "x", "threshold": 1, "op": ">"}},
        ]:
            self.file(
                json.dumps({"version": "new", "rules": rules}).encode(),
                "rules.json",
                400,
            )

    def test_wrong_segment(self):
        self.open("SME")
        self.sample("Synthetic_rules.json", 400)
        self.csv("Verified free float,18,sample")
        self.assertEqual(checks(self.state())["Free float"], "Conditional fail")
        self.assertNotIn("Market cap", checks(self.state()))

    def test_synthetic_limits(self):
        for name in [
            "Synthetic_policy.csv",
            "Synthetic_rules.json",
            "Synthetic_application.csv",
        ]:
            self.sample(name)
        res = checks(self.state())
        self.assertEqual(res["Group concentration"], "Fail")
        self.assertEqual(res["Bank holding"], "Pass")
        self.assertEqual(res["Stop loss"], "Manual review")
        self.assertEqual(
            metrics(self.state())["Annual remaining after application"], "143.0000"
        )
        self.assertEqual(
            metrics(self.state())["Portfolio balance after subscription"], "148.0000"
        )
        self.assertEqual(
            metrics(self.state())["Expected allotment (scenario)"], "0.3000"
        )

    def test_version_conflict(self):
        self.sample("Synthetic_rules.json")
        self.csv("Policy version,Other policy,evidence\nBank holding,0.25,evidence")
        self.assertNotEqual(checks(self.state())["Bank holding"], "Pass")
        self.action("approve", 409)

    def test_precision(self):
        self.csv("Issuer limit,100,evidence\nIssuer utilisation,100.000001,evidence")
        self.assertEqual(checks(self.state())["Issuer headroom"], "Conditional fail")

    def test_out_of_order(self):
        self.csv(
            "Upper band,54,source\nLower band,87,source\nPost issue shares,200,source"
        )
        self.assertIsNone(metrics(self.state())["Market cap at upper band"])
        self.action("approve", 409)

    def test_invalid_dates(self):
        self.csv("Close date,2026-02-31,source", 400)
        self.csv("Open date,2026-01-03,source\nClose date,2026-01-01,source")
        self.action("approve", 409)

    def test_non_comparable(self):
        self.csv(
            "PAT FY2026,6,e\nPAT FY2024,5,e\nPAT FY2023,3,e\nRevenue FY2026,5,e\nRevenue FY2025,0,e"
        )
        self.assertEqual(checks(self.state())["Profitability"], "Manual review")
        self.assertIsNone(metrics(self.state())["Revenue growth FY2026"])

    def test_loss(self):
        self.csv(
            "Upper band,7,e\nDiluted EPS FY2026,-3,e\nPAT FY2026,-1,e\nEPS FY2026,0,e"
        )
        self.assertTrue(
            all(v is None for k, v in metrics(self.state()).items() if "P/E" in k)
        )

    def test_market_timestamp(self):
        self.csv(
            "Upper band,50,e",
            asof="2020-01-01T10:00",
            owner="Test",
            source_type="Market snapshot",
        )
        self.assertIn("Timestamp review", {i[1] for i in a.analyse(self.state())[2]})

    def test_empty_review(self):
        self.action("approve", 409)
        self.action("brief", 400)
        self.csv("Issuer name,Example,test")
        self.action("approve", 409)

    def test_history_and_duplicate(self):
        self.csv("Upper band,80,test")
        self.action("approve")
        previous = self.state()
        self.csv("Upper band,80,test")
        self.assertEqual(previous, self.state())
        self.action("comment", reason="Check the evidence", key="Price")
        self.assertFalse(self.state()["approved"])
        self.assertTrue(a.load(self.id, 3)["approved"])
        self.action("comment", 409, reason="Old form", version=2)
        self.action("comment", 403, reason="Wrong token", token="bad")
        for v in ["0", "-1", "bad", "999999999999999999999999999"]:
            self.assertEqual(self.client.get(self.url + "?v=" + v).status_code, 404)

    def test_conflict_resolution(self):
        self.csv("Upper band,80,test\nUpper band,81,other")
        self.assertNotIn("Upper band", self.state()["facts"])
        self.action("approve", 409)
        for choice in [-1, 2, "bad"]:
            self.action("resolve", 400, key="Upper band", choice=choice, reason="Test")
        self.action("resolve", key="Upper band", choice="1", reason="Updated filing")
        self.assertEqual(self.state()["facts"]["Upper band"]["value"], "81")
        self.assertIn("data.csv", self.state()["audit"][-1]["reference"])

    def test_cite_and_export(self):
        self.csv("\nUpper band,80,test")
        s = self.state()
        f = s["facts"]["Upper band"]
        self.assertEqual(f["page"], 3)
        args = dict(
            source=f["source"],
            key="Upper band",
            excerpt="test",
            value="81",
            reason="Correction",
        )
        for page in [0, 1, 2, 4]:
            self.action("correct", 400, page=page, **args)
        self.action("correct", page=3, **args)
        self.action(
            "add",
            key="Issuer profile",
            source=f["source"],
            value="=example",
            page=3,
            excerpt="test",
            reason="Cited evidence",
        )
        self.action("comment", reason="=example")
        s = self.state()
        book = load_workbook(BytesIO(a.export(s, "working")[0]))
        self.assertNotEqual(book["Inputs"]["B3"].data_type, "f")
        self.assertIn("SYNTHETIC", a.export(s, "audit")[0].decode().upper())
        raw = a.export(s, "audit")[0].decode("utf-8-sig")
        self.assertIn("Original observation", raw)
        self.assertIn("Reviewer adjustment", raw)
        self.assertIn("'=example", raw)
        self.assertTrue(Document(BytesIO(a.export(s, "note")[0])).tables)

    def test_cloud_adapter_local(self):
        from cloud import handler

        response = handler(
            dict(
                rawPath="/",
                requestContext=dict(http=dict(method="GET"), domainName="localhost"),
            ),
            None,
        )
        self.assertEqual(response["statusCode"], 200)
        self.assertTrue(response["isBase64Encoded"])

    def test_configured_windows(self):
        self.csv(
            "PAT FY2026,1,e\nPAT FY2025,2,e\nAcquisition price,200,e\nCredit rating,BB,e\nRating outlook,Stable,e"
        )
        rules = {
            "Profitability": dict(years=2, tech_years=2, clause="Test 1"),
            "Rating": dict(minimum="BBB+", outlook="Stable", clause="Test 2"),
            "Stop loss": dict(percent=7, clause="Test 3"),
        }
        self.file(
            json.dumps(dict(version="Custom", rules=rules)).encode(),
            "custom.json",
            owner="Test desk",
            asof="2025-04-01",
        )
        self.assertEqual(checks(self.state())["Rating"], "Fail")
        self.assertEqual(checks(self.state())["Profitability"], "Pass")
        self.assertEqual(metrics(self.state())["Acquisition stop loss"], "186.0000")

    def test_synthetic_training_path(self):
        res = self.client.post(
            "/reference", data=dict(token=self.token, exercise="training")
        )
        self.assertEqual(res.status_code, 302)
        self.url = res.location.partition("?")[0]
        self.id = self.url.rsplit("/", 1)[1]
        self.assertEqual(self.state()["version"], 5)
        self.assertIn("Upper band", self.state()["conflicts"])
        self.action(
            "resolve", key="Upper band", choice="0", reason="Check the synthetic offer"
        )
        self.assertEqual(checks(self.state())["Group concentration"], "Fail")
        self.assertEqual(
            metrics(self.state())["Expected allotment (scenario)"], "0.3000"
        )
        self.assertEqual(metrics(self.state())["Acquisition stop loss"], "220.8000")
        self.assertNotIn("policy", a.load(self.id, 1))
        self.action("brief")
        self.action("approve")
        self.assertTrue(self.state()["approved"])
        note = Document(BytesIO(a.export(self.state(), "note")[0]))
        self.assertTrue(any("Group concentration" in p.text for p in note.paragraphs))

    def test_identity_review(self):
        self.csv("Issuer name,Other Limited,cover\nUpper band,200,filing")
        self.action("approve", 409)
        self.action("brief", 409)
        self.action("align", 400, reason=" ")
        self.action("align", reason="Corrected the case label after checking the cover")
        self.assertEqual(self.state()["name"], "Other Limited")
        self.assertEqual(a.load(self.id, 2)["name"], "Synthetic issuer")
        self.action("approve")

    def test_missing_source_restore(self):
        data = b"field,value,evidence\nUpper band,50,source test"
        self.file(data)
        key = self.state()["docs"][0]["hash"]
        path = a.DATA / key
        path.write_bytes(b"changed")
        self.assertEqual(self.client.get(self.url + "/doc/" + key).status_code, 409)
        self.action("approve", 409)
        self.file(data)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(len(self.state()["docs"]), 1)
        self.assertEqual(self.state()["audit"][-1]["action"], "Source restored")
        self.action("approve")

    def test_missing_readout(self):
        self.assertTrue(
            all(
                x["observed"] == ""
                for x in a.analyse(self.state())[1]
                if not x["actual"]
            )
        )

    def test_partial_band(self):
        self.csv(
            "Upper band,100,filing\nAnchor allocation price,115,filing\nTotal anchor shares,100,filing"
        )
        self.assertIsNone(metrics(self.state())["Anchor book value"])
        self.action("approve", 409)

    def test_tiny_negative(self):
        self.csv("Issuer limit,20,e\nIssuer utilisation,20.000001,e")
        self.assertEqual(metrics(self.state())["Issuer headroom"], "-0.000001")

    def test_conflict_impact(self):
        self.csv("Post issue shares,1000000,e\nUpper band,50,e")
        self.csv("Upper band,51,changed")
        self.assertIn(
            b"Impact of this revision", self.client.get(self.url + "?tab=Outputs").data
        )
        self.action("resolve", choice="1", key="Upper band", reason="Corrected")
        self.assertEqual(metrics(self.state())["Market cap at upper band"], "5.1000")
        self.assertEqual(len(self.state()["audit"][-1]["source"]), 64)

    def test_sme_thresholds(self):
        self.open("SME")
        self.csv(
            "PAT FY2025,1,e\nPAT FY2026,2,e\nVerified free float,22,e\nBank holding,4,e"
        )
        values = checks(self.state())
        self.assertEqual(values["Bank holding"], "Conditional fail")
        self.assertEqual(values["Free float"], "Conditional pass")
        self.assertEqual(values["Profitability"], "Conditional pass")


if __name__ == "__main__":
    unittest.main(verbosity=2)
