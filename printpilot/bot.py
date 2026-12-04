import asyncio
import fcntl
import logging
from pathlib import Path
from tempfile import gettempdir

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, ReplyKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

from . import orders
from .agent import Context, run_intake
from .config import Settings
from .db import Problem, audit, connect, digest, get, init, stamp
from .models import Draft
from .speech import AUDIO_LIMIT, transcribe
from .sheets import visible_time

TITLE = "PrintPilot AI"
ACK = "Order request received. Awaiting business confirmation."
HELP = (f"{TITLE}\n/neworder — start a request\n/myorders — your orders and pending requests\n"
        "/status PP-YYYY-NNNN — look up an order\n/artwork PP-YYYY-NNNN — view artwork awaiting your approval\n"
        "/cancel — discard an unsubmitted draft\n/custom — business email for custom printing\n"
        "/language en|te|hi — choose voice language\n/link CODE — link your customer record")
KEYBOARD = ReplyKeyboardMarkup([["Submit request","Cancel draft"]],resize_keyboard=True,one_time_keyboard=True)
SECOND = ReplyKeyboardMarkup([["Use transcript","Cancel draft"]],resize_keyboard=True,one_time_keyboard=True)


def linked(db, chat):
    row = db.execute("""SELECT telegram_links.customer_id FROM telegram_links JOIN customers ON customers.id=customer_id
                         WHERE chat_id=? AND archived=0""",(chat,)).fetchone()
    if not row:
        raise Problem("Ask the business for a 15-minute code, then send /link CODE.")
    return row["customer_id"]


def conversation(db,chat):
    return db.execute("SELECT * FROM bot_sessions WHERE chat_id=?",(chat,)).fetchone()


def summary(view):
    draft, review = view["draft"],view["review"]
    quote = review["quote"]
    items = "\n".join(f"• {line['quantity']} × {line['product']} ({line['unit']})" for line in quote["lines"])
    return f"{TITLE} · Review your request\n{review['customer']}\n{items}\nDelivery: {draft['due']}\nEstimated quotation: INR {quote['total']}\nSelect Submit request when ready."


