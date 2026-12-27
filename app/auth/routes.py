from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.auth.middleware import CurrentUser
from app.auth.security import create_token, hash_password, verify_password
from app.db import DbSession
from app.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class Registration(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=320)
    password: str = Field(min_length=8, max_length=128)


class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=128)


@router.post("/register", status_code=201)
def register(body: Registration, db: DbSession):
    email = body.email.strip().lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="email already registered")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    return {"id": user.id, "email": user.email}


@router.post("/login")
def login(body: Credentials, db: DbSession):
    user = db.execute(select(User).where(User.email == body.email.strip().lower())).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="invalid credentials")
    return {"access_token": create_token(user.id), "token_type": "bearer"}


@router.get("/me")
def me(user: CurrentUser):
    return {"id": user.id, "email": user.email}
