"""Stage 10: form settings with a logo, search, attachments, custom fields,
importing lists."""

import base64
import io

import pytest

from tests.conftest import login


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def logo_png(color=(31, 111, 92)) -> bytes:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(img).rectangle((20, 20, 880, 280), fill=color)
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def test_form_settings_and_logo(api):
    cust = api.post("/api/customers", json={"name": "Logo Test"}).json()
    inv = api.post("/api/invoices", json={"customer_id": cust["id"], "invoice_date": "2026-12-01", "lines": [
        {"description": "Work", "quantity": "1", "unit_price": "1000"}]}).json()
    before = api.get(f"/api/invoices/{inv['id']}/pdf").content
    assert api.get("/api/settings/forms").json()["has_logo"] is False
    bad = api.put("/api/settings/forms", json={"accent": "green"})
    assert bad.status_code == 400 and "#1f6f5c" in bad.json()["detail"]
    notpic = api.put("/api/settings/forms", json={"logo_base64": b64(b"not a picture")})
    assert notpic.status_code == 400
    s = api.put("/api/settings/forms", json={"accent": "#7A1F2B", "logo_base64": b64(logo_png()),
                                             "invoice_footer": "Cheques payable to Logo Test Ltd",
                                             "payment_instructions": "NCB account 123456, Half Way Tree branch",
                                             "show_item_codes": False}).json()
    assert s["has_logo"] and s["accent"] == "#7a1f2b"
    from PIL import Image
    stored = Image.open(io.BytesIO(base64.b64decode(s["logo_png"])))
    assert stored.width == 600                       # shrunk to fit
    after = api.get(f"/api/invoices/{inv['id']}/pdf").content
    assert b"/Subtype /Image" in after and b"/Subtype /Image" not in before
    text = _pdf_text(after)
    assert "Cheques payable to Logo Test Ltd" in text and "NCB account 123456" in text
    statement = api.get(f"/api/customers/{cust['id']}/statement/pdf",
                        params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).content
    assert b"/Subtype /Image" in statement and "NCB account 123456" in _pdf_text(statement)
    preview = api.post("/api/settings/forms/preview", json={"accent": "#000000", "remove_logo": True})
    assert preview.content.startswith(b"%PDF") and b"/Subtype /Image" not in preview.content
    assert api.get("/api/settings/forms").json()["has_logo"] is True   # the preview saved nothing
    api.put("/api/settings/forms", json={"remove_logo": True})
    assert api.get("/api/settings/forms").json()["has_logo"] is False


