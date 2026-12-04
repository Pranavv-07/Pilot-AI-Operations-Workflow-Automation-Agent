"""Material requirements, allocations, and actual production usage."""

from collections import defaultdict
from decimal import Decimal

from .db import Problem, audit, dump, get, load, record
from .models import Draft

ZERO = Decimal(0)


def quantity(value):
    return format(value.normalize(), "f")


def requirements(db, draft):
    needs, issues = defaultdict(Decimal), []
    for item in draft.items:
        if item.product_id is None:
            continue
        row = db.execute("SELECT * FROM products WHERE id=?", (item.product_id,)).fetchone()
        if not row or not row["stock_id"]:
            continue
        product = record(row)
        factor = item.specs.pages if product["stock_mode"] == "per_page" else 1
        if not factor or not item.quantity:
            issues.append(f"Enter quantity and required page count for {product['name']} stock.")
            continue
        needs[product["stock_id"]] += Decimal(product["stock_per_unit"]) * item.quantity * factor
    return needs, issues


def held(db, material_id, exclude_order=None):
    rows = db.execute("""SELECT reserved FROM material_reservations WHERE material_id=? AND used IS NULL
                          AND (? IS NULL OR order_id!=?)""", (material_id, exclude_order, exclude_order))
    return sum((Decimal(row["reserved"]) for row in rows), ZERO)


def order_materials(db, order_id):
    return {row["material_id"]: row for row in db.execute(
        "SELECT * FROM material_reservations WHERE order_id=? ORDER BY material_id", (order_id,))}


def fill(db, material_id):
    material = record(get(db, "SELECT * FROM stock WHERE id=?", (material_id,)))
    free = ZERO if material["archived"] else Decimal(material["quantity"]) - held(db, material_id)
    if free <= ZERO:
        return
    rows = db.execute("""SELECT r.* FROM material_reservations r JOIN orders o ON o.id=r.order_id
                          WHERE r.material_id=? AND r.used IS NULL AND o.status IN ('Confirmed','In Production')
                          ORDER BY o.created,o.id""", (material_id,)).fetchall()
    for row in rows:
        allocated = Decimal(row["reserved"])
        increase = min(free, Decimal(row["required"]) - allocated)
        if increase:
            db.execute("UPDATE material_reservations SET reserved=? WHERE order_id=? AND material_id=?",
                       (quantity(allocated + increase), row["order_id"], material_id))
            free -= increase
        if not free:
            break


def plan(db, order_id, draft, *, strict=True):
    needs, issues = requirements(db, draft)
    if strict and issues:
        raise Problem(" ".join(issues))
    previous = order_materials(db, order_id)
    for material_id in previous.keys() - needs.keys():
        db.execute("DELETE FROM material_reservations WHERE order_id=? AND material_id=? AND used IS NULL",
                   (order_id, material_id))
    for material_id, required in needs.items():
        old = previous.get(material_id)
        reserved = min(required, Decimal(old["reserved"])) if old else ZERO
        db.execute("""INSERT INTO material_reservations(order_id,material_id,required,reserved) VALUES (?,?,?,?)
                      ON CONFLICT(order_id,material_id) DO UPDATE SET required=excluded.required,reserved=excluded.reserved
                      WHERE material_reservations.used IS NULL""", (order_id, material_id, quantity(required), quantity(reserved)))
    affected = previous.keys() | needs.keys()
    for material_id in affected:
        fill(db, material_id)
    return affected


def stock_check(db, draft, order_id=None, *, frozen=False, complete=False):
    reservations = order_materials(db, order_id) if order_id else {}
    if frozen and reservations:
        needs = {material_id: Decimal(row["required"]) for material_id, row in reservations.items()}
        issues = []
    else:
        needs, issues = requirements(db, draft)
    materials = []
    for material_id, required in needs.items():
        stock = record(get(db, "SELECT * FROM stock WHERE id=?", (material_id,)))
        reservation = reservations.get(material_id)
        reserved = Decimal(reservation["reserved"]) if reservation else ZERO
        used = reservation["used"] if reservation else None
        available = ZERO if stock["archived"] else Decimal(stock["quantity"]) - held(db, material_id, order_id)
        if frozen and reservation and used is None:
            available = reserved
        enough = complete or used is not None or (not stock["archived"] and available >= required)
        materials.append(dict(id=material_id, name=stock["name"], unit=stock["unit"], available=quantity(available),
                              required=quantity(required), reserved=quantity(reserved), used=used, enough=enough))
        if not enough:
            issues.append(f"{stock['name']}: need {quantity(required)} {stock['unit']}, available {quantity(available)} {stock['unit']}.")
    return {"materials": materials, "issues": [] if complete else issues}


