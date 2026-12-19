"""Offline, deterministic checks independent of issuer names."""

import hashlib
import os
import random
import tempfile
import unittest
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from unittest.mock import patch

sandbox = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["ARCHIMEDES_DATA"] = sandbox.name
for key in ("CASE_BUCKET", "REVIEW_PASSWORD", "REVIEWER_CODES"):
    os.environ.pop(key, None)
import app
import cloud
import filing
import study


class General(unittest.TestCase):
    def test_random_annual_and_offer_values(self):
        rng = random.Random(20261219)
        for i in range(250):
            year = rng.randint(2001, 2026)
            price = D(rng.randint(1, 500000)) / 100
            shares = rng.randint(1, 10**10)
            revenue = rng.randint(0, 10**7) if i else 0
            profit = rng.randint(-100000, 100000)
            case = app.new("Issuer " + str(i), rng.choice(["SME", "Mainboard"]))
            body = (
                "Metric,Amount,Fiscal Year,Units,Source\n"
                f"Revenue,{revenue},{year},INR Cr,report\n"
                f"PAT,{profit},{year},INR lakh,report\n"
                f"Post issue shares,{shares},,shares,filing\n"
                f"Upper band,{price},,INR,filing\n"
            )
            with app.app.test_request_context():
                app.ingest(case, "export.csv", body.encode())
            values = {m["key"]: m["value"] for m in app.analyse(case)[0]}

            def check(key, value, values=values):
                if value is None:
                    self.assertIsNone(values[key])
                else:
                    self.assertEqual(
                        D(values[key]),
                        value
                        if abs(value) < D(".00005")
                        else value.quantize(D(".0001"), rounding=ROUND_HALF_UP),
                    )

            check("Market cap at upper band", shares * price / 10**7)
            check("PAT margin FY" + str(year), D(profit) / revenue if revenue else None)

    def test_bad_imports_atomic(self):
        with app.app.test_request_context():
            for raw in [
                "1e300",
                "NaN",
                "(1.2",
                "1,234,56,789",
                "1234567890123456",
                "-55",
                "0",
            ]:
                case = app.new("Q", "Mainboard")
                with self.assertRaises(ValueError):
                    app.ingest(
                        case,
                        "x.csv",
                        (
                            'field,value,evidence\nUpper band,50,test\nPost issue shares,"'
                            + raw
                            + '",test'
                        ).encode(),
                    )
                self.assertFalse(case["facts"] or case["docs"])
            for prefix in (
                "field,value,evidence,issuer",
                "field,amount,value,evidence",
            ):
                with self.assertRaises(ValueError):
                    app.ingest(
                        case,
                        "x.csv",
                        (prefix + "\nUpper band,50,source,other").encode(),
                    )

    def test_grouping_sign_and_basis(self):
        for raw in ("(1,23,456.78)", "(123,456.78)", "−123456.78"):
            key, v, unit, src = app.csv_input(
                dict(
                    field="PAT",
                    fy="FY2025",
                    value=raw,
                    unit="INR Cr",
                    evidence="report",
                )
            )
            self.assertEqual((key, v, unit), ("PAT FY2025", D("-1234567.8"), "INR Mn"))
            self.assertIn(raw, src)

    def test_coverage_and_conflict(self):
        s = app.new("Q", "SME")
        with app.app.test_request_context():
            app.ingest(
                s,
                "x.csv",
                b"field,value,evidence\nLower band,12,q\nUpper band,11,r\nEPS FY2022,3,s\nNAV per share FY2023,4,t",
            )
        offer, annual, note = list(app.draft_coverage(s))
        self.assertEqual(offer[1], 0)
        self.assertEqual(len(offer[-1]), 2)
        self.assertIn("EPS FY2023", annual[3])
        self.assertEqual(note[1], 0)

    def test_no_fabricated_end(self):
        self.assertFalse(
            filing.passage("Risks", "The issuer depends on a major supplier " * 60)
        )
        self.assertFalse(
            filing.passage(
                "Objects of issue", "Net proceeds towards the objects below: S. No."
            )
        )
        hits = {}
        text = "See Our Strengths - competitive advantage on page 20."
        filing.excerpt_candidates(text, "", lambda k, v, *x: hits.update({k: v}), text)
        self.assertNotIn("Strengths", hits)

    def test_reviewer_partition(self):
        code = os.urandom(20).hex()
        with (
            patch.object(app, "BUCKET", "sandbox"),
            patch.dict(
                os.environ,
                REVIEW_PASSWORD="test-owner",
                REVIEWER_CODES="panel:" + hashlib.sha256(code.encode()).hexdigest(),
            ),
        ):
            c = app.app.test_client()
            c.get("/login")
            with c.session_transaction() as sess:
                t = sess["token"]
            self.assertEqual(
                c.post(
                    "/login", data=dict(username="owner", password=code, token=t)
                ).status_code,
                403,
            )
            self.assertEqual(
                c.post(
                    "/login", data=dict(username="panel", password=code, token=t)
                ).status_code,
                302,
            )
            with patch.object(app, "cloud_keys", return_value=[]) as keys:
                self.assertEqual(c.get("/").status_code, 200)
                keys.assert_called_once_with("reviewers/panel/cases/")
                self.assertEqual(c.get("/case/" + "a" * 32).status_code, 404)
                self.assertEqual(
                    keys.call_args.args[0], "reviewers/panel/cases/" + "a" * 32 + "/"
                )
                os.environ["REVIEWER_CODES"] = ""
                self.assertEqual(c.get("/").location, "/login")

    def test_hosted_revision_round_trip(self):
        import io

        with (
            patch.object(app, "BUCKET", "test"),
            patch.object(app, "storage") as storage,
            app.app.test_request_context(),
        ):
            app.session["actor"] = "panel"
            case = app.new("Issuer", "SME")
            app.save(case)
            written = storage.return_value.put_object.call_args.kwargs
            self.assertTrue(written["Key"].startswith("reviewers/panel/cases/"))
            storage.return_value.get_object.return_value = {
                "Body": io.BytesIO(written["Body"])
            }
            with patch.object(app, "cloud_keys", return_value=[written["Key"]]):
                self.assertEqual(app.load(case["id"], 1), case)

    def test_worker_identity(self):
        with (
            patch.object(cloud, "load", return_value=app.new("Q", "SME")),
            patch.object(cloud, "storage") as storage,
            patch.object(cloud, "save") as save,
        ):
            storage.return_value.get_object.return_value = {
                "Body": __import__("io").BytesIO(
                    b"field,value,evidence\nUpper band,15,p"
                )
            }
            cloud.run_job(
                dict(case="x", job="y", name="offer.csv", parts=1, actor="panel")
            )
            self.assertEqual(save.call_args.args[0]["audit"][-1]["reviewer"], "panel")
            self.assertEqual(
                storage.return_value.put_object.call_args.kwargs["Key"],
                "reviewers/panel/jobs/y",
            )

    def test_issuer_bound_batch(self):
        with app.app.test_request_context():
            for bad in ("B Limited", "", "AB Limited"):
                case = app.new("A & B Limited", "Mainboard")
                with self.assertRaisesRegex(ValueError, "row 3"):
                    app.ingest(
                        case,
                        "x.csv",
                        (
                            "field,value,evidence,issuer\nUpper band,240,p,A & B Ltd.\nLower band,235,p,"
                            + bad
                        ).encode(),
                    )
                self.assertFalse(case["docs"] or case["facts"])
            with self.assertRaisesRegex(ValueError, "separate case"):
                app.ingest(
                    case,
                    "x.csv",
                    b"field,value,evidence\nIssuer name,A Ltd,p\nIssuer name,B Ltd,q",
                )
            app.ingest(
                case,
                "x.csv",
                b"field,value,evidence,issuer,status\nUpper band,240,p,A & B Ltd,Confirmed",
            )
            self.assertEqual(case["facts"]["Upper band"]["value"], "240")

    def test_unconfirmed_status(self):
        with app.app.test_request_context():
            case = app.new("Q", "SME")
            for status in ("Rejected", "pending", "Missing", "Disputed", "N/A"):
                with self.assertRaisesRegex(ValueError, "row 2"):
                    app.ingest(
                        case,
                        "x.csv",
                        (
                            "field,value,evidence,status\nUpper band,240,p," + status
                        ).encode(),
                    )
                self.assertFalse(case["docs"] or case["facts"])
            app.ingest(
                case,
                "x.csv",
                b"field,value,evidence,request_status\nUpper band,240,p,Missing",
            )
            self.assertIn("Upper band", case["facts"])

    def test_partial_overallocation(self):
        with app.app.test_request_context():
            for shares in (39, 40, 41):
                case = app.new("Q", "Mainboard")
                app.ingest(
                    case,
                    "x.csv",
                    f"field,value,evidence\nRetail shares,60,p\nQIB ex-anchor shares,{shares},p\nPost-anchor offer shares,100,p".encode(),
                )
                issues = app.active_blocks(app.analyse(case)[2])
                self.assertEqual("already exceed" in str(issues), shares > 40)

    def test_bad_worker_upload(self):
        import io

        for name, raw in [
            ("bad.csv", b'field,value,evidence\n"unclosed'),
            ("bad.pdf", b"bad"),
            ("bad.pptx", b"bad"),
        ]:
            with (
                patch.object(cloud, "load", return_value=app.new("Q", "SME")),
                patch.object(cloud, "storage") as storage,
                patch.object(cloud, "save") as save,
            ):
                storage.return_value.get_object.return_value = {"Body": io.BytesIO(raw)}
                cloud.run_job(
                    dict(case="x", job="y", name=name, parts=1, actor="panel")
                )
                save.assert_not_called()
                self.assertIn(
                    b"Could not parse",
                    storage.return_value.put_object.call_args.kwargs["Body"],
                )

    def test_quality_filter(self):
        row = dict(
            zip(
                study.HEADER,
                ["1", "A", "B", "x/y/Manual-first", "100", "40", "yes", "yes"],
            )
        )
        self.assertIn(
            "1 pairs saved",
            study.report([row, dict(row, pair_id="2", assisted_accepted="no")]),
        )
        with self.assertRaises(ValueError):
            study.report([dict(row, reviewer="a")])


if __name__ == "__main__":
    unittest.main()
