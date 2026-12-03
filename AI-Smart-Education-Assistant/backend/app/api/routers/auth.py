from datetime import datetime, timedelta, timezone
import base64
import hashlib
import html
import logging
import secrets
import urllib.parse
from typing import Any, Dict, Optional

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi.security import OAuth2PasswordRequestForm
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, EmailStr, ValidationError, field_validator

from app.api.deps import extract_bearer_or_cookie_token, get_current_user, oauth2_scheme
from app.core.config import settings
from app.core.limiter import limiter
from app.core.security import (
    create_access_token,
    create_purpose_token,
    create_refresh_token,
    hash_token,
)
from app.db.mongodb import get_database
from app.models.token import TokenPayload
from app.models.user import ForgotPassword, ResetPassword, UserCreate, UserInDB, UserResponse
from app.schemas.response import SuccessResponse
from app.services.auth import auth_service
from app.services.email_service import send_email

logger = logging.getLogger(__name__)
router = APIRouter()

# Short-lived PKCE / OAuth state fallback map (backed by MongoDB oauth_states when available)
_oauth_states_mem: Dict[str, Dict[str, Any]] = {}


def _cookie_security_attrs(request: Request) -> tuple[bool, str]:
    forwarded_proto = request.headers.get("x-forwarded-proto", "").lower() if request else ""
    is_https = bool(settings.COOKIE_SECURE or (request and request.url.scheme == "https") or forwarded_proto == "https")
    samesite_val = "none" if is_https else settings.COOKIE_SAMESITE
    return is_https, samesite_val


def _set_auth_cookies(
    request: Request,
    response: Response,
    access_token: str,
    refresh_token: str,
    remember_me: bool = False,
) -> str:
    secure_flag, samesite_val = _cookie_security_attrs(request)
    csrf_tok = secrets.token_urlsafe(32)
    refresh_days = settings.REMEMBER_ME_REFRESH_DAYS if remember_me else settings.REFRESH_TOKEN_EXPIRE_DAYS
    refresh_max_age = refresh_days * 86400 if remember_me else None
    access_max_age = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60 if remember_me else None

    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=secure_flag,
        samesite=samesite_val,
        max_age=access_max_age,
        path="/",
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=secure_flag,
        samesite=samesite_val,
        max_age=refresh_max_age,
        path="/",
    )
    response.set_cookie(
        key="csrf_token",
        value=csrf_tok,
        httponly=False,
        secure=secure_flag,
        samesite=samesite_val,
        max_age=refresh_max_age,
        path="/",
    )
    return csrf_tok


def _clear_auth_cookies(request: Request, response: Response) -> None:
    secure_flag, samesite_val = _cookie_security_attrs(request)
    for name in ("access_token", "refresh_token", "csrf_token"):
        response.delete_cookie(key=name, path="/", secure=secure_flag, samesite=samesite_val)


async def _issue_session_tokens(
    request: Request,
    response: Response,
    user: UserInDB,
    remember_me: bool = False,
) -> Dict[str, Any]:
    tv = int(getattr(user, "token_version", 1) or 1)
    session_id = await auth_service.create_login_session(
        user.id,
        user_agent=request.headers.get("User-Agent"),
        ip_address=request.client.host if request.client else None,
    )
    access_token = create_access_token(subject=user.id, token_version=tv, session_id=session_id)
    refresh_token = create_refresh_token(
        subject=user.id,
        token_version=tv,
        session_id=session_id,
        remember_me=remember_me,
    )
    days = settings.REMEMBER_ME_REFRESH_DAYS if remember_me else settings.REFRESH_TOKEN_EXPIRE_DAYS
    await auth_service.store_refresh_token(
        refresh_token,
        user.id,
        session_id,
        datetime.now(timezone.utc) + timedelta(days=days),
    )
    csrf_tok = _set_auth_cookies(request, response, access_token, refresh_token, remember_me=remember_me)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "csrf_token": csrf_tok,
        "token_type": "bearer",
    }


