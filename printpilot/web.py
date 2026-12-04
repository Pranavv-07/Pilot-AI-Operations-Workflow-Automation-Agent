import asyncio
import hmac
import secrets
import sqlite3
from contextlib import asynccontextmanager, suppress
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import Body, Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import auth, catalog, orders, portal, reservations, whatsapp
from .agent import Context, run_intake
from .automation import run_automations
from .config import Settings, now, today
from .db import PASSWORDS, Problem, audit, check_version, connect, digest, dump, get, init, load, stamp
from .documents import TITLES, document, filename
from .files import ART_LIMIT, artwork_file
from .integrations import run_outbox
from .models import Admin, AdminEdit, Approval, AutomationConfig, Business, Customer, CustomerApprovalDecision, CustomerUpdate, Draft, DraftEdit, IntegrationConfig, Message, Model, NotificationRequest, Payment, Product, Rate, ResetPassword, Stock, Transition, Version
from .speech import AUDIO_LIMIT, transcribe

APP_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=APP_DIR/"templates")
TABLE_MODELS = {"customers":Customer,"products":Product,"rates":Rate,"stock":Stock}


class CatalogEdit(Version):
    data: dict


class Reverse(Version):
    note: str = Field(min_length=1,max_length=500)


class Archive(Version):
    restore: bool = False


def state(request):
    return request.app.state.settings


def user(request: Request):
    info = auth.session(state(request),request.cookies.get(auth.COOKIE))
    if not info:
        raise Problem("Sign in to PrintPilot AI.",401)
    if request.method not in ("GET","HEAD","OPTIONS"):
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),info["csrf"]):
            raise Problem("Security token expired. Reload the page before trying again.",403)
    return info


User = Annotated[dict,Depends(user)]


def actor(info):
    return info["username"]


def owner(info):
    return f"admin:{info['id']}"


def response_pdf(data,kind,number):
    return Response(data,media_type="application/pdf",headers={"Content-Disposition":f'inline; filename="{filename(kind,number)}"'})


