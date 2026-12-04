import asyncio
from datetime import datetime, time, timedelta
from unittest.mock import AsyncMock

from pydantic import SecretStr

from printpilot.automation import ARTWORK_REMINDER, run_once
from printpilot.config import IST, now, today
from printpilot.db import connect, dump, stamp
from printpilot.integrations import deliver_one

from test_workflow import ORDER_TEXT, SAMPLE, post, settings, signed


def approve_order(client, headers, due="in 7 days"):
    text = ORDER_TEXT.replace("in 7 days", due)
    draft = post(client, headers, "/api/agent", {"text":text})["view"]
    order = post(client, headers, f"/api/drafts/{draft['id']}/confirm", {"version":draft["version"]})["order"]
    return f"/api/orders/{order['id']}"


def request_artwork(client, headers, order):
    upload = client.post(order+"/artwork", headers=headers, data={"version":1},
                         files={"file":(SAMPLE.name,SAMPLE.read_bytes(),"image/png")})
    assert upload.is_success, upload.text
    post(client, headers, order+"/artwork/request-approval", {"version":2})


def set_schedule(client, headers, **values):
    version = client.get("/api/settings").json()["automation"]["version"]
    reply = client.put("/api/settings/automation", headers=headers, json={"version":version,"data":values})
    assert reply.is_success, reply.text


def mock_telegram(monkeypatch):
    send_message = AsyncMock()

    class FakeTelegram:
        def __init__(self, token):
            assert token == "local-bot-test"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    FakeTelegram.send_message = send_message
    monkeypatch.setattr("telegram.Bot", FakeTelegram)
    return send_message


def test_reservations_protect_other_orders_and_record_actual_usage(signed):
    client, headers = signed
    first = approve_order(client, headers)
    second = approve_order(client, headers)
    material = lambda order: client.get(order).json()["stock"]["materials"][0]
    assert material(first)["reserved"] == "200"
    assert material(second)["reserved"] == "120"
    assert not material(second)["enough"]
    stock_id = material(first)["id"]
    suggestion = next(row for row in client.get("/api/purchase-suggestions").json() if row["id"] == stock_id)
    assert suggestion["shortage"] == "480" and suggestion["suggested"] == "980"

    post(client, headers, first+"/status", {"version":1,"status":"Cancelled","reason":"Customer request"})
    assert material(first)["reserved"] == "0" and material(second)["reserved"] == "200"
    third = approve_order(client, headers)
    request_artwork(client, headers, second)
    post(client, headers, second+"/approvals", {"version":3,"note":"Approved proof"})
    post(client, headers, second+"/status", {"version":4,"status":"In Production"})
    change = {"version":5,"status":"Ready","materials":[{"material_id":stock_id,"quantity":"201"}]}
    post(client, headers, second+"/status", change, 400)
    change["materials"][0]["quantity"] = "175"
    post(client, headers, second+"/status", change)
    post(client, headers, second+"/status", change, 409)
    assert material(second)["used"] == "175"
    assert material(third)["reserved"] == "145"
    stock = next(row for row in client.get("/api/catalog").json()["stock"] if row["id"] == stock_id)
    assert (stock["quantity"],stock["reserved"],stock["available"]) == ("145","145","0")


def test_artwork_reminder_is_deduplicated_and_stops_at_approval(signed, settings, monkeypatch):
    client, headers = signed
    first = approve_order(client, headers, "tomorrow")
    second = approve_order(client, headers, "tomorrow")
    request_artwork(client, headers, first)
    request_artwork(client, headers, second)
    assert client.get("/api/overview").json()["artwork_risks"]
    settings.telegram_bot_token = SecretStr("local-bot-test")
    sent = mock_telegram(monkeypatch)
    with connect(settings, True) as db:
        db.execute("INSERT INTO telegram_links VALUES (123,2,?)", (stamp(),))
    set_schedule(client,headers,artwork_reminders_enabled=True,artwork_reminder_hours=2)
    current = now()
    asyncio.run(run_once(settings, current+timedelta(hours=1)))
    assert not asyncio.run(deliver_one(settings))
    asyncio.run(run_once(settings, current+timedelta(hours=3)))
    asyncio.run(run_once(settings, current+timedelta(hours=4)))
    post(client, headers, second+"/approvals", {"version":3,"note":"Customer approved by phone"})
    assert asyncio.run(deliver_one(settings))
    assert asyncio.run(deliver_one(settings))
    assert not asyncio.run(deliver_one(settings))
    assert sent.await_count == 1
    order = client.get(first).json()
    assert f"/artwork {order['number']}" in sent.call_args.kwargs["text"]
    delivery = client.get(second).json()["deliveries"][0]
    assert (delivery["kind"],delivery["state"]) == (ARTWORK_REMINDER,"Skipped")


def test_owner_briefing_sends_once_at_ist_schedule(signed, settings, monkeypatch):
    client, headers = signed
    due = approve_order(client, headers, "tomorrow")
    request_artwork(client, headers, due)
    order = client.get(due).json()
    with connect(settings, True) as db:
        db.execute("""INSERT INTO outbox(order_id,revision,channel,kind,payload,state,updated)
                      VALUES (?,1,'email','status',?,'Failed',?)""",(order["id"],dump({}),stamp()))
    settings.telegram_bot_token = SecretStr("local-bot-test")
    sent = mock_telegram(monkeypatch)
    set_schedule(client,headers,briefing_enabled=True,owner_chat_id="456",briefing_time="08:00")
    morning = datetime.combine(today(),time(8),IST)
    asyncio.run(run_once(settings,morning-timedelta(seconds=1)))
    assert sent.await_count == 0

    async def simultaneous_checks():
        await asyncio.gather(run_once(settings,morning),run_once(settings,morning))

    asyncio.run(simultaneous_checks())
    assert sent.await_count == 1
    assert sent.call_args.kwargs["chat_id"] == 456
    text = sent.call_args.kwargs["text"]
    assert order["number"] in text and len(text) < 4096
    assert all(label in text for label in ("Due today", "Missing artwork", "Stock shortages", "Overdue balances", "Failed notifications"))
    assert client.get("/api/settings").json()["briefings"][0]["state"] == "Sent"
