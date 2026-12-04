from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from . import reservations
from .config import today
from .db import Problem, audit, check_version, digest, dump, get, load, record, stamp
from .models import Draft, Quote, QuoteLine, Rate, SPEC_LABELS
from .reservations import stock_check
from .whatsapp import queue_confirmation

CENT = Decimal("0.01")
OPEN = ("Confirmed", "In Production", "Ready")
NEXT = {"Confirmed": "In Production", "In Production": "Ready", "Ready": "Delivered"}


def money(amount):
    return Decimal(amount).quantize(CENT, ROUND_HALF_UP)


def setting(db, key):
    return record(get(db, "SELECT * FROM settings WHERE key=?", (key,)))


def missing(db, draft, historical=None):
    gaps = []
    if draft.customer_id is None:
        gaps.append("Customer")
    else:
        row = db.execute("SELECT archived FROM customers WHERE id=?", (draft.customer_id,)).fetchone()
        if not row or (row["archived"] and draft.customer_id != getattr(historical,"customer_id",None)):
            gaps.append("An active customer")
    if draft.due is None:
        gaps.append("Delivery deadline")
    for i, item in enumerate(draft.items, 1):
        label = f"Item {i} · " if len(draft.items) > 1 else ""
        if item.quantity is None:
            gaps.append(label+"Quantity")
        row = db.execute("SELECT * FROM products WHERE id=?", (item.product_id,)).fetchone()
        original = historical.items[i-1] if historical and i<=len(historical.items) else None
        if not row or (row["archived"] and item.product_id != getattr(original,"product_id",None)):
            gaps.append(label+"Product")
            continue
        product = record(row)
        gaps.extend(label+SPEC_LABELS[key] for key in product["required"] if getattr(item.specs, key) is None)
        dimensions = (item.specs.width, item.specs.height, item.specs.dimension_unit)
        if any(value is not None for value in dimensions):
            gaps.extend(label+SPEC_LABELS[key] for key in ("width", "height", "dimension_unit")
                        if getattr(item.specs, key) is None and key not in product["required"])
    return gaps


def rate_card(db, product_id, quantity, material=""):
    rows = db.execute("SELECT * FROM rates WHERE product_id=? AND archived=0", (product_id,)).fetchall()
    matches = []
    for row in rows:
        data = record(row)
        if data["min_qty"] <= quantity <= (data["max_qty"] or 1000000):
            if not data["spec"] or data["spec"].casefold() == (material or "").casefold():
                matches.append(data)
    matches.sort(key=lambda item: (bool(item["spec"]), item["min_qty"], item["id"]), reverse=True)
    return matches[0] if matches else None


def quote(db, draft, previous=None):
    lines = []
    old_draft, old_quote = previous or (None, None)
    for index, item in enumerate(draft.items):
        if not item.product_id or not item.quantity:
            raise Problem("Choose a product and quantity for each item before calculating a quotation.")
        if old_draft and index < len(old_draft.items) and item == old_draft.items[index]:
            lines.append(old_quote.lines[index])
            continue
        product = record(get(db, "SELECT * FROM products WHERE id=?", (item.product_id,)))
        card = rate_card(db, item.product_id, item.quantity, item.specs.material)
        if not card:
            raise Problem(f"No configured rate for {product['name']} at quantity {item.quantity}. Add the applicable rate in Settings.")
        columns = Rate.model_validate({key: card[key] for key in Rate.model_fields})
        lines.append(QuoteLine(product=product["name"], rate_id=card["id"], rate_version=card["version"], unit=product["unit"], quantity=item.quantity,
                               unit_rate=columns.unit_rate, base=money(columns.unit_rate*item.quantity), setup=columns.setup, finishing=columns.finishing, tax_percent=columns.tax_percent))
    subtotals = [line.base+line.setup+line.finishing for line in lines]
    subtotal = sum(subtotals, Decimal(0))
    if draft.discount > subtotal:
        raise Problem("Discount cannot exceed the subtotal.")
    allocated = running = tax = Decimal(0)
    for line, amount in zip(lines, subtotals):
        running += amount
        cumulative = money(draft.discount*running/subtotal) if subtotal else Decimal(0)
        tax += money((amount-(cumulative-allocated))*line.tax_percent/100)
        allocated = cumulative
    total = money(subtotal-draft.discount+tax)
    if draft.advance > total:
        raise Problem("Advance cannot exceed the total.")
    return Quote(lines=lines, subtotal=money(subtotal), discount=draft.discount, tax=money(tax), total=total,
                 advance=draft.advance, balance=money(total-draft.advance))


