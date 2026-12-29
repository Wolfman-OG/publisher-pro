"""Stage 15c routes: industry setups (choosing one when a company is made, or adding one later)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Company, User
from server.security.roles import require
from server.services import industries

router = APIRouter(prefix="/api")


class ApplyIn(BaseModel):
    industry: str
    examples: bool = True


@router.get("/industries")
def list_industries():
    """The industry setups (no sign-in needed: the setup wizard shows them before there's a login)."""
    return [industries.summary(d) for d in industries.all_industries()]


@router.get("/industries/{code}")
def industry_detail(code: str):
    return industries.get(code)


@router.get("/industry")
def current_industry(db: DbSession = Depends(get_db), user: User = Depends(current_user)):
    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    code = company.industry if company else None
    return {"industry": code, "name": industries.get(code)["name"] if code else None}


@router.post("/industries/apply")
def apply_industry(payload: ApplyIn, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    result = industries.apply(db, payload.industry, user, payload.examples)
    db.commit()
    return result
