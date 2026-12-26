from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..clinical.triage import triage
from ..database import get_db
from ..models import Role
from ..security import require_roles

router = APIRouter(prefix="/clinical", tags=["clinical decision support"])


@router.post("/triage", response_model=schemas.TriageOut)
def suggest_triage(data: schemas.TriageIn, user=Depends(require_roles(Role.doctor, Role.nurse, Role.receptionist))):
    """Suggested urgency (1 = resuscitation .. 5 = non-urgent) and department. A clinician confirms."""
    return triage(data.symptoms, data.age, data.vitals.model_dump() if data.vitals else None)


@router.get("/watchlist")
def watchlist(db: Session = Depends(get_db), user=Depends(require_roles(Role.doctor, Role.nurse))):
    """Patients whose most recent vitals show medium/high NEWS2 risk, worst first."""
    latest = (select(models.Vitals.patient_id, func.max(models.Vitals.id).label("vid"))
              .group_by(models.Vitals.patient_id).subquery())
    rows = db.execute(select(models.Vitals, models.Patient).join(latest, models.Vitals.id == latest.c.vid)
                      .join(models.Patient, models.Patient.id == models.Vitals.patient_id)
                      .where(models.Vitals.risk_level.in_(["medium", "high"]))
                      .order_by(models.Vitals.news2_score.desc())).all()
    return [{"patient_id": p.id, "mrn": p.mrn, "name": p.full_name, "news2": v.news2_score,
             "risk": v.risk_level, "heart_rate": v.heart_rate, "spo2": v.spo2,
             "bp": f"{v.systolic_bp}/{v.diastolic_bp}", "recorded_at": v.recorded_at} for v, p in rows]
