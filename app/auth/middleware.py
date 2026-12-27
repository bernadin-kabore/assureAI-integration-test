from typing import Annotated

from fastapi import Depends, Header, HTTPException

from app.auth.security import verify_token
from app.db import DbSession
from app.models import User


def get_current_user(db: DbSession, authorization: Annotated[str | None, Header()] = None) -> User:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="authentication required")
    user_id = verify_token(authorization.removeprefix("Bearer "))
    if user_id is None:
        raise HTTPException(status_code=401, detail="invalid or expired token")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="unknown user")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
