"""Default data (chart of accounts and GCT codes) loaded into a new database."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import sqlalchemy as sa

CHART_FILE = Path(__file__).resolve().parent / "chart_jm.json"


CURRENCIES = [  # code, name, symbol
    ("JMD", "Jamaican dollar", "J$"), ("USD", "US dollar", "US$"), ("CAD", "Canadian dollar", "C$"),
    ("GBP", "British pound", "£"), ("EUR", "Euro", "€"), ("TTD", "Trinidad and Tobago dollar", "TT$"),
    ("BBD", "Barbados dollar", "Bds$"), ("KYD", "Cayman Islands dollar", "CI$"), ("XCD", "East Caribbean dollar", "EC$"),
    ("BSD", "Bahamian dollar", "B$"), ("GYD", "Guyanese dollar", "G$"), ("CNY", "Chinese yuan", "¥"),
]


def load_currencies(conn: sa.Connection, home: str = "JMD") -> None:
    """The currency list (only the home currency turned on). Safe to repeat."""
    if not sa.inspect(conn).has_table("currencies"):
        return
    cur = sa.Table("currencies", sa.MetaData(), autoload_with=conn)
    if conn.execute(sa.select(sa.func.count()).select_from(cur)).scalar():
        return
    rows = [{"code": c, "name": n, "symbol": s, "is_active": c == home} for c, n, s in CURRENCIES]
    if home not in {c for c, _, _ in CURRENCIES}:
        rows.append({"code": home, "name": home, "symbol": home, "is_active": True})
    conn.execute(cur.insert(), rows)


VENDOR_TYPES = ["Materials and stock", "Subcontractor", "Professional services", "Utilities", "Rent",
                "Transport and freight", "Equipment", "Government and statutory", "Other"]


def load_vendor_types(conn: sa.Connection) -> None:
    """Starting supplier types; the user can add their own. Safe to repeat."""
    if not sa.inspect(conn).has_table("vendor_types"):
        return
    t = sa.Table("vendor_types", sa.MetaData(), autoload_with=conn)
    if conn.execute(sa.select(sa.func.count()).select_from(t)).scalar():
        return
    conn.execute(t.insert(), [{"name": n, "is_active": True} for n in VENDOR_TYPES])


def load_defaults(conn: sa.Connection) -> None:
    """Insert the default accounts and tax codes into empty tables. Safe to repeat."""
    load_currencies(conn)
    load_vendor_types(conn)
    if sa.inspect(conn).has_table("warehouses"):
        wh = sa.Table("warehouses", sa.MetaData(), autoload_with=conn)
        if not conn.execute(sa.select(sa.func.count()).select_from(wh)).scalar():
            conn.execute(wh.insert(), [{"name": "Main warehouse", "code": "MAIN", "is_default": True,
                                        "is_active": True}])
    data = json.loads(CHART_FILE.read_text(encoding="utf-8"))
    meta = sa.MetaData()
    accounts = sa.Table("accounts", meta, autoload_with=conn)
    tax_codes = sa.Table("tax_codes", meta, autoload_with=conn)
    tax_rates = sa.Table("tax_rates", meta, autoload_with=conn)

    if conn.execute(sa.select(sa.func.count()).select_from(accounts)).scalar() == 0:
        conn.execute(
            accounts.insert(),
            [
                {
                    "code": a["code"],
                    "name": a["name"],
                    "type": a["type"],
                    "subtype": a["subtype"],
                    "system_key": a.get("system_key"),
                    "is_active": True,
                }
                for a in data["accounts"]
            ],
        )

    if conn.execute(sa.select(sa.func.count()).select_from(tax_codes)).scalar() == 0:
        for tc in data["tax_codes"]:
            tc_id = conn.execute(
                tax_codes.insert()
                .values(code=tc["code"], name=tc["name"], kind=tc["kind"], is_active=True)
                .returning(tax_codes.c.id)
            ).scalar_one()
            conn.execute(
                tax_rates.insert(),
                [
                    {"tax_code_id": tc_id, "effective_from": date.fromisoformat(d), "rate": Decimal(r)}
                    for d, r in tc["rates"]
                ],
            )
