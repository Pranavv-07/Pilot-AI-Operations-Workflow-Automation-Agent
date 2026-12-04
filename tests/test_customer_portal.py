import asyncio
import base64
import json
from io import BytesIO
import re
from datetime import timedelta
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
from pydantic import SecretStr
from pypdf import PdfReader

from printpilot.config import today
from printpilot.db import connect
from printpilot.integrations import deliver_one
from printpilot.outlook import settle_receipts
from printpilot.web import create_app
from test_workflow import ORDER_TEXT, post, settings, signed

TELUGU = "మెడో లెర్నింగ్ సెంటర్ కోసం ౨౦౦ బ్రోచర్లు, ఏ5, 170 జీఎస్ఎం కోటెడ్ పేపర్, 4 పేజీలు, రెండు వైపులా, పూర్తి రంగు, మడత, రేపటికి కావాలి"


def open_portal(app,code):
    client = TestClient(app)
    login = client.get("/customer")
    form_csrf = client.cookies["printpilot_customer_entry"]
    reply = client.post("/customer/access",data={"code":code,"csrf":form_csrf})
    assert login.is_success and reply.is_success,reply.text
    csrf = re.search(r'name="csrf" content="([^"]+)"',reply.text)[1]
    return client,{"X-CSRF-Token":csrf}


def test_telugu_extracts_specs_and_typo_requires_customer_selection(signed):
    client,headers = signed
    reply = post(client,headers,"/api/agent",{"text":"school diary"})
    view = reply["view"]
    typo = post(client,headers,"/api/agent",{"text":"for Maple Groove School","draft_id":view["id"],"version":view["version"]})
    assert typo["choices"]==["Maple Grove School"]
    assert typo["view"]["draft"]["customer_id"] is None
    match = post(client,headers,"/api/agent",{"text":"Maple Grove School","draft_id":view["id"],"version":typo["view"]["version"]})
    assert match["view"]["draft"]["customer_id"]==1
    assert match["recent_orders"][0]["products"]==["Answer booklet"]

    reply = post(client,headers,"/api/agent",{"text":TELUGU})
    specs = reply["view"]["draft"]["items"][0]["specs"]
    assert reply["language"]=="te"
    assert reply["view"]["review"]["quote"]["total"]=="1850.00"
    assert reply["view"]["draft"]["due"]==str(today()+timedelta(days=1))
    assert specs["pages"]==4 and specs["sides"]=="double" and specs["gsm"]==170


def test_customer_isolated_intake_review_and_delivery(signed):
    admin,headers = signed
    code = post(admin,headers,"/api/customers/1/portal-invite")["code"]
    customer,customer_headers = open_portal(admin.app,code)
    other = TestClient(admin.app)
    other.get("/customer")
    reused = other.post("/customer/access",data={"code":code,"csrf":other.cookies["printpilot_customer_entry"]})
    assert reused.status_code==400
    assert customer.get("/api/catalog").status_code==401
    assert customer.get("/customer/orders/2/confirmation.pdf").status_code==404
    assert customer.post("/api/customer/agent",json={"text":"repeat last"}).status_code==403
    assert customer.post("/api/customer/agent",headers=customer_headers,json={"text":"repeat last","discount":100}).status_code==422

    result = post(customer,customer_headers,"/api/customer/agent",{"text":"గత ఆర్డర్, పరిమాణం: 180, రేపటికి"})
    draft = result["draft"]
    assert result["language"]=="te" and draft["before"].endswith("0001")
    assert draft["items"][0]["quantity"]==180 and draft["can_submit"]
    assert not {"discount","advance","quote","stock"}.intersection(draft)
    post(customer,customer_headers,f"/api/customer/drafts/{draft['id']}/submit",{"version":draft["version"]})
    assert customer.get("/api/customer/account").json()["requests"][0]["state"]=="Pending"

    pending = admin.get(f"/api/drafts/{draft['id']}").json()
    issued = post(admin,headers,f"/api/drafts/{draft['id']}/confirm",{"version":pending["version"]})["order"]
    assert issued["status"]=="Confirmed"
    assert customer.get("/api/customer/account").json()["requests"][0]["number"]==issued["number"]
    assert customer.get(f"/customer/orders/{issued['id']}/confirmation.pdf").headers["content-type"]=="application/pdf"
    endpoint = f"/api/orders/{issued['id']}/status"
    post(admin,headers,endpoint,{"version":1,"status":"Delivered"},400)
    for version,phase in enumerate(("In Production","Ready","Delivered"),1):
        post(admin,headers,endpoint,{"version":version,"status":phase})
    tracked = customer.get("/api/customer/account").json()["orders"][0]
    assert tracked["status"]=="Delivered" and tracked["delivered_at"]
    post(admin,headers,endpoint,{"version":4,"status":"Archived"})
    assert customer.get("/api/customer/account").json()["orders"][0]["status"]=="Delivered"
    status = post(customer,customer_headers,"/api/customer/agent",{"text":f"Show status {issued['number']}"})
    assert issued["number"] in status["reply"]