def _build_verification_email_bodies(full_name: str, verify_code: str, verify_url: str) -> tuple[str, str]:
    text_body = (
        f"Hi {full_name},\n\n"
        f"Your LearnFlow AI verification code is: {verify_code}\n\n"
        "Enter this 6-digit code on the Login page to activate your account (expires in 30 minutes).\n\n"
        f"You can also verify using this link:\n{verify_url}\n\n"
        "If you did not create this account, you can safely ignore this message."
    )
    safe_name = html.escape(full_name or "Learner")
    safe_url = html.escape(verify_url)
    safe_code = html.escape(verify_code)
    html_body = (
        "<div style=\"font-family:Segoe UI,Arial,sans-serif;max-width:520px;margin:0 auto;padding:24px;color:#0f172a;\">"
        "<h2 style=\"margin:0 0 12px;color:#4f46e5;\">Verify your LearnFlow AI account</h2>"
        f"<p style=\"margin:0 0 16px;line-height:1.5;\">Hi {safe_name}, enter this 6-digit code on the sign-in screen to verify your email:</p>"
        f"<div style=\"font-size:28px;font-weight:700;letter-spacing:6px;background:#eef2ff;color:#312e81;padding:14px 20px;border-radius:10px;text-align:center;margin:16px 0;\">{safe_code}</div>"
        "<p style=\"margin:16px 0 8px;font-size:13px;color:#475569;\">This code expires in 30 minutes. Alternatively, you can open:</p>"
        f"<p style=\"margin:0;font-size:12px;word-break:break-all;\"><a href=\"{safe_url}\">{safe_url}</a></p>"
        "</div>"
    )
    return text_body, html_body


@router.post("/register", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(request: Request, response: Response, user_in: UserCreate):
    user = await auth_service.register_user(user_in, is_verified=False)
    verify_token = auth_service.create_email_verification_token(user.id, user.email)
    verify_code = await auth_service.create_email_verification_code(user.id)
    verify_url = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={urllib.parse.quote(verify_token)}"
    text_body, html_body = _build_verification_email_bodies(user.full_name, verify_code, verify_url)
    sent = await send_email(
        user.email,
        "Your LearnFlow AI verification code",
        text_body,
        html_body=html_body,
    )
    user_response = UserResponse(**user.model_dump())
    msg = (
        "Account created. Check your email for the 6-digit verification code (or link) before signing in."
        if sent
        else "Account created, but verification email could not be delivered from the server. Check SMTP/HTTPS mailer configuration (Render may block SMTP port 587; set RESEND_API_KEY or BREVO_API_KEY) and click Resend Email."
    )
    return SuccessResponse(
        message=msg,
        data={
            "user": user_response.model_dump(),
            "verification_required": True,
            "email_sent": bool(sent),
        },
    )


class VerifyEmailRequest(BaseModel):
    token: Optional[str] = None
    email: Optional[EmailStr] = None
    code: Optional[str] = None

    @field_validator("email", mode="before")
    @classmethod
    def clean_verify_email(cls, v: Optional[str]) -> Optional[str]:
        return v.strip().lower() if isinstance(v, str) else v


class ResendVerificationRequest(BaseModel):
    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v: str) -> str:
        return v.strip().lower() if isinstance(v, str) else v


@router.post("/verify-email", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def verify_email(request: Request, body: VerifyEmailRequest):
    user = None
    if body.token:
        user = await auth_service.verify_email_token(body.token)
    elif body.email and body.code:
        user = await auth_service.verify_email_code(str(body.email), body.code)
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either a verification token or your email and 6-digit code",
        )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid, expired, or already used verification token/code",
        )
    return SuccessResponse(
        message="Email verified successfully. You can now log in.",
        data={"user": UserResponse(**user.model_dump()).model_dump()},
    )


@router.post("/resend-verification", response_model=SuccessResponse)
@limiter.limit("3/minute")
async def resend_verification(request: Request, body: ResendVerificationRequest):
    user = await auth_service.user_repo.get_by_email(str(body.email))
    if user and getattr(user, "status", "Active") == "Active" and not getattr(user, "is_verified", True):
        verify_token = auth_service.create_email_verification_token(user.id, user.email)
        verify_code = await auth_service.create_email_verification_code(user.id)
        verify_url = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={urllib.parse.quote(verify_token)}"
        text_body, html_body = _build_verification_email_bodies(user.full_name, verify_code, verify_url)
        sent = await send_email(
            user.email,
            "Your LearnFlow AI verification code",
            text_body,
            html_body=html_body,
        )
        if not sent:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Verification email could not be sent from the server (SMTP blocked or credentials rejected). Set BREVO_API_KEY or RESEND_API_KEY on Render, or verify SMTP settings.",
            )
    return SuccessResponse(message="If an unverified account exists for this email, a verification code and link have been sent.")


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    remember_me: bool = False

    @field_validator("email", mode="before")
    @classmethod
    def clean_email(cls, v: str) -> str:
        if isinstance(v, str):
            return v.strip().lower()
        return v


