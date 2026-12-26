from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..hierarchy import below, children
from ..models import Role, utcnow
from ..notify import notify
from ..security import audit, current_user, require_roles

router = APIRouter(prefix="/emergency", tags=["emergency alerts"])
RAISERS = (Role.doctor, Role.nurse, Role.receptionist)  # admin always passes; the CEO may raise too
LABELS = {"code_blue": "Code Blue", "rapid_response": "Rapid response", "stroke": "Stroke alert", "trauma": "Trauma alert",
          "fire": "Fire", "security": "Security", "other": "Emergency"}
CLINICAL = (Role.doctor, Role.nurse)


def _recipients(db: Session, raiser: models.User, audience: str) -> set[int]:
    users = db.scalars(select(models.User).where(models.User.is_active.is_(True))).all()
    if audience == "team":  # everyone who reports to the raiser, even if off duty: this is an emergency
        ids = below(raiser.id, children(db))
    elif audience == "clinical":
        ids = {u.id for u in users if u.role in CLINICAL and u.on_duty}
    else:
        ids = {u.id for u in users if u.on_duty}
    ids |= {u.id for u in users if u.role in (Role.admin, Role.ceo)}  # leadership is always told
    ids.discard(raiser.id)
    return ids


def _row(db: Session, a: models.EmergencyAlert, me: models.User, names: dict[int, str]) -> dict:
    rec = {r.user_id: r for r in a.recipients}
    mine = rec.get(me.id)
    involved = mine is not None or a.raised_by == me.id or me.role in (Role.admin, Role.ceo)
    patient = db.get(models.Patient, a.patient_id) if a.patient_id else None
    positions = dict(db.execute(select(models.User.id, models.User.position)).all())
    responded = sorted([r for r in rec.values() if r.responded_at], key=lambda r: r.responded_at)
    first = int((responded[0].responded_at - a.created_at).total_seconds()) if responded else None
    return {"id": a.id, "code_type": a.code_type, "label": LABELS[a.code_type], "location": a.location, "details": a.details,
            "status": a.status, "audience": a.audience, "raised_by_id": a.raised_by, "raised_by_name": names.get(a.raised_by, "?"),
            "raised_at": a.created_at, "resolved_at": a.resolved_at, "outcome": a.outcome,
            "patient_id": a.patient_id if involved else None,
            "patient_name": (patient.full_name if patient else None) if involved else None,
            "patient_mrn": (patient.mrn if patient else None) if involved else None,
            "notified": len(rec), "responding": sum(r.status == "responding" for r in rec.values()),
            "on_scene": sum(r.status == "on_scene" for r in rec.values()), "first_response_sec": first,
            "my_status": mine.status if mine else None,
            "can_resolve": a.status == "active" and (a.raised_by == me.id or me.role in (Role.admin, Role.ceo)),
            "responders": [{"user_id": r.user_id, "name": names.get(r.user_id, "?"), "position": positions.get(r.user_id),
                            "status": r.status, "eta_min": r.eta_min, "responded_at": r.responded_at} for r in responded]
            if involved else []}


