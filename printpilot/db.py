import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import timedelta

from argon2 import PasswordHasher

from .config import now, today
from .models import AutomationConfig, Business, Draft, IntegrationConfig

PASSWORDS = PasswordHasher()
SCHEMA = """
CREATE TABLE admins(id INTEGER PRIMARY KEY, username TEXT COLLATE NOCASE UNIQUE NOT NULL, password_hash TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE sessions(token TEXT PRIMARY KEY, admin_id INTEGER NOT NULL REFERENCES admins ON DELETE CASCADE, csrf TEXT NOT NULL, expires TEXT NOT NULL);
CREATE INDEX sessions_expiry ON sessions(expires);
CREATE TABLE login_attempts(key TEXT PRIMARY KEY, count INTEGER NOT NULL, start TEXT NOT NULL);
CREATE TABLE settings(key TEXT PRIMARY KEY, data TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, data TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1);
CREATE INDEX customers_name ON customers(name);
CREATE TABLE stock(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, data TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, data TEXT NOT NULL, stock_id INTEGER REFERENCES stock, archived INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1);
CREATE INDEX products_stock ON products(stock_id);
CREATE TABLE rates(id INTEGER PRIMARY KEY, product_id INTEGER NOT NULL REFERENCES products, data TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1);
CREATE INDEX rates_product ON rates(product_id, archived);
CREATE TABLE drafts(id INTEGER PRIMARY KEY, owner TEXT NOT NULL, customer_id INTEGER REFERENCES customers, data TEXT NOT NULL, source_order INTEGER REFERENCES orders, target_order INTEGER REFERENCES orders, target_version INTEGER, state TEXT NOT NULL DEFAULT 'Draft', version INTEGER NOT NULL DEFAULT 1, committed_order INTEGER REFERENCES orders, review TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX drafts_state ON drafts(state, updated);
CREATE TABLE orders(id INTEGER PRIMARY KEY, number TEXT NOT NULL UNIQUE, customer_id INTEGER NOT NULL REFERENCES customers, data TEXT NOT NULL, due TEXT NOT NULL, status TEXT NOT NULL, quote TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL, updated TEXT NOT NULL, chat_id INTEGER, reason TEXT NOT NULL DEFAULT '');
CREATE INDEX orders_customer ON orders(customer_id, id DESC);
CREATE INDEX orders_due ON orders(status, due);
CREATE TABLE order_items(order_id INTEGER NOT NULL REFERENCES orders, line INTEGER NOT NULL, product_id INTEGER NOT NULL REFERENCES products, data TEXT NOT NULL, PRIMARY KEY(order_id, line));
CREATE INDEX order_items_product ON order_items(product_id);
CREATE TABLE order_revisions(order_id INTEGER NOT NULL REFERENCES orders, revision INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY(order_id, revision));
CREATE TABLE sequences(year INTEGER PRIMARY KEY, counter INTEGER NOT NULL);
CREATE TABLE artwork(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders, original_name TEXT NOT NULL, file_key TEXT NOT NULL, mime TEXT NOT NULL, width INTEGER, height INTEGER, preview INTEGER NOT NULL, created TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE INDEX artwork_order ON artwork(order_id, id DESC);
CREATE TABLE approvals(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders, artwork_id INTEGER NOT NULL REFERENCES artwork, fingerprint TEXT NOT NULL, source TEXT NOT NULL, note TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL, revoked TEXT);
CREATE INDEX approvals_order ON approvals(order_id, id DESC);
CREATE TABLE payments(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders, amount TEXT NOT NULL, method TEXT NOT NULL, note TEXT NOT NULL, reverses INTEGER UNIQUE REFERENCES payments, actor TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX payments_order ON payments(order_id);
CREATE TABLE production(order_id INTEGER PRIMARY KEY REFERENCES orders, artwork_id INTEGER REFERENCES artwork, data TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE activity(id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, entity TEXT NOT NULL, details TEXT NOT NULL, created TEXT NOT NULL);
CREATE INDEX activity_entity ON activity(entity, id DESC);
CREATE TABLE telegram_links(chat_id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers, created TEXT NOT NULL);
CREATE TABLE link_codes(code TEXT PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers, expires TEXT NOT NULL, used TEXT);
CREATE TABLE bot_sessions(chat_id INTEGER PRIMARY KEY, draft_id INTEGER REFERENCES drafts, lang TEXT NOT NULL DEFAULT 'en', collecting INTEGER NOT NULL DEFAULT 0);
CREATE TABLE outbox(id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders, revision INTEGER NOT NULL, channel TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'Queued', attempts INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL, UNIQUE(order_id, revision, channel, kind));
CREATE INDEX outbox_state ON outbox(state, id);
"""


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def stamp():
    return now().isoformat(timespec="microseconds")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def load(value):
    return json.loads(value)