def _pdf_text(data: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def test_search(api):
    c = api.post("/api/customers", json={"name": "Montego Bay Marine", "phone": "876-555-0199"}).json()
    api.post("/api/vendors", json={"name": "Marine Supplies Co"})
    inv = api.post("/api/invoices", json={"customer_id": c["id"], "invoice_date": "2026-12-01", "reference": "PO-7781",
                                          "lines": [{"description": "Rope", "quantity": "1", "unit_price": "4321"}]}).json()
    api.post("/api/expenses", json={"payee_name": "Hardware", "expense_date": "2026-12-02", "method": "cheque",
                                    "lines": [{"account_id": next(a["id"] for a in api.get("/api/accounts").json()
                                                                  if a["subtype"] == "expense"),
                                               "description": "x", "quantity": "1", "unit_price": "100"}]})
    labels = lambda q: [(r["label"], r["title"]) for r in api.get("/api/search", params={"q": q}).json()]  # noqa: E731
    assert labels("marine") == [("Customer", "Montego Bay Marine"), ("Supplier", "Marine Supplies Co")]
    assert ("Invoice", inv["number"]) in [(l, t.replace("Invoice ", "")) for l, t in labels("PO-7781")]
    assert labels("555-0199") == [("Customer", "Montego Bay Marine")]
    assert ("Invoice", f"Invoice {inv['number']}") in labels("4,969.15")       # the total with GCT
    assert ("Expense", "Expense EXP-00001") in labels("1001")                  # cheque number
    assert labels("x") == []


def test_attachments(api):
    cust = api.post("/api/customers", json={"name": "Files Ltd"}).json()
    a = api.post("/api/attachments", json={"owner_type": "customer", "owner_id": cust["id"], "filename": "C:\\docs\\contract.pdf",
                                           "content_base64": b64(b"%PDF-1.4 contract"), "note": "Signed"})
    assert a.status_code == 201 and a.json()["filename"] == "contract.pdf"
    assert a.json()["content_type"] == "application/pdf"
    files = api.get("/api/attachments", params={"owner_type": "customer", "owner_id": cust["id"]}).json()
    assert [f["filename"] for f in files] == ["contract.pdf"]
    got = api.get(f"/api/attachments/{files[0]['id']}/file")
    assert got.content == b"%PDF-1.4 contract"
    assert api.post("/api/attachments", json={"owner_type": "planet", "owner_id": 1, "filename": "x",
                                              "content_base64": b64(b"x")}).status_code == 400
    assert api.post("/api/attachments", json={"owner_type": "customer", "owner_id": 999, "filename": "x",
                                              "content_base64": b64(b"x")}).status_code == 400
    big = api.post("/api/attachments", json={"owner_type": "customer", "owner_id": cust["id"], "filename": "big.bin",
                                             "content_base64": b64(b"0" * (10 * 1024 * 1024 + 1))})
    assert big.status_code in (400, 422)
    api.post("/api/users", json={"username": "vic", "full_name": "Vic", "role": "viewer", "password": "Temp1234x"})
    h = {"Authorization": f"Bearer {login(api, 'vic', 'Temp1234x').json()['token']}"}
    assert api.delete(f"/api/attachments/{files[0]['id']}", headers=h).status_code == 403
    assert api.get(f"/api/attachments/{files[0]['id']}/file", headers=h).status_code == 200
    assert api.delete(f"/api/attachments/{files[0]['id']}").status_code == 200
    assert api.get("/api/attachments", params={"owner_type": "customer", "owner_id": cust["id"]}).json() == []


def test_custom_fields(api):
    parish = api.post("/api/custom-fields", json={"applies_to": "customer", "name": "Parish", "kind": "choice",
                                                  "choices": ["Kingston", "St. Andrew", "St. James"]}).json()
    limit = api.post("/api/custom-fields", json={"applies_to": "customer", "name": "Credit limit",
                                                 "kind": "number"}).json()
    assert api.post("/api/custom-fields", json={"applies_to": "customer", "name": "parish"}).status_code == 400
    assert api.post("/api/custom-fields", json={"applies_to": "customer", "name": "X", "kind": "choice"}).status_code == 400
    c = api.post("/api/customers", json={"name": "Custom Co", "custom": {str(parish["id"]): "St. James",
                                                                         str(limit["id"]): "50,000"}})
    assert c.status_code == 201, c.text
    assert c.json()["custom"] == {str(parish["id"]): "St. James", str(limit["id"]): "50000"}
    bad = api.put(f"/api/customers/{c.json()['id']}", json={**c.json(), "custom": {str(parish["id"]): "Mars"}})
    assert bad.status_code == 400 and "must be one of" in bad.json()["detail"]
    bad = api.put(f"/api/customers/{c.json()['id']}", json={**c.json(), "custom": {str(limit["id"]): "lots"}})
    assert bad.status_code == 400
    # Turning a field off keeps its values; searching finds custom values.
    api.put(f"/api/custom-fields/{limit['id']}", json={**limit, "is_active": False})
    upd = api.put(f"/api/customers/{c.json()['id']}", json={**c.json(), "custom": {str(parish["id"]): "Kingston"}}).json()
    assert upd["custom"] == {str(parish["id"]): "Kingston", str(limit["id"]): "50000"}
    assert [r["title"] for r in api.get("/api/search", params={"q": "Kingston"}).json()] == ["Custom Co"]
    shelf = api.post("/api/custom-fields", json={"applies_to": "item", "name": "Shelf"}).json()
    it = api.post("/api/items", json={"code": "A1", "name": "Thing", "custom": {str(shelf["id"]): "B-4"}}).json()
    assert it["custom"] == {str(shelf["id"]): "B-4"}
    vf = api.post("/api/custom-fields", json={"applies_to": "vendor", "name": "Since", "kind": "date"}).json()
    v = api.post("/api/vendors", json={"name": "Dated", "custom": {str(vf["id"]): "2020-05-01"}})
    assert v.status_code == 201 and v.json()["custom"] == {str(vf["id"]): "2020-05-01"}
    assert len(api.get("/api/custom-fields", params={"applies_to": "customer"}).json()) == 1
    viewer = api.post("/api/users", json={"username": "vi2", "full_name": "V", "role": "accountant",
                                          "password": "Temp1234x"})
    h = {"Authorization": f"Bearer {login(api, 'vi2', 'Temp1234x').json()['token']}"}
    assert api.post("/api/custom-fields", headers=h, json={"applies_to": "item", "name": "Z"}).status_code == 403


CUSTOMERS_CSV = """Customer Name,Contact,E-mail,Phone,TRN,Terms,Parish
Ocho Rios Hotel,Ann Brown,ann@ochohotel.jm,876-974-1000,111222333,Net 30,St. Ann
Negril Divers,Paul Grant,,876-957-2000,,15,Westmoreland
"""


def test_import_customers(api):
    parish = api.post("/api/custom-fields", json={"applies_to": "customer", "name": "Parish"}).json()
    api.post("/api/customers", json={"name": "Negril Divers", "phone": "old"})
    pre = api.post("/api/import/customer/preview", json={"filename": "list.csv",
                                                         "content_base64": b64(CUSTOMERS_CSV.encode())}).json()
    assert pre["mapping"] == {"name": "Customer Name", "contact_name": "Contact", "email": "E-mail", "phone": "Phone",
                              "trn": "TRN", "terms_days": "Terms", f"custom:{parish['id']}": "Parish"}
    assert [r["status"] for r in pre["rows"]] == ["new", "exists"]
    assert pre["rows"][0]["values"]["terms_days"] == 30
    r = api.post("/api/import/customer", json={"filename": "list.csv", "content_base64": b64(CUSTOMERS_CSV.encode())}).json()
    assert (r["added"], r["updated"], r["skipped"]) == (1, 0, 1)
    hotel = next(c for c in api.get("/api/customers").json() if c["name"] == "Ocho Rios Hotel")
    assert hotel["trn"] == "111-222-333" and hotel["custom"] == {str(parish["id"]): "St. Ann"}
    r = api.post("/api/import/customer", json={"filename": "list.csv", "content_base64": b64(CUSTOMERS_CSV.encode()),
                                               "mode": "update"}).json()
    assert (r["added"], r["updated"]) == (0, 2)
    divers = next(c for c in api.get("/api/customers").json() if c["name"] == "Negril Divers")
    assert divers["phone"] == "876-957-2000" and divers["terms_days"] == 15
    # A bad row stops the whole import and nothing is saved.
    bad = "Name,Terms\nGood Co,30\nBad Co,soon\n"
    r = api.post("/api/import/customer", json={"filename": "b.csv", "content_base64": b64(bad.encode())}).json()
    assert r["error_count"] == 1 and r["errors"][0]["row"] == 3
    assert not any(c["name"] == "Good Co" for c in api.get("/api/customers").json())
    nohead = api.post("/api/import/customer/preview", json={"filename": "x.csv",
                                                            "content_base64": b64(b"Foo,Bar\n1,2\n")}).json()
    assert "Choose which column holds: name" in nohead["problem"]
    mapped = api.post("/api/import/customer", json={"filename": "x.csv", "content_base64": b64(b"Foo,Bar\nZed Ltd,2\n"),
                                                    "mapping": {"name": "Foo"}}).json()
    assert mapped["added"] == 1


def test_import_items_from_excel_and_vendors(api):
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["Item Code", "Description", "Type", "Sales Price", "Cost"])
    ws.append(["T100", "Tile 12x12", "Inventory Part", 450, 200.5])
    ws.append(["LAB", "Labour per hour", "Service", 3000, None])
    out = io.BytesIO()
    wb.save(out)
    r = api.post("/api/import/item", json={"filename": "items.xlsx", "content_base64": b64(out.getvalue())}).json()
    assert r["added"] == 2, r
    items = {i["code"]: i for i in api.get("/api/items").json()}
    assert items["T100"]["price"] == "450.0000" and items["T100"]["cost"] == "200.5000"
    assert items["LAB"]["kind"] == "service" and items["T100"]["kind"] == "product"
    vend = "Vendor,Phone,Print on cheque as\nCarib Cement,876-1,Caribbean Cement Co.\n"
    r = api.post("/api/import/vendor", json={"filename": "v.csv", "content_base64": b64(vend.encode())}).json()
    assert r["added"] == 1
    v = api.get("/api/vendors").json()[0]
    assert v["print_name"] == "Caribbean Cement Co."
    assert api.post("/api/import/planet", json={"filename": "v.csv", "content_base64": b64(b"a\n1")}).status_code == 404
