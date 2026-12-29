"""Jobs (projects) for a customer: estimates, orders and invoices can name one."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from server.models import Job
from server.services import BusinessError


def check_job(db: Session, job_id: Optional[int], customer_id: int) -> None:
    if job_id is None:
        return
    job = db.get(Job, job_id)
    if job is None or job.customer_id != customer_id:
        raise BusinessError("That job belongs to another customer")
