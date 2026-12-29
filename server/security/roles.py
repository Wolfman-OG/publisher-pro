"""Roles and what each one may do.

Every API route that changes something names the permission it needs; the
server refuses the request (HTTP 403) if the user's role doesn't have it.
The desktop app hides or disables what a role can't use, but the server is
what enforces it.
"""

from __future__ import annotations

from fastapi import Depends, HTTPException, status

from server.auth import current_user
from server.models import User

ROLE_LABELS = {
    "admin": "Administrator",
    "accountant": "Accountant",
    "sales": "Sales clerk",
    "viewer": "Viewer",
}

PERMISSION_LABELS = {
    "read": "view customers, items, estimates and invoices",
    "lists.edit": "add or change customers, suppliers and items",
    "accounts.edit": "change the chart of accounts",
    "tax.edit": "change GCT codes and rates",
    "journal.view": "view journal entries",
    "journal.post": "post, void or reverse journal entries",
    "estimates.edit": "create or change estimates",
    "invoices.post": "create or void invoices",
    "payments.post": "record or void payments",
    "purchases.post": "enter purchase orders, bills, expenses and bill payments",
    "banking.post": "make transfers and deposits, import statements and reconcile",
    "inventory.adjust": "adjust stock and enter stock counts",
    "attachments.edit": "attach and remove files",
    "payroll.view": "see employees, pay and payslips",
    "payroll.run": "add employees, enter hours and prepare pay runs",
    "payroll.approve": "approve and post pay runs and pay statutory deductions",
    "reports.view": "run reports",
    "budgets.edit": "set up and change budgets",
    "backup.create": "make and save backups",
    "backup.restore": "restore backups",
    "audit.view": "view the audit log",
    "users.manage": "add and change users",
    "settings.manage": "change company settings",
}

_ALL = set(PERMISSION_LABELS)

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": set(_ALL),
    "accountant": _ALL - {"users.manage", "settings.manage", "backup.restore"},
    "sales": {"read", "lists.edit", "estimates.edit", "invoices.post", "payments.post", "attachments.edit"},
    "viewer": {"read", "journal.view", "reports.view"},
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())


def user_permissions(user: User) -> set[str]:
    if user.role == "addon":   # Stage 15c: an add-on key's own permissions (set when the key is checked)
        return set(getattr(user, "addon_permissions", None) or ())
    return permissions_for(user.role)


def has(user: User, permission: str) -> bool:
    return user.is_active and permission in user_permissions(user)


def require(permission: str):
    """FastAPI dependency: the logged-in user must have this permission."""
    if permission not in PERMISSION_LABELS:
        raise ValueError(f"unknown permission {permission}")

    def check(user: User = Depends(current_user)) -> User:
        if not has(user, permission):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"This add-on key can't {PERMISSION_LABELS[permission]}. Tick it for the key in Company > Add-on "
                "Access." if user.role == "addon" else
                f"Your role ({ROLE_LABELS.get(user.role, user.role)}) can't "
                f"{PERMISSION_LABELS[permission]}. Ask an administrator.",
            )
        return user

    return check
