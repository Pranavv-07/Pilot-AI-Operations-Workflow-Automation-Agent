"""Opt-in, service-window-only order confirmations through Meta's Cloud API."""

import asyncio
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import urlencode

from httpx import AsyncClient, RequestError
from pydantic import BaseModel, Field, ValidationError

from .config import now
from .db import Problem, audit, connect, digest, dump, get, load, stamp
from .documents import document, filename

WINDOW_SECONDS = 24 * 60 * 60
WAITING = "Waiting for WhatsApp"
WAITING_DETAIL = "The PDF will send when the linked customer opens a WhatsApp reply window."
GRAPH_URL = "https://graph.facebook.com/v27.0"
PHONE = re.compile(r"[1-9][0-9]{6,14}")
USER_ID = re.compile(r"[A-Z]{2}\.[0-9]{1,40}")
LINK_COMMAND = re.compile(r"(?:/link|link)\s+([A-Za-z0-9_-]{12,32})", re.IGNORECASE)


class MessageText(BaseModel):
    body: str = Field(max_length=4096)


class InboundMessage(BaseModel):
    timestamp: int = Field(gt=0)
    type: str
    from_user_id: str = ""
    phone: str = Field(default="", alias="from")
    text: MessageText | None = None


class WebhookValue(BaseModel):
    metadata: dict[str, str] = Field(default_factory=dict)
    messages: list[dict] = Field(default_factory=list)


class WebhookChange(BaseModel):
    field: str
    value: WebhookValue


class WebhookEntry(BaseModel):
    changes: list[WebhookChange]


class Webhook(BaseModel):
    object: str
    entry: list[WebhookEntry]


def window_cutoff():
    # Allow a short margin for PDF upload and the provider request.
    return int(now().timestamp()) - WINDOW_SECONDS + 30


def issue_code(db, settings, customer_id, actor):
    get(db, "SELECT id FROM customers WHERE id=? AND archived=0", (customer_id,))
    business = settings.whatsapp_phone_number_id
    if db.execute("SELECT 1 FROM whatsapp_links WHERE business_id=? AND customer_id=?", (business, customer_id)).fetchone():
        raise Problem("Disconnect the existing WhatsApp link before issuing a new code.", 409)
    code = secrets.token_urlsafe(12)
    issued = int(now().timestamp())
    expires = issued + 900
    db.execute("DELETE FROM whatsapp_codes WHERE expires<=? OR (business_id=? AND customer_id=?)",
               (issued, business, customer_id))
    db.execute("INSERT INTO whatsapp_codes VALUES (?,?,?,?,?)", (digest(code), business, customer_id, issued, expires))
    audit(db, actor, "WhatsApp link code issued", f"customers #{customer_id}")
    command = f"LINK {code}"
    return {"command": command, "expires": datetime.fromtimestamp(expires, timezone.utc).isoformat(),
            "url": f"https://wa.me/{settings.whatsapp_business_phone}?{urlencode({'text': command})}"}


def disconnect(db, business, customer_id, actor):
    db.execute("DELETE FROM whatsapp_codes WHERE business_id=? AND customer_id=?", (business, customer_id))
    if db.execute("DELETE FROM whatsapp_links WHERE business_id=? AND customer_id=?", (business, customer_id)).rowcount:
        audit(db, actor, "WhatsApp disconnected", f"customers #{customer_id}")
    db.execute("""UPDATE outbox SET state='Cancelled',detail='WhatsApp consent was withdrawn.',updated=?
                 WHERE channel='whatsapp' AND state IN ('Waiting for WhatsApp','Queued','Failed')
                 AND order_id IN (SELECT id FROM orders WHERE customer_id=?)""", (stamp(), customer_id))


def authenticate_webhook(settings, raw, signature):
    secret = settings.whatsapp_app_secret.get_secret_value().encode()
    signed = "sha256=" + hmac.new(secret, raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signed.encode(), signature.encode())


def receive(settings, raw):
    event = Webhook.model_validate_json(raw)
    if event.object != "whatsapp_business_account":
        return
    business = settings.whatsapp_phone_number_id
    received = int(now().timestamp())
    with connect(settings, True) as db:
        for entry in event.entry:
            for change in entry.changes:
                value = change.value
                if change.field != "messages" or value.metadata.get("phone_number_id") != business:
                    continue
                for record in value.messages:
                    try:
                        message = InboundMessage.model_validate(record)
                    except ValidationError:
                        continue
                    if received - WINDOW_SECONDS < message.timestamp <= received + 30:
                        record_inbound(db, business, message, received)


def record_inbound(db, business, message, received):
    recipient = message.from_user_id if USER_ID.fullmatch(message.from_user_id) else message.phone
    if not (USER_ID.fullmatch(recipient) or PHONE.fullmatch(recipient)) or message.type in {"system", "unsupported"}:
        return
    inbound = min(received, message.timestamp)
    text = message.text.body.strip() if message.type == "text" and message.text else ""
    linked = db.execute("SELECT customer_id,last_inbound FROM whatsapp_links WHERE business_id=? AND recipient=?",
                        (business, recipient)).fetchone()
    if linked:
        if text.casefold() in {"stop", "unsubscribe"} and inbound >= linked["last_inbound"]:
            disconnect(db, business, linked["customer_id"], "WhatsApp customer")
        elif text.casefold() not in {"stop", "unsubscribe"}:
            db.execute("UPDATE whatsapp_links SET last_inbound=max(last_inbound,?) WHERE business_id=? AND recipient=?",
                       (inbound, business, recipient))
        return
    code = LINK_COMMAND.fullmatch(text)
    if code:
        saved = db.execute("""SELECT w.customer_id FROM whatsapp_codes w JOIN customers c ON c.id=w.customer_id
                             WHERE w.code=? AND w.business_id=? AND w.issued<=? AND w.expires>? AND c.archived=0""",
                           (digest(code[1]), business, inbound, received)).fetchone()
        if saved and db.execute("""INSERT OR IGNORE INTO whatsapp_links(business_id,customer_id,recipient,last_inbound)
                                  VALUES (?,?,?,?)""", (business, saved["customer_id"], recipient, inbound)).rowcount:
            db.execute("DELETE FROM whatsapp_codes WHERE business_id=? AND customer_id=?", (business, saved["customer_id"]))
            audit(db, "WhatsApp customer", "WhatsApp linked", f"customers #{saved['customer_id']}")


