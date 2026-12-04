import hmac
import secrets
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from . import auth, orders
from .agent import Context, run_intake
from .config import now
from .db import Problem, audit, check_version, connect, digest, get, stamp
from .documents import document, filename, status_filename
from .models import Draft, Message, Version
from .speech import AUDIO_LIMIT, transcribe

router = APIRouter()
templates = Jinja2Templates(directory=Path(__file__).parent/"templates")
COOKIE = "printpilot_customer"
FORM_COOKIE = "printpilot_customer_entry"
SESSION_SECONDS = 7*24*60*60


def config(request):
    return request.app.state.settings


def identity(request):
    token = request.cookies.get(COOKIE,"")
    if not token or len(token)>120:
        return None
    with connect(config(request)) as db:
        row = db.execute("""SELECT c.id,c.name,s.csrf FROM portal_sessions s JOIN customers c ON c.id=s.customer_id
                            WHERE s.token=? AND s.expires>? AND c.archived=0""",(digest(token),stamp())).fetchone()
    return dict(row) if row else None


def customer(request: Request):
    info = identity(request)
    if not info:
        raise Problem("Enter your customer access code.",401)
    if request.method not in ("GET","HEAD") and not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),info["csrf"]):
        raise Problem("Reload the customer portal before trying again.",403)
    return info


Customer = Annotated[dict,Depends(customer)]


def customer_owner(info):
    return f"customer:{info['id']}"


def new_invite(db, customer_id, actor):
    get(db,"SELECT id FROM customers WHERE id=? AND archived=0",(customer_id,))
    code = secrets.token_urlsafe(15)
    expires = (now()+timedelta(hours=24)).isoformat(timespec="microseconds")
    db.execute("DELETE FROM portal_invites WHERE expires<=?",(stamp(),))
    db.execute("INSERT INTO portal_invites VALUES (?,?,?)",(digest(code),customer_id,expires))
    audit(db,actor,"Customer portal code issued",f"customers #{customer_id}")
    return {"code":code,"expires":expires}


def customer_login(settings, code, host):
    attempt = digest("portal:"+host)
    cutoff = (now()-timedelta(minutes=10)).isoformat(timespec="microseconds")
    with connect(settings,True) as db:
        db.execute("DELETE FROM login_attempts WHERE start<?",(cutoff,))
        row = db.execute("SELECT count FROM login_attempts WHERE key=?",(attempt,)).fetchone()
        if row and row["count"]>=12:
            raise Problem("Too many attempts. Try again in 10 minutes.",429)
        db.execute("""INSERT INTO login_attempts VALUES (?,1,?)
                      ON CONFLICT(key) DO UPDATE SET count=count+1""",(attempt,stamp()))
        found = db.execute("""SELECT i.customer_id FROM portal_invites i JOIN customers c ON c.id=i.customer_id
                              WHERE i.token=? AND i.expires>? AND c.archived=0""",(digest(code),stamp())).fetchone()
        if found:
            token, csrf = secrets.token_urlsafe(32),secrets.token_urlsafe(32)
            expiry = (now()+timedelta(seconds=SESSION_SECONDS)).isoformat(timespec="microseconds")
            db.execute("DELETE FROM portal_invites WHERE token=?",(digest(code),))
            db.execute("DELETE FROM portal_sessions WHERE expires<=?",(stamp(),))
            db.execute("INSERT INTO portal_sessions VALUES (?,?,?,?)",(digest(token),found["customer_id"],csrf,expiry))
            db.execute("DELETE FROM login_attempts WHERE key=?",(attempt,))
            return token
    raise Problem("This access code is invalid, already used or expired. Ask the business for a new code.",400)


def page(request, info=None, error="", status=200):
    settings = config(request)
    with connect(settings) as db:
        business = orders.setting(db,"business")
    csrf = info["csrf"] if info else secrets.token_urlsafe(32)
    reply = templates.TemplateResponse(request,"customer.html",{
        "customer":info,"business":business,"csrf":csrf,"error":error,"voice_ready":settings.voice_ready
    },status_code=status)
    if not info:
        auth.cookie(reply,request,FORM_COOKIE,csrf,600)
    return reply


@router.get("/customer")
def portal(request:Request):
    return page(request,identity(request))


@router.post("/customer/access")
def access(request: Request,code: Annotated[str,Form(max_length=90)],csrf: Annotated[str,Form(max_length=120)]):
    if not csrf or not hmac.compare_digest(request.cookies.get(FORM_COOKIE,""),csrf):
        return page(request,error="The entry form expired. Enter your access code again.",status=403)
    try:
        token = customer_login(config(request),code.strip(),request.client.host if request.client else "unknown")
    except Problem as exc:
        return page(request,error=str(exc),status=exc.status)
    response = RedirectResponse("/customer",303)
    auth.cookie(response,request,COOKIE,token,SESSION_SECONDS)
    response.delete_cookie(FORM_COOKIE)
    return response


@router.post("/api/customer/logout")
def logout(request:Request,info:Customer):
    with connect(config(request),True) as db:
        db.execute("DELETE FROM portal_sessions WHERE token=?",(digest(request.cookies[COOKIE]),))
    response = JSONResponse({"ok":True})
    response.delete_cookie(COOKIE)
    return response


def public_order(order):
    status = order["status"]
    if status=="Archived":
        status = "Delivered" if order["delivered_at"] else "Closed"
    return {key:order[key] for key in ("id","number","due","delivered_at","balance","paid")} | {
        "status":status,"total":order["quote"]["total"],
        "items":[{"product":line["product"],"quantity":line["quantity"],"unit":line["unit"]} for line in order["quote"]["lines"]],
    }


