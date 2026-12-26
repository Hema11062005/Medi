from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..database import get_db
from ..security import current_user

router = APIRouter(prefix="/notifications", tags=["notifications"])


def _mine(user: models.User):
    """Private alerts reach only their recipient. Admins also see every role's alerts;
    everyone else sees their own role's alerts plus broadcasts."""
    mine = models.Notification.user_id == user.id
    shared = models.Notification.user_id.is_(None)
    if user.role == models.Role.admin:
        return or_(mine, shared)
    return or_(mine, and_(shared, or_(models.Notification.role == user.role.value, models.Notification.role.is_(None))))


@router.get("", response_model=list[schemas.NotificationOut])
def list_notifications(unread: bool = False, limit: int = 50, db: Session = Depends(get_db),
                       user=Depends(current_user)):
    stmt = select(models.Notification).where(_mine(user))
    if unread:
        stmt = stmt.where(models.Notification.is_read.is_(False))
    return db.scalars(stmt.order_by(models.Notification.id.desc()).limit(min(limit, 200))).all()


@router.get("/unread-count")
def unread_count(db: Session = Depends(get_db), user=Depends(current_user)):
    rows = db.scalars(select(models.Notification.id).where(_mine(user), models.Notification.is_read.is_(False))).all()
    return {"count": len(rows)}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user=Depends(current_user)):
    n = db.scalar(select(models.Notification).where(models.Notification.id == notification_id, _mine(user)))
    if not n:
        raise HTTPException(404, "Notification not found")
    n.is_read = True
    db.commit()
    return {"ok": True}


@router.post("/read-all")
def mark_all_read(db: Session = Depends(get_db), user=Depends(current_user)):
    for n in db.scalars(select(models.Notification).where(_mine(user), models.Notification.is_read.is_(False))):
        n.is_read = True
    db.commit()
    return {"ok": True}