@router.post("/alerts", status_code=201)
def raise_alert(data: schemas.AlertIn, db: Session = Depends(get_db), user=Depends(require_roles(*RAISERS, Role.ceo))):
    """Raise a code for a case. Everyone in the audience gets a full-screen alert and can confirm they are coming."""
    if not data.confirm:
        raise HTTPException(422, "Confirm that this is a real emergency before raising an alert")
    patient = db.get(models.Patient, data.patient_id) if data.patient_id else None
    if data.patient_id and not patient:
        raise HTTPException(404, "Patient not found")
    location = (data.location or "").strip()
    if not location and patient:  # use the patient's bed when they are admitted
        adm = db.scalar(select(models.Admission).where(models.Admission.patient_id == patient.id, models.Admission.status == "admitted"))
        location = f"{adm.bed.ward.name}, bed {adm.bed.label}" if adm else ""
    if not location:
        raise HTTPException(422, "Say where the emergency is (location)")
    ids = _recipients(db, user, data.audience)
    if not ids:
        raise HTTPException(409, "Nobody is available to alert. Choose a wider audience.")
    a = models.EmergencyAlert(code_type=data.code_type, raised_by=user.id, patient_id=data.patient_id, location=location,
                              details=data.details, audience=data.audience)
    a.recipients = [models.AlertRecipient(user_id=i) for i in ids]
    db.add(a)
    db.flush()
    label = LABELS[data.code_type]
    for i in ids:
        notify(db, None, "critical", f"{label.upper()}: {location}", f"Raised by {user.full_name}. {data.details}".strip(),
               "#/emergency", user_id=i, live=False)
        emit(db, "emergency", "", user_id=i, alert_id=a.id, code_type=data.code_type, label=label, location=location,
             from_name=user.full_name, details=data.details)
    emit(db, "emergency_board", f"{label.upper()} at {location}, raised by {user.full_name}", alert_id=a.id, state="raised")
    audit(db, user, "emergency.raise", f"{data.code_type} at {location} audience={data.audience} notified={len(ids)}")
    db.commit()
    db.refresh(a)
    return _row(db, a, user, dict(db.execute(select(models.User.id, models.User.full_name)).all()))


@router.get("/alerts")
def list_alerts(status: str = "active", limit: int = 30, db: Session = Depends(get_db), user=Depends(current_user)):
    """The emergency board. Anyone signed in sees active codes; patient details only for people involved."""
    stmt = select(models.EmergencyAlert).where(models.EmergencyAlert.status == status)
    names = dict(db.execute(select(models.User.id, models.User.full_name)).all())
    rows = db.scalars(stmt.order_by(models.EmergencyAlert.id.desc()).limit(min(limit, 100))).all()
    return [_row(db, a, user, names) for a in rows]


def _alert(db: Session, alert_id: int) -> models.EmergencyAlert:
    a = db.get(models.EmergencyAlert, alert_id)
    if not a:
        raise HTTPException(404, "Alert not found")
    return a


@router.post("/alerts/{alert_id}/respond")
def respond(alert_id: int, data: schemas.AlertRespond, db: Session = Depends(get_db), user=Depends(current_user)):
    a = _alert(db, alert_id)
    rec = next((r for r in a.recipients if r.user_id == user.id), None)
    if not rec:
        raise HTTPException(403, "You were not part of this alert")
    if a.status != "active":
        raise HTTPException(409, "This emergency has been resolved")
    rec.status, rec.eta_min, rec.responded_at = data.status, data.eta_min, utcnow()
    verb = f"is responding (ETA {data.eta_min} min)" if data.status == "responding" and data.eta_min is not None else \
        "is responding" if data.status == "responding" else "is on scene"
    emit(db, "emergency_board", f"{user.full_name} {verb}: {LABELS[a.code_type]} at {a.location}", alert_id=a.id, state="response")
    audit(db, user, "emergency.respond", f"alert={a.id} {data.status}")
    db.commit()
    db.refresh(a)
    return _row(db, a, user, dict(db.execute(select(models.User.id, models.User.full_name)).all()))


@router.post("/alerts/{alert_id}/resolve")
def resolve(alert_id: int, data: schemas.AlertResolve, db: Session = Depends(get_db), user=Depends(current_user)):
    a = _alert(db, alert_id)
    if a.raised_by != user.id and user.role not in (Role.admin, Role.ceo):
        raise HTTPException(403, "Only the person who raised the alert, or leadership, can resolve it")
    if a.status != "active":
        raise HTTPException(409, "Already resolved")
    a.status, a.resolved_at, a.resolved_by, a.outcome = "resolved", utcnow(), user.id, data.outcome
    emit(db, "emergency_board", f"Resolved: {LABELS[a.code_type]} at {a.location}", alert_id=a.id, state="resolved")
    audit(db, user, "emergency.resolve", f"alert={a.id}")
    db.commit()
    db.refresh(a)
    return _row(db, a, user, dict(db.execute(select(models.User.id, models.User.full_name)).all()))
