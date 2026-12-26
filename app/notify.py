from sqlalchemy.orm import Session

from . import models
from .events import emit


def notify(db: Session, role: str | None, level: str, title: str, body: str = "", link: str | None = None,
           user_id: int | None = None, live: bool = True):
    """Queue an in-app notification. role=None broadcasts to everyone unless user_id is set,
    which makes it private to that person. Caller commits; the live event goes out after commit."""
    db.add(models.Notification(role=role, user_id=user_id, level=level, title=title, body=body, link=link))
    if live:
        emit(db, "notification", title, role=role, user_id=user_id, level=level, link=link)
