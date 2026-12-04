import asyncio
import json
import shutil
import subprocess
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from pypdf import PdfReader

from printpilot import agent, bot, orders, speech
from printpilot.config import Settings
from printpilot.db import connect, digest
from printpilot.integrations import deliver_one
from test_workflow import ORDER_TEXT, SAMPLE, post, settings, signed


def test_groq_uses_distinct_requests_and_matching_validated_tool_ids(signed, monkeypatch):
    client, headers = signed
    # Change configuration of the in-process adapter only. No network request is made.
    from pydantic import SecretStr
    client.app.state.settings.groq_api_key = SecretStr("test-double")
    responses = []

    class FakeGroq:
        def __enter__(self):
            return NS(chat=NS(completions=NS(create=self.complete)))

        def __exit__(self,*args):
            return False

        def complete(self,**params):
            responses.append(params)
            if len(responses)==1:
                schema=params["response_format"]["json_schema"]
                assert schema["strict"] and not params.get("tools")
                raw=dict.fromkeys(schema["schema"]["required"])
                raw.update(request_kind="query",repeat=False)
                message=NS(content=json.dumps(raw))
            elif len(responses)==2:
                definitions={row["function"]["name"] for row in params["tools"]}
                assert "get_due_orders" in definitions and "prepare_order_draft" not in definitions
                assert "response_format" not in params
                def call(name,argument,key):
                    payload={"id":key,"type":"function","function":{"name":name,"arguments":argument}}
                    return NS(id=key,function=NS(name=name,arguments=argument),model_dump=lambda:payload)
                message=NS(content=None,tool_calls=[
                    call("get_due_orders","{\"days\":3}","tool-1"),
                    call("get_unpaid_balances","{\"user_id\":7}","tool-2"),
                    call("unregistered","{}","tool-3"),
                ])
            else:
                tail=params["messages"][-3:]
                assert [entry["tool_call_id"] for entry in tail]==["tool-1","tool-2","tool-3"]
                assert len(json.loads(tail[0]["content"]))==2
                assert all("error" in json.loads(entry["content"]) for entry in tail[1:])
                message=NS(content="Two jobs are due, including an overdue job.",tool_calls=None)
            return NS(choices=[NS(message=message)])

    monkeypatch.setattr(agent,"groq_client",lambda *_:FakeGroq())
    result=post(client,headers,"/api/agent",{"text":"Show orders due."})
    assert result["mode"]=="Groq" and result["reply"].startswith("Two jobs")
    assert [event["title"] for event in result["events"]]==["Checked due orders","Tool request rejected","Tool request rejected"]


def fake_update(text, chat_id=128, voice=None):
    message=NS(text=text,voice=voice,reply_text=AsyncMock(),reply_document=AsyncMock())
    return NS(effective_chat=NS(id=chat_id,type="private"),effective_message=message)


def test_telegram_link_intake_and_customer_submitted_approval(signed, settings):
    client,headers=signed
    code=post(client,headers,"/api/customers/2/link")["code"]
    context=NS(bot_data={"settings":settings},args=[code],user_data={})
    update=fake_update("/link "+code)
    asyncio.run(bot.command(update,context))
    assert "record linked" in update.effective_message.reply_text.call_args.args[0]
    repeat=fake_update("/link "+code,chat_id=999)
    asyncio.run(bot.command(repeat,context))
    assert "invalid, already used or expired" in repeat.effective_message.reply_text.call_args.args[0]
    requested=fake_update("/neworder")
    asyncio.run(bot.command(requested,context))
    assert "Send the product" in requested.effective_message.reply_text.call_args.args[0]
    drafted=fake_update(ORDER_TEXT.replace(" for Meadow Learning Centre",""))
    asyncio.run(bot.intake(drafted,context))
    assert "Review your request" in drafted.effective_message.reply_text.call_args.args[0]
    submit=fake_update("Submit request")
    asyncio.run(bot.intake(submit,context))
    assert submit.effective_message.reply_text.call_args.args[0]==bot.ACK
    with connect(settings) as db:
        stored=db.execute("SELECT * FROM drafts WHERE owner='telegram:128'").fetchone()
        assert stored["state"]=="Pending"
        assert db.execute("SELECT count(*) FROM orders").fetchone()[0]==3
        ledger=db.execute("SELECT code,used FROM link_codes").fetchone()
        assert ledger["code"]==digest(code) and ledger["used"] is not None
    result=post(client,headers,f"/api/drafts/{stored['id']}/confirm",{"version":stored["version"]})["order"]
    retry=post(client,headers,f"/api/drafts/{stored['id']}/confirm",{"version":stored["version"]})
    assert not retry["created"] and result["chat_id"]==128
    oid=result["id"]
    artwork=client.post(f"/api/orders/{oid}/artwork",headers=headers,data={"version":1},files={"file":(SAMPLE.name,SAMPLE.read_bytes())})
    assert artwork.is_success,artwork.text
    aid=artwork.json()["id"]
    post(client,headers,f"/api/orders/{oid}/artwork/request-approval",{"version":2})
    with connect(settings,True) as db:
        assert orders.submit_customer_approval(db,oid,aid,3,2,128)
        assert not orders.submit_customer_approval(db,oid,aid,3,2,128)
    current=client.get(f"/api/orders/{oid}").json()["artwork"]
    assert current["state"]=="Awaiting approval" and current["submissions"][0]["decision"] is None
    post(client,headers,f"/api/orders/{oid}/status",{"version":3,"status":"In Production"},400)
    sid=current["submissions"][0]["id"]
    post(client,headers,f"/api/orders/{oid}/customer-approvals/{sid}",{"version":3,"accept":True,"note":"Reviewed submitted artwork."})
    final=client.get(f"/api/orders/{oid}").json()["artwork"]
    assert final["state"]=="Approved"
    assert final["approvals"][0]["source"]=="Customer submitted via Telegram"