def save_items(db, order_id, draft):
    db.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
    db.executemany("INSERT INTO order_items(order_id,line,product_id,data) VALUES (?,?,?,?)",
                   [(order_id, i, item.product_id, item.model_dump_json()) for i, item in enumerate(draft.items, 1)])


def paid(db, order_id):
    return sum((Decimal(row[0]) for row in db.execute("SELECT amount FROM payments WHERE order_id=?", (order_id,))), Decimal(0))


def order_base(db, order_id):
    row = get(db, "SELECT orders.*,customers.name AS customer FROM orders JOIN customers ON customers.id=orders.customer_id WHERE orders.id=?", (order_id,), "Order not found.")
    obj = dict(row)
    obj["draft"] = load(obj.pop("data"))
    obj["quote"] = load(obj["quote"])
    obj["paid"] = str(money(paid(db, order_id)))
    obj["balance"] = str(money(Decimal(obj["quote"]["total"])-Decimal(obj["paid"])))
    return obj


def snapshot(db, order_id):
    order = order_base(db, order_id)
    order["business"] = setting(db, "business")
    db.execute("INSERT INTO order_revisions VALUES (?,?,?)", (order_id, order["version"], dump(order)))
    return order


def order_list(db, customer_id=None, query="", statuses=None, limit=300):
    rows = db.execute("""SELECT o.id FROM orders o JOIN customers c ON c.id=o.customer_id
                         WHERE (? IS NULL OR o.customer_id=?) AND (instr(lower(o.number),lower(?))>0 OR instr(lower(c.name),lower(?))>0)
                         ORDER BY o.id DESC""", (customer_id, customer_id, query, query))
    out = []
    for row in rows:
        order = order_base(db, row["id"])
        if statuses is None or order["status"] in statuses:
            out.append(order)
        if limit and len(out) >= limit:
            break
    return out


def artwork_required(db, draft):
    return any(record(get(db, "SELECT * FROM products WHERE id=?", (item.product_id,)))["artwork_required"]
               for item in draft.items if item.product_id)


def fingerprint(draft):
    return digest(dump({"customer": draft.customer_id, "items": [item.model_dump(mode="json") for item in draft.items], "reference": draft.artwork_reference}))


def artwork_check(db, order_id, draft):
    files = [dict(row) for row in db.execute("""SELECT id,original_name,mime,width,height,preview,created,archived,approval_requested
                                                FROM artwork WHERE order_id=? ORDER BY id DESC""", (order_id,))]
    approvals = [dict(row) for row in db.execute("SELECT id,artwork_id,fingerprint,source,note,actor,created,revoked FROM approvals WHERE order_id=? ORDER BY id DESC", (order_id,))]
    current = next((item for item in files if not item["archived"]), None)
    approved = current and any(row["artwork_id"] == current["id"] and row["fingerprint"] == fingerprint(draft) and not row["revoked"] for row in approvals)
    state = "Approved" if approved else ("Awaiting approval" if current["approval_requested"] else "Uploaded") if current else "Missing"
    if current and current["width"] and len(draft.items) == 1:
        spec = draft.items[0].specs
        factors = {"mm": Decimal("25.4"), "cm": Decimal("2.54"), "in": Decimal(1)}
        if spec.width and spec.height and spec.dimension_unit:
            factor = factors[spec.dimension_unit]
            current["dpi"] = [round(current["width"]*factor/spec.width), round(current["height"]*factor/spec.height)]
    submissions = []
    for row in db.execute("SELECT id,artwork_id,fingerprint,created,decision,decided_at,reviewed_by FROM customer_approvals WHERE order_id=? ORDER BY id DESC", (order_id,)):
        active = bool(current and current["id"] == row["artwork_id"] and row["fingerprint"] == fingerprint(draft))
        submissions.append({**dict(row),"current":active})
    return {"state":state,"current":current,"versions":files,"approvals":approvals,
            "submissions":submissions,"required":artwork_required(db,draft)}


