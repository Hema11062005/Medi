from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..clinical.triage import triage
from ..database import get_db
from ..events import emit
from ..models import Role, utcnow
from ..notify import notify
from ..routers.patients import age_of
from ..security import audit, require_roles

router = APIRouter(prefix="/queue", tags=["queue"])
STAFF = (Role.receptionist, Role.doctor, Role.nurse)


def _today_start() -> datetime:
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)


def _row(e: models.QueueEntry) -> dict:
    end = e.called_at or utcnow()
    return {"id": e.id, "token": e.token, "department": e.department, "priority": e.priority,
            "complaint": e.complaint, "status": e.status, "patient_id": e.patient_id,
            "patient_name": e.patient.full_name, "mrn": e.patient.mrn, "age": age_of(e.patient),
            "created_at": e.created_at, "called_at": e.called_at, "waited_min": int((end - e.created_at).total_seconds() // 60)}


@router.post("", status_code=201)
def join_queue(data: schemas.QueueIn, db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    """Add a walk-in patient. Without `priority`, urgency is suggested from the complaint."""
    p = db.get(models.Patient, data.patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    active = db.scalar(select(models.QueueEntry).where(
        models.QueueEntry.patient_id == p.id, models.QueueEntry.status.in_(["waiting", "in_consultation"])))
    if active:
        raise HTTPException(409, f"Patient is already in the queue as {active.token}")
    priority = data.priority or (triage([data.complaint], age_of(p))["level"] if data.complaint.strip() else 4)
    n = len(db.scalars(select(models.QueueEntry.id).where(
        models.QueueEntry.department == data.department, models.QueueEntry.created_at >= _today_start())).all())
    e = models.QueueEntry(patient_id=p.id, department=data.department, priority=priority,
                          complaint=data.complaint, token=f"{data.department[:1].upper()}-{n + 1:03d}")
    db.add(e)
    if priority <= 2:
        notify(db, "doctor", "critical" if priority == 1 else "warning",
               f"Urgent walk-in (level {priority}): {p.full_name}", data.complaint, "#/queue")
    emit(db, "queue", f"Token {e.token} joined the {data.department} queue (priority {priority})")
    audit(db, user, "queue.join", f"patient={p.id} {e.token}")
    db.commit()
    db.refresh(e)
    return _row(e)


@router.get("")
def list_queue(department: str | None = None, include_done: bool = False, db: Session = Depends(get_db),
               user=Depends(require_roles(*STAFF))):
    stmt = select(models.QueueEntry).where(models.QueueEntry.created_at >= _today_start())
    if department:
        stmt = stmt.where(models.QueueEntry.department == department)
    if not include_done:
        stmt = stmt.where(models.QueueEntry.status.in_(["waiting", "in_consultation"]))
    rows = db.scalars(stmt).all()
    rows.sort(key=lambda e: (e.status != "in_consultation", e.priority, e.created_at))
    return [_row(e) for e in rows]


@router.patch("/{entry_id}/status")
def set_status(entry_id: int, body: schemas.QueueStatus, db: Session = Depends(get_db),
               user=Depends(require_roles(Role.doctor, Role.nurse, Role.receptionist))):
    e = db.get(models.QueueEntry, entry_id)
    if not e:
        raise HTTPException(404, "Queue entry not found")
    if body.status == "in_consultation" and not e.called_at:
        e.called_at = utcnow()
    e.status = body.status
    emit(db, "queue", f"Token {e.token}: {body.status.replace('_', ' ')}")
    audit(db, user, "queue.status", f"{e.token}->{body.status}")
    db.commit()
    db.refresh(e)
    return _row(e)


@router.get("/stats")
def stats(db: Session = Depends(get_db), user=Depends(require_roles(*STAFF, Role.ceo))):
    rows = db.scalars(select(models.QueueEntry).where(models.QueueEntry.created_at >= _today_start())).all()
    called = [(e.called_at - e.created_at).total_seconds() / 60 for e in rows if e.called_at]
    by_dept: dict[str, int] = {}
    for e in rows:
        if e.status == "waiting":
            by_dept[e.department] = by_dept.get(e.department, 0) + 1
    return {"seen_today": sum(e.status == "done" for e in rows), "waiting": sum(e.status == "waiting" for e in rows),
            "avg_wait_min": round(sum(called) / len(called), 1) if called else 0, "waiting_by_department": by_dept}
