import re
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from printpilot.agent import CONTEXT, REGISTRY, Context, invoke
from printpilot.config import Settings, today
from printpilot.db import Problem, connect, init
from printpilot.web import create_app

SAMPLE = Path(__file__).resolve().parents[1]/"sample_artwork"/"PrintPilot-AI-brochure-sample.png"
ORDER_TEXT = ("200 brochures for Meadow Learning Centre, A5, 170 GSM coated paper, "
              "4 pages, double-sided, full colour, fold, due in 7 days")


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None,data_dir=tmp_path,demo_mode=True,seed_demo_data=True,
                    groq_api_key="",telegram_bot_token="",smtp_host="",google_sheets_id="",
                    google_cloud_stt=False,google_web_stt=False)


def sign_in(client,username="admin",password="admin123"):
    assert client.get("/login").status_code == 200
    match = re.search(r'name="csrf" content="([^"]+)"',client.post("/login",data={
        "username":username,"password":password,"csrf":client.cookies["printpilot_signin"],
    }).text)
    assert match
    return {"X-CSRF-Token":match[1]}


@pytest.fixture
def signed(settings):
    with TestClient(create_app(settings)) as client:
        yield client, sign_in(client)


def post(client, headers, path, payload=None, expected=200):
    reply = client.post(path,json=payload,headers=headers)
    assert reply.status_code==expected,reply.text
    return reply.json()


def pdf(client,url,expected):
    result=client.get(url)
    assert result.status_code==200,result.content[:200]
    assert "PrintPilot-AI" in result.headers["Content-Disposition"]
    reader=PdfReader(BytesIO(result.content))
    text=" ".join(page.extract_text() for page in reader.pages)
    assert "PrintPilot AI" in text and expected in text
    return result.content


