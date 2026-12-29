"""Editable forms: the company logo, accent colour, footers and payment
instructions used on every printed invoice, estimate, order and receipt."""

from __future__ import annotations

import base64
import io
import re
from typing import Optional

from sqlalchemy.orm import Session

from server.models import AppSetting
from server.services import BusinessError

KEY = "forms"
DEFAULTS = {
    "logo_png": None,               # base64 PNG, at most 600 px wide
    "accent": "#1f6f5c",
    "invoice_footer": "",
    "estimate_footer": "",
    "payment_instructions": "",
    "show_item_codes": True,
}
MAX_LOGO_BYTES = 2_000_000


def form_settings(db: Session) -> dict:
    row = db.get(AppSetting, KEY)
    return {**DEFAULTS, **(row.value if row else {})}


def clean_logo(content_base64: Optional[str]) -> Optional[str]:
    """Check an uploaded logo (PNG, JPEG, GIF, BMP) and keep it as a small PNG."""
    if not content_base64:
        return None
    try:
        raw = base64.b64decode(content_base64, validate=True)
    except ValueError:
        raise BusinessError("The logo could not be read") from None
    if len(raw) > MAX_LOGO_BYTES:
        raise BusinessError("The logo is too big (2 MB at most)")
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:  # noqa: BLE001 - any unreadable image
        raise BusinessError("That file isn't a picture the app can read (use PNG or JPEG)") from None
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    if img.width > 600:
        img = img.resize((600, max(1, round(img.height * 600 / img.width))))
    out = io.BytesIO()
    img.save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


def check(values: dict) -> dict:
    accent = (values.get("accent") or DEFAULTS["accent"]).strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        raise BusinessError("The colour must look like #1f6f5c")
    out = {
        "accent": accent.lower(),
        "invoice_footer": (values.get("invoice_footer") or "").strip()[:300],
        "estimate_footer": (values.get("estimate_footer") or "").strip()[:300],
        "payment_instructions": (values.get("payment_instructions") or "").strip()[:600],
        "show_item_codes": bool(values.get("show_item_codes", True)),
    }
    return out


def save_form_settings(db: Session, values: dict) -> dict:
    current = form_settings(db)
    new = {**current, **check(values)}
    if values.get("remove_logo"):
        new["logo_png"] = None
    elif values.get("logo_base64"):
        new["logo_png"] = clean_logo(values["logo_base64"])
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=new))
    else:
        row.value = new
    db.flush()
    return new


def logo_bytes(settings: dict) -> Optional[bytes]:
    return base64.b64decode(settings["logo_png"]) if settings.get("logo_png") else None
