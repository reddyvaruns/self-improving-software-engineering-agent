from __future__ import annotations

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import RevokedToken, User
from ..security import decode_token, token_identifier

bearer = HTTPBearer(auto_error=False)


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> User:
    if credentials is None:
        raise HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_token(credentials.credentials, settings.jwt_secret)
    except ValueError:
        raise HTTPException(401, "Invalid or expired access token", headers={"WWW-Authenticate": "Bearer"}) from None
    user = db.get(User, claims.get("sub"))
    if db.get(RevokedToken, token_identifier(credentials.credentials, claims)) is not None:
        raise HTTPException(401, "Access token has been revoked", headers={"WWW-Authenticate": "Bearer"})
    if user is None or not user.active:
        raise HTTPException(401, "User is unavailable")
    return user
