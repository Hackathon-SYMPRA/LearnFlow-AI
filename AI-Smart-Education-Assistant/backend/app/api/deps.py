from typing import Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from jwt.exceptions import InvalidTokenError
from pydantic import ValidationError
from app.core.config import settings
from app.models.token import TokenPayload
from app.models.user import UserInDB
from app.repositories.user import user_repo
from app.services.auth import auth_service

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_STR}/auth/token",
    auto_error=False,
)

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def extract_bearer_or_cookie_token(
    request: Request,
    header_token: Optional[str],
    *,
    enforce_csrf: bool = True,
) -> Optional[str]:
    if header_token:
        return header_token
    cookie_token = request.cookies.get("access_token") if request else None
    if cookie_token and enforce_csrf and request.method.upper() not in _SAFE_METHODS:
        csrf_cookie = request.cookies.get("csrf_token")
        csrf_header = request.headers.get("X-CSRF-Token")
        if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed",
            )
    return cookie_token


async def get_current_token(
    request: Request,
    header_token: Optional[str] = Depends(oauth2_scheme),
) -> str:
    token = extract_bearer_or_cookie_token(request, header_token, enforce_csrf=True)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


async def get_current_user(token: str = Depends(get_current_token)) -> UserInDB:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if await auth_service.is_token_revoked(token):
        raise credentials_exception

    try:
        payload = jwt.decode(
            token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
        )
        token_data = TokenPayload(**payload)

        if token_data.type != "access" or not token_data.sub:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except (InvalidTokenError, ValidationError):
        raise credentials_exception

    user = await user_repo.get_by_id(token_data.sub)
    if not user or getattr(user, "status", "Active") != "Active":
        raise credentials_exception

    user_tv = int(getattr(user, "token_version", 1) or 1)
    token_tv = int(getattr(token_data, "tv", 1) or 1)
    if token_tv < user_tv:
        raise credentials_exception

    if token_data.sid and await auth_service.is_session_revoked(token_data.sid):
        raise credentials_exception

    return user
