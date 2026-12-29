"""Stage 13 routes: the licence and who is signed in."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from server.auth import current_user, get_db
from server.licensing import licence
from server.models import Session, User
from server.security.roles import has, require
from server.services import BusinessError, audit
from shared.schemas import LicenceIn

router = APIRouter(prefix="/api/licence", dependencies=[Depends(current_user)])


def _names(request: Request) -> dict:
    return {c["id"]: c["name"] for c in request.app.state.companies.names()}


@router.get("")
def get_licence(request: Request, user: User = Depends(current_user)):
    st = licence.status(request.app.state.settings, request.app.state.companies)
    names = _names(request)
    if has(user, "settings.manage"):
        for s in st["signed_in"]:
            s["company"] = names.get(s["company_id"], s["company_id"])
    else:  # others see the counts, not who
        st["signed_in"] = []
        st.pop("email", None)
    return st


@router.put("")
def put_licence(payload: LicenceIn, request: Request, db=Depends(get_db),
                user: User = Depends(require("settings.manage"))):
    try:
        details = licence.install(request.app.state.settings, payload.text)
    except licence.LicenceError as exc:
        raise BusinessError(str(exc)) from exc
    audit.record(db, user, "update", "licence", None,
                 f"Licence {details.get('id')} entered: {details.get('licensee')}, {details['users']} users")
    db.commit()
    return get_licence(request, user)


@router.delete("")
def delete_licence(request: Request, db=Depends(get_db), user: User = Depends(require("settings.manage"))):
    licence.remove(request.app.state.settings)
    audit.record(db, user, "delete", "licence", None, "Licence removed (back to the trial)")
    db.commit()
    return get_licence(request, user)


@router.delete("/sessions/{company_id}/{session_id}")
def sign_out(company_id: str, session_id: int, request: Request, db=Depends(get_db),
             user: User = Depends(require("settings.manage"))):
    """Sign someone out (for example a computer left on), to free their place."""
    cf = request.app.state.companies.get(company_id)
    with cf.db.session_factory() as other:
        s = other.get(Session, session_id)
        if s is None:
            raise HTTPException(404, "That person isn't signed in")
        who = s.user.username
        other.delete(s)
        other.commit()
    audit.record(db, user, "delete", "session", session_id, f"Signed out {who} ({company_id}) to free a licence place")
    db.commit()
    return get_licence(request, user)
