from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..clinical.safety import check_prescription
from ..database import get_db
from ..events import emit
from ..models import Role
from ..notify import notify
from ..security import audit, require_roles

router = APIRouter(prefix="/pharmacy", tags=["pharmacy"])
VIEW = (Role.pharmacist, Role.doctor, Role.nurse)


@router.post("/medicines", response_model=schemas.MedicineOut, status_code=201)
def add_medicine(data: schemas.MedicineCreate, db: Session = Depends(get_db),
                 user=Depends(require_roles(Role.pharmacist))):
    if db.scalar(select(models.Medicine).where(models.Medicine.name == data.name)):
        raise HTTPException(409, "Medicine already exists")
    m = models.Medicine(**data.model_dump())
    db.add(m)
    db.commit()
    db.refresh(m)
    return m


@router.get("/medicines", response_model=list[schemas.MedicineOut])
def list_medicines(low_stock: bool = False, db: Session = Depends(get_db), user=Depends(require_roles(*VIEW))):
    meds = db.scalars(select(models.Medicine).order_by(models.Medicine.name)).all()
    return [m for m in meds if not low_stock or m.stock <= m.reorder_level]


@router.post("/medicines/{medicine_id}/restock", response_model=schemas.MedicineOut)
def restock(medicine_id: int, data: schemas.Restock, db: Session = Depends(get_db),
            user=Depends(require_roles(Role.pharmacist))):
    m = db.get(models.Medicine, medicine_id)
    if not m:
        raise HTTPException(404, "Medicine not found")
    m.stock += data.quantity
    if data.batch_no:
        m.batch_no = data.batch_no
    if data.expiry_date:
        m.expiry_date = data.expiry_date
    emit(db, "pharmacy", f"{m.name} restocked")
    audit(db, user, "medicine.restock", f"{m.name} +{data.quantity}")
    db.commit()
    db.refresh(m)
    return m


@router.get("/expiring", response_model=list[schemas.MedicineOut])
def expiring(days: int = 60, db: Session = Depends(get_db), user=Depends(require_roles(*VIEW))):
    """Medicines that are expired or expire within `days`."""
    limit = date.today() + timedelta(days=days)
    return db.scalars(select(models.Medicine).where(models.Medicine.expiry_date.is_not(None),
                                                    models.Medicine.expiry_date <= limit)
                      .order_by(models.Medicine.expiry_date)).all()


@router.post("/prescriptions", response_model=schemas.PrescriptionOut, status_code=201)
def prescribe(data: schemas.PrescriptionCreate, force: bool = False, db: Session = Depends(get_db),
              user=Depends(require_roles(Role.doctor))):
    patient = db.get(models.Patient, data.patient_id)
    med = db.get(models.Medicine, data.medicine_id)
    if not patient or not med or not db.get(models.Doctor, data.doctor_id):
        raise HTTPException(404, "Patient, doctor or medicine not found")
    current = db.scalars(select(models.Medicine.name).join(
        models.Prescription, models.Prescription.medicine_id == models.Medicine.id)
        .where(models.Prescription.patient_id == patient.id)).all()
    warnings = check_prescription(med.name, patient.allergies, list(current))
    if warnings and not force:
        raise HTTPException(409, {"message": "Safety warnings. Re-submit with force=true to override.",
                                  "warnings": warnings})
    rx = models.Prescription(**data.model_dump())
    db.add(rx)
    emit(db, "pharmacy", "New prescription issued", patient_id=patient.id)
    audit(db, user, "rx.create", f"patient={patient.id} med={med.name} override={bool(warnings)}")
    db.commit()
    db.refresh(rx)
    out = schemas.PrescriptionOut.model_validate(rx)
    out.warnings = warnings
    return out


@router.get("/prescriptions", response_model=list[schemas.PrescriptionOut])
def list_prescriptions(pending: bool = True, patient_id: int | None = None, db: Session = Depends(get_db),
                       user=Depends(require_roles(*VIEW))):
    stmt = select(models.Prescription)
    if pending:
        stmt = stmt.where(models.Prescription.dispensed.is_(False))
    if patient_id:
        stmt = stmt.where(models.Prescription.patient_id == patient_id)
    return db.scalars(stmt.order_by(models.Prescription.id.desc())).all()


@router.post("/prescriptions/{rx_id}/dispense", response_model=schemas.PrescriptionOut)
def dispense(rx_id: int, db: Session = Depends(get_db), user=Depends(require_roles(Role.pharmacist))):
    rx = db.get(models.Prescription, rx_id)
    if not rx:
        raise HTTPException(404, "Prescription not found")
    if rx.dispensed:
        raise HTTPException(409, "Already dispensed")
    med = db.get(models.Medicine, rx.medicine_id)
    if med.expiry_date and med.expiry_date < date.today():
        raise HTTPException(409, f"{med.name} batch expired on {med.expiry_date}. Restock with a new batch.")
    if med.stock < rx.quantity:
        raise HTTPException(409, f"Insufficient stock ({med.stock} left)")
    med.stock -= rx.quantity
    rx.dispensed = True
    if med.stock <= med.reorder_level:
        notify(db, "pharmacist", "warning", f"Low stock: {med.name}",
               f"{med.stock} left (reorder level {med.reorder_level}).", "#/pharmacy")
    emit(db, "pharmacy", f"{med.name} dispensed")
    audit(db, user, "rx.dispense", f"rx={rx_id}")
    db.commit()
    db.refresh(rx)
    return rx
