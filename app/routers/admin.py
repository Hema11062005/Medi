from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..hierarchy import would_loop
from ..security import audit, require_roles

router = APIRouter(tags=["admin & analytics"])


@router.get("/admin/users", response_model=list[schemas.UserOut])
def list_users(db: Session = Depends(get_db), user=Depends(require_roles())):
    return db.scalars(select(models.User).order_by(models.User.id)).all()


@router.patch("/admin/users/{user_id}", response_model=schemas.UserOut)
def update_user(user_id: int, data: schemas.UserAdminUpdate, db: Session = Depends(get_db),
                admin=Depends(require_roles())):
    u = db.get(models.User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    if u.id == admin.id and (data.is_active is False or (data.role and data.role != models.Role.admin)):
        raise HTTPException(409, "You cannot deactivate or demote your own account")
    if data.is_active is not None:
        u.is_active = data.is_active
    if data.role:
        u.role = data.role
    if data.unlock:
        u.failed_logins, u.locked_until = 0, None
    if data.position is not None:
        u.position = data.position
    if data.department is not None:
        u.department = data.department
    if data.clear_manager:
        u.manager_id = None
    elif data.manager_id is not None:
        if not db.get(models.User, data.manager_id):
            raise HTTPException(404, "Manager not found")
        if would_loop(db, u.id, data.manager_id):
            raise HTTPException(409, "That would create a reporting loop (someone would report to themselves)")
        u.manager_id = data.manager_id
    audit(db, admin, "user.update", f"{u.email} {data.model_dump(exclude_none=True)}")
    db.commit()
    db.refresh(u)
    return u


@router.get("/admin/audit")
def audit_log(limit: int = 100, action: str | None = None, db: Session = Depends(get_db),
              admin=Depends(require_roles())):
    stmt = select(models.AuditLog, models.User.email).outerjoin(models.User, models.User.id == models.AuditLog.user_id)
    if action:
        stmt = stmt.where(models.AuditLog.action.like(f"{action}%"))
    rows = db.execute(stmt.order_by(models.AuditLog.id.desc()).limit(min(limit, 500))).all()
    return [{"id": a.id, "at": a.at, "user": email or "system", "action": a.action, "detail": a.detail}
            for a, email in rows]


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), user=Depends(require_roles(models.Role.ceo))):
    count = lambda m, *w: db.scalar(select(func.count()).select_from(m).where(*w))
    soon = date.today() + timedelta(days=60)
    beds = count(models.Bed)
    occupied = count(models.Bed, models.Bed.status == "occupied")
    return {
        "patients": count(models.Patient),
        "doctors": count(models.Doctor),
        "appointments_scheduled": count(models.Appointment, models.Appointment.status == "scheduled"),
        "unpaid_invoices": count(models.Invoice, models.Invoice.status != "paid"),
        "outstanding_balance": round(sum(i.balance_due for i in db.scalars(
            select(models.Invoice).where(models.Invoice.status != "paid"))), 2),
        "revenue_collected": db.scalar(select(func.coalesce(func.sum(models.Payment.amount), 0))),
        "low_stock_medicines": count(models.Medicine, models.Medicine.stock <= models.Medicine.reorder_level),
        "expiring_medicines": count(models.Medicine, models.Medicine.expiry_date.is_not(None),
                                    models.Medicine.expiry_date <= soon),
        "pending_lab_orders": count(models.LabOrder, models.LabOrder.status == "ordered"),
        "admitted_now": count(models.Admission, models.Admission.status == "admitted"),
        "beds_total": beds, "beds_occupied": occupied,
        "bed_occupancy_pct": round(100 * occupied / beds, 1) if beds else 0,
        "claims_pending": count(models.Invoice, models.Invoice.claim_status == "submitted"),
    }


@router.get("/analytics/overview")
def overview(days: int = 14, db: Session = Depends(get_db), user=Depends(require_roles(models.Role.ceo))):
    """Daily series for charts: appointments booked and payments collected."""
    days = max(1, min(days, 90))
    today = date.today()
    labels = [(today - timedelta(days=i)) for i in range(days - 1, -1, -1)]
    appts = {d: 0 for d in labels}
    for a in db.scalars(select(models.Appointment)):
        if a.scheduled_at.date() in appts:
            appts[a.scheduled_at.date()] += 1
    rev = {d: 0.0 for d in labels}
    for p in db.scalars(select(models.Payment)):
        if p.paid_at.date() in rev:
            rev[p.paid_at.date()] += p.amount
    triage_mix = {str(k): 0 for k in range(1, 6)}
    for e in db.scalars(select(models.QueueEntry)):
        triage_mix[str(e.priority)] += 1
    return {"labels": [d.isoformat() for d in labels], "appointments": list(appts.values()),
            "revenue": [round(v, 2) for v in rev.values()], "queue_priority_mix": triage_mix}
