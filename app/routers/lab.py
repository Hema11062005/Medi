from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..models import Role
from ..notify import notify
from ..security import audit, require_roles

router = APIRouter(prefix="/lab", tags=["lab"])


def flag_result(value: float, low: float, high: float) -> str:
    span = max(high - low, 1e-9)
    if value < low - span * 0.5 or value > high + span * 0.5:
        return "critical"
    if value < low:
        return "low"
    if value > high:
        return "high"
    return "normal"


@router.post("/orders", response_model=schemas.LabOrderOut, status_code=201)
def order_test(data: schemas.LabOrderCreate, db: Session = Depends(get_db), user=Depends(require_roles(Role.doctor))):
    if not db.get(models.Patient, data.patient_id) or not db.get(models.Doctor, data.doctor_id):
        raise HTTPException(404, "Patient or doctor not found")
    o = models.LabOrder(**data.model_dump())
    db.add(o)
    audit(db, user, "lab.order", f"patient={data.patient_id} test={data.test_name}")
    db.commit()
    db.refresh(o)
    return o


@router.get("/orders", response_model=list[schemas.LabOrderOut])
def list_orders(patient_id: int | None = None, status: str | None = None, db: Session = Depends(get_db),
                user=Depends(require_roles(Role.doctor, Role.nurse, Role.lab_tech))):
    stmt = select(models.LabOrder)
    if patient_id:
        stmt = stmt.where(models.LabOrder.patient_id == patient_id)
    if status:
        stmt = stmt.where(models.LabOrder.status == status)
    return db.scalars(stmt.order_by(models.LabOrder.id.desc())).all()


@router.post("/orders/{order_id}/result", response_model=schemas.LabOrderOut)
def enter_result(order_id: int, data: schemas.LabResult, db: Session = Depends(get_db),
                 user=Depends(require_roles(Role.lab_tech))):
    o = db.get(models.LabOrder, order_id)
    if not o:
        raise HTTPException(404, "Order not found")
    if data.ref_low >= data.ref_high:
        raise HTTPException(422, "ref_low must be below ref_high")
    o.result_value, o.unit, o.ref_low, o.ref_high = data.result_value, data.unit, data.ref_low, data.ref_high
    o.flag = flag_result(data.result_value, data.ref_low, data.ref_high)
    o.status = "completed"
    if o.flag == "critical":
        p = db.get(models.Patient, o.patient_id)
        notify(db, "doctor", "critical", f"Critical lab result: {o.test_name}",
               f"{p.full_name} ({p.mrn}): {o.result_value} {o.unit}, range {o.ref_low}-{o.ref_high}.",
               f"#/patients/{p.id}")
    emit(db, "lab", f"{o.test_name} result entered ({o.flag})", patient_id=o.patient_id)
    audit(db, user, "lab.result", f"order={order_id} flag={o.flag}")
    db.commit()
    db.refresh(o)
    return o
