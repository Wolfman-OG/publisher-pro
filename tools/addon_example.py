#!/usr/bin/env python3
"""A small example add-on for Publisher Pro, using only Python's standard library.

Make a key in Publisher Pro (Company > Add-on Access > New key…), then:

    export PUBLISHER_PRO_KEY=pp_xxxxxxxx_...           (Windows: set PUBLISHER_PRO_KEY=...)
    python3 addon_example.py whoami
    python3 addon_example.py customers
    python3 addon_example.py add-customer "Online order: K. Brown" kbrown@example.com
    python3 addon_example.py invoice <customer id> "Floor tiles" 10 2000

and, to receive webhooks (Company > Add-on Access > Webhooks > New webhook…, address
http://<this computer>:8099/):

    python3 addon_example.py listen --port 8099 --secret whsec_...

Options: --server http://127.0.0.1:8765 (the default, this computer), --company <id> for a company
other than the first. Another computer reaches Publisher Pro only with Network Sharing on (https).
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer


def call(args, method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(args.server.rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", f"Bearer {args.key}")
    req.add_header("Content-Type", "application/json")
    if args.company:
        req.add_header("X-Company", args.company)
    ctx = ssl.create_default_context()
    if args.insecure:   # Publisher Pro's own certificate on the office network
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=30) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        detail = json.loads(e.read() or b"{}").get("detail", e.reason)
        sys.exit(f"Publisher Pro said {e.code}: {detail}")


def verify(secret: str, body: bytes, header: str, tolerance: int = 300) -> bool:
    """Check X-Publisher-Pro-Signature: t=<unix time>,v1=<HMAC-SHA256 of "<t>.<body>"> ."""
    try:
        parts = dict(p.split("=", 1) for p in header.split(","))
        ts = int(parts["t"])
    except (ValueError, KeyError):
        return False
    if abs(time.time() - ts) > tolerance:
        return False
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, parts.get("v1", ""))


def listen(port: int, secret: str) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if not verify(secret, body, self.headers.get("X-Publisher-Pro-Signature", "")):
                self.send_response(401)
                self.end_headers()
                print("Refused a delivery with a wrong signature")
                return
            event = json.loads(body)
            print(f"{event['occurred_at']}  {event['event']:<20} {event.get('summary') or ''}")
            self.send_response(204)   # any 2xx means "got it"; anything else is tried again later
            self.end_headers()

        def log_message(self, *a):
            pass

    print(f"Listening for Publisher Pro webhooks on port {port} (Ctrl+C to stop)")
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Example Publisher Pro add-on")
    p.add_argument("--server", default=os.environ.get("PUBLISHER_PRO_SERVER", "http://127.0.0.1:8765"))
    p.add_argument("--key", default=os.environ.get("PUBLISHER_PRO_KEY"))
    p.add_argument("--company", default=os.environ.get("PUBLISHER_PRO_COMPANY"))
    p.add_argument("--insecure", action="store_true", help="don't check the server's certificate")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    sub.add_parser("customers")
    a = sub.add_parser("add-customer")
    a.add_argument("name")
    a.add_argument("email", nargs="?")
    i = sub.add_parser("invoice")
    i.add_argument("customer_id", type=int)
    i.add_argument("description")
    i.add_argument("quantity")
    i.add_argument("unit_price")
    l_ = sub.add_parser("listen")
    l_.add_argument("--port", type=int, default=8099)
    l_.add_argument("--secret", required=True)
    args = p.parse_args(argv)
    if args.cmd == "listen":
        listen(args.port, args.secret)
        return 0
    if not args.key:
        sys.exit("Give the add-on key with --key or PUBLISHER_PRO_KEY")
    if args.cmd == "whoami":
        print(json.dumps(call(args, "GET", "/api/addons/whoami"), indent=2))
    elif args.cmd == "customers":
        for c in call(args, "GET", "/api/customers"):
            print(f"{c['id']:>5}  {c['name']}")
    elif args.cmd == "add-customer":
        c = call(args, "POST", "/api/customers", {"name": args.name, "email": args.email})
        print(f"Added customer {c['id']}: {c['name']}")
    elif args.cmd == "invoice":
        taxes = {t["code"]: t["id"] for t in call(args, "GET", "/api/tax-codes")}
        inv = call(args, "POST", "/api/invoices", {
            "customer_id": args.customer_id, "invoice_date": date.today().isoformat(),
            "lines": [{"description": args.description, "quantity": args.quantity, "unit_price": args.unit_price,
                       "tax_code_id": taxes.get("S")}]})
        print(f"Invoice {inv.get('number', inv.get('id'))} for {inv.get('total')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