def finish(db, order, actual, actor, *, cancelled=False):
    order_id = order["id"]
    rows = order_materials(db, order_id)
    if not rows and order["status"] == "In Production":
        plan(db, order_id, Draft.model_validate_json(order["data"]))
        rows = order_materials(db, order_id)
    pending = {material_id: row for material_id, row in rows.items() if row["used"] is None}
    if actual is None:
        quantities = {key: ZERO if cancelled else Decimal(row["required"]) for key, row in pending.items()}
    else:
        quantities = {item.material_id: item.quantity for item in actual}
        if len(quantities) != len(actual) or quantities.keys() != pending.keys():
            raise Problem("Enter one actual quantity for each planned material.")
    used = []
    for material_id, amount in quantities.items():
        stock = record(get(db, "SELECT * FROM stock WHERE id=?", (material_id,)))
        available = Decimal(stock["quantity"]) - held(db, material_id, order_id)
        if amount and (stock["archived"] or amount > available):
            raise Problem(f"{stock['name']}: only {quantity(available)} {stock['unit']} can be used without taking stock reserved for another job.")
        if amount:
            info = load(get(db, "SELECT data FROM stock WHERE id=?", (material_id,))["data"])
            info["quantity"] = quantity(Decimal(info["quantity"]) - amount)
            db.execute("UPDATE stock SET data=?,version=version+1 WHERE id=?", (dump(info), material_id))
        db.execute("UPDATE material_reservations SET reserved='0',used=? WHERE order_id=? AND material_id=?",
                   (quantity(amount), order_id, material_id))
        used.append(f"{quantity(amount)} {stock['unit']} · {stock['name']}")
    for material_id in pending:
        fill(db, material_id)
    if used:
        action = "Material reservations released" if cancelled else "Material usage recorded"
        note = "Actual quantities: " if actual is not None else "Recorded from plan: " if not cancelled else "Recorded usage: "
        audit(db, actor, action, order["number"], note + ", ".join(used))
    return pending.keys()


def stock_levels(db, row):
    reserved = held(db, row["id"])
    return row | {"reserved": quantity(reserved), "available": quantity(Decimal(row["quantity"]) - reserved)}


def purchase_suggestions(db):
    demand = defaultdict(list)
    for row in db.execute("""SELECT r.material_id,r.required,o.id,o.number,o.due FROM material_reservations r
                            JOIN orders o ON o.id=r.order_id WHERE r.used IS NULL AND o.status IN ('Confirmed','In Production')
                            ORDER BY o.due,o.id"""):
        demand[row["material_id"]].append(dict(id=row["id"], number=row["number"], due=row["due"], required=row["required"]))
    # Demo samples and orders created before material tracking can still surface their requirements.
    for row in db.execute("""SELECT id,number,due,data FROM orders o WHERE status IN ('Confirmed','In Production')
                            AND NOT EXISTS (SELECT 1 FROM material_reservations r WHERE r.order_id=o.id)"""):
        needs, _ = requirements(db, Draft.model_validate_json(row["data"]))
        for material_id, required in needs.items():
            demand[material_id].append(dict(id=row["id"], number=row["number"], due=row["due"], required=quantity(required)))
    suggestions = []
    for row in db.execute("SELECT * FROM stock WHERE archived=0 ORDER BY name"):
        material = stock_levels(db, record(row))
        orders = sorted(demand[material["id"]], key=lambda order: (order["due"], order["id"]))
        required = sum((Decimal(order["required"]) for order in orders), ZERO)
        on_hand = Decimal(material["quantity"])
        suggested = required + Decimal(material["reorder_level"]) - on_hand
        if suggested > ZERO:
            suggestions.append(material | {"demand": quantity(required), "shortage": quantity(max(ZERO, required-on_hand)),
                                           "suggested": quantity(suggested), "orders": orders})
    return suggestions
