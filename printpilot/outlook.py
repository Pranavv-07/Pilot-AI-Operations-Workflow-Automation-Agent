"""Exchange email requests and receipts with a Power Automate flow via OneDrive."""

import base64
import hashlib
import os
from html import escape
from tempfile import NamedTemporaryFile

from .db import connect, dump, load, stamp


def notification_id(settings, job):
    namespace = hashlib.sha256(os.fsencode(settings.database.resolve())).hexdigest()[:12]
    return f"printpilot-{namespace}-{job['id']}-{job['attempts']}"


def publish(settings, job, address, subject, prose, attachment, attachment_name):
    directory = settings.outlook_flow_directory.expanduser() / "Outbox"
    key = notification_id(settings, job)
    target = directory / f"{key}.json"
    if target.exists():
        return
    body = {
        "notification_id": key,
        "to": address,
        "subject": subject,
        "body_html": escape(prose).replace("\n", "<br>"),
        "attachments": [] if attachment is None else [{
            "Name": attachment_name, "ContentBytes": base64.b64encode(attachment).decode("ascii"),
        }],
    }
    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", dir=directory, prefix=".printpilot-", suffix=".tmp",
                                encoding="utf-8", delete=False) as stream:
            temp_path = stream.name
            stream.write(dump(body))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, target)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


def settle_receipts(settings):
    if not settings.outlook_flow_ready:
        return
    directory = settings.outlook_flow_directory.expanduser() / "Receipts"
    with connect(settings) as db:
        jobs = [dict(row) for row in db.execute("""SELECT id,attempts,state FROM outbox WHERE channel='email'
                                                 AND state IN ('Awaiting Outlook','Failed')
                                                 AND (state='Awaiting Outlook' OR detail LIKE 'The previous delivery was interrupted.%')""")]
    receipts = []
    for job in jobs:
        key = notification_id(settings, job)
        path = directory / f"{key}.json"
        try:
            with path.open(encoding="utf-8-sig") as stream:
                outcome = load(stream.read(4096))
        except (OSError, ValueError):
            continue
        if not isinstance(outcome, dict) or outcome.get("notification_id") != key:
            continue
        state = outcome.get("status")
        if state not in ("sent", "failed"):
            continue
        receipts.append((job, state))
    if receipts:
        with connect(settings, True) as db:
            for job, state in receipts:
                status = "Sent" if state == "sent" else "Failed"
                detail = ("Outlook accepted the email. Power Automate recorded delivery."
                          if state == "sent" else "Power Automate reported an Outlook error. Check the flow run before retrying.")
                db.execute("""UPDATE outbox SET state=?,detail=?,updated=?
                              WHERE id=? AND attempts=? AND state=?""",
                           (status,detail,stamp(),job["id"],job["attempts"],job["state"]))