def test_durable_delivery_queue_acceptance_retry_and_attachments(signed, settings, monkeypatch):
    client,headers=signed
    # Start a private queue with fake provider adapters; the application's live worker remains disabled.
    from pydantic import SecretStr
    profile=next(row for row in client.get("/api/catalog").json()["customers"] if row["id"]==2)
    profile_id,version=profile.pop("id"),profile.pop("version")
    profile.pop("archived")
    profile["email"]="sample@example.invalid"
    response=client.put(f"/api/catalog/customers/{profile_id}",headers=headers,json={"version":version,"data":profile})
    assert response.is_success,response.text
    view=post(client,headers,"/api/agent",{"text":ORDER_TEXT})["view"]
    settings.smtp_host="example.invalid"
    settings.smtp_from="printpilot@example.invalid"
    settings.google_sheets_id="test-sheet"
    settings.google_application_credentials=settings.data_dir/"unused.json"
    settings.telegram_bot_token=SecretStr("test-double")
    with connect(settings,True) as db:
        db.execute("INSERT INTO telegram_links VALUES (42,2,'2026-01-01T00:00:00+00:00')")
    created=post(client,headers,f"/api/drafts/{view['id']}/confirm",{"version":view["version"]})
    jobs=client.get("/api/settings").json()["outbox"]
    assert sorted(job["channel"] for job in jobs if job["kind"]=="confirmation")==["email","sheets","telegram"]
    assert len(jobs)==4 and any(job["kind"].startswith("stock refresh ") for job in jobs)

    telegram_send=AsyncMock()
    class TestBot:
        def __init__(self,token): self.token=token
        async def __aenter__(self): return NS(send_document=telegram_send)
        async def __aexit__(self,*args): return False
    monkeypatch.setattr("telegram.Bot",TestBot)
    email_send=AsyncMock(side_effect=[RuntimeError("sensitive diagnostic omitted"),None])
    monkeypatch.setattr("aiosmtplib.send",email_send)
    synced=[]
    monkeypatch.setattr("printpilot.integrations.send_sheet",lambda _,order:synced.append(order))
    for _ in jobs:
        assert asyncio.run(deliver_one(settings))
    assert not asyncio.run(deliver_one(settings))
    email_job=next(job for job in client.get("/api/settings").json()["outbox"] if job["channel"]=="email")
    assert email_job["state"]=="Failed" and "sensitive" not in email_job["detail"]
    post(client,headers,f"/api/outbox/{email_job['id']}/retry")
    assert asyncio.run(deliver_one(settings))
    assert all(job["state"]=="Sent" for job in client.get("/api/settings").json()["outbox"])
    attachment=list(email_send.call_args.args[0].iter_attachments())[0]
    assert "PrintPilot-AI-confirmation" in attachment.get_filename()
    assert "Order confirmation" in PdfReader(BytesIO(attachment.get_payload(decode=True))).pages[0].extract_text()
    assert telegram_send.call_args.kwargs["chat_id"]==42
    assert synced[0]["id"]==created["order"]["id"]
    assert synced[1]["id"]!=created["order"]["id"] and synced[1]["stock"]["issues"]


@pytest.mark.skipif(not shutil.which("ffmpeg"),reason="ffmpeg is required for compressed audio")
def test_ffmpeg_converts_ogg_and_falls_back_to_selected_google_language(tmp_path,monkeypatch):
    from pydantic import SecretStr
    wav=tmp_path/"sample.ogg"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=1",
                    "-c:a","libopus",str(wav)],check=True)
    settings=Settings(_env_file=None,data_dir=tmp_path,groq_api_key=SecretStr("test-double"),google_web_stt=True,google_cloud_stt=False)
    def offline(*_):
        raise TimeoutError
    def google(_,chunk,language):
        assert chunk.sample_rate==16000 and chunk.sample_width==2 and language=="te-IN"
        return "Mock transcript"
    monkeypatch.setattr(speech,"groq_client",offline)
    monkeypatch.setattr("speech_recognition.Recognizer.recognize_google",google)
    result=speech.transcribe(settings,wav.read_bytes(),"te")
    assert result=={"text":"Mock transcript","provider":"Google speech recognition","fallback":True}