def record_approval(db, order, note, actor, submission=None):
    if order["status"]!="Confirmed":
        raise Problem("Record approval before releasing production.")
    draft = Draft.model_validate_json(order["data"])
    art = artwork_check(db,order["id"],draft)
    current = art["current"]
    if not current or art["state"]=="Approved":
        raise Problem("Choose artwork that is awaiting approval.")
    signature = fingerprint(draft)
    if submission and (submission["artwork_id"] != current["id"] or submission["fingerprint"] != signature):
        raise Problem("The submitted approval describes superseded artwork or specifications.",409)
    db.execute("UPDATE artwork SET approval_requested=coalesce(approval_requested,?) WHERE id=?",(stamp(),current["id"]))
    source = "Customer submitted via Telegram" if submission else "Manually recorded customer approval"
    approval = db.execute("""INSERT INTO approvals(order_id,artwork_id,fingerprint,source,note,actor,created)
                              VALUES (?,?,?,?,?,?,?)""",(order["id"],current["id"],signature,source,note,actor,stamp())).lastrowid
    db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?",(stamp(),order["id"]))
    audit(db,actor,"Customer artwork approval recorded",order["number"],f"Approval #{approval} · Artwork #{current['id']} · {source}")
    return approval


def invalidate_submissions(db, order_id):
    db.execute("UPDATE customer_approvals SET decision='Superseded',decided_at=? WHERE order_id=? AND decision IS NULL",(stamp(),order_id))


def submit_customer_approval(db, order_id, artwork_id, order_version, customer_id, chat_id):
    row = get(db,"SELECT * FROM orders WHERE id=? AND customer_id=?",(order_id,customer_id),"Order not found.")
    check_version(row,order_version)
    draft = Draft.model_validate_json(row["data"])
    art = artwork_check(db,order_id,draft)
    if row["status"]!="Confirmed" or art["state"]!="Awaiting approval" or art["current"]["id"]!=artwork_id:
        raise Problem("That artwork is no longer awaiting approval. Request the current artwork in Telegram.")
    result = db.execute("""INSERT INTO customer_approvals(order_id,artwork_id,fingerprint,chat_id,created)
                           VALUES (?,?,?,?,?) ON CONFLICT(order_id,artwork_id,fingerprint,chat_id) WHERE decision IS NULL DO NOTHING""",
                        (order_id,artwork_id,fingerprint(draft),chat_id,stamp()))
    if result.rowcount:
        audit(db,"Telegram","Customer artwork approval submitted",row["number"],f"Artwork #{artwork_id}")
    return bool(result.rowcount)


def blockers(db, order):
    draft = Draft.model_validate(order["draft"])
    stock = stock_check(db, draft, order["id"], frozen=True, complete=order["status"] not in ("Confirmed", "In Production"))
    art = artwork_check(db, order["id"], draft)
    specs = missing(db, draft, historical=draft)
    reasons = list(stock["issues"])
    if specs:
        reasons.append("Missing specifications: "+", ".join(specs))
    if (art["required"] or art["current"]) and art["state"] != "Approved":
        reasons.append("Artwork is missing." if art["state"] == "Missing" else "Current artwork needs approval.")
    return {"stock": stock, "artwork": art, "reasons": reasons}


