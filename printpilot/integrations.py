import asyncio
import logging
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formatdate

from .automation import ARTWORK_REMINDER, pending_artwork
from .config import now
from .db import connect, get, load, record, stamp
from .documents import document, filename, status_filename
from .outlook import publish, settle_receipts
from .orders import details, order_base, setting
from .sheets import send_sheet, visible_time
from .whatsapp import WAITING, send_confirmation, window_cutoff

log = logging.getLogger("printpilot.integrations")


def claim(settings):
    with connect(settings,True) as db:
        stale = (now()-timedelta(minutes=5)).isoformat(timespec="microseconds")
        db.execute("""UPDATE outbox SET state=CASE WHEN channel='whatsapp' THEN 'Check WhatsApp' ELSE 'Failed' END,
                      detail='The previous delivery was interrupted. Check the provider before retrying.', updated=?
                      WHERE state='Sending' AND updated<?""", (stamp(),stale))
        row = db.execute("""SELECT * FROM outbox candidate WHERE
                            (state='Queued' OR (state=? AND channel='whatsapp' AND EXISTS (
                                SELECT 1 FROM whatsapp_links w JOIN orders o ON o.customer_id=w.customer_id
                                WHERE o.id=candidate.order_id AND w.business_id=?
                                AND w.last_inbound>max(w.blocked_through,?)
                            ))) AND NOT EXISTS
                            (SELECT 1 FROM outbox prior WHERE prior.channel=candidate.channel AND prior.state='Sending')
                            ORDER BY id LIMIT 1""", (WAITING, settings.whatsapp_phone_number_id, window_cutoff())).fetchone()
        if row is None:
            return None
        db.execute("UPDATE outbox SET state='Sending',attempts=attempts+1,updated=? WHERE id=?", (stamp(),row["id"]))
        return dict(row) | {"attempts":row["attempts"]+1}


def outcome(settings, job, state, detail):
    with connect(settings,True) as db:
        db.execute("UPDATE outbox SET state=?,detail=?,updated=? WHERE id=? AND state='Sending'",
                   (state,detail,stamp(),job["id"]))


async def send_job(settings,job):
    payload = load(job["payload"])
    order, channel = payload["order"], job["channel"]
    if channel=="whatsapp":
        return await send_confirmation(settings,payload)
    with connect(settings) as db:
        enabled = setting(db,"integrations")[channel]
        if channel=="sheets":
            order = details(db,order["id"])
        else:
            latest = get(db,"SELECT status,customer_id FROM orders WHERE id=?",(order["id"],))
            customer = record(get(db,"SELECT * FROM customers WHERE id=?",(latest["customer_id"],)))
            stale_status = job["kind"]=="reminder" and latest["status"] in ("Cancelled","Archived")
            if stale_status or latest["customer_id"] != order["customer_id"] or customer["archived"]:
                return "Skipped","Order or customer changed before delivery."
            if channel == "email" and customer["email"] != payload["to"]:
                return "Skipped","Customer email changed before delivery."
            if job["kind"] == ARTWORK_REMINDER:
                art = pending_artwork(db, order_base(db, order["id"]))
                if (not setting(db, "automation")["artwork_reminders_enabled"] or not art
                        or art["id"] != payload["artwork_id"] or art["approval_requested"] != payload["requested"]):
                    return "Skipped","Artwork approval is resolved, superseded or no longer eligible."
        if channel == "telegram":
            link = db.execute("SELECT customer_id FROM telegram_links WHERE chat_id=?", (payload["to"],)).fetchone()
            if not link or link["customer_id"] != order["customer_id"]:
                return "Skipped","The originating chat is no longer linked to this customer."
    if not enabled or not settings.providers[channel]:
        return "Skipped","Integration is disabled or its credentials are missing."
    if channel=="sheets":
        await asyncio.to_thread(send_sheet,settings,order)
        return "Sent","Synchronized to the order register and reporting dashboard."
    confirmation = job["kind"]=="confirmation"
    if confirmation:
        topic = "Order confirmation"
        prose = (f"PrintPilot AI · Order {order['number']} confirmed.\nCustomer: {order['customer']}\n"
                 f"Delivery: {order['due']}\nTotal: INR {order['quote']['total']} · Balance: INR {order['balance']}")
    elif job["kind"]=="status":
        topic = f"Order update · {order['status']}"
        prose = (f"PrintPilot AI · {order['number']} is now {order['status']}.\n"
                 f"Customer: {order['customer']}\nScheduled delivery: {order['due']}")
        if order.get("delivered_at") and order["status"]=="Delivered":
            prose += f"\nDelivered: {visible_time(order['delivered_at'])} IST"
    elif job["kind"] == ARTWORK_REMINDER:
        topic, prose = "Artwork approval reminder", payload["message"]
    else:
        topic, prose = "Order reminder", payload["message"]
    attachment = None
    attachment_name = None
    if job["kind"] in ("confirmation","status"):
        kind = "confirmation" if confirmation else "status"
        attachment = document(order,kind)
        attachment_name = filename(kind,order["number"]) if confirmation else status_filename(order)
    if channel=="email":
        subject = f"PrintPilot AI | {topic} | {order['number']}"
        if settings.outlook_flow_directory:
            await asyncio.to_thread(publish,settings,job,payload["to"],subject,prose,attachment,attachment_name)
            return "Awaiting Outlook","Queued in OneDrive. Waiting for the Power Automate receipt."

        import aiosmtplib

        message = EmailMessage()
        message["From"] = settings.smtp_from
        message["To"] = payload["to"]
        if payload["business"].get("email"):
            message["Reply-To"] = payload["business"]["email"]
        message["Subject"] = subject
        message["Date"] = formatdate(usegmt=True)
        message["Message-ID"] = f"<printpilot-{order['number']}-{job['id']}@{settings.smtp_from.rsplit('@',1)[-1].strip('>')}>"
        message.set_content(prose)
        if attachment:
            message.add_attachment(attachment,maintype="application",subtype="pdf",filename=attachment_name)
        await aiosmtplib.send(message,hostname=settings.smtp_host,port=settings.smtp_port,
                             username=settings.smtp_username or None,password=settings.smtp_password.get_secret_value() or None,
                             use_tls=settings.smtp_port==465,start_tls=False if settings.smtp_port==465 else settings.smtp_starttls,timeout=12)
    elif channel=="telegram":
        from telegram import Bot, InputFile

        async with Bot(settings.telegram_bot_token.get_secret_value()) as bot:
            if attachment:
                await bot.send_document(chat_id=payload["to"],document=InputFile(attachment,attachment_name),
                                        caption=prose,read_timeout=12,write_timeout=12)
            else:
                await bot.send_message(chat_id=payload["to"],text=prose,read_timeout=12)
    return "Sent","Provider accepted the message."


async def deliver_one(settings):
    job = await asyncio.to_thread(claim,settings)
    if not job:
        return False
    try:
        state, detail = await send_job(settings,job)
    except Exception as exc:
        # Exceptions from provider clients may embed credentials or request URLs.
        state, detail = "Failed", f"{type(exc).__name__}. Check provider settings, permissions and connectivity before retrying."
    await asyncio.to_thread(outcome,settings,job,state,detail)
    return True


async def run_outbox(settings):
    while True:
        try:
            await asyncio.to_thread(settle_receipts,settings)
            worked = await deliver_one(settings)
        except Exception as exc:
            log.warning("PrintPilot AI delivery worker: %s",type(exc).__name__)
            worked = False
        await asyncio.sleep(0.05 if worked else 2)
