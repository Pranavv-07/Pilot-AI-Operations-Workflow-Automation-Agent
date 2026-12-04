"""Daily owner briefing and customer artwork reminders."""

import asyncio
import logging
from datetime import timedelta, timezone

from . import orders
from .config import IST, now
from .db import audit, connect, dump, get, record, stamp
from .models import Draft

log = logging.getLogger("printpilot.automation")
ARTWORK_REMINDER = "artwork reminder"


def pending_artwork(db, order):
    if order["status"] != "Confirmed":
        return None
    art = orders.artwork_check(db, order["id"], Draft.model_validate(order["draft"]))
    if art["state"] == "Awaiting approval" and not any(
        row["current"] and row["decision"] is None for row in art["submissions"]
    ):
        return art["current"]
    return None


def schedule_reminders(db, settings, selected, preferences, when):
    telegram = selected["telegram"] and settings.providers["telegram"]
    email = selected["email"] and settings.providers["email"]
    if not preferences["artwork_reminders_enabled"] or not (telegram or email):
        return
    cutoff = (when - timedelta(hours=preferences["artwork_reminder_hours"])).isoformat(timespec="microseconds")
    candidates = db.execute("""SELECT o.id FROM orders o JOIN customers c ON c.id=o.customer_id
        JOIN artwork a ON a.id=(SELECT max(id) FROM artwork WHERE order_id=o.id AND archived=0)
        WHERE o.status='Confirmed' AND c.archived=0 AND a.approval_requested<=?
        AND NOT EXISTS (SELECT 1 FROM approvals p WHERE p.artwork_id=a.id AND p.revoked IS NULL)
        AND NOT EXISTS (SELECT 1 FROM artwork_reminders r WHERE r.order_id=o.id AND r.artwork_id=a.id AND r.requested=a.approval_requested)
        ORDER BY o.due,o.id""", (cutoff,)).fetchall()
    for entry in candidates:
        order = orders.order_base(db, entry["id"])
        art = pending_artwork(db, order)
        if not art:
            continue
        chat = orders.telegram_destination(db, order) if telegram else None
        mailbox = record(get(db, "SELECT * FROM customers WHERE id=?", (order["customer_id"],)))["email"] if email else ""
        link = db.execute("SELECT 1 FROM telegram_links WHERE chat_id=? AND customer_id=?", (chat, order["customer_id"])).fetchone()
        if link:
            channel, address = "telegram", chat
            action = f"Send /artwork {order['number']} to review the current file."
        elif mailbox:
            channel, address = "email", mailbox
            action = "Reply to the business to review or approve the current file."
        else:
            continue
        message = (f"PrintPilot AI · Artwork approval is pending for {order['number']}.\n"
                   f"Scheduled delivery: {order['due']}. {action}")
        payload = {"order":order, "to":address, "business":orders.setting(db, "business"), "message":message,
                   "artwork_id":art["id"], "requested":art["approval_requested"]}
        job = db.execute("""INSERT INTO outbox(order_id,revision,channel,kind,payload,updated) VALUES (?,?,?,?,?,?)
                            ON CONFLICT(order_id,revision,channel,kind) DO NOTHING RETURNING id""",
                         (order["id"],order["version"],channel,ARTWORK_REMINDER,dump(payload),stamp())).fetchone()
        if job:
            db.execute("INSERT INTO artwork_reminders VALUES (?,?,?,?)",(order["id"],art["id"],art["approval_requested"],job["id"]))
            audit(db, "Automation", "Artwork reminder queued", order["number"], f"Artwork #{art['id']} · {channel}")


def claim_briefing(db, preferences, when):
    local = when.astimezone(IST)
    day = local.date().isoformat()
    db.execute("""UPDATE owner_briefings SET state='Failed',detail='Delivery was interrupted. Check your Telegram chat.',updated=?
                 WHERE state='Sending' AND updated<?""", (stamp(), (when-timedelta(minutes=5)).isoformat(timespec="microseconds")))
    if local.strftime("%H:%M") < preferences["briefing_time"]:
        return None
    claim = db.execute("INSERT OR IGNORE INTO owner_briefings VALUES (?,'Sending','',?)", (day, stamp()))
    return (day, int(preferences["owner_chat_id"])) if claim.rowcount else None


