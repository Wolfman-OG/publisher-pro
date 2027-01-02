"""Used by test_linux_deb.sh: enter some data through the API, or check it is still there.

    python3 scripts/linux_test_data.py create|check
"""

import datetime
import json
import sys
import time
import urllib.request

URL = "http://127.0.0.1:8765/api"
USER = {"username": "admin", "password": "Smoke-Test-8488"}


def call(path, body=None, token=None, method=None, company=None):
    headers = {"Content-Type": "application/json"}
    if company:
        headers["X-Company"] = company
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(URL + path, json.dumps(body).encode() if body is not None else None, headers,
                                 method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"null")


for _ in range(60):
    try:
        call("/health")
        break
    except OSError:
        time.sleep(1)

if sys.argv[1] == "create":
    call("/setup", {"company": {"name": "Smoke Test Ltd", "country": "JM"}, "admin": {**USER, "full_name": "Admin"}})
    token = call("/auth/login", USER)["token"]
    customer = call("/customers", {"name": "Half Moon Resort"}, token)
    std = next(t["id"] for t in call("/tax-codes", token=token) if t["code"] == "S")
    call("/invoices", {"customer_id": customer["id"], "invoice_date": datetime.date.today().isoformat(),
                       "lines": [{"description": "Tiles", "quantity": "2", "unit_price": "1000", "tax_code_id": std}]},
         token)
    call("/backups", token=token, method="POST")
    # A second company has its own database: both must survive.
    second = call("/companies", {"name": "Second Company Ltd", "country": "JM"}, token)["id"]
    token = call("/auth/login", USER, company=second)["token"]
    call("/customers", {"name": "Negril Villas"}, token, company=second)
else:
    token = call("/auth/login", USER)["token"]
    assert "Half Moon Resort" in json.dumps(call("/customers", token=token)), "the customer is gone"
    assert "Half Moon Resort" in json.dumps(call("/invoices", token=token)), "the invoice is gone"
    call("/backups", token=token, method="POST")    # the bundled pg_dump works
    second = next(c["id"] for c in call("/companies", token=token) if c["name"] == "Second Company Ltd")
    token = call("/auth/login", USER, company=second)["token"]
    assert "Negril Villas" in json.dumps(call("/customers", token=token, company=second)), "the second company is gone"
print("data", sys.argv[1], "ok")
