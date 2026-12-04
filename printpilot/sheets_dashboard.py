"""Native Google Sheets layout and formulas for the PrintPilot order dashboard."""


TITLE = "PrintPilot AI · Order dashboard"
STATUSES = ("Confirmed", "In Production", "Ready", "Delivered", "Cancelled", "Archived")
WINDOWS = ("All dates", "Next 7 days", "Next 30 days", "This month", "Overdue")
COLUMNS = ("Order", "Customer", "Items", "Delivery date", "Status", "Total INR", "Paid INR",
           "Balance INR", "Artwork", "Stock blockers", "Delivered IST", "Updated IST")
WIDTHS = (24, 128, 154, 186, 104, 112, 108, 101, 110, 119, 224, 138, 144)
HELPER_COLUMN = 26
DETAIL_ROWS = 100
CHART_ROW = 12
DETAIL_HEADER = 27
REGISTER_WIDTH = len(COLUMNS)
INK = "#173630"
DEEP = "#103D34"
TEAL = "#007D72"
PLUM = "#62508C"
PAPER = "#F1F6F4"
WHITE = "#FFFFFF"
MUTED = "#50665F"
BORDER = "#D7E5E0"
AMBER = "#FDF1DA"
DATE_FORMAT = {"type": "DATE", "pattern": "dd mmm yyyy"}
INR_FORMAT = {"type": "NUMBER", "pattern": '"₹"#,##0.00;("₹"#,##0.00)'}


def tab_ref(title):
    return "'" + title.replace("'", "''") + "'"


def rgb(hex_color):
    return {name: int(hex_color[i:i + 2], 16) / 255 for i, name in
            zip((1, 3, 5), ("red", "green", "blue"))}


def grid(sheet, r1, r2=None, c1=0, c2=None):
    span = {"sheetId": sheet, "startRowIndex": r1, "startColumnIndex": c1}
    if r2 is not None:
        span["endRowIndex"] = r2
    if c2 is not None:
        span["endColumnIndex"] = c2
    return span


def cell_style(span, style):
    return {"repeatCell": {"range": span, "cell": {"userEnteredFormat": style},
                           "fields": ",".join("userEnteredFormat." + key for key in style)}}


def dimensions(sheet, dimension, first, last, **properties):
    return {"updateDimensionProperties": {
        "range": {"sheetId": sheet, "dimension": dimension, "startIndex": first, "endIndex": last},
        "properties": properties, "fields": ",".join(properties),
    }}


def column_widths(sheet, widths):
    return [dimensions(sheet, "COLUMNS", i, i + 1, pixelSize=width) for i, width in enumerate(widths)]


def write_rows(sheet, rows, row=0, col=0):
    def cell(value):
        if value == "":
            return {}
        return {"userEnteredValue": {"formulaValue" if value.startswith("=") else "stringValue": value}}

    return {"updateCells": {"start": {"sheetId": sheet, "rowIndex": row, "columnIndex": col},
                            "rows": [{"values": [cell(value) for value in line]} for line in rows],
                            "fields": "userEnteredValue"}}


def dashboard_rows(orders_title):
    order, moment, updated = register_columns(orders_title, "A", "I", "N")
    start = [[""] * len(WIDTHS) for _ in range(DETAIL_HEADER + 2)]
    start[0][0] = TITLE
    start[2][1] = '=COUNTIF($AA$2:$AA,"?*")&" matching orders"'
    start[2][8] = (
        f'=IFNA("Latest order update: "&INDEX(SORT(FILTER({{{moment},{updated}}},'
        f'ROW({order})>1,{order}<>"",{updated}<>""),1,FALSE),1,2)&" IST","No orders synced")'
    )
    for column, label, option in ((1, "Status", "All statuses"), (3, "Delivery window", "All dates"),
                                  (5, "Customer", "All customers")):
        start[4][column], start[5][column] = label, option

    metrics = (
        (1, "Matching orders", '=COUNTIF($AA$2:$AA,"?*")'),
        (3, "Open orders", "=SUM($AN$2:$AN$4)"),
        (5, "Delivered", "=$AN$5"),
        (7, "Order value", '=SUMIFS($AF$2:$AF,$AE$2:$AE,"<>Cancelled",$AE$2:$AE,"<>Archived")'),
        (9, "Outstanding balance", '=SUMIFS($AH$2:$AH,$AE$2:$AE,"<>Cancelled",$AE$2:$AE,"<>Archived")'),
        (11, "Payments received", '=SUMIFS($AG$2:$AG,$AE$2:$AE,"<>Cancelled",$AE$2:$AE,"<>Archived")'),
    )
    for column, title, formula in metrics:
        start[7][column], start[8][column] = title, formula

    start[DETAIL_HEADER - 1][1] = "Order details"
    start[DETAIL_HEADER - 1][8] = '=IF(COUNTIF($AA$2:$AA,"?*")>100,"First 100 by delivery date","Sorted by delivery date")'
    start[DETAIL_HEADER][1:] = COLUMNS
    start[DETAIL_HEADER + 1][1] = (
        '=IFNA(ARRAY_CONSTRAIN(FILTER($AA$2:$AL,$AA$2:$AA<>""),100,12),"No orders match the filters")'
    )
    return start


