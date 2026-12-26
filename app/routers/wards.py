from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..models import Role, utcnow
from ..notify import notify
from ..security import audit, require_roles

router = APIRouter(tags=["wards & admissions"])
STAFF = (Role.doctor, Role.nurse, Role.receptionist)


@router.post("/wards", status_code=201)
def create_ward(data: schemas.WardCreate, db: Session = Depends(get_db), user=Depends(require_roles())):
    if db.scalar(select(models.Ward).where(models.Ward.name == data.name)):
        raise HTTPException(409, "Ward already exists")
    w = models.Ward(**data.model_dump())
    db.add(w)
    db.commit()
    return {"id": w.id, "name": w.name, "kind": w.kind}


@router.post("/wards/{ward_id}/beds", status_code=201)
def add_bed(ward_id: int, data: schemas.BedCreate, db: Session = Depends(get_db), user=Depends(require_roles())):
    if not db.get(models.Ward, ward_id):
        raise HTTPException(404, "Ward not found")
    b = models.Bed(ward_id=ward_id, label=data.label)
    db.add(b)
    db.commit()
    return {"id": b.id, "label": b.label, "status": b.status}


@router.get("/wards")
def wards_overview(db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    """Every ward with its beds and who is in them right now."""
    active = {a.bed_id: a for a in db.scalars(select(models.Admission).where(models.Admission.status == "admitted"))}
    out = []
    for w in db.scalars(select(models.Ward).order_by(models.Ward.id)).all():
        beds = []
        for b in sorted(w.beds, key=lambda b: b.label):
            a = active.get(b.id)
            beds.append({"id": b.id, "label": b.label, "status": b.status,
                         "admission_id": a.id if a else None, "patient_id": a.patient_id if a else None,
                         "patient_name": a.patient.full_name if a else None,
                         "admitted_at": a.admitted_at if a else None})
        out.append({"id": w.id, "name": w.name, "kind": w.kind, "beds": beds,
                    "available": sum(b["status"] == "available" for b in beds)})
    return out


@router.patch("/beds/{bed_id}/status")
def set_bed_status(bed_id: int, body: schemas.BedStatus, db: Session = Depends(get_db),
                   user=Depends(require_roles(Role.nurse))):
    """Mark a bed cleaned (available) or needing cleaning. Occupied beds are changed by admit/discharge."""
    b = db.get(models.Bed, bed_id)
    if not b:
        raise HTTPException(404, "Bed not found")
    if b.status == "occupied":
        raise HTTPException(409, "Bed is occupied. Discharge the patient first.")
    b.status = body.status
    emit(db, "wards", f"Bed {b.label} is now {body.status}")
    audit(db, user, "bed.status", f"{b.label}->{body.status}")
    db.commit()
    return {"id": b.id, "status": b.status}


@router.post("/admissions", response_model=schemas.AdmissionOut, status_code=201)
def admit(data: schemas.AdmitIn, db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    p = db.get(models.Patient, data.patient_id)
    bed = db.get(models.Bed, data.bed_id)
    if not p or not bed or not db.get(models.Doctor, data.doctor_id):
        raise HTTPException(404, "Patient, doctor or bed not found")
    if bed.status != "available":
        raise HTTPException(409, f"Bed {bed.label} is {bed.status}")
    if db.scalar(select(models.Admission).where(models.Admission.patient_id == p.id,
                                                models.Admission.status == "admitted")):
        raise HTTPException(409, "Patient is already admitted")
    a = models.Admission(**data.model_dump())
    bed.status = "occupied"
    db.add(a)
    notify(db, "nurse", "info", f"New admission: {p.full_name}", f"Bed {bed.label} ({bed.ward.name}). {data.diagnosis}",
           "#/wards")
    emit(db, "wards", f"Bed {bed.label} is now occupied")
    audit(db, user, "admission.admit", f"patient={p.id} bed={bed.label}")
    db.commit()
    db.refresh(a)
    return a


@router.get("/admissions", response_model=list[schemas.AdmissionOut])
def list_admissions(status: str = "admitted", db: Session = Depends(get_db), user=Depends(require_roles(*STAFF))):
    return db.scalars(select(models.Admission).where(models.Admission.status == status)
                      .order_by(models.Admission.admitted_at.desc())).all()


def build_discharge_summary(db: Session, a: models.Admission, notes: str, follow_up_days: int) -> str:
    p, end = a.patient, a.discharged_at
    rx = db.scalars(select(models.Prescription).where(
        models.Prescription.patient_id == p.id, models.Prescription.created_at >= a.admitted_at)).all()
    labs = db.scalars(select(models.LabOrder).where(
        models.LabOrder.patient_id == p.id, models.LabOrder.created_at >= a.admitted_at)).all()
    v = db.scalar(select(models.Vitals).where(models.Vitals.patient_id == p.id)
                  .order_by(models.Vitals.recorded_at.desc()))
    doc = db.get(models.Doctor, a.doctor_id)
    L = [f"DISCHARGE SUMMARY", f"Patient: {p.full_name} ({p.mrn})  Gender: {p.gender}  DOB: {p.date_of_birth}",
         f"Allergies: {p.allergies or 'none recorded'}",
         f"Admitted: {a.admitted_at:%Y-%m-%d %H:%M} UTC   Discharged: {end:%Y-%m-%d %H:%M} UTC "
         f"({(end - a.admitted_at).days} day stay)",
         f"Treating doctor: {doc.full_name if doc else '-'}   Ward/Bed: {a.bed.ward.name} / {a.bed.label}",
         f"Diagnosis: {a.diagnosis or 'not recorded'}", "", "Medicines prescribed:"]
    L += [f"  - {r.medicine.name}: {r.dosage}, qty {r.quantity}" for r in rx] or ["  - none"]
    L += ["", "Investigations:"]
    L += [f"  - {l.test_name}: " + (f"{l.result_value} {l.unit} ({l.flag})" if l.status == 'completed' else "pending")
          for l in labs] or ["  - none"]
    if v:
        L += ["", f"Last vitals: HR {v.heart_rate}, BP {v.systolic_bp}/{v.diastolic_bp}, SpO2 {v.spo2}%, "
                  f"temp {v.temperature_c} C, NEWS2 {v.news2_score}"]
    L += ["", f"Notes: {notes or '-'}", f"Follow-up: review in {follow_up_days} days. Return immediately if symptoms worsen."]
    return "\n".join(L)


@router.post("/admissions/{admission_id}/discharge", response_model=schemas.AdmissionOut)
def discharge(admission_id: int, data: schemas.DischargeIn, db: Session = Depends(get_db),
              user=Depends(require_roles(Role.doctor))):
    a = db.get(models.Admission, admission_id)
    if not a:
        raise HTTPException(404, "Admission not found")
    if a.status != "admitted":
        raise HTTPException(409, "Already discharged")
    a.status, a.discharged_at = "discharged", utcnow()
    a.bed.status = "cleaning"
    a.discharge_summary = build_discharge_summary(db, a, data.notes, data.follow_up_days)
    notify(db, "nurse", "info", f"Bed {a.bed.label} needs cleaning", f"{a.patient.full_name} was discharged.", "#/wards")
    emit(db, "wards", f"Bed {a.bed.label} released for cleaning")
    audit(db, user, "admission.discharge", f"admission={admission_id}")
    db.commit()
    db.refresh(a)
    return a