def details(db, order_id):
    order = order_base(db, order_id)
    order.update(blockers(db, order))
    order["payments"] = [dict(row) for row in db.execute("SELECT * FROM payments WHERE order_id=? ORDER BY id DESC", (order_id,))]
    order["production"] = bool(db.execute("SELECT 1 FROM production WHERE order_id=?", (order_id,)).fetchone())
    order["history"] = [dict(row) for row in db.execute("SELECT * FROM activity WHERE entity=? ORDER BY id DESC", (order["number"],))]
    order["revisions"] = [row[0] for row in db.execute("SELECT revision FROM order_revisions WHERE order_id=? ORDER BY revision DESC", (order_id,))]
    order["deliveries"] = [dict(row) for row in db.execute("SELECT id,channel,kind,state,detail FROM outbox WHERE order_id=? ORDER BY id DESC", (order_id,))]
    return order


def due_orders(db, horizon=3):
    return [o for o in order_list(db, statuses=OPEN, limit=None) if o["due"] <= str(today()+timedelta(days=horizon))]


def unpaid(db):
    return [o for o in order_list(db, statuses=(*OPEN, "Delivered"), limit=None) if Decimal(o["balance"]) > 0]


def overview(db, day=None):
    day = day or today()
    active = order_list(db, statuses=OPEN, limit=None)
    due = sorted((o for o in active if o["due"] <= str(day+timedelta(days=3))), key=lambda item: item["due"])
    balances = unpaid(db)
    needs_art, needs_approval, stock, risks = [], [], [], []
    art_deadline = str(day + timedelta(days=setting(db, "automation")["artwork_risk_days"]))
    for order in active:
        checks = blockers(db, order)
        art = checks["artwork"]
        if art["required"] and art["state"] == "Missing":
            needs_art.append(order)
        elif art["state"] in ("Uploaded", "Awaiting approval"):
            needs_approval.append(order)
        if order["status"] == "Confirmed" and art["state"] == "Awaiting approval" and order["due"] <= art_deadline:
            next_action = "Review the customer's approval" if any(row["current"] and row["decision"] is None for row in art["submissions"]) else "Follow up for artwork approval"
            risks.append({**order, "next_action":next_action})
        if checks["stock"]["issues"]:
            stock.append({**order,"issues": checks["stock"]["issues"]})
    requests = [dict(row) for row in db.execute("SELECT d.id,d.updated,c.name AS customer FROM drafts d LEFT JOIN customers c ON c.id=d.customer_id WHERE d.state='Pending' ORDER BY d.updated DESC")]
    failed = [dict(row) for row in db.execute("SELECT outbox.id,orders.number,outbox.order_id,channel,detail FROM outbox JOIN orders ON order_id=orders.id WHERE state IN ('Failed','Check WhatsApp') ORDER BY outbox.id DESC")]
    return dict(active=active, due=due, overdue=[o for o in due if o["due"] < str(day)], unpaid=balances,
                balance=str(sum((Decimal(o["balance"]) for o in balances), Decimal(0))), artwork=needs_art, approvals=needs_approval,
                artwork_risks=sorted(risks, key=lambda order: order["due"]), stock=stock, pending=requests, failed=failed, date=str(day))


def draft_row(db, draft_id, owner=None):
    row = get(db, "SELECT * FROM drafts WHERE id=?", (draft_id,), "Draft not found.")
    if owner is not None and row["owner"] != owner and not (owner.startswith("admin:") and (row["state"] == "Pending" or row["state"] == "Committed" and not row["owner"].startswith("admin:"))):
        raise Problem("Draft not found.", 404)
    return row


def old_pricing(db, row):
    if not row or not row["target_order"]:
        return None
    old = get(db, "SELECT * FROM orders WHERE id=?", (row["target_order"],))
    return Draft.model_validate_json(old["data"]), Quote.model_validate_json(old["quote"])