def test_order_stages_send_versioned_pdfs_and_track_outlook_receipts(signed, settings, monkeypatch):
    client, headers = signed
    profile = next(row for row in client.get("/api/catalog").json()["customers"] if row["id"]==1)
    profile_id,version = profile.pop("id"),profile.pop("version")
    profile.pop("archived")
    profile["email"]="customer@example.invalid"
    assert client.put(f"/api/catalog/customers/{profile_id}",headers=headers,json={"version":version,"data":profile}).is_success
    with connect(settings,True) as db:
        db.execute("INSERT INTO telegram_links VALUES (14,1,'2026-01-01T00:00:00+00:00')")
    settings.outlook_flow_directory = settings.data_dir / "bridge"
    outbox = settings.outlook_flow_directory / "Outbox"
    receipts = settings.outlook_flow_directory / "Receipts"
    outbox.mkdir(parents=True)
    receipts.mkdir()
    settings.telegram_bot_token = SecretStr("test-double")
    send_chat = AsyncMock()

    class TestBot:
        def __init__(self,*args):
            self.send_document=send_chat
        async def __aenter__(self):
            return self
        async def __aexit__(self,*args):
            return False

    monkeypatch.setattr("telegram.Bot",TestBot)
    draft = post(client,headers,"/api/agent",{"text":"Repeat the last order for Maple Grove School, due tomorrow"})["view"]
    order = post(client,headers,f"/api/drafts/{draft['id']}/confirm",{"version":draft["version"]})["order"]
    endpoint = f"/api/orders/{order['id']}/status"
    stages = ("Confirmed","In Production","Ready","Delivered")
    for version,phase in enumerate(stages[1:],1):
        post(client,headers,endpoint,{"version":version,"status":phase})

    # Run dispatch after all transitions to cover rapidly updated orders.
    for _ in range(8):
        assert asyncio.run(deliver_one(settings))
    assert not asyncio.run(deliver_one(settings))
    assert send_chat.await_count==4
    for stage, call in zip(stages,send_chat.call_args_list):
        assert call.kwargs["chat_id"]==14
        assert stage.lower() in call.kwargs["caption"].lower()
        content=call.kwargs["document"].input_file_content
        assert stage in PdfReader(BytesIO(content)).pages[0].extract_text()
        if stage=="Delivered":
            assert "-delivered-" in call.kwargs["document"].filename

    notices = [json.loads(path.read_text()) for path in sorted(outbox.glob("*.json"))]
    assert len(notices)==4
    for stage, notice in zip(stages,notices):
        assert notice["to"]=="customer@example.invalid"
        attachment=notice["attachments"][0]
        assert attachment["Name"].endswith(".pdf")
        pdf=PdfReader(BytesIO(base64.b64decode(attachment["ContentBytes"])))
        assert stage in pdf.pages[0].extract_text()
    states = [row["state"] for row in client.get("/api/settings").json()["outbox"] if row["channel"]=="email"]
    assert states==["Awaiting Outlook"]*4
    for notice in notices:
        key=notice["notification_id"]
        (receipts/f"{key}.json").write_text(json.dumps({"notification_id":key,"status":"sent"}))
    settle_receipts(settings)
    assert all(row["state"]=="Sent" for row in client.get("/api/settings").json()["outbox"])