async def command(update:Update, context:ContextTypes.DEFAULT_TYPE):
    chat, message = update.effective_chat,update.effective_message
    if not message or not chat or chat.type!="private":
        return
    settings = context.bot_data["settings"]
    action = message.text.split(maxsplit=1)[0].split("@")[0].lower()
    if action=="/ownerchat":
        await message.reply_text(f"PrintPilot AI · Your private chat ID is {chat.id}. Enter it in Settings → Automations to receive the owner briefing.")
        return
    if action in ("/start","/help") and not (action=="/start" and context.args):
        await message.reply_text(HELP)
        return
    cid = chat.id
    reply, markup, attachment = "",None,None
    try:
        with connect(settings,action in ("/start","/link","/neworder","/cancel","/language")) as db:
            if action in ("/start","/link"):
                if len(context.args)!=1:
                    raise Problem("Send /link CODE using the code provided by the business.")
                code = digest(context.args[0])
                row = get(db,"SELECT * FROM link_codes WHERE code=? AND expires>? AND used IS NULL",(code,stamp()),"That code is invalid, already used or expired.")
                get(db,"SELECT id FROM customers WHERE id=? AND archived=0",(row["customer_id"],),"This customer record is inactive.")
                old = db.execute("SELECT customer_id FROM telegram_links WHERE chat_id=?",(cid,)).fetchone()
                if old and old[0]!=row["customer_id"]:
                    raise Problem("This chat is already linked. Ask the business to review your account.")
                db.execute("UPDATE link_codes SET used=? WHERE code=?",(stamp(),code))
                db.execute("INSERT OR IGNORE INTO telegram_links VALUES (?,?,?)",(cid,row["customer_id"],stamp()))
                audit(db,"Telegram","Customer chat linked",f"customers #{row['customer_id']}")
                reply = f"{TITLE} · Customer record linked. Use /neworder to begin."
            else:
                customer = linked(db,cid)
                current = conversation(db,cid)
                if action=="/neworder":
                    if current and current["collecting"] and current["draft_id"]:
                        raise Problem("A draft is already open. Continue with your details or use /cancel first.")
                    db.execute("""INSERT INTO bot_sessions(chat_id,collecting) VALUES (?,1)
                                  ON CONFLICT(chat_id) DO UPDATE SET collecting=1,draft_id=NULL""",(cid,))
                    context.user_data.pop("transcript",None)
                    reply = f"{TITLE} · Send the product, quantity, specifications and delivery deadline. You can start with what you know."
                elif action=="/cancel":
                    if current and current["collecting"] and current["draft_id"]:
                        db.execute("UPDATE drafts SET state='Discarded',version=version+1,updated=? WHERE id=? AND state IN ('Draft','Quoted')",(stamp(),current["draft_id"]))
                    db.execute("UPDATE bot_sessions SET collecting=0,draft_id=NULL WHERE chat_id=?",(cid,))
                    context.user_data.pop("transcript",None)
                    reply,markup = "Draft closed. Submitted requests remain visible in /myorders.",ReplyKeyboardRemove()
                elif action=="/language":
                    language = (context.args or [""])[0]
                    if language not in ("en","te","hi"):
                        raise Problem("Choose /language en, /language te or /language hi.")
                    db.execute("INSERT INTO bot_sessions(chat_id,lang) VALUES (?,?) ON CONFLICT(chat_id) DO UPDATE SET lang=excluded.lang",(cid,language))
                    reply = "Voice language updated."
                elif action=="/custom":
                    email = orders.setting(db,"business")["email"]
                    reply = f"PrintPilot AI · Email {email} for custom printing or artwork." if email else "Ask the shop for its custom-order email."
                elif action=="/myorders":
                    listing = orders.order_list(db,customer_id=customer,limit=12)
                    pending = [f"Request #{row['id']} · Awaiting business confirmation" for row in db.execute("""SELECT id FROM drafts WHERE (owner=? OR owner=?) AND state='Pending'
                                 ORDER BY id DESC LIMIT 10""",(f"telegram:{cid}",f"customer:{customer}"))]
                    lines = [f"{row['number']} · {row['status']} · {row['due']}" for row in listing]+pending
                    reply = f"{TITLE}\n"+("\n".join(lines) if lines else "No orders or pending requests yet.")
                elif action in ("/status","/artwork"):
                    number = (context.args or [""])[0].upper()
                    found = [row for row in orders.order_list(db,customer,number) if row["number"]==number]
                    if not found:
                        raise Problem("Send /status followed by one of your order numbers. Use /myorders to find it.")
                    row = found[0]
                    if action=="/status":
                        reply = f"{TITLE}\n{row['number']} · {row['status']}\nDelivery: {row['due']}\nOutstanding: INR {row['balance']}"
                        if row["delivered_at"]:
                            reply += f"\nDelivered: {visible_time(row['delivered_at'])} IST"
                    else:
                        art = orders.artwork_check(db,row["id"],Draft.model_validate(row["draft"]))
                        if row["status"]!="Confirmed" or art["state"]!="Awaiting approval":
                            raise Problem("There is no artwork awaiting your approval for this order.")
                        version = art["current"]["id"]
                        asset = get(db,"SELECT original_name,file_key FROM artwork WHERE id=?", (version,))
                        attachment = (settings.uploads/asset["file_key"], asset["original_name"])
                        reply = f"{TITLE} · {row['number']}\nReview the original artwork, version #{version}, before submitting approval."
                        markup = InlineKeyboardMarkup([[InlineKeyboardButton(f"Approve artwork #{version}",callback_data=f"art:{row['id']}:{version}:{row['version']}")]])
    except Problem as exc:
        reply = str(exc)
    if attachment:
        path, name = attachment
        if not path.is_file():
            await message.reply_text("This artwork file is unavailable. Contact the business.")
            return
        with path.open("rb") as original:
            await message.reply_document(InputFile(original,filename=name),caption=reply,reply_markup=markup)
    elif reply:
        await message.reply_text(reply,reply_markup=markup)


async def customer_approval(update, context):
    chat, query = update.effective_chat, update.callback_query
    if not chat or chat.type!="private" or not query:
        return
    settings = context.bot_data["settings"]
    try:
        _, oid, aid, version = query.data.split(":")
        with connect(settings,True) as db:
            customer = linked(db,chat.id)
            added = orders.submit_customer_approval(db,int(oid),int(aid),int(version),customer,chat.id)
    except Problem as error:
        await query.answer(str(error),show_alert=True)
        return
    await query.answer("Artwork approval submitted." if added else "Approval already submitted.")
    if query.message:
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text(f"{TITLE} · Artwork approval received. The business will review it before releasing production.")


