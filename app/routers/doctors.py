from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..security import current_user, require_roles

router = APIRouter(prefix="/doctors", tags=["doctors"])


@router.post("", response_model=schemas.DoctorOut, status_code=201)
def create_doctor(data: schemas.DoctorCreate, db: Session = Depends(get_db),
                  user=Depends(require_roles())):  # admin only
    d = models.Doctor(**data.model_dump())
    db.add(d)
    db.commit()
    db.refresh(d)
    return d


@router.get("", response_model=list[schemas.DoctorOut])
def list_doctors(specialization: str | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    stmt = select(models.Doctor)
    if specialization:
        stmt = stmt.where(models.Doctor.specialization.ilike(f"%{specialization}%"))
    return db.scalars(stmt).all()


@router.patch("/{doctor_id}/availability", response_model=schemas.DoctorOut)
def set_availability(doctor_id: int, available: bool, db: Session = Depends(get_db),
                     user=Depends(require_roles())):
    d = db.get(models.Doctor, doctor_id)
    if not d:
        raise HTTPException(404, "Doctor not found")
    d.is_available = available
    db.commit()
    db.refresh(d)
    return d