def review(db, draft, row=None):
    previous = old_pricing(db, row)
    gaps = missing(db, draft, historical=previous[0] if previous else None)
    pricing, error = None, ""
    if not gaps:
        try:
            pricing = quote(db, draft, previous).model_dump(mode="json")
        except Problem as exc:
            error = str(exc)
    customer = db.execute("SELECT name FROM customers WHERE id=?", (draft.customer_id,)).fetchone()
    if previous and pricing and Decimal(pricing["total"]) < paid(db, row["target_order"]):
        error, pricing = "The revised total is below payments already recorded. Reverse the applicable payment first.", None
    return dict(missing=gaps, quote=pricing, quote_error=error, customer=customer["name"] if customer else None,
                stock=stock_check(db, draft, row["target_order"] if row else None))


def reusable_artwork(comparison, draft):
    if comparison and comparison["draft"]["customer_id"]==draft.customer_id and comparison["draft"]["artwork_reference"]==draft.artwork_reference:
        return comparison.get("source_artwork")
    return None


def draft_view(db, row):
    draft = Draft.model_validate_json(row["data"])
    comparison = load(row["comparison"]) if row["comparison"] else None
    if comparison is None and (row["source_order"] or row["target_order"]):
        comparison = order_base(db,row["source_order"] or row["target_order"])
    return {key:row[key] for key in ("id","version","state","source_order","target_order","committed_order","updated","question")} | {
        "draft": draft.model_dump(mode="json"),
        "review": load(row["review"]) if row["review"] else review(db,draft,row),
        "before": comparison,
        "reused_artwork": reusable_artwork(comparison,draft) if row["source_order"] else None,
    }