def test_local_demo_security_and_last_admin(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/overview").status_code==401
        assert client.get("/orders/1/document/quotation.pdf",follow_redirects=False).status_code==303
        assert client.get("/artwork/1",follow_redirects=False).status_code==303
        client.get("/login")
        assert client.post("/login",data={"username":"admin","password":"admin123","csrf":"wrong"}).status_code==403
        headers=sign_in(client)
        assert client.post("/api/logout").status_code==403
        admin=client.get("/api/settings").json()["admins"][0]
        assert "password_hash" not in admin
        assert client.put("/api/admins/1",headers=headers,json={**admin,"active":False}).status_code==422
        assert client.put("/api/admins/1",headers=headers,json={"username":"admin","active":False,"version":1}).status_code==400
        assert client.request("DELETE","/api/admins/1",headers=headers,json={"version":1}).status_code==400
        old=client.cookies["printpilot_session"]
        post(client,headers,"/api/logout")
        client.cookies["printpilot_session"]=old
        assert client.get("/api/overview").status_code==401


def test_bootstrap_requires_secure_credentials(settings):
    settings.demo_mode=False
    with pytest.raises(RuntimeError,match="ADMIN_USERNAME"):
        init(settings)


def test_login_throttle_and_reset_revokes_other_sessions(signed, settings):
    client, headers=signed
    result=post(client,headers,"/api/admins",{"username":"operator","password":"a long sample password"})
    with TestClient(create_app(settings),base_url="https://testserver") as second:
        second_headers=sign_in(second,"operator","a long sample password")
        assert second.get("/api/overview").status_code==200
        post(client,headers,f"/api/admins/{result['id']}/password",{"password":"a different sample password","version":1})
        assert second.post("/api/logout",headers=second_headers).status_code==401
        for i in range(9):
            second.get("/login")
            failed=second.post("/login",data={"username":"operator","password":"invalid","csrf":second.cookies["printpilot_signin"]})
            assert failed.status_code==(401 if i<8 else 429)
        assert "Secure" in second.get("/login").headers["set-cookie"]


def test_repeat_search_followups_dates_and_scope(signed, settings):
    client,headers=signed
    before=client.get("/api/orders/1").json()
    reply=post(client,headers,"/api/agent",{"text":"Repeat for Maple Grove School, quantity 180"})
    view=reply["view"]
    assert view["source_order"]==1
    assert view["before"]["draft"]==before["draft"]
    assert view["draft"]["items"][0]["specs"]==before["draft"]["items"][0]["specs"]
    assert view["review"]["missing"]==["Delivery deadline"]
    next_reply=post(client,headers,"/api/agent",{"text":"tomorrow","draft_id":view["id"],"version":view["version"]})
    new=next_reply["view"]
    assert new["review"]["quote"]["total"]=="1800.00"
    assert new["draft"]["due"]>str(today())
    assert any(event["title"]=="Calculated quotation" for event in next_reply["events"])
    assert client.get("/api/orders/1").json()["draft"]==before["draft"]
    token=CONTEXT.set(Context(settings,"telegram:123",customer_id=3))
    try:
        with pytest.raises(Problem,match="not found"):
            invoke("get_order",{"order_id":1})
        with pytest.raises(Problem,match="not authorised"):
            invoke("get_unpaid_balances",{})
        assert invoke("search_customers",{"query":"Maple"})==[]
    finally:
        CONTEXT.reset(token)
    assert all(hasattr(tool,"invoke") and tool.args_schema for tool in REGISTRY.values())


def test_ambiguous_repeat_carries_requested_changes(signed):
    client,headers=signed
    second=post(client,headers,"/api/agent",{"text":"Repeat for Maple Grove School, quantity 151, due tomorrow"})["view"]
    post(client,headers,f"/api/drafts/{second['id']}/confirm",{"version":second["version"]})
    ambiguity=post(client,headers,"/api/agent",{"text":"Repeat for Maple Grove School, quantity 175, due tomorrow"})
    assert "Which order" in ambiguity["reply"]
    partial=ambiguity["view"]
    post(client,headers,f"/api/drafts/{partial['id']}/confirm",{"version":partial["version"]},400)
    selected=post(client,headers,"/api/agent",{"text":re.findall(r"PP-\d{4}-\d{4}",ambiguity["reply"])[-1],
                                               "draft_id":partial["id"],"version":partial["version"]})["view"]
    assert selected["review"]["quote"]["total"]=="1750.00"
    assert not selected["question"]


def test_full_order_lifecycle_and_documents(signed, settings):
    client,headers=signed
    # Enable Sheets after startup so the test can inspect the durable queue without network calls.
    settings.google_sheets_id = "test-register"
    settings.google_application_credentials = settings.data_dir / "test-sheets.json"
    view=post(client,headers,"/api/agent",{"text":ORDER_TEXT})["view"]
    assert view["review"]["missing"]==[]
    assert view["review"]["quote"]["total"]=="1850.00"
    draft_id,version=view["id"],view["version"]
    pdf(client,f"/api/drafts/{draft_id}/quotation.pdf","Quotation")
    created=post(client,headers,f"/api/drafts/{draft_id}/confirm",{"version":version})
    order=created["order"]
    same=post(client,headers,f"/api/drafts/{draft_id}/confirm",{"version":version})
    assert created["created"] and not same["created"] and same["order"]["id"]==order["id"]
    oid=order["id"]
    api=f"/api/orders/{oid}"
    pdf(client,f"/orders/{oid}/document/confirmation.pdf","Order confirmation")
    post(client,headers,api+"/status",{"version":1,"status":"In Production"},400)
    assert client.post(api+"/artwork",headers=headers,data={"version":1},files={"file":("fake.pdf",b"not a PDF")}).status_code==400
    uploaded=client.post(api+"/artwork",headers=headers,data={"version":1},files={"file":(SAMPLE.name,SAMPLE.read_bytes(),"image/png")})
    assert uploaded.status_code==200,uploaded.text
    aid=uploaded.json()["id"]
    current=client.get(api).json()
    assert current["artwork"]["state"]=="Uploaded"
    assert client.get(f"/artwork/{aid}").content==SAMPLE.read_bytes()
    assert client.get(f"/artwork/{aid}/preview").headers["content-type"]=="image/jpeg"
    assert current["artwork"]["current"]["dpi"]==[284,283]
    post(client,headers,api+"/artwork/request-approval",{"version":2})
    assert client.get(api).json()["artwork"]["state"]=="Awaiting approval"
    post(client,headers,api+"/approvals",{"version":3,"note":"Approved by customer via phone"})
    assert client.get(api).json()["artwork"]["state"]=="Approved"
    material = next(row for row in client.get("/api/catalog").json()["stock"] if row["name"]=="170 GSM coated paper")
    stock = {key: material[key] for key in ("name","unit","quantity","reorder_level")}
    stock["quantity"] = "640"
    assert client.put(f"/api/catalog/stock/{material['id']}",headers=headers,
                      json={"version":material["version"],"data":stock}).is_success
    pid=post(client,headers,api+"/payments",{"version":4,"amount":"125.05","method":"UPI"})["id"]
    pdf(client,f"/orders/{oid}/document/payment.pdf?payment_id={pid}","125.05")
    post(client,headers,api+f"/payments/{pid}/reverse",{"version":5,"note":"Receipt entered in error"})
    assert client.get(api).json()["balance"]=="1850.00"
    post(client,headers,api+f"/payments/{pid}/reverse",{"version":6,"note":"Duplicate"},400)
    post(client,headers,api+"/status",{"version":6,"status":"In Production"})
    pdf(client,f"/orders/{oid}/document/production.pdf","Production card")
    printed=client.get(f"/orders/{oid}/print")
    assert "Brochure · 200" in printed.text
    assert client.get(api).json()["status"]=="In Production"
    post(client,headers,api+"/status",{"version":7,"status":"Ready"})
    post(client,headers,api+"/status",{"version":8,"status":"Delivered"})
    post(client,headers,api+"/status",{"version":9,"status":"Archived"})
    with connect(settings) as db:
        queued = db.execute("SELECT revision,kind FROM outbox WHERE order_id=? AND channel='sheets' ORDER BY id",(oid,))
        assert [tuple(row) for row in queued]==[
            (1,"confirmation"),(2,"confirmation"),(3,"confirmation"),(4,"confirmation"),
            (4,f"stock refresh {material['id']}.{material['version']+1}"),
            *((version,"confirmation") for version in range(5,11)),
        ]


def test_stale_quote_and_amendment_preserve_prices_and_revalidate_approval(signed):
    client,headers=signed
    view=post(client,headers,"/api/agent",{"text":ORDER_TEXT})["view"]
    rates=client.get("/api/catalog").json()["rates"]
    rate=next(row for row in rates if row["product_id"]==4)
    version=rate.pop("version")
    rate_id=rate.pop("id")
    rate.pop("archived")
    def rate_price(price,version):
        response=client.put(f"/api/catalog/rates/{rate_id}",headers=headers,
                            json={"data":{**rate,"unit_rate":price},"version":version})
        assert response.is_success,response.text
    rate_price("9.00",version)
    endpoint=f"/api/drafts/{view['id']}"
    post(client,headers,endpoint+"/confirm",{"version":view["version"]},409)
    refreshed=client.put(endpoint,headers=headers,json={"version":view["version"],"draft":view["draft"]}).json()
    post(client,headers,endpoint+"/confirm",{"version":view["version"]},409)
    order=post(client,headers,endpoint+"/confirm",{"version":refreshed["version"]})["order"]
    assert order["quote"]["total"]=="1950.00"
    path=f"/api/orders/{order['id']}"
    assert client.post(path+"/artwork",headers=headers,data={"version":1},files={"file":(SAMPLE.name,SAMPLE.read_bytes())}).is_success
    post(client,headers,path+"/approvals",{"version":2,"note":"Customer signed off on original version."})
    rate_price("50.00",version+1)
    unchanged=post(client,headers,path+"/amend",{"version":3})
    assert unchanged["review"]["quote"]["total"]=="1950.00"
    edited={**unchanged["draft"],"items":[{**unchanged["draft"]["items"][0],"quantity":25}]}
    amended=client.put(f"/api/drafts/{unchanged['id']}",headers=headers,json={"version":1,"draft":edited}).json()
    assert amended["review"]["quote"]["total"]=="1400.00"
    post(client,headers,f"/api/drafts/{unchanged['id']}/confirm",{"version":amended["version"]})
    actual=client.get(path).json()
    assert actual["artwork"]["state"]=="Uploaded" and actual["artwork"]["approvals"][0]["revoked"]
    pdf(client,f"/orders/{order['id']}/document/quotation.pdf?revision=1","1950.00")


def test_stock_checks_and_demo_operational_queries(signed):
    client,headers=signed
    data=client.get("/api/overview").json()
    assert len(data["pending"])==1 and len(data["overdue"])==1
    assert data["balance"]=="7500.00" and data["stock"][0]["number"].endswith("0002")
    blocked=post(client,headers,"/api/orders/2/status",{"version":1,"status":"In Production"},400)
    assert "need 400 sheet" in blocked["detail"] and "Artwork is missing" in blocked["detail"]
    results=post(client,headers,"/api/agent",{"text":"Show orders due in the next 3 days"})
    assert len(results["results"])==2 and results["events"][0]["title"]=="Checked due orders"
    with pytest.raises(ValueError):
        from printpilot.models import Payment
        Payment(amount=Decimal("-1"),method="Cash",version=1)


def test_repeat_pins_source_artwork_and_needs_its_own_approval(signed):
    client,headers=signed
    brochure=client.get("/api/orders/2").json()
    path="/api/orders/2"
    sample_pdf=client.get("/orders/1/document/quotation.pdf").content
    artwork=client.post(path+"/artwork",headers=headers,data={"version":1},
                        files={"file":("sample-source.pdf",sample_pdf,"application/pdf")})
    assert artwork.is_success,artwork.text
    art_id=artwork.json()["id"]
    preview=client.get(f"/artwork/{art_id}/preview")
    assert preview.headers["content-type"]=="image/jpeg" and preview.content.startswith(b"\xff\xd8")
    post(client,headers,path+"/approvals",{"version":2,"note":"Sample source approved."})
    view=post(client,headers,"/api/agent",{"text":f"Repeat {brochure['number']}, quantity 150, due tomorrow"})["view"]
    assert view["reused_artwork"]["id"]==art_id
    # Another upload must not change the source file the owner previously reviewed.
    changed=client.post(path+"/artwork",headers=headers,data={"version":3},
                        files={"file":(SAMPLE.name,SAMPLE.read_bytes(),"image/png")})
    assert changed.is_success,changed.text
    order=post(client,headers,f"/api/drafts/{view['id']}/confirm",{"version":view["version"]})["order"]
    art=client.get(f"/api/orders/{order['id']}").json()["artwork"]
    assert art["state"]=="Uploaded" and art["approvals"]==[]
    assert art["current"]["id"]!=art_id and art["current"]["original_name"]=="sample-source.pdf"
    assert client.get(f"/artwork/{art['current']['id']}").content==sample_pdf
