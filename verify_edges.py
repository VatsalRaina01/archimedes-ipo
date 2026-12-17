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


def metrics(s):
    return {m["key"]: m["value"] for m in a.analyse(s)[0]}


def checks(s):
    return {c["name"]: c["status"] for c in a.analyse(s)[1]}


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
            json.dumps(dict(version="Custom", rules=rules)).encode(), "custom.json"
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
        self.action("approve")
        self.assertTrue(self.state()["approved"])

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
