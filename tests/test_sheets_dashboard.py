from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from printpilot.sheets import BASE_COLUMNS, COLUMNS, DASH_TITLE, upsert
from printpilot.sheets_dashboard import DETAIL_HEADER, calculation_rows


class Workbook:
    def __init__(self, register=None, dashboard=None):
        self.writes = []
        self.register = register or []
        self.dashboard = dashboard or []

    @staticmethod
    def result(value):
        return SimpleNamespace(execute=lambda **_:value)

    def get(self, **_):
        return self.result({"sheets":[{"properties":{"sheetId":1,"title":"Orders"}},
                                      {"properties":{"sheetId":2,"title":"Dashboard"}}]})

    def values(self):
        return self

    def batchGet(self, **_):
        return self.result({"valueRanges":[{"values":self.register},{"values":self.dashboard}]})

    def batchUpdate(self, **data):
        self.writes.append(("batch",data))
        return self.result({})

    def append(self, **data):
        self.writes.append(("append",data))
        return self.result({})

    def update(self, **data):
        self.writes.append(("update",data))
        return self.result({})


@pytest.fixture
def order():
    return {"number":"PP-2026-0012","customer":"Sample","due":"2026-12-14","status":"Delivered","version":4,
            "updated":"2026-12-14T09:00:00+00:00","delivered_at":"2026-12-14T08:00:00+00:00",
            "quote":{"total":"2000.50","lines":[{"product":"Brochure","quantity":200,"unit":"copy"}]},
            "paid":"100.00","balance":"1900.50","artwork":{"state":"Approved"},"stock":{"issues":[]}}


def test_dashboard_and_register_layout_and_typed_cells(order):
    book=Workbook()
    upsert(book,"example","Orders","Dashboard",order)
    assert [kind for kind,_ in book.writes]==["batch","append"]
    layout=book.writes[0][1]["body"]["requests"]
    assert any("setBasicFilter" in request for request in layout)
    assert any("addConditionalFormatRule" in request for request in layout)
    values=[request["updateCells"] for request in layout if "updateCells" in request]
    assert values[0]["rows"][0]["values"][-1]["userEnteredValue"]["stringValue"]==COLUMNS[-1]
    assert values[1]["rows"][0]["values"][0]["userEnteredValue"]["stringValue"]==DASH_TITLE
    assert "FILTER($AA$2:$AL" in values[1]["rows"][DETAIL_HEADER+1]["values"][1]["userEnteredValue"]["formulaValue"]
    filter_formula, _ = calculation_rows("Printer's Orders")
    assert "'Printer''s Orders'!$A:$A" in filter_formula
    assert all(ref in filter_formula for ref in ("$B$6","$D$6","$F$6"))
    assert sum("addChart" in request for request in layout)==3
    assert sum("setDataValidation" in request for request in layout)==3
    assert book.writes[1][1]["insertDataOption"]=="OVERWRITE"
    row=book.writes[1][1]["body"]["values"][0]
    assert row[2]==(date(2026,12,14)-date(1899,12,30)).days
    assert row[4:7]==[2000.5,100.0,1900.5]
    assert row[12]=="14 Dec 2026 13:30"


def test_dashboard_preserves_unrelated_tabs_and_upserts_legacy_data(order):
    legacy = [order["number"],order["customer"],order["due"],"Confirmed","2000.5","100","1900.5",3,order["updated"]]
    conflict=Workbook(register=[list(BASE_COLUMNS),legacy],dashboard=[["Other report"]])
    with pytest.raises(ValueError,match="unrelated"):
        upsert(conflict,"example","Orders","Dashboard",order)
    assert not conflict.writes
    book=Workbook(register=[list(BASE_COLUMNS),legacy],dashboard=[[DASH_TITLE]])
    upsert(book,"example","Orders","Dashboard",order)
    assert book.writes[-1][1]["range"]=="'Orders'!A2:N2"
    older = deepcopy(order)
    older["version"] = 2
    newer=Workbook(register=[list(COLUMNS),legacy],dashboard=[[DASH_TITLE]])
    upsert(newer,"example","Orders","Dashboard",older)
    assert not newer.writes