@router.post("/login", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def login(request: Request, response: Response, login_in: LoginRequest):
    user = await auth_service.authenticate_user(email=str(login_in.email), password=login_in.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not getattr(user, "is_verified", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before signing in.",
        )

    if getattr(user, "totp_enabled", False) and getattr(user, "totp_secret", None):
        temp_token = create_purpose_token(
            user.id,
            "2fa_pending",
            expires_minutes=5,
            extra={"rm": bool(login_in.remember_me)},
        )
        return SuccessResponse(
            message="Two-factor authentication code required",
            data={"requires_2fa": True, "temp_token": temp_token},
        )

    tokens = await _issue_session_tokens(request, response, user, remember_me=login_in.remember_me)
    user_response = UserResponse(**user.model_dump())

    return SuccessResponse(
        message="Login successful",
        data={
            "user": user_response.model_dump(),
            "tokens": tokens,
        },
    )


class TwoFactorLoginRequest(BaseModel):
    temp_token: str
    code: str


@router.post("/2fa/verify", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def verify_two_factor_login(request: Request, response: Response, body: TwoFactorLoginRequest):
    if await auth_service.is_token_revoked(body.temp_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="2FA challenge expired or used")
    try:
        payload = jwt.decode(body.temp_token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
        if payload.get("type") != "2fa_pending" or not payload.get("sub"):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA token")
    except InvalidTokenError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired 2FA token")

    user = await auth_service.user_repo.get_by_id(payload["sub"])
    if not user or getattr(user, "status", "Active") != "Active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    if not auth_service.verify_second_factor(user, body.code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA verification code")

    # Consume backup code if matched
    norm_code = (body.code or "").replace("-", "").strip().upper()
    code_hash = hash_token(norm_code)
    backup_codes = list(getattr(user, "totp_backup_codes", []) or [])
    if code_hash in backup_codes:
        backup_codes.remove(code_hash)
        await auth_service.user_repo.update(user.id, {"totp_backup_codes": backup_codes})

    await auth_service.revoke_token(body.temp_token)
    remember_me = bool(payload.get("rm", False))
    tokens = await _issue_session_tokens(request, response, user, remember_me=remember_me)
    return SuccessResponse(
        message="Two-factor authentication verified",
        data={
            "user": UserResponse(**user.model_dump()).model_dump(),
            "tokens": tokens,
        },
    )


@router.post("/token")
@limiter.limit("20/minute")
async def login_oauth2_form(request: Request, response: Response, form_data: OAuth2PasswordRequestForm = Depends()):
    user = await auth_service.authenticate_user(email=form_data.username, password=form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not getattr(user, "is_verified", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email address is not verified",
        )
    if getattr(user, "totp_enabled", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Two-factor authentication enabled; use /auth/login and /auth/2fa/verify",
        )
    return await _issue_session_tokens(request, response, user, remember_me=False)


class LogoutRequest(BaseModel):
    refresh_token: Optional[str] = None


@router.post("/logout", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def logout(
    request: Request,
    response: Response,
    body: Optional[LogoutRequest] = None,
    header_token: Optional[str] = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    access_tok = extract_bearer_or_cookie_token(request, header_token, enforce_csrf=False)
    if access_tok:
        await auth_service.revoke_token(access_tok)
        try:
            payload = jwt.decode(access_tok, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            if payload.get("sid"):
                await auth_service.revoke_session(current_user.id, payload["sid"])
        except InvalidTokenError:
            pass

    refresh_tok = (body.refresh_token if body and body.refresh_token else None) or request.cookies.get("refresh_token")
    if refresh_tok:
        await auth_service.revoke_token(refresh_tok)

    _clear_auth_cookies(request, response)
    return SuccessResponse(message="Logged out successfully")


class RefreshRequest(BaseModel):
    refresh_token: Optional[str] = None


@router.post("/refresh", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def refresh_token(request: Request, response: Response, body: Optional[RefreshRequest] = None):
    raw_refresh = (body.refresh_token if body and body.refresh_token else None) or request.cookies.get("refresh_token")
    if not raw_refresh:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token missing")

    if not (body and body.refresh_token) and request.cookies.get("refresh_token"):
        csrf_cookie = request.cookies.get("csrf_token")
        csrf_header = request.headers.get("X-CSRF-Token")
        if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed")

    if await auth_service.is_token_revoked(raw_refresh):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked",
        )
    try:
        payload = jwt.decode(
            raw_refresh, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
        )
        token_data = TokenPayload(**payload)

        if token_data.type != "refresh" or not token_data.sub:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token type",
            )
    except (InvalidTokenError, ValidationError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate refresh token",
        )

    user = await auth_service.user_repo.get_by_id(token_data.sub)
    if not user or getattr(user, "status", "Active") != "Active":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    user_tv = int(getattr(user, "token_version", 1) or 1)
    token_tv = int(getattr(token_data, "tv", 1) or 1)
    if token_tv < user_tv:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalidated",
        )

    if token_data.sid and await auth_service.is_session_revoked(token_data.sid):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked",
        )

    await auth_service.revoke_token(raw_refresh)
    remember_me = bool(getattr(token_data, "rm", False))
    new_access_token = create_access_token(
        subject=user.id, token_version=user_tv, session_id=token_data.sid
    )
    new_refresh_token = create_refresh_token(
        subject=user.id,
        token_version=user_tv,
        session_id=token_data.sid,
        remember_me=remember_me,
    )
    days = settings.REMEMBER_ME_REFRESH_DAYS if remember_me else settings.REFRESH_TOKEN_EXPIRE_DAYS
    await auth_service.store_refresh_token(
        new_refresh_token,
        user.id,
        token_data.sid,
        datetime.now(timezone.utc) + timedelta(days=days),
    )
    csrf_tok = _set_auth_cookies(request, response, new_access_token, new_refresh_token, remember_me=remember_me)

    return SuccessResponse(
        message="Token refreshed",
        data={
            "access_token": new_access_token,
            "refresh_token": new_refresh_token,
            "csrf_token": csrf_tok,
            "token_type": "bearer",
        },
    )


@router.post("/forgot-password", response_model=SuccessResponse)
@limiter.limit("5/minute")
async def forgot_password(request: Request, body: ForgotPassword):
    user = await auth_service.user_repo.get_by_email(str(body.email))
    if user and getattr(user, "status", "Active") == "Active":
        reset_token = auth_service.create_password_reset_token(user.id, user.email)
        reset_url = f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?token={urllib.parse.quote(reset_token)}"
        await send_email(
            user.email,
            "Reset your LearnFlow AI password",
            f"Reset your password using this single-use link (valid 15 minutes):\n{reset_url}",
        )
    # Identical generic response regardless of account existence (prevents enumeration)
    return SuccessResponse(message="If this email exists, a reset link has been sent.", data=None)


@router.post("/reset-password", response_model=SuccessResponse)
@limiter.limit("5/minute")
async def reset_password(request: Request, response: Response, body: ResetPassword):
    ok = await auth_service.verify_and_reset_password(body.token, body.new_password)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    _clear_auth_cookies(request, response)
    return SuccessResponse(message="Password has been reset successfully.")


# ---- OAuth2 (Google & GitHub) with State + PKCE & Safe Account Linking ----

def _make_pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


async def _save_oauth_state(state: str, provider: str, verifier: str) -> None:
    record = {
        "_id": state,
        "provider": provider,
        "code_verifier": verifier,
        "created_at": datetime.now(timezone.utc),
    }
    _oauth_states_mem[state] = record
    try:
        db = get_database()
        await db["oauth_states"].insert_one(record)
    except Exception:
        pass


async def _pop_oauth_state(state: str, provider: str) -> Optional[str]:
    rec = _oauth_states_mem.pop(state, None)
    if not rec:
        try:
            db = get_database()
            rec = await db["oauth_states"].find_one({"_id": state, "provider": provider})
            if rec:
                await db["oauth_states"].delete_one({"_id": state})
        except Exception:
            rec = None
    if not rec or rec.get("provider") != provider:
        return None
    created = rec.get("created_at")
    if created:
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created > timedelta(minutes=10):
            return None
    return rec.get("code_verifier")


@router.get("/oauth/{provider}/url", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def get_oauth_authorization_url(request: Request, provider: str):
    prov = provider.lower().strip()
    if prov not in ("google", "github"):
        raise HTTPException(status_code=400, detail="Unsupported OAuth provider")

    state = create_purpose_token("oauth", f"oauth_{prov}", expires_minutes=10)
    verifier = secrets.token_urlsafe(48)
    challenge = _make_pkce_challenge(verifier)
    redirect_uri = f"{settings.OAUTH_REDIRECT_BASE_URL.rstrip('/')}{settings.API_V1_STR}/auth/oauth/{prov}/callback"

    if prov == "google":
        if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Google OAuth is not configured on this server (set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET).",
            )
        await _save_oauth_state(state, prov, verifier)
        params = urllib.parse.urlencode(
            {
                "client_id": settings.GOOGLE_CLIENT_ID,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "openid email profile",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return SuccessResponse(message="OAuth URL generated", data={"url": f"https://accounts.google.com/o/oauth2/v2/auth?{params}"})

    if not settings.GITHUB_CLIENT_ID or not settings.GITHUB_CLIENT_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on this server (set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET).",
        )
    await _save_oauth_state(state, prov, verifier)
    params = urllib.parse.urlencode(
        {
            "client_id": settings.GITHUB_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "scope": "read:user user:email",
            "state": state,
        }
    )
    return SuccessResponse(message="OAuth URL generated", data={"url": f"https://github.com/login/oauth/authorize?{params}"})


@router.get("/oauth/{provider}/callback")
@limiter.limit("20/minute")
async def oauth_callback(
    request: Request,
    provider: str,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    prov = provider.lower().strip()
    frontend_login = f"{settings.FRONTEND_URL.rstrip('/')}/login"
    if error:
        return RedirectResponse(f"{frontend_login}?oauth_error={urllib.parse.quote(error)}")
    if prov not in ("google", "github") or not code or not state:
        return RedirectResponse(f"{frontend_login}?oauth_error=invalid_callback")

    verifier = await _pop_oauth_state(state, prov)
    if not verifier:
        return RedirectResponse(f"{frontend_login}?oauth_error=invalid_state")

    try:
        jwt.decode(state, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except InvalidTokenError:
        return RedirectResponse(f"{frontend_login}?oauth_error=expired_state")

    redirect_uri = f"{settings.OAUTH_REDIRECT_BASE_URL.rstrip('/')}{settings.API_V1_STR}/auth/oauth/{prov}/callback"
    email: Optional[str] = None
    full_name: str = "LearnFlow Learner"
    provider_uid: Optional[str] = None
    email_verified = False

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            if prov == "google":
                token_res = await client.post(
                    "https://oauth2.googleapis.com/token",
                    data={
                        "client_id": settings.GOOGLE_CLIENT_ID,
                        "client_secret": settings.GOOGLE_CLIENT_SECRET,
                        "code": code,
                        "code_verifier": verifier,
                        "grant_type": "authorization_code",
                        "redirect_uri": redirect_uri,
                    },
                )
                token_res.raise_for_status()
                access_tok = token_res.json().get("access_token")
                if not access_tok:
                    return RedirectResponse(f"{frontend_login}?oauth_error=token_exchange_failed")
                info_res = await client.get(
                    "https://www.googleapis.com/oauth2/v3/userinfo",
                    headers={"Authorization": f"Bearer {access_tok}"},
                )
                info_res.raise_for_status()
                info = info_res.json()
                email = info.get("email")
                email_verified = bool(info.get("email_verified"))
                full_name = info.get("name") or full_name
                provider_uid = str(info.get("sub") or "")
            else:
                token_res = await client.post(
                    "https://github.com/login/oauth/access_token",
                    headers={"Accept": "application/json"},
                    data={
                        "client_id": settings.GITHUB_CLIENT_ID,
                        "client_secret": settings.GITHUB_CLIENT_SECRET,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                )
                token_res.raise_for_status()
                access_tok = token_res.json().get("access_token")
                if not access_tok:
                    return RedirectResponse(f"{frontend_login}?oauth_error=token_exchange_failed")
                gh_headers = {"Authorization": f"Bearer {access_tok}", "Accept": "application/json"}
                user_res = await client.get("https://api.github.com/user", headers=gh_headers)
                user_res.raise_for_status()
                u_info = user_res.json()
                provider_uid = str(u_info.get("id") or "")
                full_name = u_info.get("name") or u_info.get("login") or full_name
                emails_res = await client.get("https://api.github.com/user/emails", headers=gh_headers)
                emails_res.raise_for_status()
                for item in emails_res.json():
                    if item.get("primary") and item.get("verified"):
                        email = item.get("email")
                        email_verified = True
                        break
    except Exception as exc:
        logger.warning(f"OAuth callback error ({prov}): {exc}")
        return RedirectResponse(f"{frontend_login}?oauth_error=provider_error")

    if not email or not email_verified or not provider_uid:
        return RedirectResponse(f"{frontend_login}?oauth_error=unverified_provider_email")

    existing = await auth_service.user_repo.get_by_email(email)
    if existing:
        if getattr(existing, "status", "Active") != "Active":
            return RedirectResponse(f"{frontend_login}?oauth_error=account_inactive")
        providers = dict(getattr(existing, "oauth_providers", {}) or {})
        providers[prov] = provider_uid
        user = await auth_service.user_repo.update(
            existing.id,
            {"oauth_providers": providers, "is_verified": True, "last_login": datetime.now(timezone.utc)},
        )
    else:
        random_pw = f"OAuth!{secrets.token_urlsafe(24)}9aA"
        user_create = UserCreate(
            email=email,
            full_name=full_name[:120],
            password=random_pw,
            confirm_password=random_pw,
        )
        user = await auth_service.user_repo.create(
            user_create,
            is_verified=True,
            oauth_providers={prov: provider_uid},
        )

    raw_exchange_code = secrets.token_urlsafe(32)
    code_hash = hash_token(raw_exchange_code)
    rec = {
        "_id": f"ex:{code_hash}",
        "provider": "oauth_exchange",
        "user_id": user.id,
        "remember_me": True,
        "created_at": datetime.now(timezone.utc),
    }
    _oauth_states_mem[rec["_id"]] = rec
    try:
        db = get_database()
        await db["oauth_states"].insert_one(rec)
    except Exception:
        pass

    return RedirectResponse(
        f"{settings.FRONTEND_URL.rstrip('/')}/login?oauth_code={urllib.parse.quote(raw_exchange_code)}"
    )


class OAuthExchangeRequest(BaseModel):
    code: str


@router.post("/oauth/exchange", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def exchange_oauth_code(request: Request, response: Response, body: OAuthExchangeRequest):
    raw_code = (body.code or "").strip()
    if not raw_code:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing OAuth exchange code")
    key = f"ex:{hash_token(raw_code)}"
    rec = _oauth_states_mem.pop(key, None)
    if not rec:
        try:
            db = get_database()
            rec = await db["oauth_states"].find_one({"_id": key, "provider": "oauth_exchange"})
            if rec:
                await db["oauth_states"].delete_one({"_id": key})
        except Exception:
            rec = None
    else:
        try:
            db = get_database()
            await db["oauth_states"].delete_one({"_id": key})
        except Exception:
            pass

    if not rec or rec.get("provider") != "oauth_exchange":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or already used OAuth code")

    created = rec.get("created_at")
    if created:
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - created > timedelta(minutes=2):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="OAuth exchange code expired")

    user = await auth_service.user_repo.get_by_id(rec["user_id"])
    if not user or getattr(user, "status", "Active") != "Active":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    tokens = await _issue_session_tokens(request, response, user, remember_me=bool(rec.get("remember_me", True)))
    return SuccessResponse(
        message="OAuth sign-in successful",
        data={
            "user": UserResponse(**user.model_dump()).model_dump(),
            "tokens": tokens,
        },
    )