@contextmanager
def connect(settings, write=False):
    db = sqlite3.connect(settings.database, timeout=8, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=8000")
    try:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def audit(db, actor, action, entity, details=""):
    db.execute("INSERT INTO activity(actor,action,entity,details,created) VALUES (?,?,?,?,?)",
               (actor, action, entity, details, stamp()))


def get(db, sql, args=(), message="Record not found."):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise Problem(message, 404)
    return row


def check_version(row, version):
    if row["version"] != version:
        raise Problem("This record changed. Reload it and review the latest version.", 409)


def record(row):
    result = load(row["data"])
    result.update({key: row[key] for key in row.keys() if key != "data"})
    if isinstance(result.get("archived"), int):
        result["archived"] = bool(result["archived"])
    return result


def init(settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.uploads.mkdir(exist_ok=True)
    connection = sqlite3.connect(settings.database, timeout=8)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
    finally:
        connection.close()
    with connect(settings, True) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 8:
            raise RuntimeError("The database requires a newer PrintPilot AI version.")
        if version < 1:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("PRAGMA user_version=1")
        if version < 2:
            db.execute("CREATE INDEX drafts_owner ON drafts(owner, state, updated)")
            db.execute("PRAGMA user_version=2")
        if version < 3:
            db.execute("ALTER TABLE drafts ADD COLUMN question TEXT NOT NULL DEFAULT ''")
            db.execute("ALTER TABLE drafts ADD COLUMN repeat_pending INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE artwork ADD COLUMN approval_requested TEXT")
            db.execute("UPDATE artwork SET approval_requested=created")
            db.execute("PRAGMA user_version=3")
        if version < 4:
            db.execute("""CREATE TABLE customer_approvals(
                id INTEGER PRIMARY KEY,order_id INTEGER NOT NULL REFERENCES orders,artwork_id INTEGER NOT NULL REFERENCES artwork,
                fingerprint TEXT NOT NULL,chat_id INTEGER NOT NULL,created TEXT NOT NULL,
                decision TEXT,decided_at TEXT,reviewed_by TEXT
            )""")
            db.execute("CREATE INDEX customer_approvals_order ON customer_approvals(order_id,id DESC)")
            db.execute("""CREATE UNIQUE INDEX customer_approvals_open ON
                        customer_approvals(order_id,artwork_id,fingerprint,chat_id) WHERE decision IS NULL""")
            db.execute("PRAGMA user_version=4")
        if version < 5:
            db.execute("ALTER TABLE drafts ADD COLUMN comparison TEXT")
            db.execute("PRAGMA user_version=5")
        if version < 6:
            db.execute("""CREATE TABLE portal_invites(
                token TEXT PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers, expires TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE portal_sessions(
                token TEXT PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers,
                csrf TEXT NOT NULL, expires TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX portal_sessions_expiry ON portal_sessions(expires)")
            db.execute("ALTER TABLE drafts ADD COLUMN submitted TEXT")
            db.execute("UPDATE drafts SET submitted=updated WHERE state='Pending'")
            db.execute("ALTER TABLE orders ADD COLUMN delivered_at TEXT")
            db.execute("""UPDATE orders SET delivered_at=(SELECT max(created) FROM activity
                WHERE entity=orders.number AND action='Status changed to Delivered')""")
            db.execute("PRAGMA user_version=6")
        if version < 7:
            db.execute("""CREATE TABLE whatsapp_links(
                business_id TEXT NOT NULL, customer_id INTEGER NOT NULL REFERENCES customers,
                recipient TEXT NOT NULL, last_inbound INTEGER NOT NULL, blocked_through INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(business_id,customer_id), UNIQUE(business_id,recipient)
            )""")
            db.execute("""CREATE TABLE whatsapp_codes(
                code TEXT PRIMARY KEY, business_id TEXT NOT NULL,
                customer_id INTEGER NOT NULL REFERENCES customers, issued INTEGER NOT NULL, expires INTEGER NOT NULL,
                UNIQUE(business_id,customer_id)
            )""")
            db.execute("""UPDATE settings SET data=json_set(data,'$.whatsapp',json('false'))
                          WHERE key='integrations' AND json_type(data,'$.whatsapp') IS NULL""")
            db.execute("PRAGMA user_version=7")
        if version < 8:
            db.execute("""CREATE TABLE material_reservations(
                order_id INTEGER NOT NULL REFERENCES orders, material_id INTEGER NOT NULL REFERENCES stock,
                required TEXT NOT NULL, reserved TEXT NOT NULL DEFAULT '0', used TEXT,
                PRIMARY KEY(order_id,material_id)
            )""")
            db.execute("CREATE INDEX material_reservations_open ON material_reservations(material_id,order_id) WHERE used IS NULL")
            db.execute("""CREATE TABLE artwork_reminders(
                order_id INTEGER NOT NULL REFERENCES orders, artwork_id INTEGER NOT NULL REFERENCES artwork,
                requested TEXT NOT NULL, outbox_id INTEGER NOT NULL REFERENCES outbox,
                PRIMARY KEY(order_id,artwork_id,requested)
            )""")
            db.execute("""CREATE TABLE owner_briefings(
                day TEXT PRIMARY KEY, state TEXT NOT NULL, detail TEXT NOT NULL, updated TEXT NOT NULL
            )""")
            from . import reservations
            for order in db.execute("SELECT id,data FROM orders WHERE status IN ('Confirmed','In Production') ORDER BY id"):
                reservations.plan(db, order["id"], Draft.model_validate_json(order["data"]), strict=False)
            db.execute("PRAGMA user_version=8")
        if not db.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
            name, password = settings.admin_username, settings.admin_password.get_secret_value()
            if settings.demo_mode:
                name, password = "admin", "admin123"
            else:
                from .models import Admin
                from pydantic import ValidationError
                try:
                    account = Admin(username=name, password=password)
                except ValidationError:
                    raise RuntimeError("Set a valid ADMIN_USERNAME and a secure ADMIN_PASSWORD of at least 12 characters.") from None
                name, password = account.username, account.password
            db.execute("INSERT INTO admins(username,password_hash) VALUES (?,?)", (name, PASSWORDS.hash(password)))
        elif not settings.demo_mode:
            hashes = db.execute("SELECT password_hash FROM admins WHERE active=1")
            if any(_matches_demo(row["password_hash"]) for row in hashes):
                raise RuntimeError("Reset the demo admin password before using this database outside demo mode.")
        defaults = Business(name="PrintPilot AI Demo Press" if settings.demo_mode else "PrintPilot AI",
                            footer="Local demonstration • Sample business" if settings.demo_mode else "")
        db.execute("INSERT OR IGNORE INTO settings(key,data) VALUES ('business',?),('integrations',?)",
                   (defaults.model_dump_json(), IntegrationConfig().model_dump_json()))
        db.execute("INSERT OR IGNORE INTO settings(key,data) VALUES ('automation',?)", (AutomationConfig().model_dump_json(),))
        if settings.demo_mode and settings.seed_demo_data and not db.execute("SELECT 1 FROM settings WHERE key='seeded'").fetchone():
            seed(db)
            db.execute("INSERT INTO settings(key,data) VALUES ('seeded','{}')")


def _matches_demo(value):
    from argon2.exceptions import VerificationError
    try:
        return PASSWORDS.verify(value, "admin123")
    except VerificationError:
        return False


def seed(db):
    from .models import Customer, Product, Rate, Stock, Draft, Item, Specifications
    from .orders import quote, save_items, snapshot
    for row in (Customer(name="Maple Grove School", notes="Sample school customer"), Customer(name="Meadow Learning Centre", notes="Sample customer"), Customer(name="Blue Oak Stationery", kind="Dealer", notes="Sample dealer")):
        db.execute("INSERT INTO customers(name,data) VALUES (?,?)", (row.name, row.model_dump_json()))
    for row in (Stock(name="70 GSM writing paper", unit="sheet", quantity=18000, reorder_level=2000), Stock(name="170 GSM coated paper", unit="sheet", quantity=320, reorder_level=500)):
        db.execute("INSERT INTO stock(name,data) VALUES (?,?)", (row.name, row.model_dump_json()))
    relevant = ["width", "height", "dimension_unit", "material", "gsm", "pages", "sides", "colour", "finish"]
    products = [
        ("Notebook", "book", relevant, False, 1, 1, "per_page", "39.50"),
        ("Answer booklet", "booklet", relevant, False, 1, 1, "per_page", "10.00"),
        ("School diary", "diary", relevant, True, 1, 1, "per_page", "58.00"),
        ("Brochure", "copy", relevant, True, 2, 1, "per_unit", "8.50"),
        ("Printed file", "file", [key for key in relevant if key != "pages"], True, None, 0, "per_unit", "16.00"),
        ("Paper product", "sheet", ["width", "height", "dimension_unit", "material", "gsm"], False, None, 0, "per_unit", "4.00"),
    ]
    for name, unit, required, artwork, stock, usage, mode, price in products:
        row = Product(name=name, unit=unit, required=required, artwork_required=artwork, stock_id=stock, stock_per_unit=usage, stock_mode=mode)
        pid = db.execute("INSERT INTO products(name,data,stock_id) VALUES (?,?,?)", (name, row.model_dump_json(), stock)).lastrowid
        db.execute("INSERT INTO rates(product_id,data) VALUES (?,?)", (pid, Rate(product_id=pid, unit_rate=price, setup=150 if artwork else 0).model_dump_json()))
    sample = [
        (1, 2, 150, -32, "Delivered", "70 GSM writing paper", 70, 16, "Black and white", "Saddle stitch"),
        (2, 4, 400, 2, "Confirmed", "170 GSM coated paper", 170, 4, "Full colour", "Fold"),
        (3, 1, 100, -1, "Confirmed", "70 GSM writing paper", 70, 80, "Black and white", "Staple"),
    ]
    for number, (customer, product, qty, due, status, material, gsm, pages, colour, finish) in enumerate(sample, 1):
        draft = Draft(customer_id=customer, due=today()+timedelta(days=due), items=[Item(product_id=product, quantity=qty, specs=Specifications(width=148,height=210,dimension_unit="mm",material=material,gsm=gsm,pages=pages,sides="double",colour=colour,finish=finish))])
        pricing = quote(db, draft)
        oid = db.execute("INSERT INTO orders(number,customer_id,data,due,status,quote,created,updated) VALUES (?,?,?,?,?,?,?,?)",
                         (f"PP-{today().year}-{number:04}", customer, draft.model_dump_json(), str(draft.due), status, pricing.model_dump_json(), stamp(), stamp())).lastrowid
        save_items(db, oid, draft)
        snapshot(db, oid)
        if status == "Delivered":
            db.execute("INSERT INTO payments(order_id,amount,method,note,actor,created) VALUES (?,?,?,?,?,?)", (oid,str(pricing.total),"Cash","Sample settled payment","Demo setup",stamp()))
    db.execute("INSERT INTO sequences VALUES (?,?)", (today().year, len(sample)))
    pending = Draft(customer_id=2, due=today()+timedelta(days=5), items=[Item(product_id=5,quantity=200)])
    db.execute("INSERT INTO drafts(owner,customer_id,data,state,created,updated) VALUES (?,?,?,'Pending',?,?)", ("demo",2,pending.model_dump_json(),stamp(),stamp()))
    audit(db, "Demo setup", "Sample records created", "demo")