def public_draft(db, view):
    draft = view["draft"]
    items = []
    for item in draft["items"]:
        product = db.execute("SELECT name FROM products WHERE id=?",(item["product_id"],)).fetchone()
        items.append({"product":product["name"] if product else None,"quantity":item["quantity"],
                      "specs":{key:value for key,value in item["specs"].items() if value is not None}})
    return {"id":view["id"],"version":view["version"],"items":items,"due":draft["due"],"notes":draft["notes"],
            "missing":view["review"]["missing"],"before":view["before"]["number"] if view["before"] else None,
            "can_submit":bool(not view["question"] and all(item["product"] and item["quantity"] for item in items))}


@router.get("/api/customer/account")
def account(request:Request,info:Customer):
    with connect(config(request)) as db:
        listing = orders.order_list(db,customer_id=info["id"],limit=100)
        mine = customer_owner(info)
        requests = [dict(row) for row in db.execute("""SELECT d.id,d.state,d.submitted,o.number
                    FROM drafts d LEFT JOIN orders o ON d.committed_order=o.id
                    WHERE (d.owner=? OR d.customer_id=? AND d.owner LIKE 'telegram:%')
                    AND d.submitted IS NOT NULL ORDER BY d.id DESC LIMIT 100""",(mine,info["id"]))]
        active = db.execute("SELECT * FROM drafts WHERE owner=? AND state IN ('Draft','Quoted') ORDER BY id DESC LIMIT 1",(mine,)).fetchone()
        draft = public_draft(db,orders.draft_view(db,active)) if active else None
    return {"name":info["name"],"orders":[public_order(row) for row in listing],"requests":requests,"active":draft}


@router.post("/api/customer/agent")
def intake(request:Request,payload:Message,info:Customer):
    settings = config(request)
    mine = customer_owner(info)
    if payload.draft_id:
        with connect(settings) as db:
            row = orders.draft_row(db,payload.draft_id,mine)
            if row["state"] not in ("Draft","Quoted"):
                raise Problem("This request is already closed or submitted. Start a new request.",409)
    context = Context(settings,mine,info["id"],draft_id=payload.draft_id,version=payload.version)
    result = run_intake(context,payload.text,payload.source)
    if "view" in result:
        with connect(settings) as db:
            view = public_draft(db,result["view"])
        reply = result["reply"]
        if not view["missing"] and not result["view"]["question"]:
            reply = "Your request is ready to review and send to the business."
        return {"reply":reply,"draft":view,"language":result["language"],"choices":result.get("choices",[])}
    return {"reply":result["reply"],"language":result["language"]}


@router.post("/api/customer/drafts/{draft_id}/submit")
def submit(draft_id:int,request:Request,version:Version,info:Customer):
    mine = customer_owner(info)
    with connect(config(request),True) as db:
        row = orders.draft_row(db,draft_id,mine)
        if row["submitted"] and row["state"] in ("Pending","Committed"):
            return {"id":draft_id,"state":row["state"]}
        check_version(row,version.version)
        if row["state"] not in ("Draft","Quoted") or row["customer_id"]!=info["id"]:
            raise Problem("This request cannot be submitted.",409)
        draft = Draft.model_validate_json(row["data"])
        view = public_draft(db,orders.draft_view(db,row))
        if not view["can_submit"]:
            raise Problem("Confirm the print product and quantity before sending your request.")
        if draft.discount!=Decimal(0) or draft.advance!=Decimal(0):
            raise Problem("Ask the business to finalize pricing and payments.")
        moment = stamp()
        db.execute("UPDATE drafts SET state='Pending',submitted=?,updated=?,version=version+1 WHERE id=?",(moment,moment,draft_id))
        audit(db,"Customer portal","Print request submitted",f"Draft #{draft_id}")
    return {"id":draft_id,"state":"Pending"}


@router.post("/api/customer/drafts/{draft_id}/discard")
def discard(draft_id:int,request:Request,version:Version,info:Customer):
    with connect(config(request),True) as db:
        row = orders.draft_row(db,draft_id,customer_owner(info))
        check_version(row,version.version)
        if row["state"] not in ("Draft","Quoted"):
            raise Problem("Contact the business about a request you already submitted.",409)
        db.execute("UPDATE drafts SET state='Discarded',updated=?,version=version+1 WHERE id=?",(stamp(),draft_id))
    return {"ok":True}


@router.post("/api/customer/transcribe")
async def speech(request:Request,info:Customer,file:Annotated[UploadFile,File()],language:Annotated[str,Form()]="en"):
    raw = await file.read(AUDIO_LIMIT+1)
    await file.close()
    return await run_in_threadpool(transcribe,config(request),raw,language)


@router.get("/customer/orders/{order_id}/confirmation.pdf")
@router.get("/customer/orders/{order_id}/status.pdf")
def confirmation(request:Request,order_id:int,info:Customer):
    with connect(config(request)) as db:
        get(db,"SELECT id FROM orders WHERE id=? AND customer_id=?",(order_id,info["id"]),"Order not found.")
        order = orders.order_base(db,order_id)
        order["business"] = orders.setting(db,"business")
    if order["status"]=="Archived":
        order["status"] = "Delivered" if order.get("delivered_at") else "Cancelled"
    kind = "confirmation" if order["status"]=="Confirmed" else "status"
    name = filename(kind,order["number"]) if kind=="confirmation" else status_filename(order)
    return Response(document(order,kind),media_type="application/pdf",
                    headers={"Content-Disposition":f'inline; filename="{name}"'})
