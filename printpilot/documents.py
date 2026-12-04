from datetime import datetime
from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .config import IST
from .models import SPEC_LABELS

INK = colors.HexColor("#182c27")
GREEN = colors.HexColor("#205747")
MINT = colors.HexColor("#e6f3ed")
EDGE = colors.HexColor("#d6e4dd")
GRAY = colors.HexColor("#526660")
WHITE = colors.white
TITLES = {"quotation":"Quotation","confirmation":"Order confirmation","status":"Order status update","production":"Production card","payment":"Payment acknowledgement"}


def document(order, kind, payment=None):
    output = BytesIO()
    business = order.get("business",{})
    number = order["number"]
    title = TITLES[kind]
    doc = SimpleDocTemplate(output,pagesize=A4,leftMargin=18*mm,rightMargin=18*mm,topMargin=33*mm,bottomMargin=22*mm,
                            title=f"PrintPilot AI · {title} · {number}",author="PrintPilot AI")
    styles = {
        "title": ParagraphStyle("title",fontName="Helvetica-Bold",fontSize=27,leading=32,textColor=INK),
        "body": ParagraphStyle("body",fontName="Helvetica",fontSize=9.5,leading=14,textColor=INK),
        "small": ParagraphStyle("small",fontName="Helvetica",fontSize=8.5,leading=12,textColor=GRAY),
        "upper": ParagraphStyle("upper",fontName="Helvetica-Bold",fontSize=9,leading=13,textColor=GREEN),
        "right": ParagraphStyle("right",fontName="Helvetica",fontSize=9.5,leading=14,textColor=INK,alignment=TA_RIGHT),
        "heading": ParagraphStyle("heading",fontName="Helvetica-Bold",fontSize=9,leading=13,textColor=WHITE),
    }
    def p(value,style="body"):
        return Paragraph(escape(str(value)).replace("\n","<br/>"),styles[style])

    def bands(rows,widths,header=True):
        scale = (A4[0]-36*mm-12)/sum(widths)
        table = Table(rows,colWidths=[width*scale for width in widths],repeatRows=1 if header else 0,hAlign="LEFT",splitInRow=1)
        rulings = [
            ("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),11),
            ("RIGHTPADDING",(0,0),(-1,-1),11),("TOPPADDING",(0,0),(-1,-1),9),
            ("BOTTOMPADDING",(0,0),(-1,-1),9),("LINEBELOW",(0,-1),(-1,-1),0.5,EDGE),
        ]
        if header:
            rulings.extend([("BACKGROUND",(0,0),(-1,0),GREEN),("ROWBACKGROUNDS",(0,1),(-1,-1),[MINT,WHITE])])
        else:
            rulings.append(("BACKGROUND",(0,0),(-1,-1),MINT))
        table.setStyle(TableStyle(rulings))
        return table

    story = [p(title,"title"),Spacer(1,4*mm)]
    identity = [
        [p("CUSTOMER","upper"),p("REFERENCE","upper"),p("DELIVERY DATE","upper")],
        [p(order["customer"]),p(number),p(order["due"] or "Pending")],
    ]
    story += [bands(identity,[76*mm,49*mm,49*mm],False),Spacer(1,6*mm)]
    if kind in ("confirmation","status") and order.get("status"):
        delivered = order.get("delivered_at") if order["status"]=="Delivered" else None
        at = delivered or order.get("updated")
        when = datetime.fromisoformat(at).astimezone(IST).strftime("%d %b %Y, %H:%M IST") if at else "Pending"
        story += [bands([[p("ORDER STATUS","upper"),p("DELIVERED AT" if delivered else "UPDATED AT","upper"),p("REVISION","upper")],
                         [p(order["status"]),p(when),p(f"#{order.get('version',1)}")]],
                        [70*mm,69*mm,35*mm],False),Spacer(1,5*mm)]
    if kind == "payment":
        story += [bands([[p("PAYMENT ID","heading"),p("METHOD","heading"),p("AMOUNT","heading")],
                         [p(f"#{payment['id']}"),p(payment["method"]),p(amount(payment["amount"]),"right")]],
                        [48*mm,75*mm,51*mm]),Spacer(1,4*mm),
                  p("Recorded: "+datetime.fromisoformat(payment["created"]).astimezone(IST).strftime("%d %b %Y, %H:%M IST"),"small")]
        if payment["note"]:
            story += [Spacer(1,3*mm),p(payment["note"])]
    else:
        production = kind == "production"
        rows = [[p("ITEM & SPECIFICATIONS","heading"),p("QUANTITY","heading")]]
        if not production:
            rows[0] += [p("UNIT RATE","heading"),p("BASE","heading")]
        for item,line in zip(order["draft"]["items"],order["quote"]["lines"]):
            spec = " · ".join(f"{SPEC_LABELS[key]}: {value}" for key,value in item["specs"].items() if value is not None)
            first = Paragraph(f"<b>{escape(line['product'])}</b><br/>{escape(spec)}",styles["body"])
            row = [first,p(f"{line['quantity']} × {line['unit']}")]
            if not production:
                row += [p(amount(line["unit_rate"],rate=True),"right"),p(amount(line["base"]),"right")]
            rows.append(row)
        story += [bands(rows,[133*mm,41*mm] if production else [82*mm,30*mm,30*mm,32*mm]),Spacer(1,5*mm)]
        if production:
            art = order.get("artwork",{}).get("current")
            story += [p("ARTWORK AT RELEASE","upper"),p(f"Version #{art['id']} · {art['original_name']}" if art else "No artwork required")]
        else:
            quote = order["quote"]
            totals = [
                ("Setup charges",sum(Decimal(row["setup"]) for row in quote["lines"])),("Finishing charges",sum(Decimal(row["finishing"]) for row in quote["lines"])),
                ("Subtotal",quote["subtotal"]),("Discount",quote["discount"]),("Tax",quote["tax"]),("Total",quote["total"]),
                ("Received" if kind in ("confirmation","status") else "Advance",
                 order.get("paid",quote["advance"]) if kind in ("confirmation","status") else quote["advance"]),
                ("Balance",order.get("balance",quote["balance"]) if kind in ("confirmation","status") else quote["balance"]),
            ]
            story.append(bands([[p(label,"upper" if label in ("Total","Balance") else "body"),p(amount(value),"right")] for label,value in totals],
                               [108*mm,66*mm],False))
        for key,label in (("artwork_reference","Artwork reference"),("notes","Order notes")):
            if order["draft"].get(key):
                story += [Spacer(1,4*mm),p(label,"upper"),p(order["draft"][key])]
    story += [Spacer(1,7*mm),p("Production reference" if kind=="production" else "Business document · All amounts in INR","small")]
    for key in ("address","email","phone","footer"):
        if business.get(key):
            story.append(p(business[key],"small"))

    def frame(canvas, layout):
        width,height=A4
        margin = 18*mm+6
        canvas.setFillColor(GREEN)
        canvas.rect(0,height-24*mm,width,24*mm,fill=1,stroke=0)
        canvas.setFillColor(WHITE)
        canvas.setFont("Helvetica-Bold",16)
        canvas.drawString(margin,height-12*mm,"PrintPilot AI")
        canvas.setFont("Helvetica",9)
        canvas.drawString(margin,height-17*mm,business.get("name","")[:105])
        canvas.setStrokeColor(EDGE)
        canvas.line(margin,15*mm,width-margin,15*mm)
        canvas.setFillColor(GRAY)
        canvas.drawString(margin,10*mm,number)
        canvas.drawRightString(width-margin,10*mm,str(layout.page))
    doc.build(story,onFirstPage=frame,onLaterPages=frame)
    return output.getvalue()


def amount(value, rate=False):
    decimal = Decimal(value)
    if rate:
        figures = format(decimal,".4f").rstrip("0")
        digits = len(figures.split(".")[1])
        return "INR "+figures+"0"*max(0,2-digits)
    return f"INR {decimal:.2f}"


def filename(kind,number):
    return f"PrintPilot-AI-{kind}-{number}.pdf"


def status_filename(order):
    stage = order["status"].lower().replace(" ","-")
    return filename(stage,f"{order['number']}-v{order['version']}")