def create_app(settings=None):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(init,settings)
        workers = []
        providers = settings.providers
        if any(providers[k] for k in ("telegram","whatsapp","email","sheets")):
            workers.append(asyncio.create_task(run_outbox(settings)))
        if providers["telegram"] or providers["email"]:
            workers.append(asyncio.create_task(run_automations(settings)))
        try:
            yield
        finally:
            for worker in workers:
                worker.cancel()
            for worker in workers:
                with suppress(asyncio.CancelledError):
                    await worker

    app = FastAPI(title="PrintPilot AI",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.settings = settings
    app.mount("/static",StaticFiles(directory=APP_DIR/"static"),name="static")
    app.include_router(portal.router)

    @app.middleware("http")
    async def headers(request, call_next):
        limit = 13*1024*1024 if request.url.path.endswith("/artwork") else 9*1024*1024 if request.url.path.endswith("/transcribe") else 256*1024
        size = request.headers.get("content-length","")
        if size.isdigit() and int(size)>limit:
            return JSONResponse({"detail":"Request exceeds the allowed upload size."},413)
        # Also enforce a streaming limit for requests without Content-Length.
        receive = request._receive
        received = 0
        async def bounded_receive():
            nonlocal received
            message = await receive()
            received += len(message.get("body",b""))
            if received>limit:
                from starlette.exceptions import HTTPException
                raise HTTPException(413,"Request exceeds the allowed upload size.")
            return message
        request._receive = bounded_receive
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'"
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(Problem)
    async def problem(request,exc):
        if exc.status==401 and not request.url.path.startswith("/api/"):
            return RedirectResponse("/customer" if request.url.path.startswith("/customer/") else "/login",303)
        return JSONResponse({"detail":str(exc)},exc.status)

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity(request,exc):
        return JSONResponse({"detail":"This change conflicts with an existing record or reference."},409)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation(request,exc):
        details = [".".join(str(part) for part in error["loc"] if part!="body")+": "+error["msg"] for error in exc.errors()[:4]]
        return JSONResponse({"detail":" · ".join(details)},422)

    def login_view(request,error="",status=200):
        key = secrets.token_urlsafe(32)
        reply = templates.TemplateResponse(request,"login.html",{"csrf":key,"demo":settings.demo_mode,"error":error},status_code=status)
        auth.cookie(reply,request,auth.LOGIN_COOKIE,key,600)
        return reply

    @app.get("/login")
    def login_screen(request: Request):
        if auth.session(settings,request.cookies.get(auth.COOKIE)):
            return RedirectResponse("/",303)
        return login_view(request)

    @app.post("/login")
    def login_post(request: Request, username: Annotated[str,Form(max_length=40)],
                   password: Annotated[str,Form(max_length=128)], csrf: Annotated[str,Form(max_length=120)]):
        if not csrf or not hmac.compare_digest(request.cookies.get(auth.LOGIN_COOKIE,""),csrf):
            return login_view(request,"Sign-in form expired. Try again.",403)
        try:
            token,expiry = auth.login(settings,username.strip(),password,request.client.host if request.client else "unknown")
        except Problem as exc:
            return login_view(request,str(exc),exc.status)
        response = RedirectResponse("/",303)
        auth.cookie(response,request,auth.COOKIE,token,expiry)
        response.delete_cookie(auth.LOGIN_COOKIE)
        return response

    @app.post("/api/logout")
    def logout(request: Request, info: User):
        with connect(settings,True) as db:
            db.execute("DELETE FROM sessions WHERE token=?", (digest(request.cookies[auth.COOKIE]),))
            audit(db,actor(info),"Signed out","authentication")
        response = JSONResponse({"ok":True})
        response.delete_cookie(auth.COOKIE)
        return response

    @app.get("/")
    @app.get("/desk")
    @app.get("/orders")
    @app.get("/orders/{order_id:int}")
    @app.get("/customers")
    @app.get("/settings")
    def shell(request: Request, info: User):
        with connect(settings) as db:
            business = orders.setting(db,"business")
        return templates.TemplateResponse(request,"app.html",{"user":info,"business":business,"demo":settings.demo_mode,"date":today(),"voice_ready":settings.voice_ready})

    @app.get("/api/overview")
    def overview(info: User):
        with connect(settings) as db:
            return orders.overview(db)

    @app.get("/api/catalog")
    def all_catalog(info: User):
        with connect(settings) as db:
            records = {table:catalog.list_records(db,table) for table in TABLE_MODELS}
            linked = {row[0] for row in db.execute("SELECT customer_id FROM whatsapp_links WHERE business_id=?",
                                                  (settings.whatsapp_phone_number_id,))}
            return {**records, "whatsapp_ready":settings.providers["whatsapp"], "whatsapp_customers":sorted(linked)}

    @app.get("/api/purchase-suggestions")
    def purchase_suggestions(info: User):
        with connect(settings) as db:
            return reservations.purchase_suggestions(db)

    @app.post("/api/catalog/{table}")
    def create_record(table: str, info: User, payload: Annotated[dict,Body()]):
        if table not in TABLE_MODELS:
            raise Problem("Unknown record type.",404)
        data = TABLE_MODELS[table].model_validate(payload)
        with connect(settings,True) as db:
            return catalog.save_record(db,table,data,actor(info))

    @app.put("/api/catalog/{table}/{record_id}")
    def update_record(table: str, record_id: int, change: CatalogEdit, info: User):
        if table not in TABLE_MODELS:
            raise Problem("Unknown record type.",404)
        if table == "customers":
            updated = CustomerUpdate.model_validate({**change.data,"version":change.version})
            data = Customer.model_validate(updated.model_dump(exclude={"version"}))
        else:
            data = TABLE_MODELS[table].model_validate(change.data)
        with connect(settings,True) as db:
            saved = catalog.save_record(db,table,data,actor(info),record_id,change.version)
            if table=="stock":
                orders.refresh_stock_views(db,settings,record_id,saved["version"])
            return saved

    @app.post("/api/catalog/{table}/{record_id}/archive")
    def archive_record(table: str,record_id: int,change: Archive,info: User):
        if table not in TABLE_MODELS:
            raise Problem("Unknown record type.",404)
        with connect(settings,True) as db:
            catalog.archive_record(db,table,record_id,change.version,actor(info),change.restore)
            if table=="stock":
                orders.refresh_stock_views(db,settings,record_id,change.version+1)
        return {"ok":True}

    @app.post("/api/customers/{customer_id}/link")
    def link_code(customer_id: int, info: User):
        code = secrets.token_urlsafe(9)
        expires = (now()+timedelta(minutes=15)).isoformat(timespec="microseconds")
        with connect(settings,True) as db:
            get(db,"SELECT id FROM customers WHERE id=? AND archived=0",(customer_id,))
            db.execute("DELETE FROM link_codes WHERE expires<?",(stamp(),))
            db.execute("INSERT INTO link_codes(code,customer_id,expires) VALUES (?,?,?)",(digest(code),customer_id,expires))
            audit(db,actor(info),"Telegram link code issued",f"customers #{customer_id}")
        return {"code":code,"expires":expires}

    @app.post("/api/customers/{customer_id}/portal-invite")
    def portal_invite(customer_id:int,info:User):
        with connect(settings,True) as db:
            return portal.new_invite(db,customer_id,actor(info))

    @app.post("/api/customers/{customer_id}/whatsapp-link")
    def whatsapp_link(customer_id: int, info: User):
        if not settings.providers["whatsapp"]:
            raise Problem("Configure the WhatsApp Cloud API settings first.")
        with connect(settings, True) as db:
            return whatsapp.issue_code(db, settings, customer_id, actor(info))

    @app.delete("/api/customers/{customer_id}/whatsapp-link")
    def whatsapp_unlink(customer_id: int, info: User):
        with connect(settings, True) as db:
            get(db, "SELECT id FROM customers WHERE id=?", (customer_id,))
            whatsapp.disconnect(db, settings.whatsapp_phone_number_id, customer_id, actor(info))
        return {"ok":True}

    @app.get("/webhooks/whatsapp")
    def whatsapp_verify(request: Request):
        if not settings.providers["whatsapp"]:
            raise Problem("Webhook unavailable.", 404)
        query = request.query_params
        expected = settings.whatsapp_verify_token.get_secret_value()
        challenge = query.get("hub.challenge", "")
        if (query.get("hub.mode") != "subscribe" or not challenge.isascii() or not challenge.isdecimal()
                or len(challenge) > 64 or not hmac.compare_digest(query.get("hub.verify_token", "").encode(), expected.encode())):
            raise Problem("Webhook verification failed.", 403)
        return PlainTextResponse(challenge)

    @app.post("/webhooks/whatsapp")
    async def whatsapp_incoming(request: Request):
        if not settings.providers["whatsapp"]:
            raise Problem("Webhook unavailable.", 404)
        raw = await request.body()
        if not whatsapp.authenticate_webhook(settings, raw, request.headers.get("x-hub-signature-256", "")):
            raise Problem("Webhook signature verification failed.", 403)
        try:
            await run_in_threadpool(whatsapp.receive, settings, raw)
        except ValidationError:
            raise Problem("Invalid WhatsApp webhook payload.") from None
        return Response(status_code=200)

    @app.get("/api/settings")
    def settings_view(info: User):
        with connect(settings) as db:
            data = {
                "business":orders.setting(db,"business"),
                "integrations":orders.setting(db,"integrations"),
                "automation":orders.setting(db,"automation"),
                "briefings":[dict(row) for row in db.execute("SELECT * FROM owner_briefings ORDER BY day DESC LIMIT 7")],
                "admins":[dict(row) for row in db.execute("SELECT id,username,active,version FROM admins ORDER BY username")],
                "activity":[dict(row) for row in db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 120")],
                "outbox":[dict(row) for row in db.execute("""SELECT outbox.id,orders.number,channel,kind,state,attempts,detail,outbox.updated
                                     FROM outbox JOIN orders ON order_id=orders.id ORDER BY outbox.id DESC LIMIT 100""")],
            }
        return {**data,"providers":settings.providers,"cookie_secure":settings.cookie_secure,"current_admin":info["id"]}

    @app.put("/api/settings/{key}")
    def settings_edit(key: str, payload: CatalogEdit,info: User):
        types = {"business":Business,"integrations":IntegrationConfig,"automation":AutomationConfig}
        if key not in types:
            raise Problem("Setting not found.",404)
        change = types[key].model_validate(payload.data)
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM settings WHERE key=?", (key,))
            check_version(row,payload.version)
            db.execute("UPDATE settings SET data=?,version=version+1 WHERE key=?", (change.model_dump_json(),key))
            audit(db,actor(info),"Settings updated",key,", ".join(k for k,v in change.model_dump().items() if load(row["data"]).get(k)!=v))
        return {"ok":True}

    @app.post("/api/admins")
    def admin_create(payload: Admin,info: User):
        hashed = PASSWORDS.hash(payload.password)
        with connect(settings,True) as db:
            admin_id = db.execute("INSERT INTO admins(username,password_hash) VALUES (?,?)",(payload.username,hashed)).lastrowid
            audit(db,actor(info),"Admin created",f"admin #{admin_id}",payload.username)
        return {"id":admin_id}

    def admin_guard(db,admin_id,version,deactivate):
        row = get(db,"SELECT id,username,active,version FROM admins WHERE id=?",(admin_id,))
        check_version(row,version)
        if deactivate and row["active"] and db.execute("SELECT count(*) FROM admins WHERE active=1").fetchone()[0]<2:
            raise Problem("Keep at least one active admin.")
        return row

    @app.put("/api/admins/{admin_id}")
    def admin_edit(admin_id: int,payload: AdminEdit,info: User):
        with connect(settings,True) as db:
            admin_guard(db,admin_id,payload.version,not payload.active)
            db.execute("UPDATE admins SET username=?,active=?,version=version+1 WHERE id=?",(payload.username,int(payload.active),admin_id))
            if not payload.active:
                db.execute("DELETE FROM sessions WHERE admin_id=?",(admin_id,))
            audit(db,actor(info),"Admin updated",f"admin #{admin_id}",payload.username)
        return {"ok":True}

    @app.post("/api/admins/{admin_id}/password")
    def admin_password(admin_id: int,payload: ResetPassword,info: User):
        hashed = PASSWORDS.hash(payload.password)
        with connect(settings,True) as db:
            admin_guard(db,admin_id,payload.version,False)
            db.execute("UPDATE admins SET password_hash=?,version=version+1 WHERE id=?",(hashed,admin_id))
            db.execute("DELETE FROM sessions WHERE admin_id=?",(admin_id,))
            audit(db,actor(info),"Admin password reset",f"admin #{admin_id}")
        return {"ok":True}

    @app.delete("/api/admins/{admin_id}")
    def admin_delete(admin_id: int,payload: Version,info: User):
        with connect(settings,True) as db:
            admin_guard(db,admin_id,payload.version,True)
            db.execute("DELETE FROM admins WHERE id=?",(admin_id,))
            audit(db,actor(info),"Admin deleted",f"admin #{admin_id}")
        return {"ok":True}

    @app.get("/api/drafts")
    def drafts(info: User):
        with connect(settings) as db:
            return [dict(row) for row in db.execute("""SELECT d.id,d.state,d.updated,c.name AS customer,d.target_order FROM drafts d
                    LEFT JOIN customers c ON c.id=d.customer_id WHERE (owner=? AND d.state IN ('Draft','Quoted')) OR d.state='Pending'
                    ORDER BY d.updated DESC LIMIT 100""", (owner(info),))]

    @app.post("/api/drafts")
    def draft_new(payload: Draft,info: User):
        with connect(settings,True) as db:
            return orders.persist_draft(db,owner(info),payload)

    @app.get("/api/drafts/{draft_id}")
    def draft_get(draft_id: int,info: User):
        with connect(settings) as db:
            return orders.draft_view(db,orders.draft_row(db,draft_id,owner(info)))

    @app.put("/api/drafts/{draft_id}")
    def draft_update(draft_id: int,payload: DraftEdit,info: User):
        with connect(settings,True) as db:
            row = orders.draft_row(db,draft_id,owner(info))
            check_version(row,payload.version)
            return orders.persist_draft(db,owner(info),payload.draft,row)

    @app.post("/api/drafts/{draft_id}/discard")
    def draft_discard(draft_id: int,payload: Version,info: User):
        with connect(settings,True) as db:
            row = orders.draft_row(db,draft_id,owner(info))
            check_version(row,payload.version)
            if row["state"] not in ("Draft","Quoted","Pending"):
                raise Problem("This draft is closed.")
            db.execute("UPDATE drafts SET state='Discarded',version=version+1,updated=? WHERE id=?",(stamp(),draft_id))
            audit(db,actor(info),"Draft discarded",f"Draft #{draft_id}")
        return {"ok":True}

    @app.post("/api/drafts/{draft_id}/confirm")
    def draft_confirm(draft_id: int,payload: Version,info: User):
        with connect(settings,True) as db:
            oid, created = orders.commit_draft(db,settings,owner(info),actor(info),draft_id,payload.version)
            return {"order":orders.order_base(db,oid),"created":created}

    @app.get("/api/drafts/{draft_id}/quotation.pdf")
    def draft_quote(draft_id: int,info: User):
        with connect(settings) as db:
            view = orders.draft_view(db,orders.draft_row(db,draft_id,owner(info)))
            if not view["review"]["quote"]:
                raise Problem("Complete the draft to generate a quotation.")
            order = {"number":f"DRAFT-{draft_id}-V{view['version']}","customer":view["review"]["customer"],"due":view["draft"]["due"],
                     "draft":view["draft"],"quote":view["review"]["quote"],"business":orders.setting(db,"business")}
        return response_pdf(document(order,"quotation"),"quotation",order["number"])

    @app.post("/api/agent")
    def agent(payload: Message,info: User):
        context = Context(settings,owner(info),draft_id=payload.draft_id,version=payload.version)
        return run_intake(context,payload.text,payload.source)

    @app.post("/api/transcribe")
    async def speech(info: User,file: Annotated[UploadFile,File()],language: Annotated[str,Form()] = "en"):
        raw = await file.read(AUDIO_LIMIT+1)
        await file.close()
        return await run_in_threadpool(transcribe,settings,raw,language)

    @app.get("/api/orders")
    def list_orders(info: User,q: str="",status: str=""):
        with connect(settings) as db:
            return orders.order_list(db,query=q[:120],statuses=(status,) if status else None)

    @app.get("/api/orders/{order_id}")
    def order_detail(order_id: int,info: User):
        with connect(settings) as db:
            return orders.details(db,order_id)

    @app.post("/api/orders/{order_id}/amend")
    def amend(order_id: int,payload: Version,info: User):
        with connect(settings,True) as db:
            order = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(order,payload.version)
            if order["status"]!="Confirmed":
                raise Problem("Only orders awaiting production can be amended.")
            draft = Draft.model_validate_json(order["data"])
            return orders.persist_draft(db,owner(info),draft,target=order_id,target_version=order["version"])

    @app.post("/api/orders/{order_id}/status")
    def status(order_id:int,payload:Transition,info:User):
        with connect(settings,True) as db:
            orders.transition(db,settings,order_id,payload,actor(info))
        return {"ok":True}

    @app.post("/api/orders/{order_id}/payments")
    def pay(order_id:int,payload:Payment,info:User):
        with connect(settings,True) as db:
            pid = orders.modify_payment(db,settings,order_id,payload.version,actor(info),payment=payload)
        return {"id":pid}

    @app.post("/api/orders/{order_id}/payments/{payment_id}/reverse")
    def reverse(order_id:int,payment_id:int,payload:Reverse,info:User):
        with connect(settings,True) as db:
            pid = orders.modify_payment(db,settings,order_id,payload.version,actor(info),reverse=payment_id,note=payload.note)
        return {"id":pid}

    @app.post("/api/orders/{order_id}/artwork")
    async def artwork_add(order_id:int,info:User,file: Annotated[UploadFile,File()],version: Annotated[int,Form()]):
        raw = await file.read(ART_LIMIT+1)
        name = file.filename
        await file.close()

        def store():
            with connect(settings) as db:
                row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
                check_version(row,version)
                if row["status"]!="Confirmed":
                    raise Problem("Artwork can be updated while awaiting production.")
            asset = artwork_file(settings,raw,name)
            try:
                with connect(settings,True) as db:
                    row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
                    check_version(row,version)
                    aid = db.execute("""INSERT INTO artwork(order_id,original_name,file_key,mime,width,height,preview,created)
                                     VALUES (?,?,?,?,?,?,?,?)""",(order_id,*asset.values(),stamp())).lastrowid
                    db.execute("UPDATE approvals SET revoked=? WHERE order_id=? AND revoked IS NULL",(stamp(),order_id))
                    orders.invalidate_submissions(db,order_id)
                    db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order_id))
                    audit(db,actor(info),"Artwork uploaded",row["number"],f"Version #{aid} · {asset['original_name']}")
                    orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
                return {"id":aid}
            except BaseException:
                key = settings.uploads/asset["file_key"]
                key.unlink(missing_ok=True)
                key.with_suffix(".jpg").unlink(missing_ok=True)
                raise
        return await run_in_threadpool(store)

    @app.get("/artwork/{art_id}")
    @app.get("/artwork/{art_id}/{mode}")
    def artwork_download(art_id:int,info:User,mode:str="original"):
        with connect(settings) as db:
            row = get(db,"SELECT * FROM artwork WHERE id=?",(art_id,))
        path = settings.uploads/row["file_key"]
        if mode=="preview" and row["preview"]:
            return FileResponse(path.with_suffix(".jpg"),media_type="image/jpeg")
        if mode!="original":
            raise Problem("No preview is available.",404)
        return FileResponse(path,media_type=row["mime"],filename=row["original_name"])

    @app.post("/api/orders/{order_id}/artwork/{art_id}/archive")
    def artwork_archive(order_id:int,art_id:int,payload:Archive,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(row,payload.version)
            if row["status"]!="Confirmed":
                raise Problem("Artwork versions are locked after production release.")
            get(db,"SELECT id FROM artwork WHERE id=? AND order_id=?",(art_id,order_id))
            if not payload.restore:
                db.execute("UPDATE approvals SET revoked=? WHERE artwork_id=? AND revoked IS NULL",(stamp(),art_id))
            db.execute("UPDATE artwork SET archived=? WHERE id=?",(int(not payload.restore),art_id))
            orders.invalidate_submissions(db,order_id)
            db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order_id))
            audit(db,actor(info),"Artwork restored" if payload.restore else "Artwork archived",row["number"],f"Version #{art_id}")
            orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
        return {"ok":True}

    @app.post("/api/orders/{order_id}/artwork/request-approval")
    def request_approval(order_id:int,payload:Version,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(row,payload.version)
            if row["status"]!="Confirmed":
                raise Problem("Only confirmed orders awaiting production can request artwork approval.")
            art = orders.artwork_check(db,order_id,Draft.model_validate_json(row["data"]))
            if art["state"]!="Uploaded":
                raise Problem("Upload an artwork version before marking it awaiting approval.")
            db.execute("UPDATE artwork SET approval_requested=? WHERE id=?",(stamp(),art["current"]["id"]))
            db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order_id))
            audit(db,actor(info),"Artwork marked awaiting approval",row["number"],f"Artwork #{art['current']['id']}")
            orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
        return {"ok":True}

    @app.post("/api/orders/{order_id}/approvals")
    def approve(order_id:int,payload:Approval,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(row,payload.version)
            aid = orders.record_approval(db,row,payload.note,actor(info))
            orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
        return {"id":aid}

    @app.post("/api/orders/{order_id}/customer-approvals/{submission_id}")
    def review_submission(order_id:int,submission_id:int,payload:CustomerApprovalDecision,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(row,payload.version)
            submission = get(db,"SELECT * FROM customer_approvals WHERE id=? AND order_id=? AND decision IS NULL",(submission_id,order_id))
            if payload.accept:
                orders.record_approval(db,row,payload.note,actor(info),submission)
                orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
            else:
                db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order_id))
                audit(db,actor(info),"Customer submission declined",row["number"],payload.note)
            db.execute("UPDATE customer_approvals SET decision=?,decided_at=?,reviewed_by=? WHERE id=?",
                       ("Accepted" if payload.accept else "Declined",stamp(),actor(info),submission_id))
        return {"ok":True}

    @app.post("/api/orders/{order_id}/approvals/{approval_id}/revoke")
    def revoke(order_id:int,approval_id:int,payload:Approval,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            check_version(row,payload.version)
            if row["status"]!="Confirmed":
                raise Problem("Approvals are locked after production release.")
            get(db,"SELECT id FROM approvals WHERE id=? AND order_id=? AND revoked IS NULL",(approval_id,order_id))
            db.execute("UPDATE approvals SET revoked=? WHERE id=?",(stamp(),approval_id))
            db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order_id))
            audit(db,actor(info),"Approval revoked",row["number"],f"Approval #{approval_id} · {payload.note}")
            orders.queue_enabled(db,settings,orders.order_base(db,order_id),sync_only=True)
        return {"ok":True}

    @app.get("/orders/{order_id}/document/{kind}.pdf")
    def order_pdf(order_id:int,kind:str,info:User,revision:int|None=None,payment_id:int|None=None):
        if kind not in TITLES:
            raise Problem("Document not found.",404)
        with connect(settings) as db:
            order = orders.order_base(db,order_id)
            order["business"] = orders.setting(db,"business")
            payment = None
            if kind=="production":
                order = load(get(db,"SELECT data FROM production WHERE order_id=?", (order_id,), "Release production before downloading the card.")["data"])
            elif kind=="payment":
                payment = dict(get(db,"SELECT * FROM payments WHERE id=? AND order_id=?",(payment_id,order_id)))
            elif revision or kind=="quotation":
                if not revision:
                    revision = db.execute("SELECT max(revision) FROM order_revisions WHERE order_id=?", (order_id,)).fetchone()[0]
                order = load(get(db,"SELECT data FROM order_revisions WHERE order_id=? AND revision=?", (order_id,revision))["data"])
        return response_pdf(document(order,kind,payment),kind,order["number"])

    @app.get("/orders/{order_id}/print")
    def production_print(request:Request,order_id:int,info:User):
        with connect(settings) as db:
            order = load(get(db,"SELECT data FROM production WHERE order_id=?", (order_id,), "Release production before opening the card.")["data"])
        return templates.TemplateResponse(request,"print.html",{"order":order})

    @app.post("/api/notifications")
    def notification(payload:NotificationRequest,info:User):
        if not settings.providers[payload.channel]:
            raise Problem("Configure this provider before queuing a delivery.")
        with connect(settings,True) as db:
            order = orders.order_base(db,payload.order_id)
            order["business"] = orders.setting(db,"business")
            if payload.kind=="reminder" and (payload.channel=="sheets" or Decimal(order["balance"])<=0):
                raise Problem("A payment reminder requires an outstanding balance and a message channel.")
            if payload.channel!="sheets" and (order["status"] in ("Cancelled","Archived") or payload.kind=="confirmation" and order["status"]!="Confirmed"):
                raise Problem("This order status does not allow that notification.")
            orders.queue(db,order,payload.kind,payload.channel)
            audit(db,actor(info),"Delivery requested",order["number"],f"{payload.channel} · {payload.kind}")
        return {"ok":True}

    @app.post("/api/sheets/sync")
    def sync_sheet(info:User):
        if not settings.providers["sheets"]:
            raise Problem("Connect Google Sheets before synchronizing.")
        with connect(settings,True) as db:
            if not orders.setting(db,"integrations")["sheets"]:
                raise Problem("Enable Google Sheets in delivery preferences first.")
            issued = orders.order_list(db,limit=None)
            for order in issued:
                orders.queue(db,order,channel="sheets")
                db.execute("""UPDATE outbox SET state='Queued',detail='',updated=?
                              WHERE order_id=? AND revision=? AND channel='sheets' AND kind='confirmation'
                              AND state IN ('Sent','Failed','Skipped')""",
                           (stamp(),order["id"],order["version"]))
            audit(db,actor(info),"Sheets refresh queued","integrations",f"{len(issued)} orders")
        return {"orders":len(issued)}

    @app.post("/api/outbox/{job_id}/retry")
    def retry(job_id:int,info:User):
        with connect(settings,True) as db:
            row = get(db,"SELECT * FROM outbox WHERE id=? AND state IN ('Failed','Skipped')",(job_id,),"Only failed or skipped deliveries can be retried.")
            if not settings.providers[row["channel"]] or not orders.setting(db,"integrations")[row["channel"]]:
                raise Problem("Enable and configure the provider before retrying.")
            db.execute("UPDATE outbox SET state='Queued',detail='',updated=? WHERE id=?",(stamp(),job_id))
            audit(db,actor(info),"Delivery queued for retry",f"Delivery #{job_id}",row["channel"])
        return {"ok":True}

    return app


app = create_app()
