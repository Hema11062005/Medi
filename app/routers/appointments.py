from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..models import Role
from ..security import audit, require_roles

router = APIRouter(prefix="/appointments", tags=["appointments"])
STAFF = (Role.receptionist, Role.doctor, Role.nurse)


def _overlaps(db: Session, doctor_id: int, start, minutes: int, exclude_id: int | None = None):
    end = start + timedelta(minutes=minutes)
    rows = db.scalars(select(models.Appointment).where(
        models.Appointment.doctor_id == doctor_id,
        models.Appointment.status.in_(["scheduled", "checked_in"]))).all()
    return [a for a in rows if a.id != exclude_id and a.scheduled_at < end
            and start < a.scheduled_at + timedelta(minutes=a.duration_min)]


@router.post("", response_model=schemas.AppointmentOut, status_code=201)
def book(data: schemas.AppointmentCreate, db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    if not db.get(models.Patient, data.patient_id):
        raise HTTPException(404, "Patient not found")
    doc = db.get(models.Doctor, data.doctor_id)
    if not doc:
        raise HTTPException(404, "Doctor not found")
    if not doc.is_available:
        raise HTTPException(409, "Doctor is not available")
    if _overlaps(db, data.doctor_id, data.scheduled_at, data.duration_min):
        raise HTTPException(409, "Doctor already has an appointment in that slot")
    a = models.Appointment(**data.model_dump())
    db.add(a)
    emit(db, "appointments", "New appointment booked")
    audit(db, user, "appointment.book", f"patient={data.patient_id} doctor={data.doctor_id}")
    db.commit()
    db.refresh(a)
    return a


@router.get("", response_model=list[schemas.AppointmentOut])
def list_appointments(doctor_id: int | None = None, patient_id: int | None = None,
                      db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    stmt = select(models.Appointment)
    if doctor_id:
        stmt = stmt.where(models.Appointment.doctor_id == doctor_id)
    if patient_id:
        stmt = stmt.where(models.Appointment.patient_id == patient_id)
    return db.scalars(stmt.order_by(models.Appointment.scheduled_at)).all()


@router.patch("/{appointment_id}/status", response_model=schemas.AppointmentOut)
def update_status(appointment_id: int, body: schemas.StatusUpdate, db: Session = Depends(get_db),
                  user=Depends(require_roles(*STAFF))):
    a = db.get(models.Appointment, appointment_id)
    if not a:
        raise HTTPException(404, "Appointment not found")
    a.status = body.status
    emit(db, "appointments", f"Appointment marked {body.status.replace('_', ' ')}")
    audit(db, user, "appointment.status", f"{appointment_id}->{body.status}")
    db.commit()
    db.refresh(a)
    return a


@router.get("/slots/{doctor_id}")
def free_slots(doctor_id: int, day: str, slot_min: int = 30, db: Session = Depends(get_db),
               user=Depends(require_roles(*STAFF))):
    """Free slots between 09:00 and 17:00 on `day` (YYYY-MM-DD)."""
    from datetime import datetime
    try:
        start = datetime.fromisoformat(day).replace(hour=9, minute=0)
    except ValueError:
        raise HTTPException(422, "day must be YYYY-MM-DD")
    end, out, t = start.replace(hour=17), [], start
    while t + timedelta(minutes=slot_min) <= end:
        if not _overlaps(db, doctor_id, t, slot_min):
            out.append(t.isoformat())
        t += timedelta(minutes=slot_min)
    return {"doctor_id": doctor_id, "free_slots": out}
