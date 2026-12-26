from datetime import timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models, schemas
from ..config import LOCKOUT_MINUTES, MAX_FAILED_LOGINS
from ..database import get_db
from ..security import (audit, create_token, current_user, hash_password,
                        verify_password)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/setup-status")
def setup_status(db: Session = Depends(get_db)):
    """True until the first (admin) account exists."""
    return {"needs_setup": db.scalar(select(func.count(models.User.id))) == 0}


@router.post("/register", response_model=schemas.UserOut, status_code=201)
def register(data: schemas.UserCreate, db: Session = Depends(get_db),
             authorization: str | None = Header(default=None)):
    """The very first account becomes the admin. After that only an admin may create users."""
    user_count = db.scalar(select(func.count(models.User.id)))
    if user_count == 0:
        data.role = models.Role.admin
    else:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(401, "Admin token required")
        admin = current_user(token=authorization.split(" ", 1)[1], db=db)
        if admin.role != models.Role.admin:
            raise HTTPException(403, "Only admins can create users")
    if db.scalar(select(models.User).where(models.User.email == data.email)):
        raise HTTPException(409, "Email already registered")
    if data.manager_id and not db.get(models.User, data.manager_id):
        raise HTTPException(404, "Manager not found")
    user = models.User(email=data.email, full_name=data.full_name, hashed_password=hash_password(data.password),
                       role=data.role, position=data.position, department=data.department, manager_id=data.manager_id)
    db.add(user)
    audit(db, None, "user.create", data.email)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=schemas.Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.scalar(select(models.User).where(models.User.email == form.username))
    now = models.utcnow()
    if user and user.locked_until and user.locked_until > now:
        mins = int((user.locked_until - now).total_seconds() // 60) + 1
        raise HTTPException(423, f"Account locked after repeated failed logins. Try again in {mins} min.")
    if not user or not user.is_active or not verify_password(form.password, user.hashed_password):
        if user:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILED_LOGINS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_logins = 0
                audit(db, user, "login.locked", user.email)
            db.commit()
        raise HTTPException(401, "Incorrect email or password")
    user.failed_logins, user.locked_until = 0, None
    audit(db, user, "login")
    db.commit()
    return schemas.Token(access_token=create_token(user))


@router.get("/me", response_model=schemas.UserOut)
def me(user: models.User = Depends(current_user)):
    return user
