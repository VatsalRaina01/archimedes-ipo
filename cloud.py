"""HTTP API v2 adapter and SQS document worker."""

import base64
import csv
import hashlib
import json
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from flask import session
from pypdfium2 import PdfiumError
from werkzeug.exceptions import Conflict
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Response

from app import BUCKET, app, ingest, load, save, storage, workspace


def status(job, message, actor=None):
    storage().put_object(
        Bucket=BUCKET,
        Key=workspace(actor or session["actor"]) + "jobs/" + job,
        Body=message.encode(),
    )


def run_job(data):
    cid, job, name = data["case"], data["job"], data["name"]
    with app.test_request_context():
        actor = data["actor"]
        session["actor"] = actor
        s = load(cid)
        try:
            parts = [
                storage()
                .get_object(Bucket=BUCKET, Key=f"staging/{actor}/{cid}/{job}/{i}")[
                    "Body"
                ]
                .read()
                for i in range(data["parts"])
            ]
            raw = b"".join(parts)
            if len(raw) > 32 * 1024 * 1024:
                raise ValueError("32 MB maximum")
            digest = hashlib.sha256(raw).hexdigest()
            if any(doc["hash"] == digest for doc in s["docs"]):
                status(job, "Completed. This document was already added.")
                return
            if data.get("version", s["version"]) != s["version"]:
                status(job, "Case changed. Reload and resubmit this document.")
                return
            ingest(s, name, raw, data.get("metadata"))
            save(s)
            status(job, "Completed. Open the latest case revision.")
        except Conflict:
            raise
        except (csv.Error, BadZipFile, ParseError, PdfiumError):
            status(
                job, "Could not parse document: check quoting, file type or encryption."
            )
        except (ValueError, KeyError, ArithmeticError) as err:
            status(job, "Could not parse document: " + str(err)[:160])


def handler(event, context):
    if "Records" in event:
        failed = []
        for record in event["Records"]:
            try:
                run_job(json.loads(record["body"]))
            except Exception:
                failed.append({"itemIdentifier": record["messageId"]})
                try:
                    data = json.loads(record["body"])
                    status(
                        data["job"],
                        "Processing failed. Check the source or retry.",
                        data["actor"],
                    )
                except (KeyError, ValueError, TypeError):
                    continue
        return {"batchItemFailures": failed}
    http = event["requestContext"]["http"]
    body = event.get("body") or ""
    headers = dict(event.get("headers", {}))
    if event.get("cookies"):
        headers["cookie"] = "; ".join(event["cookies"])
    env = EnvironBuilder(
        path=event["rawPath"],
        query_string=event.get("rawQueryString", ""),
        method=http["method"],
        headers=headers,
        data=base64.b64decode(body) if event.get("isBase64Encoded") else body.encode(),
        base_url="https://" + event["requestContext"]["domainName"],
    ).get_environ()
    response = Response.from_app(app, env)
    return dict(
        statusCode=response.status_code,
        headers={
            k: v
            for k, v in response.headers
            if k.lower() not in ["set-cookie", "content-length"]
        },
        cookies=response.headers.getlist("Set-Cookie"),
        body=base64.b64encode(response.get_data()).decode(),
        isBase64Encoded=True,
    )
