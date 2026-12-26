from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..events import emit
from ..hierarchy import below, children
from ..models import Role, utcnow
from ..notify import notify
from ..security import audit, current_user, require_roles

router = APIRouter(prefix="/staff", tags=["workforce and team calls"])
OVERSIGHT = (Role.ceo,)  # admin always passes require_roles


def _staff_row(u: models.User, names: dict[int, str]) -> dict:
    return {"id": u.id, "full_name": u.full_name, "email": u.email, "role": u.role.value, "position": u.position,
            "department": u.department, "manager_id": u.manager_id, "manager_name": names.get(u.manager_id),
            "is_active": u.is_active, "on_duty": u.on_duty}


def _names(db: Session) -> dict[int, str]:
    return dict(db.execute(select(models.User.id, models.User.full_name)).all())


# ------------------------------------------------------------ workforce (CEO / admin)
@router.get("", response_model=list[schemas.StaffOut])
def list_staff(role: Role | None = None, department: str | None = None, position: str | None = None,
               q: str | None = None, include_inactive: bool = False, db: Session = Depends(get_db),
               user=Depends(require_roles(*OVERSIGHT))):
    """Every worker. Filter by position and department to see who fills a requirement."""
    stmt = select(models.User)
    if not include_inactive:
        stmt = stmt.where(models.User.is_active.is_(True))
    if role:
        stmt = stmt.where(models.User.role == role)
    if department:
        stmt = stmt.where(func.lower(models.User.department) == department.lower())
    if position:
        stmt = stmt.where(func.lower(models.User.position) == position.lower())
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(models.User.full_name.ilike(like), models.User.email.ilike(like),
                              models.User.position.ilike(like)))
    names = _names(db)
    return [_staff_row(u, names) for u in db.scalars(stmt.order_by(models.User.department, models.User.full_name))]


def _requirement_rows(db: Session) -> list[dict]:
    users = db.scalars(select(models.User).where(models.User.is_active.is_(True))).all()
    out = []
    for r in db.scalars(select(models.PositionRequirement).order_by(models.PositionRequirement.department,
                                                                   models.PositionRequirement.position)):
        filled = sum(1 for u in users if (u.position or "").lower() == r.position.lower()
                     and (u.department or "").lower() == r.department.lower())
        out.append({"id": r.id, "position": r.position, "department": r.department, "required_count": r.required_count,
                    "qualification": r.qualification, "filled": filled, "gap": max(r.required_count - filled, 0),
                    "status": "understaffed" if filled < r.required_count else
                              "fully staffed" if filled == r.required_count else "over-staffed"})
    return out


@router.get("/requirements", response_model=list[schemas.RequirementOut])
def requirements(db: Session = Depends(get_db), user=Depends(require_roles(*OVERSIGHT))):
    """Each position's required headcount against the people actually in it."""
    return _requirement_rows(db)


@router.get("/summary")
def summary(db: Session = Depends(get_db), user=Depends(require_roles(*OVERSIGHT))):
    rows = _requirement_rows(db)
    active = db.scalars(select(models.User).where(models.User.is_active.is_(True))).all()
    return {"workers": len(active), "on_duty": sum(u.on_duty for u in active),
            "open_positions": sum(r["gap"] for r in rows), "understaffed_positions": sum(r["status"] == "understaffed" for r in rows),
            "unassigned": sum(1 for u in active if not u.position)}


@router.post("/requirements", response_model=schemas.RequirementOut, status_code=201)
def add_requirement(data: schemas.RequirementIn, db: Session = Depends(get_db), user=Depends(require_roles(*OVERSIGHT))):
    dup = db.scalar(select(models.PositionRequirement).where(
        func.lower(models.PositionRequirement.position) == data.position.lower(),
        func.lower(models.PositionRequirement.department) == data.department.lower()))
    if dup:
        raise HTTPException(409, "That position already has a requirement in this department. Edit it instead.")
    r = models.PositionRequirement(**data.model_dump())
    db.add(r)
    audit(db, user, "staffing.requirement.add", f"{data.position}/{data.department} x{data.required_count}")
    db.commit()
    return next(x for x in _requirement_rows(db) if x["id"] == r.id)


@router.patch("/requirements/{req_id}", response_model=schemas.RequirementOut)
def update_requirement(req_id: int, data: schemas.RequirementUpdate, db: Session = Depends(get_db),
                       user=Depends(require_roles(*OVERSIGHT))):
    r = db.get(models.PositionRequirement, req_id)
    if not r:
        raise HTTPException(404, "Requirement not found")
    if data.required_count is not None:
        r.required_count = data.required_count
    if data.qualification is not None:
        r.qualification = data.qualification
    audit(db, user, "staffing.requirement.update", f"{r.position}/{r.department} x{r.required_count}")
    db.commit()
    return next(x for x in _requirement_rows(db) if x["id"] == r.id)


@router.delete("/requirements/{req_id}", status_code=204)
def delete_requirement(req_id: int, db: Session = Depends(get_db), user=Depends(require_roles(*OVERSIGHT))):
    r = db.get(models.PositionRequirement, req_id)
    if not r:
        raise HTTPException(404, "Requirement not found")
    audit(db, user, "staffing.requirement.delete", f"{r.position}/{r.department}")
    db.delete(r)
    db.commit()


