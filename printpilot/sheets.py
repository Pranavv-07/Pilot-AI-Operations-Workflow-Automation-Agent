from datetime import date, datetime
from decimal import Decimal

from .config import IST
from .sheets_dashboard import DATE_FORMAT, INR_FORMAT, TITLE as DASH_TITLE
from .sheets_dashboard import cell_style, column_widths, dashboard_requests, grid, tab_ref, write_rows

BASE_COLUMNS = ("Order number","Customer","Delivery date","Status","Total INR","Paid INR","Balance INR","Revision","Updated UTC")
COLUMNS = (*BASE_COLUMNS,"Items","Artwork","Stock blockers","Delivered IST","Updated IST")
GREEN = {"red":.11,"green":.29,"blue":.22}
WHITE = {"red":1,"green":1,"blue":1}


def visible_time(value):
    return datetime.fromisoformat(value).astimezone(IST).strftime("%d %b %Y %H:%M") if value else ""


def status_line(order):
    products = " · ".join(f"{line['product']} × {line['quantity']} {line['unit']}" for line in order["quote"]["lines"])
    artwork = order.get("artwork",{})
    art_state = artwork.get("state","")
    if art_state=="Missing" and not artwork.get("required"):
        art_state = "Optional"
    return [
        order["number"],order["customer"],(date.fromisoformat(order["due"])-date(1899,12,30)).days,
        order["status"],*[float(Decimal(value)) for value in (order["quote"]["total"],order["paid"],order["balance"])],
        order["version"],order["updated"],products,art_state,"; ".join(order.get("stock",{}).get("issues",[])),
        visible_time(order.get("delivered_at")),visible_time(order["updated"]),
    ]


def register_layout(sheet):
    header = {"backgroundColor":GREEN,"textFormat":{"foregroundColor":WHITE,"bold":True},
              "verticalAlignment":"MIDDLE","wrapStrategy":"WRAP"}
    return [
        {"updateSheetProperties":{"properties":{"sheetId":sheet,"gridProperties":{"frozenRowCount":1}},
                                  "fields":"gridProperties.frozenRowCount"}},
        {"setBasicFilter":{"filter":{"range":grid(sheet,0,c2=len(COLUMNS))}}},
        cell_style(grid(sheet,0,1,c2=len(COLUMNS)),header),
        cell_style(grid(sheet,1,c1=2,c2=3),{"numberFormat":DATE_FORMAT}),
        cell_style(grid(sheet,1,c1=4,c2=7),{"numberFormat":INR_FORMAT}),
        *column_widths(sheet,(122,176,125,120,109,109,109,78,170,245,145,245,175,175)),
    ]


def execute(request):
    return request.execute(num_retries=2)


def ensure_layout(book, spreadsheet_id, orders_title, dashboard_title):
    properties = {sheet["properties"]["title"]:sheet["properties"] for sheet in execute(book.get(
        spreadsheetId=spreadsheet_id,fields="sheets.properties(sheetId,title,gridProperties(rowCount,columnCount))"
    )).get("sheets",[])}
    missing = [title for title in (orders_title,dashboard_title) if title not in properties]
    if missing:
        result = execute(book.batchUpdate(spreadsheetId=spreadsheet_id,
            body={"requests":[{"addSheet":{"properties":{"title":title}}} for title in missing]}))
        for item in result["replies"]:
            prop = item["addSheet"]["properties"]
            properties[prop["title"]] = prop
    return properties


def upsert(book, sid, orders_title, dashboard_title, order):
    if orders_title.casefold()==dashboard_title.casefold():
        raise ValueError("Choose different register and dashboard tab names.")
    props = ensure_layout(book,sid,orders_title,dashboard_title)
    orders, dashboard = tab_ref(orders_title),tab_ref(dashboard_title)
    values = book.values()
    response = execute(values.batchGet(spreadsheetId=sid,ranges=[orders+"!A:N",dashboard+"!A1:L16"],
                                      valueRenderOption="UNFORMATTED_VALUE"))
    register, preview = (part.get("values",[]) for part in response["valueRanges"])
    header = tuple(register[0]) if register else ()
    if header not in ((),BASE_COLUMNS,COLUMNS):
        raise ValueError("The order register contains an incompatible header.")
    if header==BASE_COLUMNS and any(any(cell != "" for cell in row[len(BASE_COLUMNS):]) for row in register[1:]):
        raise ValueError("The extra register columns already contain values.")
    marker = preview[0][0] if preview and preview[0] else None
    if preview and marker != DASH_TITLE:
        raise ValueError("The dashboard tab already contains unrelated content.")
    styles = []
    source, dashboard_props = props[orders_title], props[dashboard_title]
    dashboard_id = dashboard_props["sheetId"]
    dashboard_grid = dashboard_props.get("gridProperties", {})
    rows = dashboard_grid.get("rowCount", 1000)
    columns = dashboard_grid.get("columnCount", 26)
    if header!=COLUMNS:
        styles.extend(register_layout(source["sheetId"]))
        styles.append(write_rows(source["sheetId"],[COLUMNS]))
    if not preview:
        styles.extend(dashboard_requests(dashboard_id,orders_title,max(rows, len(register)+100),columns))
    elif len(register) + 1 >= rows:
        styles.append({"appendDimension":{"sheetId":dashboard_id,"dimension":"ROWS","length":1000}})
    if styles:
        execute(book.batchUpdate(spreadsheetId=sid,body={"requests":styles}))
    current = next(((index,row) for index,row in enumerate(register[1:],2) if row and row[0]==order["number"]),None)
    if current and int(current[1][7])>order["version"]:
        return
    data = {"values":[status_line(order)]}
    if current:
        execute(values.update(spreadsheetId=sid,range=f"{orders}!A{current[0]}:N{current[0]}",valueInputOption="RAW",body=data))
    else:
        execute(values.append(spreadsheetId=sid,range=orders+"!A:N",valueInputOption="RAW",insertDataOption="OVERWRITE",body=data))


def send_sheet(settings, order):
    import httplib2
    from google.oauth2 import service_account
    from google_auth_httplib2 import AuthorizedHttp
    from googleapiclient.discovery import build

    credentials = service_account.Credentials.from_service_account_file(
        str(settings.google_application_credentials),scopes=["https://www.googleapis.com/auth/spreadsheets"])
    transport = AuthorizedHttp(credentials,http=httplib2.Http(timeout=12))
    service = build("sheets","v4",http=transport,cache_discovery=False)
    upsert(service.spreadsheets(),settings.google_sheets_id,settings.google_sheets_tab,settings.google_dashboard_tab,order)
