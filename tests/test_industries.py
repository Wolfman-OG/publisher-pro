"""Stage 15c: industry setups."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from server.services import industries
from tests.conftest import SETUP

FOLDER = Path(__file__).resolve().parents[1] / "server" / "seed" / "industries"


def test_every_industry_file_is_sound():
    chart = json.loads((FOLDER.parent / "chart_jm.json").read_text())
    base_codes = {a["code"] for a in chart["accounts"]}
    subtypes = {a["subtype"] for a in chart["accounts"]}
    all_ = industries.all_industries()
    assert len(all_) >= 12 and all_[0]["code"] == "general"
    for d in all_:
        codes = [a["code"] for a in d["accounts"]]
        assert len(codes) == len(set(codes)), d["code"]
        assert not set(codes) & base_codes, (d["code"], set(codes) & base_codes)   # never clashes with the chart
        for a in d["accounts"]:
            assert a["type"] in ("asset", "liability", "equity", "income", "expense") and a["subtype"] in subtypes, a
        own = set(codes) | base_codes
        for it in d["items"]:
            assert it["income_account"] in own and it.get("tax_code", "S") in ("S", "Z", "E"), it
            assert it["kind"] in ("service", "product")
        for f in d["custom_fields"]:
            assert f["applies_to"] in ("customer", "vendor", "item") and f["kind"] in ("text", "number", "date", "choice")
        assert d["tips"] and d["description"]


@pytest.mark.parametrize("code", [d["code"] for d in industries.all_industries()])
def test_each_applies_cleanly_twice(api, code):
    r = api.post("/api/industries/apply", json={"industry": code})
    assert r.status_code == 200, r.text
    out = r.json()
    d = industries.get(code)
    assert len(out["added"]["accounts"]) == len(d["accounts"]) and len(out["added"]["items"]) == len(d["items"])
    assert len(out["added"]["custom_fields"]) == len(d["custom_fields"])
    again = api.post("/api/industries/apply", json={"industry": code}).json()
    assert again["added"] == {"accounts": [], "items": [], "custom_fields": []}
    accounts = {a["code"]: a for a in api.get("/api/accounts").json()}
    assert all(a["code"] in accounts for a in d["accounts"])
    if code != "general":
        assert api.get("/api/industry").json()["industry"] == code


def test_chosen_at_setup_with_or_without_examples(client):
    body = json.loads(json.dumps(SETUP))
    body["company"].update(industry="construction", country="TT", industry_examples=False)
    r = client.post("/api/setup", json=body)
    assert r.status_code == 201, r.text
    token = client.post("/api/auth/login", json={"username": "admin", "password": "Secret123"}).json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    me = client.get("/api/auth/me").json()
    assert me["company"]["industry"] == "construction" and me["company"]["country"] == "TT"
    codes = {a["code"]: a["name"] for a in client.get("/api/accounts").json()}
    assert codes["1120"] == "Retentions Receivable" and "VAT" in codes["2100"]
    assert client.get("/api/items").json() == []                       # no examples asked for
    fields = {f["name"] for f in client.get("/api/custom-fields").json()}
    assert "Site address" in fields
    # a second industry adds to it, and a clash is reported, not overwritten
    out = client.post("/api/industries/apply", json={"industry": "hardware"}).json()
    assert any("2050" in s for s in out["skipped"])
    assert codes == {**codes, **{k: v for k, v in codes.items()}}
    assert {a["code"]: a["name"] for a in client.get("/api/accounts").json()}["2050"] == "Retentions Payable"
    items = {i["code"]: i for i in client.get("/api/items").json()}
    assert items["CEMENT-42"]["track_stock"] and items["CEMENT-42"]["unit"] == "bag"


def test_medical_examples_use_the_exempt_code(api):
    api.post("/api/industries/apply", json={"industry": "medical"})
    taxes = {t["id"]: t["code"] for t in api.get("/api/tax-codes").json()}
    items = {i["code"]: i for i in api.get("/api/items").json()}
    assert taxes[items["CONSULT"]["tax_code_id"]] == "E"


def test_list_is_public_and_apply_is_for_administrators(client, api):
    assert len(api.get("/api/industries", headers={"Authorization": ""}).json()) >= 12
    assert api.get("/api/industries/retail").json()["name"].startswith("Retail")
    assert api.post("/api/industries/apply", json={"industry": "nope"}).status_code == 400
    api.post("/api/users", json={"username": "clerk", "full_name": "Clerk", "role": "sales", "password": "Clerk1234"})
    t = api.post("/api/auth/login", json={"username": "clerk", "password": "Clerk1234"}).json()["token"]
    r = api.post("/api/industries/apply", json={"industry": "retail"}, headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 403


def test_new_company_with_an_industry(api):
    r = api.post("/api/companies", json={"name": "Negril Guest House", "industry": "hospitality"})
    assert r.status_code == 201, r.text
    assert api.post("/api/companies", json={"name": "Wrong Industry Ltd", "industry": "spaceflight"}).status_code == 400
    names = [c["name"] for c in api.get("/api/companies").json()]
    assert "Wrong Industry Ltd" not in names
    cid = r.json()["id"]
    t = api.post("/api/auth/login", json={"username": "admin", "password": "Secret123"},
                 headers={"X-Company": cid}).json()["token"]
    h = {"X-Company": cid, "Authorization": f"Bearer {t}"}
    rooms = api.get("/api/items", headers=h).json()
    assert any(i["code"] == "ROOM-NIGHT" for i in rooms)
    api.delete("/api/companies/current", params={"confirm_name": "Negril Guest House"}, headers=h)
