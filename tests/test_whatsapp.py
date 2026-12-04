import asyncio
import hashlib
import hmac
import json
from email import policy
from email.parser import BytesParser
from functools import partial
from io import BytesIO

import httpx
import pytest
from pydantic import SecretStr
from pypdf import PdfReader

from printpilot import whatsapp
from printpilot.config import now
from printpilot.db import connect
from printpilot.integrations import deliver_one

from test_workflow import ORDER_TEXT, post, settings, signed


@pytest.fixture
def channel(signed, settings):
    client, headers = signed
    settings.whatsapp_phone_number_id = "123456789"
    settings.whatsapp_business_phone = "15550109999"
    settings.whatsapp_access_token = SecretStr("test-graph-token")
    settings.whatsapp_app_secret = SecretStr("test-app-secret")
    settings.whatsapp_verify_token = SecretStr("test-verify-token")
    version = client.get("/api/settings").json()["integrations"]["version"]
    reply = client.put("/api/settings/integrations", headers=headers,
                       json={"version":version,"data":{"whatsapp":True}})
    assert reply.is_success, reply.text
    return client, headers, settings


def incoming(client, channel_settings, text, *, timestamp=None, user_id="US.13491208655302741918", phone="",
             signed_event=True, business=None):
    origin = {"from_user_id":user_id} if user_id else {"from":phone}
    raw = json.dumps({"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":{
        "metadata":{"phone_number_id":business or channel_settings.whatsapp_phone_number_id},
        "messages":[{**origin,"type":"text","timestamp":str(timestamp or int(now().timestamp())),"text":{"body":text}}],
    }}]}]}).encode()
    secret = channel_settings.whatsapp_app_secret.get_secret_value().encode()
    signature = hmac.new(secret if signed_event else b"wrong-key", raw, hashlib.sha256).hexdigest()
    return client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256":f"sha256={signature}"})


def issue(client, headers):
    draft = post(client, headers, "/api/agent", {"text":ORDER_TEXT})["view"]
    url = f"/api/drafts/{draft['id']}/confirm"
    result = post(client, headers, url, {"version":draft["version"]})
    assert result["created"]
    duplicate = post(client, headers, url, {"version":draft["version"]})
    assert not duplicate["created"] and duplicate["order"]["id"] == result["order"]["id"]
    return result["order"]


def state(client, order):
    deliveries = client.get(f"/api/orders/{order['id']}").json()["deliveries"]
    return [row["state"] for row in deliveries if row["channel"]=="whatsapp"]


def test_approval_queues_once_and_signed_customer_message_releases_the_pdf(channel, monkeypatch):
    client, headers, config = channel
    callback = "/webhooks/whatsapp"
    params = {"hub.mode":"subscribe","hub.verify_token":"test-verify-token","hub.challenge":"12345"}
    assert client.get(callback, params=params).text == "12345"
    assert client.get(callback, params=params | {"hub.verify_token":"wrong"}).status_code == 403

    outbound = []
    def graph(request):
        assert request.headers["Authorization"] == "Bearer test-graph-token"
        if request.url.path.endswith("/media"):
            upload = BytesParser(policy=policy.default).parsebytes(
                f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode() + request.content)
            attachment = next(part for part in upload.iter_parts() if part.get_filename())
            assert attachment.get_content_type() == "application/pdf"
            pdf = PdfReader(BytesIO(attachment.get_payload(decode=True)))
            assert "Order confirmation" in pdf.pages[0].extract_text()
            assert order["number"] in pdf.pages[0].extract_text()
            return httpx.Response(200, json={"id":"media-test"})
        assert request.url.path.endswith("/messages")
        outbound.append(json.loads(request.content))
        return httpx.Response(200, json={"messages":[{"id":"wamid.test"}]})
    monkeypatch.setattr(whatsapp,"AsyncClient",partial(httpx.AsyncClient,transport=httpx.MockTransport(graph)))

    order = issue(client, headers)
    assert state(client, order) == [whatsapp.WAITING]
    assert not asyncio.run(deliver_one(config))

    url = f"/api/customers/{order['customer_id']}/whatsapp-link"
    assert client.post(url).status_code == 403
    invite = post(client, headers, url)
    assert invite["url"].startswith(f"https://wa.me/{config.whatsapp_business_phone}?text=LINK+")
    command = invite["command"]
    assert incoming(client, config, command, signed_event=False).status_code == 403
    assert incoming(client, config, command, business="987654321").status_code == 200
    assert not asyncio.run(deliver_one(config))

    assert incoming(client, config, command).status_code == 200
    assert order["customer_id"] in client.get("/api/catalog").json()["whatsapp_customers"]
    assert asyncio.run(deliver_one(config))
    assert state(client, order) == ["Sent"]
    assert incoming(client, config, command).status_code == 200
    assert not asyncio.run(deliver_one(config))
    assert len(outbound) == 1
    assert outbound[0]["recipient"] == "US.13491208655302741918"
    assert outbound[0]["type"] == "document"
    assert outbound[0]["document"]["id"] == "media-test"
    assert outbound[0]["document"]["filename"].endswith(f"{order['number']}.pdf")


def test_closed_windows_wait_and_opt_out_never_sends(channel, monkeypatch):
    client, headers, config = channel
    order = issue(client, headers)
    code = post(client,headers,f"/api/customers/{order['customer_id']}/whatsapp-link")["command"]
    phone = {"user_id":"","phone":"15550101111"}
    assert incoming(client, config, code, **phone).status_code == 200
    then = int(now().timestamp())-whatsapp.WINDOW_SECONDS-1
    with connect(config,True) as db:
        db.execute("UPDATE whatsapp_links SET last_inbound=?",(then,))
    assert not asyncio.run(deliver_one(config))
    assert incoming(client, config, "Earlier message",timestamp=then, **phone).status_code == 200
    assert not asyncio.run(deliver_one(config))

    sent = []
    def graph(request):
        if request.url.path.endswith("/media"):
            return httpx.Response(200,json={"id":"test-media"})
        sent.append(json.loads(request.content))
        return httpx.Response(400,json={"error":{"code":131047}})
    monkeypatch.setattr(whatsapp,"AsyncClient",partial(httpx.AsyncClient,transport=httpx.MockTransport(graph)))
    assert incoming(client, config, "Hello", **phone).status_code == 200
    assert asyncio.run(deliver_one(config))
    assert sent[0]["to"] == phone["phone"]
    assert state(client, order) == [whatsapp.WAITING]
    assert not asyncio.run(deliver_one(config))

    assert incoming(client, config, "STOP", **phone).status_code == 200
    assert incoming(client, config, code, **phone).status_code == 200
    assert state(client, order) == ["Cancelled"]
    assert order["customer_id"] not in client.get("/api/catalog").json()["whatsapp_customers"]
    assert not asyncio.run(deliver_one(config))