def persist_draft(db, owner, draft, row=None, source=None, source_version=None, target=None, target_version=None, question="", repeat_pending=False):
    if row and row["state"] not in ("Draft", "Quoted", "Pending"):
        raise Problem("Start a new draft to make further changes.",409)
    comparison = row["comparison"] if row else None
    if source:
        if row and row["target_order"]:
            raise Problem("Start a new draft to repeat a different order.")
        before = order_base(db,source)
        check_version(before,source_version)
        art = artwork_check(db,source,Draft.model_validate(before["draft"]))["current"]
        comparison = dump(before | {"source_artwork":art})
    if target:
        comparison = dump(order_base(db,target))
    proxy = row or {"target_order":target}
    result = review(db,draft,proxy)
    state = "Pending" if row and row["state"]=="Pending" else ("Quoted" if result["quote"] and not question else "Draft")
    if row:
        db.execute("""UPDATE drafts SET customer_id=?,data=?,source_order=?,review=?,state=?,
                      version=version+1,updated=?,question=?,repeat_pending=?,comparison=? WHERE id=?""",
                   (draft.customer_id,draft.model_dump_json(),source or row["source_order"],dump(result),
                    state,stamp(),question,int(repeat_pending),comparison,row["id"]))
        draft_id = row["id"]
    else:
        draft_id = db.execute("""INSERT INTO drafts(owner,customer_id,data,source_order,target_order,target_version,review,
                                 state,created,updated,question,repeat_pending,comparison) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (owner,draft.customer_id,draft.model_dump_json(),source,target,target_version,
                               dump(result),state,stamp(),stamp(),question,int(repeat_pending),comparison)).lastrowid
    return draft_view(db,draft_row(db,draft_id))


def telegram_destination(db, order):
    if order["chat_id"]:
        return order["chat_id"]
    link = db.execute("SELECT chat_id FROM telegram_links WHERE customer_id=? ORDER BY created DESC LIMIT 1",
                      (order["customer_id"],)).fetchone()
    return link["chat_id"] if link else None


def queue(db, order, kind="confirmation", channel=None):
    selected = setting(db,"integrations")
    customer = record(get(db,"SELECT * FROM customers WHERE id=?", (order["customer_id"],)))
    business = setting(db,"business")
    destinations = {"telegram": telegram_destination(db,order), "email": customer["email"], "sheets": True}
    for name, destination in destinations.items():
        if channel and name != channel:
            continue
        if name=="sheets" and kind!="confirmation" and not kind.startswith("stock refresh "):
            continue
        if not selected[name] or not destination:
            if channel:
                raise Problem(f"{name.title()} is disabled or this customer has no destination.")
            continue
        payload = {"order":order, "to":destination, "business":business}
        if kind == "reminder":
            payload["message"] = reminder_text(order, "balance")
        db.execute("INSERT OR IGNORE INTO outbox(order_id,revision,channel,kind,payload,updated) VALUES (?,?,?,?,?,?)",
                   (order["id"],order["version"],name,kind,dump(payload),stamp()))


def queue_enabled(db, settings, order, sync_only=False, kind="confirmation"):
    available = settings.providers
    customer = record(get(db, "SELECT * FROM customers WHERE id=?", (order["customer_id"],)))
    selected = setting(db,"integrations")
    for name, has_destination in (("telegram", telegram_destination(db,order)), ("email", customer["email"]), ("sheets", True)):
        if sync_only and name != "sheets":
            continue
        if selected[name] and has_destination and available[name]:
            queue(db,order,kind if name!="sheets" else "confirmation",channel=name)


def refresh_stock_views(db, settings, material_id, material_revision, *, exclude_order=None):
    if not settings.providers["sheets"] or not setting(db,"integrations")["sheets"]:
        return
    affected = db.execute("""SELECT o.id FROM orders o WHERE o.status IN ('Confirmed','In Production') AND (? IS NULL OR o.id!=?)
                             AND (EXISTS (SELECT 1 FROM material_reservations r WHERE r.order_id=o.id AND r.material_id=?)
                             OR EXISTS (SELECT 1 FROM order_items i JOIN products p ON p.id=i.product_id
                                        WHERE i.order_id=o.id AND p.stock_id=?))""",(exclude_order,exclude_order,material_id,material_id))
    for row in affected:
        queue(db,order_base(db,row["id"]),kind=f"stock refresh {material_id}.{material_revision}",channel="sheets")


def commit_draft(db, settings, owner, actor, draft_id, version):
    row = draft_row(db, draft_id, owner)
    if row["committed_order"] and version == row["version"]-1:
        return row["committed_order"], False
    check_version(row, version)
    if row["state"] not in ("Quoted", "Pending") or row["question"]:
        raise Problem("Complete the draft and calculate its quotation first.")
    draft = Draft.model_validate_json(row["data"])
    current = review(db, draft, row)
    prior_quote = load(row["review"])["quote"] if row["review"] else None
    if not current["quote"]:
        raise Problem(current["quote_error"] or "Complete all required fields before confirming.")
    if current["quote"] != prior_quote or current["customer"] != load(row["review"])["customer"]:
        raise Problem("Rates or customer details changed. Save the draft again to review the latest quotation.", 409)
    target = row["target_order"]
    if target:
        old = get(db, "SELECT * FROM orders WHERE id=?", (target,))
        check_version(old,row["target_version"])
        if old["status"] != "Confirmed":
            raise Problem("Only confirmed orders awaiting production can be amended.")
        previous_draft = Draft.model_validate_json(old["data"])
        if draft.advance != previous_draft.advance:
            raise Problem("Use Payments to correct an advance already recorded.")
        original_request = db.execute("SELECT 1 FROM drafts WHERE committed_order=? AND owner LIKE 'customer:%'", (target,)).fetchone()
        if (old["chat_id"] or original_request) and draft.customer_id != old["customer_id"]:
            raise Problem("A customer-submitted order cannot be reassigned to another customer.")
        db.execute("UPDATE orders SET customer_id=?,data=?,due=?,quote=?,version=version+1,updated=? WHERE id=?",
                   (draft.customer_id,draft.model_dump_json(),str(draft.due),dump(current["quote"]),stamp(),target))
        if fingerprint(previous_draft) != fingerprint(draft):
            db.execute("UPDATE approvals SET revoked=? WHERE order_id=? AND revoked IS NULL",(stamp(),target))
            db.execute("UPDATE artwork SET approval_requested=NULL WHERE order_id=?",(target,))
            invalidate_submissions(db,target)
        order_id = target
    else:
        if row["owner"].startswith("telegram:"):
            chat_id = int(row["owner"].split(":")[1])
            link = get(db,"SELECT customer_id FROM telegram_links WHERE chat_id=?", (chat_id,), "The originating Telegram chat is no longer linked.")
            if link["customer_id"] != draft.customer_id:
                raise Problem("The request belongs to a different linked customer.")
        else:
            if row["owner"].startswith("customer:") and row["owner"] != f"customer:{draft.customer_id}":
                raise Problem("The request belongs to a different customer.")
            link = db.execute("SELECT chat_id FROM telegram_links WHERE customer_id=? ORDER BY created DESC LIMIT 1", (draft.customer_id,)).fetchone()
            chat_id = link["chat_id"] if link else None
        year = today().year
        count = db.execute("INSERT INTO sequences VALUES (?,1) ON CONFLICT(year) DO UPDATE SET counter=counter+1 RETURNING counter", (year,)).fetchone()[0]
        order_id = db.execute("""INSERT INTO orders(number,customer_id,data,due,status,quote,created,updated,chat_id)
                                 VALUES (?,?,?,?,'Confirmed',?,?,?,?)""",
                              (f"PP-{year}-{count:04}",draft.customer_id,draft.model_dump_json(),str(draft.due),dump(current["quote"]),stamp(),stamp(),chat_id)).lastrowid
        if draft.advance:
            db.execute("INSERT INTO payments(order_id,amount,method,note,actor,created) VALUES (?,?,'Other',?,?,?)",
                       (order_id,str(draft.advance),"Advance received at confirmation",actor,stamp()))
        if row["source_order"] and row["comparison"]:
            artwork = reusable_artwork(load(row["comparison"]),draft)
            if artwork:
                result = db.execute("""INSERT INTO artwork(order_id,original_name,file_key,mime,width,height,preview,created)
                                       SELECT ?,original_name,file_key,mime,width,height,preview,? FROM artwork
                                       WHERE order_id=? AND id=? AND archived=0""",
                                    (order_id,stamp(),row["source_order"],artwork["id"]))
                if not result.rowcount:
                    raise Problem("The selected source artwork was archived. Reload the repeat order to review available artwork.",409)
    save_items(db, order_id, draft)
    materials = reservations.plan(db, order_id, draft)
    result = snapshot(db, order_id)
    queue_enabled(db, settings, result)
    queue_confirmation(db, settings, result, amendment=bool(target))
    for material_id in materials:
        refresh_stock_views(db, settings, material_id, f"order-{order_id}-{result['version']}", exclude_order=order_id)
    db.execute("UPDATE drafts SET state='Committed',committed_order=?,version=version+1,updated=? WHERE id=?", (order_id,stamp(),draft_id))
    audit(db,actor,"Order amended" if target else "Order confirmed",result["number"],f"Draft #{draft_id} · version {result['version']}")
    return order_id, True


def modify_payment(db, settings, order_id, version, actor, payment=None, reverse=None, note=""):
    row = get(db,"SELECT * FROM orders WHERE id=?", (order_id,))
    check_version(row,version)
    before = order_base(db, order_id)
    if reverse:
        original = get(db,"SELECT * FROM payments WHERE id=? AND order_id=?", (reverse,order_id))
        if original["reverses"] or db.execute("SELECT 1 FROM payments WHERE reverses=?", (reverse,)).fetchone():
            raise Problem("That payment cannot be reversed again.")
        amount, method = -Decimal(original["amount"]), original["method"]
    else:
        if row["status"] in ("Cancelled","Archived"):
            raise Problem("This order cannot accept new payments.")
        if payment.amount > Decimal(before["balance"]):
            raise Problem("Payment exceeds the outstanding balance.")
        amount, method, note = payment.amount, payment.method, payment.note
    pid = db.execute("INSERT INTO payments(order_id,amount,method,note,reverses,actor,created) VALUES (?,?,?,?,?,?,?)",
                     (order_id,str(amount),method,note,reverse,actor,stamp())).lastrowid
    db.execute("UPDATE orders SET version=version+1,updated=? WHERE id=?", (stamp(),order_id))
    result = snapshot(db, order_id)
    queue_enabled(db, settings, result, sync_only=True)
    audit(db,actor,"Payment reversed" if reverse else "Payment recorded",row["number"],f"Payment #{pid} · INR {amount}")
    return pid


def transition(db, settings, order_id, payload, actor):
    row = get(db,"SELECT * FROM orders WHERE id=?", (order_id,))
    check_version(row,payload.version)
    old, new = row["status"], payload.status
    allowed = (new == NEXT.get(old)
               or new == "Cancelled" and old in OPEN
               or new == "Archived" and old in ("Delivered","Cancelled"))
    if not allowed:
        raise Problem(f"Cannot move from {old} to {new}.")
    if new == "Cancelled" and not payload.reason:
        raise Problem("Enter a cancellation reason.")
    if payload.materials is not None and not (old == "In Production" and new in {"Ready", "Cancelled"}):
        raise Problem("Material usage can be recorded when completing or cancelling a job in production.")
    affected = ()
    if new == "In Production":
        order = details(db, order_id)
        if order["reasons"]:
            raise Problem("Resolve production blockers: "+" ".join(order["reasons"]))
        if not reservations.order_materials(db, order_id):
            affected = reservations.plan(db, order_id, Draft.model_validate(order["draft"]))
            order["stock"] = stock_check(db, Draft.model_validate(order["draft"]), order_id, frozen=True)
        art = order["artwork"]["current"]
        order["business"] = setting(db,"business")
        db.execute("INSERT INTO production VALUES (?,?,?,?)", (order_id,art["id"] if art else None,dump(order),stamp()))
    if new == "Ready" or (new == "Cancelled" and old in {"Confirmed", "In Production"}):
        affected = reservations.finish(db, row, payload.materials, actor, cancelled=new=="Cancelled")
    changed_at = stamp()
    delivered_at = changed_at if new=="Delivered" else row["delivered_at"]
    db.execute("""UPDATE orders SET status=?,reason=?,version=version+1,updated=?,delivered_at=? WHERE id=?""",
               (new,payload.reason or row["reason"],changed_at,delivered_at,order_id))
    result = snapshot(db,order_id)
    queue_enabled(db,settings,result,sync_only=new=="Archived",kind="status")
    for material_id in affected:
        refresh_stock_views(db, settings, material_id, f"order-{order_id}-{result['version']}", exclude_order=order_id)
    if new in {"Cancelled", "Archived"}:
        db.execute("""UPDATE outbox SET state='Cancelled',detail='The order was closed before WhatsApp could send.',updated=?
                     WHERE channel='whatsapp' AND order_id=? AND state IN ('Waiting for WhatsApp','Queued','Failed')""",
                   (stamp(), order_id))
    audit(db,actor,f"Status changed to {new}",row["number"],payload.reason)


def reminder_text(order, topic):
    if topic == "balance":
        return f"PrintPilot AI · Hello {order['customer']}, order {order['number']} has an outstanding balance of INR {order['balance']}. Please contact us if you have already paid."
    return f"PrintPilot AI · Hello {order['customer']}, please send or approve the artwork for {order['number']}. The scheduled delivery date is {order['due']}."