async def intake(update:Update, context:ContextTypes.DEFAULT_TYPE):
    chat, message = update.effective_chat,update.effective_message
    if not message or not chat or chat.type!="private":
        return
    settings = context.bot_data["settings"]
    cid, owner = chat.id,f"telegram:{chat.id}"
    try:
        text = message.text or ""
        if text.casefold()=="cancel draft":
            with connect(settings,True) as db:
                linked(db,cid)
                current = conversation(db,cid)
                if current and current["collecting"] and current["draft_id"]:
                    db.execute("UPDATE drafts SET state='Discarded',version=version+1,updated=? WHERE id=? AND state IN ('Draft','Quoted')",(stamp(),current["draft_id"]))
                db.execute("UPDATE bot_sessions SET collecting=0,draft_id=NULL WHERE chat_id=?",(cid,))
            context.user_data.pop("transcript",None)
            await message.reply_text("Draft closed.",reply_markup=ReplyKeyboardRemove())
            return
        with connect(settings) as db:
            customer = linked(db,cid)
            current = conversation(db,cid)
            if not current or not current["collecting"]:
                raise Problem("Send /neworder to start a request.")
            draft_id = current["draft_id"]
            row = orders.draft_row(db,draft_id,owner) if draft_id else None
            version = row["version"] if row else None
        if message.voice:
            if message.voice.duration>60 or (message.voice.file_size or 0)>AUDIO_LIMIT:
                raise Problem("Send a voice note of up to 60 seconds and 8 MB.")
            await message.reply_text("Transcribing your voice note…")
            remote = await message.voice.get_file(read_timeout=15)
            raw = await remote.download_as_bytearray(read_timeout=15)
            result = await asyncio.to_thread(transcribe,settings,bytes(raw),current["lang"])
            context.user_data["transcript"] = result["text"]
            await message.reply_text(f"Transcript via {result['provider']}:\n{result['text'][:3500]}\n\nSelect Use transcript, or send edited text.",reply_markup=SECOND)
            return
        if text.casefold()=="use transcript":
            text = context.user_data.get("transcript","")
            if not text:
                raise Problem("There is no transcript to use. Type your order or send a voice note.")
        context.user_data.pop("transcript",None)
        if text.casefold()=="submit request":
            with connect(settings,True) as db:
                row = orders.draft_row(db,draft_id,owner) if draft_id else None
                if not row or row["state"]!="Quoted" or not row["review"]:
                    raise Problem("Complete and review the order details before submitting.")
                view = orders.draft_view(db,row)
                current_review = orders.review(db, Draft.model_validate(view["draft"]))
                if current_review["quote"] != view["review"]["quote"]:
                    raise Problem("The quotation changed. Send the latest details to refresh and review it.")
                moment = stamp()
                db.execute("UPDATE drafts SET state='Pending',version=version+1,updated=?,submitted=? WHERE id=?",(moment,moment,draft_id))
                db.execute("UPDATE bot_sessions SET collecting=0,draft_id=NULL WHERE chat_id=?",(cid,))
                audit(db,"Telegram","Customer order request submitted",f"Draft #{draft_id}")
            await message.reply_text(ACK,reply_markup=ReplyKeyboardRemove())
            return
        result = await asyncio.to_thread(run_intake,Context(settings,owner,customer,draft_id=draft_id,version=version),text)
        view = result.get("view")
        if view:
            with connect(settings,True) as db:
                db.execute("UPDATE bot_sessions SET draft_id=? WHERE chat_id=? AND collecting=1",(view["id"],cid))
        complete = view and view["review"]["quote"] and result["reply"].startswith("The draft")
        await message.reply_text((summary(view) if complete else result["reply"])[:4000],reply_markup=KEYBOARD if complete else ReplyKeyboardRemove())
    except Problem as exc:
        await message.reply_text(str(exc))
    except ValueError:
        await message.reply_text("Some order details are invalid. Try the product, quantity and date in separate messages.")


async def on_error(update, context):
    logging.getLogger("printpilot.bot").warning("Telegram update failed: %s",type(context.error).__name__)


def main():
    settings = Settings()
    if not settings.providers["telegram"]:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN before starting the PrintPilot AI Telegram worker.")
    init(settings)
    lock_path = Path(gettempdir())/f"printpilot-telegram-{digest(settings.telegram_bot_token.get_secret_value())[:24]}.lock"
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("A PrintPilot AI Telegram polling worker is already running for this token.")
        app = Application.builder().token(settings.telegram_bot_token.get_secret_value()).concurrent_updates(False).build()
        app.bot_data["settings"] = settings
        app.add_handler(CommandHandler(["start","help","link","neworder","myorders","status","cancel","language","artwork","custom","ownerchat"],command))
        app.add_handler(CallbackQueryHandler(customer_approval,pattern=r"^art:[0-9]+:[0-9]+:[0-9]+$"))
        app.add_handler(MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.VOICE,intake))
        app.add_error_handler(on_error)
        print("PrintPilot AI · Telegram long polling")
        try:
            app.run_polling(allowed_updates=["message","callback_query"],bootstrap_retries=0)
        except Exception as exc:
            raise SystemExit(f"Telegram polling could not start ({type(exc).__name__}). Check the token, network, and other workers.") from None


if __name__ == "__main__":
    main()