# ------------------------------------------------------------ my team + duty status
def _team_ids(db: Session, user: models.User) -> set[int]:
    if user.role in (Role.admin, Role.ceo):
        return {i for (i,) in db.execute(select(models.User.id)) if i != user.id}
    return below(user.id, children(db))


@router.get("/team", response_model=list[schemas.StaffOut])
def my_team(db: Session = Depends(get_db), user=Depends(current_user)):
    """Everyone who works below you. Empty if nobody reports to you."""
    ids = _team_ids(db, user)
    names = _names(db)
    rows = db.scalars(select(models.User).where(models.User.id.in_(ids), models.User.is_active.is_(True))
                      .order_by(models.User.department, models.User.full_name)).all() if ids else []
    return [_staff_row(u, names) for u in rows]


@router.post("/me/duty", response_model=schemas.StaffOut)
def set_duty(data: schemas.DutyIn, db: Session = Depends(get_db), user=Depends(current_user)):
    user.on_duty = data.on_duty
    emit(db, "staff", f"{user.full_name} is now {'on' if data.on_duty else 'off'} duty")
    db.commit()
    return _staff_row(user, _names(db))


# ------------------------------------------------------------ calls
def _call_row(c: models.StaffCall, names: dict[int, str]) -> dict:
    return {"id": c.id, "from_user_id": c.from_user_id, "from_name": names.get(c.from_user_id, "?"),
            "to_user_id": c.to_user_id, "to_name": names.get(c.to_user_id, "?"), "message": c.message,
            "urgency": c.urgency, "location": c.location, "status": c.status, "created_at": c.created_at,
            "acknowledged_at": c.acknowledged_at}


@router.post("/calls", response_model=schemas.CallOut, status_code=201)
def call_worker(data: schemas.CallIn, db: Session = Depends(get_db), user=Depends(current_user)):
    """Page someone who works below you. They get an incoming-call card straight away."""
    target = db.get(models.User, data.to_user_id)
    if not target or not target.is_active:
        raise HTTPException(404, "That person was not found")
    if target.id == user.id:
        raise HTTPException(422, "You cannot call yourself")
    if target.id not in _team_ids(db, user):
        raise HTTPException(403, "You can only call people who report to you")
    if not target.on_duty and data.urgency != "emergency":
        raise HTTPException(409, f"{target.full_name} is off duty. Mark the call as an emergency to override.")
    call = models.StaffCall(from_user_id=user.id, to_user_id=target.id, message=data.message,
                            urgency=data.urgency, location=data.location)
    db.add(call)
    db.flush()
    where = f" Location: {data.location}." if data.location else ""
    notify(db, None, "critical" if data.urgency == "emergency" else "warning" if data.urgency == "urgent" else "info",
           f"{user.full_name} is calling you", f"{data.message}{where}", "#/calls", user_id=target.id, live=False)
    emit(db, "call", f"{user.full_name} is calling you: {data.message}", user_id=target.id, call_id=call.id,
         from_name=user.full_name, message=data.message, urgency=data.urgency, location=data.location)
    audit(db, user, "staff.call", f"to={target.email} urgency={data.urgency}")
    db.commit()
    db.refresh(call)
    return _call_row(call, _names(db))


@router.get("/calls", response_model=list[schemas.CallOut])
def list_calls(box: str = "inbox", status: str | None = None, db: Session = Depends(get_db), user=Depends(current_user)):
    col = models.StaffCall.to_user_id if box == "inbox" else models.StaffCall.from_user_id
    stmt = select(models.StaffCall).where(col == user.id)
    if status:
        stmt = stmt.where(models.StaffCall.status == status)
    names = _names(db)
    return [_call_row(c, names) for c in db.scalars(stmt.order_by(models.StaffCall.id.desc()).limit(60))]


def _own_call(db: Session, call_id: int, user: models.User, recipient_only: bool) -> models.StaffCall:
    c = db.get(models.StaffCall, call_id)
    if not c or user.id not in ((c.to_user_id,) if recipient_only else (c.to_user_id, c.from_user_id)):
        raise HTTPException(404, "Call not found")
    return c


@router.post("/calls/{call_id}/acknowledge", response_model=schemas.CallOut)
def acknowledge(call_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    c = _own_call(db, call_id, user, recipient_only=True)
    if c.status != "sent":
        raise HTTPException(409, f"Call is already {c.status}")
    c.status, c.acknowledged_at = "acknowledged", utcnow()
    emit(db, "call_update", f"{user.full_name} acknowledged your call", user_id=c.from_user_id, call_id=c.id)
    db.commit()
    db.refresh(c)
    return _call_row(c, _names(db))


@router.post("/calls/{call_id}/complete", response_model=schemas.CallOut)
def complete(call_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    c = _own_call(db, call_id, user, recipient_only=False)
    if c.status == "completed":
        raise HTTPException(409, "Call is already completed")
    c.status = "completed"
    c.acknowledged_at = c.acknowledged_at or utcnow()
    other = c.from_user_id if user.id == c.to_user_id else c.to_user_id
    emit(db, "call_update", f"{user.full_name} closed the call", user_id=other, call_id=c.id)
    db.commit()
    db.refresh(c)
    return _call_row(c, _names(db))