def queue_confirmation(db, settings, order, *, amendment=False):
    if not settings.providers["whatsapp"]:
        return
    row = get(db, "SELECT data FROM settings WHERE key='integrations'")
    if not load(row["data"]).get("whatsapp"):
        return
    payload = dump({"order": order, "business_id": settings.whatsapp_phone_number_id})
    if amendment:
        db.execute("""UPDATE outbox SET payload=?,updated=? WHERE order_id=? AND channel='whatsapp'
                     AND state=? AND json_extract(payload,'$.order.customer_id')=?
                     AND json_extract(payload,'$.business_id')=?""",
                   (payload, stamp(), order["id"], WAITING, order["customer_id"], settings.whatsapp_phone_number_id))
    else:
        db.execute("""INSERT OR IGNORE INTO outbox(order_id,revision,channel,kind,payload,state,detail,updated)
                     VALUES (?,?,'whatsapp','confirmation',?,?,?,?)""",
                   (order["id"], order["version"], payload, WAITING, WAITING_DETAIL, stamp()))


def dispatch_target(settings, payload):
    order = payload["order"]
    with connect(settings) as db:
        selected = load(get(db, "SELECT data FROM settings WHERE key='integrations'")["data"])
        current = get(db, """SELECT o.status,o.customer_id,c.archived FROM orders o JOIN customers c ON o.customer_id=c.id
                            WHERE o.id=?""", (order["id"],))
        if (not settings.providers["whatsapp"] or not selected.get("whatsapp")
                or payload["business_id"] != settings.whatsapp_phone_number_id or current["archived"]
                or current["status"] in {"Cancelled", "Archived"} or current["customer_id"] != order["customer_id"]):
            return "Skipped", "WhatsApp is disabled, or the original order or customer is no longer eligible."
        row = db.execute("""SELECT recipient,last_inbound FROM whatsapp_links WHERE business_id=? AND customer_id=?
                           AND last_inbound>max(blocked_through,?)""",
                         (payload["business_id"], order["customer_id"], window_cutoff())).fetchone()
        if not row:
            return WAITING, WAITING_DETAIL
        return row["recipient"], row["last_inbound"]


def block_inbound(settings, payload, recipient, inbound):
    with connect(settings, True) as db:
        db.execute("""UPDATE whatsapp_links SET blocked_through=max(blocked_through,?)
                     WHERE business_id=? AND customer_id=? AND recipient=?""",
                   (inbound, payload["business_id"], payload["order"]["customer_id"], recipient))


async def send_confirmation(settings, payload):
    recipient, inbound = await asyncio.to_thread(dispatch_target, settings, payload)
    if recipient in {"Skipped", WAITING}:
        return recipient, inbound
    order = payload["order"]
    pdf = await asyncio.to_thread(document, order, "confirmation")
    name = filename("confirmation", order["number"])
    endpoint = f"{GRAPH_URL}/{settings.whatsapp_phone_number_id}"
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"}
    async with AsyncClient(headers=headers, timeout=12) as client:
        upload = await client.post(f"{endpoint}/media", data={"messaging_product": "whatsapp", "type": "application/pdf"},
                                   files={"file": (name, pdf, "application/pdf")})
        upload.raise_for_status()
        media_id = upload.json()["id"]
        if not isinstance(media_id, str) or not media_id:
            raise ValueError("WhatsApp did not return a media ID.")
        target, updated_inbound = await asyncio.to_thread(dispatch_target, settings, payload)
        if target in {"Skipped", WAITING}:
            return target, updated_inbound
        if target != recipient:
            return WAITING, WAITING_DETAIL
        address_field = "recipient" if USER_ID.fullmatch(recipient) else "to"
        confirmation = {
            "messaging_product": "whatsapp", "recipient_type": "individual", address_field: recipient,
            "type": "document", "document": {"id": media_id, "filename": name,
                                              "caption": f"PrintPilot AI · Order {order['number']} confirmed.\n"
                                                         f"Scheduled delivery: {order['due']}"},
        }
        try:
            response = await client.post(f"{endpoint}/messages", json=confirmation)
        except RequestError:
            return "Check WhatsApp", "Delivery was interrupted. Check the WhatsApp chat for the confirmation."
        if response.is_server_error:
            return "Check WhatsApp", "Meta returned a server error. Check the WhatsApp chat for the confirmation."
        if not response.is_success:
            if response.json().get("error", {}).get("code") == 131047:
                await asyncio.to_thread(block_inbound, settings, payload, recipient, updated_inbound)
                return WAITING, WAITING_DETAIL
            response.raise_for_status()
        try:
            message_id = response.json()["messages"][0]["id"]
        except (KeyError, IndexError, ValueError, TypeError):
            message_id = None
        if isinstance(message_id, str) and message_id:
            return "Sent", "WhatsApp accepted the confirmation PDF."
    return "Check WhatsApp", "Meta returned no confirmation ID. Check the WhatsApp chat for the confirmation."