def register_columns(title, *letters):
    return [f"{tab_ref(title)}!${letter}:${letter}" for letter in letters]


def calculation_rows(orders_title):
    order, customer, items, due, state, value, paid, balance, art, stock, delivered, updated = register_columns(
        orders_title, "A", "B", "J", "C", "D", "E", "F", "G", "K", "L", "M", "N")
    # Whole-column references keep row 2 in the dashboard when the provider inserts a row.
    valid = f'ROW({order})>1,{order}<>""'
    date = f'IF({due}="","",IFERROR(INT({due}),IFERROR(DATEVALUE({due}),"")))'
    selected_fields = (
        order, customer, items, date, state, *(f"IFERROR(1*{column},0)" for column in (value, paid, balance)),
        art, stock, delivered, updated,
    )
    active = f'(({state}="Confirmed")+({state}="In Production")+({state}="Ready"))'
    window = (
        f'(($D$6="All dates")+($D$6="")+'
        f'($D$6="Next 7 days")*({date}>=TODAY())*({date}<TODAY()+7)+'
        f'($D$6="Next 30 days")*({date}>=TODAY())*({date}<TODAY()+30)+'
        f'($D$6="This month")*({date}>=EOMONTH(TODAY(),-1)+1)*({date}<=EOMONTH(TODAY(),0))+'
        f'($D$6="Overdue")*({date}<TODAY())*({date}>0)*{active})>0'
    )
    filtered = (
        f'=ARRAYFORMULA(IFNA(SORT(FILTER({{{",".join(selected_fields)}}},{valid},'
        f'(({state}=$B$6)+($B$6="All statuses")+($B$6=""))>0,'
        f'(({customer}=$F$6)+($F$6="All customers")+($F$6=""))>0,{window}),4,TRUE),""))'
    )
    customers = f'=IFNA(VSTACK("All customers",SORT(UNIQUE(FILTER({customer},{valid},{customer}<>"")))),"All customers")'
    return filtered, customers


def chart_rows():
    live_state, due, art, stock = ("$AE$2:$AE", "$AD$2:$AD", "$AI$2:$AI", "$AJ$2:$AJ")
    active = STATUSES[:3]
    def work_count(criteria):
        return "=" + "+".join(f'COUNTIFS({live_state},"{phase}",{criteria})' for phase in active)

    queue = (
        ("Overdue", work_count(f'{due},">0",{due},"<"&TODAY()')),
        ("Due in 3 days", work_count(f'{due},">="&TODAY(),{due},"<="&TODAY()+3')),
        ("Artwork to review", f'=SUMPRODUCT(--REGEXMATCH({live_state},"^({"|".join(active)})$"),--REGEXMATCH({art},"^(Missing|Uploaded|Awaiting approval)$"))'),
        ("Stock blockers", work_count(f'{stock},"?*"')),
    )
    rows = [["Status", "Orders", "Month", "Order value (INR)", "Work queue", "Orders"]]
    for i, state in enumerate(STATUSES):
        r = i + 2
        month = f'=EDATE(EOMONTH(IF(COUNT({due}),MAX({due}),TODAY()),-1)+1,{i-5})'
        amount = f'=SUMIFS($AF$2:$AF,{due},">="&AO{r},{due},"<"&EDATE(AO{r},1),{live_state},"<>Cancelled",{live_state},"<>Archived")'
        rows.append([state, f'=COUNTIF({live_state},AM{r})', month, amount, *(queue[i] if i < len(queue) else ("", ""))])
    return rows


def source_range(sheet, column, count):
    return {"sourceRange": {"sources": [grid(sheet, 0, count, column, column + 1)]}}


