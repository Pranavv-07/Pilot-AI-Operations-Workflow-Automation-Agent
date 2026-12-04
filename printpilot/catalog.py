from decimal import Decimal

from . import reservations
from .db import Problem, audit, check_version, get, load, record, stamp

TABLES = {"customers","products","rates","stock"}


def list_records(db, table):
    assert table in TABLES
    sort = "name,id" if table != "rates" else "product_id,id"
    rows = [record(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY archived,{sort}")]
    return [reservations.stock_levels(db, row) for row in rows] if table=="stock" else rows


def validate_reference(db,table,payload,old):
    if table == "products" and payload.stock_id:
        row = get(db,"SELECT archived FROM stock WHERE id=?", (payload.stock_id,), "Material stock was not found.")
        if row["archived"]:
            raise Problem("Choose an active stock material.")
    if table == "rates":
        row = get(db,"SELECT archived FROM products WHERE id=?", (payload.product_id,), "Product was not found.")
        if row["archived"]:
            raise Problem("Choose an active product.")
        for entry in db.execute("SELECT * FROM rates WHERE product_id=? AND archived=0 AND id!=?", (payload.product_id,old or 0)):
            data = load(entry["data"])
            if data["spec"].casefold() == payload.spec.casefold():
                if payload.min_qty <= (data["max_qty"] or float("inf")) and data["min_qty"] <= (payload.max_qty or float("inf")):
                    raise Problem("A rate already covers part of this quantity range for the same material.")


def save_record(db,table,payload,actor,record_id=None,version=None):
    assert table in TABLES
    old = None
    if record_id:
        old = get(db,f"SELECT * FROM {table} WHERE id=?", (record_id,))
        check_version(old,version)
        if table=="stock":
            used = db.execute("SELECT 1 FROM material_reservations WHERE material_id=?", (record_id,)).fetchone()
            referenced = db.execute("SELECT 1 FROM products WHERE stock_id=? AND archived=0", (record_id,)).fetchone()
            if load(old["data"])["unit"] != payload.unit and (used or referenced):
                raise Problem("Create a new material to change units used by products or orders.")
            if payload.quantity < reservations.held(db, record_id):
                raise Problem("The new count is below the quantity already reserved for orders.")
    validate_reference(db,table,payload,record_id)
    data = {"data":payload.model_dump_json()}
    if table=="rates":
        data["product_id"] = payload.product_id
    else:
        data["name"] = payload.name
    if table=="products":
        data["stock_id"] = payload.stock_id
        if old and load(old["data"])["unit"] != payload.unit and db.execute("SELECT 1 FROM order_items WHERE product_id=?", (record_id,)).fetchone():
            raise Problem("Create a new product to change a unit used in issued orders.")
    columns = ",".join(data)
    if record_id:
        assignments = ",".join(f"{col}=?" for col in data)
        db.execute(f"UPDATE {table} SET {assignments},version=version+1 WHERE id=?", (*data.values(),record_id))
    else:
        placeholders = ",".join("?" for _ in data)
        record_id = db.execute(f"INSERT INTO {table}({columns}) VALUES ({placeholders})",tuple(data.values())).lastrowid
    label = getattr(payload,"name",f"Product #{getattr(payload,'product_id','')}")
    if old:
        prior = load(old["data"])
        changed = [key for key,value in payload.model_dump(mode="json").items() if prior.get(key) != value]
        label += " · "+(", ".join(changed) if changed else "No data change")
    audit(db,actor,"Record updated" if old else "Record created",f"{table} #{record_id}",label)
    saved = record(get(db,f"SELECT * FROM {table} WHERE id=?", (record_id,)))
    if table=="stock":
        reservations.fill(db, record_id)
        return reservations.stock_levels(db, saved)
    return saved


def archive_record(db,table,record_id,version,actor,restore=False):
    assert table in TABLES
    row = get(db,f"SELECT * FROM {table} WHERE id=?", (record_id,))
    check_version(row,version)
    if table=="stock" and not restore and db.execute("SELECT 1 FROM products WHERE stock_id=? AND archived=0", (record_id,)).fetchone():
        raise Problem("Reassign active products before archiving this material.")
    if table=="stock" and not restore and db.execute("SELECT 1 FROM material_reservations WHERE material_id=? AND used IS NULL", (record_id,)).fetchone():
        raise Problem("This material is still planned for an open order.")
    if restore and table in ("rates","products"):
        from .models import Rate, Product
        payload = (Rate if table=="rates" else Product).model_validate_json(row["data"])
        validate_reference(db,table,payload,record_id)
    db.execute(f"UPDATE {table} SET archived=?,version=version+1 WHERE id=?", (int(not restore),record_id))
    if table=="stock" and restore:
        reservations.fill(db, record_id)
    if table=="customers" and not restore:
        db.execute("DELETE FROM portal_sessions WHERE customer_id=?", (record_id,))
        db.execute("DELETE FROM portal_invites WHERE customer_id=?", (record_id,))
        db.execute("DELETE FROM whatsapp_codes WHERE customer_id=?", (record_id,))
        db.execute("DELETE FROM whatsapp_links WHERE customer_id=?", (record_id,))
        db.execute("""UPDATE outbox SET state='Cancelled',detail='The customer was archived before WhatsApp could send.',updated=?
                     WHERE channel='whatsapp' AND state IN ('Waiting for WhatsApp','Queued','Failed')
                     AND order_id IN (SELECT id FROM orders WHERE customer_id=?)""", (stamp(), record_id))
    audit(db,actor,"Record restored" if restore else "Record archived",f"{table} #{record_id}")
