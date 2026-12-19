"""Isolated integration checks. No real users, models or bank records."""

import csv
import io
import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

from engine import annual_columns
from study import compare

temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["ARCHIMEDES_DATA"] = temp.name
for key in (
    "CASE_BUCKET",
    "BEDROCK_MODEL_ID",
    "ARCHIMEDES_OLLAMA_MODEL",
    "ENABLE_TEXTRACT",
    "REVIEW_PASSWORD",
):
    os.environ.pop(key, None)
import accounts
import app as a

secret = secrets.token_urlsafe(20)


def csrf(c):
    with c.session_transaction() as st:
        return st["token"]


def login(name):
    c = a.app.test_client()
    c.get("/login")
    r = c.post("/login", data={"token": csrf(c), "username": name, "password": secret})
    assert r.status_code == 302
    return c


class Team(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for role in accounts.ROLES:
            accounts.set_account(role, role, secret)
        cls.writer = login("analyst")
        cls.reader = login("viewer")
        cls.checker = login("reviewer")

    def setUp(self):
        self.url = self.writer.post(
            "/new",
            data={"name": "Trial", "kind": "Mainboard", "token": csrf(self.writer)},
        ).location
        self.cid = self.url.split("/")[-1]
        self.data = (
            b"field,value,evidence\nUpper band,112,quote\nMarket lot,100,filing\n"
        )
        self.assertEqual(
            self.send(
                self.writer, "upload", file=(io.BytesIO(self.data), "trial.csv")
            ).status_code,
            302,
        )

    def send(self, c, op, **kwargs):
        return c.post(
            self.url + "/" + op,
            data=dict(token=csrf(c), version=a.load(self.cid)["version"], **kwargs),
        )

    def test_assigned_case(self):
        location = self.writer.post(
            "/new",
            data={
                "token": csrf(self.writer),
                "name": "Private test",
                "kind": "Mainboard",
                "assigned_reviewer": "reviewer",
            },
        ).location

        def send(loc):
            return self.writer.post(
                loc + "/upload",
                data={
                    "token": csrf(self.writer),
                    "version": a.load(loc.split("/")[-1])["version"],
                    "classification": "Restricted",
                    "file": (
                        io.BytesIO(self.data + b"Lower band,80,test\n"),
                        "record.csv",
                    ),
                },
            )

        self.assertEqual(send(self.url).status_code, 400)
        self.assertEqual(send(location).status_code, 302)
        accounts.set_account("unassigned", "reviewer", secret)
        for c in [self.reader, login("unassigned")]:
            self.assertNotIn(b"Private test", c.get("/").data)
            for suffix in ["", "?v=1", "/export/2/note", "/requests/2"]:
                self.assertEqual(c.get(location + suffix).status_code, 403)
        self.assertEqual(
            self.writer.get(location + "/export/2/working").status_code, 403
        )
        self.assertEqual(
            self.checker.get(location + "/export/2/working").status_code, 200
        )

    def test_login(self):
        c = a.app.test_client()
        self.assertEqual(c.get(self.url).location, "/login")
        c.get("/login")
        self.assertEqual(
            c.post(
                "/login",
                data={"token": csrf(c), "username": "reviewer", "password": "bad"},
            ).status_code,
            403,
        )
        c = login("analyst")
        c.post("/logout", data={"token": csrf(c)})
        self.assertEqual(c.get(self.url).location, "/login")

    def test_viewer(self):
        for tab in ["Overview", "Documents", "Working", "Review", "Outputs"]:
            r = self.reader.get(self.url + "?tab=" + tab)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn(b"/export/", r.data)
            self.assertNotIn(b"/doc/", r.data)
        for op in (
            "approve",
            "brief",
            "upload",
            "add",
            "align",
            "correct",
            "comment",
            "resolve",
        ):
            self.assertEqual(self.send(self.reader, op).status_code, 403)
        for link in [
            "/doc/" + a.load(self.cid)["docs"][0]["hash"],
            "/evidence",
            "/export/2/audit",
            "/requests/2",
        ]:
            self.assertEqual(self.reader.get(self.url + link).status_code, 403)
        for link in ["/new", "/reference"]:
            self.assertEqual(
                self.reader.post(link, data={"token": csrf(self.reader)}).status_code,
                403,
            )

    def test_maker_checker(self):
        self.assertEqual(self.send(self.writer, "approve").status_code, 403)
        self.assertEqual(self.send(self.writer, "resolve").status_code, 403)
        for op in ("upload", "correct", "align", "brief", "add"):
            self.assertEqual(self.send(self.checker, op).status_code, 403)
        self.assertEqual(self.send(self.checker, "approve").status_code, 302)
        s = a.load(self.cid)
        self.assertTrue(s["approved"])
        self.assertEqual(
            [e["reviewer"] for e in s["audit"]], ["analyst", "analyst", "reviewer"]
        )
        self.assertEqual(
            self.send(self.writer, "comment", reason="Re-open").status_code, 302
        )
        self.assertFalse(a.load(self.cid)["approved"])

    def test_rotation(self):
        accounts.set_account("switch", "analyst", secret)
        c = login("switch")
        self.assertEqual(
            self.send(
                c,
                "upload",
                file=(
                    io.BytesIO(b"field,value,evidence\nLower band,100,test"),
                    "q.csv",
                ),
            ).status_code,
            302,
        )
        accounts.set_account("switch", "reviewer", secret)
        self.assertEqual(c.get(self.url).location, "/login")
        self.assertEqual(self.send(login("switch"), "approve").status_code, 403)

    def test_invalid_model(self):
        with patch.dict(os.environ, ARCHIMEDES_OLLAMA_MODEL="test"):
            for pick in ([-1], [True], [0, 0], [400], [], ["malformed"]):
                with patch.object(a, "local_rank", return_value=pick):
                    self.assertEqual(self.send(self.writer, "brief").status_code, 302)
                    self.assertIn("fallback", a.load(self.cid)["briefing_mode"])
            with patch.object(a, "local_rank", return_value=[0]):
                self.assertEqual(self.send(self.writer, "brief").status_code, 302)
                self.assertIn("Local Ollama", a.load(self.cid)["briefing_mode"])

    def test_request(self):
        resp = self.writer.get(self.url + "/requests/2")
        rows = list(csv.DictReader(io.StringIO(resp.data.decode("utf-8-sig"))))
        self.assertEqual(len(rows), 25)
        self.assertTrue(all(row["request_status"] == "Missing" for row in rows))
        answer = io.StringIO()
        writer = csv.DictWriter(answer, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerow(dict(rows[0], value="Trial rules", evidence="Public trial"))
        with a.app.test_request_context():
            case = a.new("Example", "Mainboard")
            a.ingest(case, "reply.csv", answer.getvalue().encode())
            self.assertEqual(case["facts"]["Policy version"]["value"], "Trial rules")
        self.assertEqual(
            self.send(
                self.writer, "upload", file=(io.BytesIO(resp.data), "blank.csv")
            ).status_code,
            400,
        )
        p = (a.ROOT / "samples/Synthetic_policy.csv").read_bytes()
        self.assertEqual(
            self.send(
                self.writer, "upload", file=(io.BytesIO(p), "Synthetic_policy.csv")
            ).status_code,
            302,
        )
        data = self.checker.get(self.url + "?tab=Review").data
        self.assertIn(b"Simulation only", data)
        self.assertNotIn(b"0 missing", data)

    def test_passages(self):
        raw = (a.ROOT / "samples/Synthetic_Accounts.pdf").read_bytes()
        with a.app.test_request_context():
            s = a.load(self.cid)
            a.ingest(s, "test.pdf", raw)
            a.save(s)
        doc = a.load(self.cid)["docs"][-1]
        query = {
            "tab": "Working",
            "pdf": doc["hash"],
            "find": "Revenue from operations",
        }
        r = self.writer.get(self.url, query_string=query)
        self.assertIn(b"Cite this passage", r.data)
        self.assertEqual(self.reader.get(self.url, query_string=query).status_code, 403)
        query["pdf"] = "a" * 64
        self.assertEqual(self.writer.get(self.url, query_string=query).status_code, 403)
        (a.DATA / doc["hash"]).write_bytes(b"changed")
        self.assertEqual(self.checker.get(self.url + "/export/3/note").status_code, 409)
        (a.DATA / doc["hash"]).write_bytes(raw)

    def test_time_log(self):
        row = {
            "pair_id": "1",
            "analyst": "A",
            "reviewer": "B",
            "task": "Matched case",
            "manual_seconds": "99",
            "assisted_seconds": "99",
            "manual_accepted": "yes",
            "assisted_accepted": "yes",
        }
        self.assertEqual(
            compare([row, dict(row, pair_id="2", assisted_accepted="no")]), (2, 1, 0)
        )
        self.assertEqual(compare([]), (0, 0, None))
        self.assertLess(compare([dict(row, assisted_seconds="150")])[2], 0)
        for invalid in (
            {"reviewer": "a"},
            {"manual_seconds": "nan"},
            {"assisted_seconds": "-1"},
        ):
            with self.assertRaises(ValueError):
                compare([dict(row, **invalid)])
        with self.assertRaises(ValueError):
            compare([row, row])

    def test_units(self):
        text = "Summary of Restated Statement of Profit and Loss\n(Amount in INR crores)\nParticulars For the year ended March 31, 2025 March 31, 2024\nINCOME\nI. Revenue from operations 10.2 8.5\nIX. Loss for the year (1.5) -"

        def parse(t):
            rows = {}
            annual_columns(t, lambda key, v, *rest: rows.update({key: v}))
            return rows

        self.assertEqual(
            parse(text),
            {
                "Revenue FY2025": "102.0",
                "Revenue FY2024": "85.0",
                "PAT FY2025": "-15.0",
            },
        )
        self.assertEqual(
            parse(text.replace("crores", "lakhs"))["Revenue FY2025"], "1.02"
        )
        for t in [
            text.replace("crores", "unknown"),
            text.replace("2025", "2024"),
            text.replace("March", "December"),
        ]:
            self.assertEqual(parse(t), {})
        self.assertNotIn("Revenue FY2025", parse(text.replace("10.2", "10.2 11.2")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