def dashboard_charts(sheet):
    def chart(title, start_col, width, spec):
        common = {"title": title, "fontName": "Arial", "hiddenDimensionStrategy": "SHOW_ALL",
                  "titleTextFormat": {"bold": True, "fontSize": 13, "foregroundColor": rgb(INK)},
                  "backgroundColorStyle": {"rgbColor": rgb(WHITE)}}
        return {"addChart": {"chart": {"spec": common | spec, "position": {"overlayPosition": {
            "anchorCell": {"sheetId": sheet, "rowIndex": CHART_ROW, "columnIndex": start_col},
            "offsetXPixels": 3, "offsetYPixels": 2, "widthPixels": width, "heightPixels": 251,
        }}}}}

    def basic(kind, labels, values, count, color):
        return {"basicChart": {
            "chartType": kind, "legendPosition": "NO_LEGEND", "headerCount": 1,
            "domains": [{"domain": source_range(sheet, labels, count)}],
            "series": [{"series": source_range(sheet, values, count), "targetAxis": "LEFT_AXIS",
                        "colorStyle": {"rgbColor": rgb(color)}}],
        }}

    return [
        chart("Orders by status", 1, sum(WIDTHS[1:4]) - 14, {"pieChart": {
            "domain": source_range(sheet, 38, 7), "series": source_range(sheet, 39, 7),
            "legendPosition": "RIGHT_LEGEND", "pieHole": .60,
        }}),
        chart("Order value by delivery month (INR)", 4, sum(WIDTHS[4:8]) - 14, basic("COLUMN", 40, 41, 7, TEAL)),
        chart("Orders needing attention", 8, sum(WIDTHS[8:11]) - 14, basic("BAR", 42, 43, 5, PLUM)),
    ]


def dropdown(sheet, col, values, kind="ONE_OF_LIST"):
    return {"setDataValidation": {"range": grid(sheet, 5, 6, col, col + 1), "rule": {
        "condition": {"type": kind, "values": [{"userEnteredValue": option} for option in values]},
        "strict": True, "showCustomUi": True,
    }}}


