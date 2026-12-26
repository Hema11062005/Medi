import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..clinical.risk import news2
from ..clinical.summary import summarize
from ..database import get_db
from ..events import emit
from ..models import Role
from ..notify import notify
from ..security import audit, require_roles

router = APIRouter(prefix="/patients", tags=["patients"])
CLINICAL = (Role.doctor, Role.nurse)
FRONT = (Role.receptionist, Role.doctor, Role.nurse)


def get_patient_or_404(db: Session, patient_id: int) -> models.Patient:
    p = db.get(models.Patient, patient_id)
    if not p:
        raise HTTPException(404, "Patient not found")
    return p


def age_of(p: models.Patient) -> int:
    t, d = date.today(), p.date_of_birth
    return t.year - d.year - ((t.month, t.day) < (d.month, d.day))


@router.post("", response_model=schemas.PatientOut, status_code=201)
def create_patient(data: schemas.PatientCreate, db: Session = Depends(get_db),
                   user=Depends(require_roles(*FRONT))):
    p = models.Patient(**data.model_dump(), mrn="MRN-" + uuid.uuid4().hex[:8].upper())
    db.add(p)
    audit(db, user, "patient.create", p.mrn)
    db.commit()
    db.refresh(p)
    return p


@router.get("", response_model=list[schemas.PatientOut])
def list_patients(q: str | None = Query(None, description="name or MRN"),
                  skip: int = 0, limit: int = Query(50, le=200),
                  db: Session = Depends(get_db), user=Depends(require_roles(*FRONT, Role.pharmacist, Role.lab_tech))):
    stmt = select(models.Patient)
    if q:
        stmt = stmt.where(or_(models.Patient.full_name.ilike(f"%{q}%"), models.Patient.mrn.ilike(f"%{q}%")))
    return db.scalars(stmt.order_by(models.Patient.id.desc()).offset(skip).limit(limit)).all()


@router.get("/{patient_id}", response_model=schemas.PatientOut)
def get_patient(patient_id: int, db: Session = Depends(get_db),
                user=Depends(require_roles(*FRONT, Role.pharmacist, Role.lab_tech))):
    p = get_patient_or_404(db, patient_id)
    audit(db, user, "patient.view", p.mrn)
    db.commit()
    return p


@router.put("/{patient_id}", response_model=schemas.PatientOut)
def update_patient(patient_id: int, data: schemas.PatientCreate, db: Session = Depends(get_db),
                   user=Depends(require_roles(*FRONT))):
    p = get_patient_or_404(db, patient_id)
    for k, v in data.model_dump().items():
        setattr(p, k, v)
    audit(db, user, "patient.update", p.mrn)
    db.commit()
    db.refresh(p)
    return p


# ---- vitals + early warning
@router.post("/{patient_id}/vitals", response_model=schemas.VitalsOut, status_code=201)
def record_vitals(patient_id: int, data: schemas.VitalsCreate, db: Session = Depends(get_db),
                  user=Depends(require_roles(*CLINICAL))):
    p = get_patient_or_404(db, patient_id)
    score, risk, _ = news2(resp_rate=data.resp_rate, spo2=data.spo2, on_oxygen=data.on_oxygen,
                           systolic_bp=data.systolic_bp, heart_rate=data.heart_rate,
                           alert=data.alert, temperature_c=data.temperature_c)
    v = models.Vitals(patient_id=patient_id, news2_score=score, risk_level=risk, **data.model_dump())
    db.add(v)
    if risk in ("medium", "high"):
        level = "critical" if risk == "high" else "warning"
        for role in ("doctor", "nurse"):
            notify(db, role, level, f"{risk.title()} deterioration risk: {p.full_name}",
                   f"NEWS2 {score}. Review {p.mrn} now.", f"#/patients/{p.id}")
    emit(db, "vitals", f"Vitals recorded, NEWS2 {score} ({risk})", patient_id=patient_id)
    audit(db, user, "vitals.record", f"patient={patient_id} news2={score}")
    db.commit()
    db.refresh(v)
    return v


@router.get("/{patient_id}/vitals", response_model=list[schemas.VitalsOut])
def vitals_history(patient_id: int, db: Session = Depends(get_db), user=Depends(require_roles(*CLINICAL))):
    get_patient_or_404(db, patient_id)
    return db.scalars(select(models.Vitals).where(models.Vitals.patient_id == patient_id)
                      .order_by(models.Vitals.recorded_at.desc())).all()


@router.get("/{patient_id}/summary")
def patient_summary(patient_id: int, db: Session = Depends(get_db), user=Depends(require_roles(*CLINICAL))):
    p = get_patient_or_404(db, patient_id)
    v = db.scalar(select(models.Vitals).where(models.Vitals.patient_id == p.id)
                  .order_by(models.Vitals.recorded_at.desc()))
    meds = db.scalars(select(models.Medicine.name).join(
        models.Prescription, models.Prescription.medicine_id == models.Medicine.id)
        .where(models.Prescription.patient_id == p.id)).all()
    labs = db.scalars(select(models.LabOrder).where(
        models.LabOrder.patient_id == p.id, models.LabOrder.flag.in_(["high", "low", "critical"]))).all()
    facts = {"name": p.full_name, "age": age_of(p), "gender": p.gender, "mrn": p.mrn, "allergies": p.allergies,
             "medicines": sorted(set(meds)),
             "abnormal_labs": [f"{l.test_name} {l.result_value}{l.unit} ({l.flag})" for l in labs],
             "latest_vitals": {"hr": v.heart_rate, "bp": f"{v.systolic_bp}/{v.diastolic_bp}", "spo2": v.spo2,
                               "news2": v.news2_score, "risk": v.risk_level} if v else None}
    audit(db, user, "patient.summary", p.mrn)
    db.commit()
    return summarize(facts)


@router.get("/{patient_id}/timeline")
def timeline(patient_id: int, db: Session = Depends(get_db), user=Depends(require_roles(*CLINICAL))):
    """One chronological record of everything that happened to this patient."""
    get_patient_or_404(db, patient_id)
    ev = []
    q = lambda m: db.scalars(select(m).where(m.patient_id == patient_id)).all()
    for a in q(models.Appointment):
        ev.append((a.scheduled_at, "appointment", f"Appointment ({a.status})", a.reason))
    for v in q(models.Vitals):
        ev.append((v.recorded_at, "vitals", f"Vitals recorded, NEWS2 {v.news2_score} ({v.risk_level})",
                   f"HR {v.heart_rate}, BP {v.systolic_bp}/{v.diastolic_bp}, SpO2 {v.spo2}%, temp {v.temperature_c}"))
    for r in q(models.Prescription):
        ev.append((r.created_at, "prescription", f"Prescribed {r.medicine.name}",
                   f"{r.dosage}, qty {r.quantity}, {'dispensed' if r.dispensed else 'not yet dispensed'}"))
    for l in q(models.LabOrder):
        d = f"{l.result_value} {l.unit} ({l.flag})" if l.status == "completed" else "awaiting result"
        ev.append((l.created_at, "lab", f"Lab: {l.test_name}", d))
    for a in q(models.Admission):
        ev.append((a.admitted_at, "admission", "Admitted", a.diagnosis))
        if a.discharged_at:
            ev.append((a.discharged_at, "admission", "Discharged", ""))
    for i in q(models.Invoice):
        ev.append((i.created_at, "billing", f"Invoice #{i.id} ({i.status})", f"Total {i.total:.2f}"))
    ev.sort(key=lambda e: e[0], reverse=True)
    return [{"at": at, "type": t, "title": title, "detail": d} for at, t, title, d in ev]