def prepare(settings, when):
    when = when.astimezone(timezone.utc)
    with connect(settings) as db:
        preferences = orders.setting(db, "automation")
    if not (preferences["briefing_enabled"] or preferences["artwork_reminders_enabled"]):
        return None
    with connect(settings, True) as db:
        preferences = orders.setting(db, "automation")
        selected = orders.setting(db, "integrations")
        schedule_reminders(db, settings, selected, preferences, when)
        if preferences["briefing_enabled"] and selected["telegram"] and settings.providers["telegram"]:
            return claim_briefing(db, preferences, when)
    return None


def briefing_text(view, when):
    today = when.astimezone(IST).date()
    tomorrow = (today + timedelta(days=1)).isoformat()
    overdue = today.isoformat()
    due = [item for item in view["due"] if item["due"] <= tomorrow]
    due_actions = {"Confirmed":"Check production blockers", "In Production":"Check production progress", "Ready":"Arrange delivery"}
    sections = (
        ("Due today, tomorrow or overdue", [f"{o['number']} · {o['due']} · {due_actions[o['status']]}" for o in due]),
        ("Missing artwork", [f"{o['number']} · Request the artwork file" for o in view["artwork"]]),
        ("Artwork deadlines at risk", [f"{o['number']} · {o['due']} · {o['next_action']}" for o in view["artwork_risks"]]),
        ("Stock shortages", [f"{o['number']} · Review purchase suggestions · {' '.join(o['issues'])}" for o in view["stock"]]),
        ("Overdue balances", [f"{o['number']} · INR {o['balance']} · Follow up on payment" for o in view["unpaid"] if o["due"] < overdue]),
        ("Failed notifications", [f"{o['number']} · {o['channel']} · Check delivery history" for o in view["failed"]]),
    )
    lines = [f"PrintPilot AI · Owner briefing · {today:%d %b %Y} IST"]
    for title, rows in sections:
        lines.append(f"\n{title} ({len(rows)})")
        lines.extend(f"• {line[:130]}" for line in rows[:4])
        if len(rows) > 4:
            lines.append(f"+{len(rows)-4} more in PrintPilot AI")
    return "\n".join(lines)


def build_briefing(settings, when):
    with connect(settings) as db:
        return briefing_text(orders.overview(db, when.astimezone(IST).date()), when)


def finish_briefing(settings, day, state, detail):
    with connect(settings, True) as db:
        db.execute("UPDATE owner_briefings SET state=?,detail=?,updated=? WHERE day=? AND state='Sending'",
                   (state, detail, stamp(), day))
        audit(db, "Automation", f"Owner briefing {state.lower()}", day, detail)


async def run_once(settings, when=None):
    when = when or now()
    claim = await asyncio.to_thread(prepare, settings, when)
    if not claim:
        return
    from telegram import Bot

    day, chat = claim
    try:
        message = await asyncio.to_thread(build_briefing, settings, when)
        async with Bot(settings.telegram_bot_token.get_secret_value()) as bot:
            await bot.send_message(chat_id=chat, text=message, read_timeout=12, write_timeout=12)
    except Exception as exc:
        await asyncio.to_thread(finish_briefing, settings, day, "Failed", f"{type(exc).__name__}. Check your private bot chat and Telegram settings.")
    else:
        await asyncio.to_thread(finish_briefing, settings, day, "Sent", "Telegram accepted the owner briefing.")


async def run_automations(settings):
    while True:
        try:
            await run_once(settings)
        except Exception as exc:
            log.warning("PrintPilot AI automation worker: %s", type(exc).__name__)
        await asyncio.sleep(30)