def dashboard_requests(sheet, orders_title, rows=1000, columns=26):
    end = DETAIL_HEADER + 1 + DETAIL_ROWS
    base = {"horizontalAlignment": "LEFT", "verticalAlignment": "MIDDLE", "wrapStrategy": "CLIP",
            "textFormat": {"fontFamily": "Arial", "fontSize": 10, "foregroundColor": rgb(INK)}}

    def paint(r1, r2, c1, c2, fill, color=INK, size=10, bold=False, **extra):
        return cell_style(grid(sheet, r1, r2, c1, c2), {
            **base, "backgroundColor": rgb(fill), "textFormat": {
                "fontFamily": "Arial", "fontSize": size, "foregroundColor": rgb(color), "bold": bold},
            **extra,
        })

    def merge(r1, r2, c1, c2):
        return {"mergeCells": {"range": grid(sheet, r1, r2, c1, c2), "mergeType": "MERGE_ALL"}}

    def highlight(formula, r1, r2, c1, c2, fill, color=INK, index=0):
        return {"addConditionalFormatRule": {"index": index, "rule": {
            "ranges": [grid(sheet, r1, r2, c1, c2)],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": formula}]},
                            "format": {"backgroundColor": rgb(fill), "textFormat": {"foregroundColor": rgb(color)}}},
        }}}

    filtered, customers = calculation_rows(orders_title)
    requests = [
        {"updateSheetProperties": {"properties": {
            "sheetId": sheet, "gridProperties": {"rowCount": max(rows, end), "columnCount": max(columns, 45),
                                                 "frozenRowCount": 3, "hideGridlines": True},
            "tabColorStyle": {"rgbColor": rgb(TEAL)}},
            "fields": "gridProperties(rowCount,columnCount,frozenRowCount,hideGridlines),tabColorStyle"}},
        *column_widths(sheet, WIDTHS),
        dimensions(sheet, "COLUMNS", HELPER_COLUMN, 45, hiddenByUser=True),
        dimensions(sheet, "ROWS", 0, 2, pixelSize=23),
        dimensions(sheet, "ROWS", 2, 3, pixelSize=24),
        dimensions(sheet, "ROWS", 3, 4, pixelSize=10),
        dimensions(sheet, "ROWS", 4, 6, pixelSize=25),
        dimensions(sheet, "ROWS", 6, 7, pixelSize=9),
        dimensions(sheet, "ROWS", 7, 10, pixelSize=25),
        dimensions(sheet, "ROWS", 10, 12, pixelSize=10),
        dimensions(sheet, "ROWS", CHART_ROW, DETAIL_HEADER - 1, pixelSize=19),
        dimensions(sheet, "ROWS", DETAIL_HEADER - 1, DETAIL_HEADER + 1, pixelSize=26),
        dimensions(sheet, "ROWS", DETAIL_HEADER + 1, end, pixelSize=22),
        paint(0, end, 0, 13, PAPER),
        merge(0, 2, 0, 13),
        paint(0, 2, 0, 13, DEEP, WHITE, 21, True, padding={"left": 24, "right": 6, "top": 4, "bottom": 4}),
        merge(2, 3, 1, 8), merge(2, 3, 8, 13),
        paint(2, 3, 1, 13, PAPER, MUTED),
    ]
    for lo, hi in ((1, 3), (3, 5), (5, 9)):
        requests.extend([merge(4, 5, lo, hi), merge(5, 6, lo, hi),
                         paint(4, 5, lo, hi, PAPER, MUTED, 10, True),
                         paint(5, 6, lo, hi, AMBER, INK, 11, True)])
    requests.extend([dropdown(sheet, 1, ("All statuses", *STATUSES)), dropdown(sheet, 3, WINDOWS),
                     dropdown(sheet, 5, ("=$AS$2:$AS",), "ONE_OF_RANGE")])
    for lo, fill in zip(range(1, 13, 2), ("#E2F1EB", "#E6F3F0", "#EBF0FA", "#E6F3F0", "#FBEEDB", "#EDEAF7")):
        hi = lo + 2
        format_number = {} if lo < 7 else {"numberFormat": INR_FORMAT}
        requests += [
            merge(7, 8, lo, hi), merge(8, 10, lo, hi),
            paint(7, 8, lo, hi, fill, MUTED, 10, True, horizontalAlignment="CENTER"),
            paint(8, 10, lo, hi, fill, INK, 18, True, horizontalAlignment="CENTER", **format_number),
        ]
    requests += [
        merge(DETAIL_HEADER - 1, DETAIL_HEADER, 1, 8),
        merge(DETAIL_HEADER - 1, DETAIL_HEADER, 8, 13),
        paint(DETAIL_HEADER - 1, DETAIL_HEADER, 1, 13, DEEP, WHITE, 12, True),
        paint(DETAIL_HEADER, DETAIL_HEADER + 1, 1, 13, "#DCEAE5", INK, 10, True, horizontalAlignment="CENTER"),
        paint(DETAIL_HEADER + 1, end, 1, 13, WHITE),
        cell_style(grid(sheet, DETAIL_HEADER + 1, end, 4, 5), {"numberFormat": DATE_FORMAT}),
        cell_style(grid(sheet, DETAIL_HEADER + 1, end, 6, 9), {"numberFormat": INR_FORMAT, "horizontalAlignment": "RIGHT"}),
        cell_style(grid(sheet, 1, 7, 40, 41), {"numberFormat": {"type": "DATE", "pattern": "mmm yy"}}),
        cell_style(grid(sheet, 1, 7, 41, 42), {"numberFormat": INR_FORMAT}),
    ]
    first = DETAIL_HEADER + 2
    requests += [
        highlight(f'=AND($B{first}<>"",MOD(ROW(),2)=0)', DETAIL_HEADER + 1, end, 1, 13, "#F5F9F7"),
        highlight(f'=AND($E{first}>0,$E{first}<TODAY(),OR($F{first}="Confirmed",$F{first}="In Production",$F{first}="Ready"))',
                  DETAIL_HEADER + 1, end, 4, 5, "#FBE4DE", "#892F25"),
        highlight(f'=$F{first}="Delivered"', DETAIL_HEADER + 1, end, 5, 6, "#DBF1E4", "#176039"),
        highlight(f'=$F{first}="In Production"', DETAIL_HEADER + 1, end, 5, 6, "#E6EBFA", "#3A4B84"),
        highlight(f'=$K{first}<>""', DETAIL_HEADER + 1, end, 10, 11, AMBER, "#774E1C"),
        write_rows(sheet, dashboard_rows(orders_title)),
        write_rows(sheet, [COLUMNS, (filtered,)], col=HELPER_COLUMN),
        write_rows(sheet, chart_rows(), col=38),
        write_rows(sheet, [("Customer choices",), (customers,)], col=44),
        *dashboard_charts(sheet),
    ]
    return requests
