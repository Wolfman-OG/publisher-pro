"""Stage 15b: the company's country and what the app calls things there."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.countries import profile
from server.countries.setup import apply_country, has_transactions
from server.models import User
from server.security.roles import require
from server.services import audit

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


@router.get("/country")
def get_country(db: DbSession = Depends(get_db)):
    return {**profile.public(profile.of(db)), "can_change": not has_transactions(db),
            "choices": [{"code": c, "name": n} for c, n in profile.CHOICES]}


class CountryIn(BaseModel):
    code: str


@router.put("/country")
def set_country(payload: CountryIn, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    before = profile.code_of(db)
    apply_country(db, payload.code)
    audit.record(db, user, "update", "company", None,
                 f"Country changed from {profile.get(before).name} to {profile.get(payload.code).name}")
    db.commit()
    return get_country(db)
