import os
import secrets
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import jwt
from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, Field
from starlette.requests import Request

from app.api.deps import extract_bearer_or_cookie_token, get_current_user, oauth2_scheme
from app.core.config import settings
from app.core.limiter import limiter
from app.core.security import (
    generate_totp_secret,
    hash_token,
    verify_password,
    verify_totp_code,
)
from app.db.mongodb import get_database
from app.models.user import ChangePassword, EmailChangeRequest, UserInDB, UserResponse, UserUpdate
from app.repositories.settings import settings_repo
from app.repositories.user import user_repo
from app.schemas.response import SuccessResponse
from app.services.auth import auth_service
from app.services.email_service import send_email

router = APIRouter()


class TwoFactorVerifyCodeRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=16)


class TwoFactorDisableRequest(BaseModel):
    current_password: str = Field(..., min_length=1)


class DeleteAccountRequest(BaseModel):
    current_password: Optional[str] = None
    confirm_text: Optional[str] = None


def _clear_cookies(response: Response) -> None:
    for cookie_name in ("access_token", "refresh_token", "csrf_token"):
        response.delete_cookie(cookie_name, path="/")


@router.get("/me", response_model=SuccessResponse)
async def read_user_me(current_user: UserInDB = Depends(get_current_user)):
    user_response = UserResponse(**current_user.model_dump())
    return SuccessResponse(message="User profile retrieved successfully", data=user_response)


@router.patch("/profile", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def update_user(
    request: Request,
    user_in: UserUpdate,
    current_user: UserInDB = Depends(get_current_user),
):
    update_data = user_in.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid fields provided to update",
        )

    updated_user = await user_repo.update(current_user.id, update_data)
    if not updated_user:
        raise HTTPException(status_code=404, detail="User not found")

    # Keep settings in sync for default_subject & daily_study_goal
    settings_sync: Dict[str, Any] = {}
    if "default_subject" in update_data:
        settings_sync["default_subject"] = update_data["default_subject"]
    if "daily_study_goal" in update_data and update_data["daily_study_goal"] is not None:
        g_val = float(update_data["daily_study_goal"])
        settings_sync["daily_study_goal"] = f"{int(g_val) if g_val.is_integer() else g_val} hours"
    if settings_sync:
        try:
            existing_s = await settings_repo.get_by_user(current_user.id, limit=1)
            if existing_s:
                await settings_repo.update(existing_s[0].id, settings_sync, user_id=current_user.id)
        except Exception:
            pass

    user_response = UserResponse(**updated_user.model_dump())
    return SuccessResponse(message="User profile updated successfully", data=user_response)


@router.post("/email-change", response_model=SuccessResponse)
@limiter.limit("5/minute")
async def request_email_change(
    request: Request,
    body: EmailChangeRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    """Verify current password, enforce uniqueness, and email a single-use verification link to the new address."""
    if not verify_password(body.current_password, current_user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Incorrect current password")

    new_email = str(body.new_email).strip().lower()
    if new_email == str(current_user.email).strip().lower():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New email must differ from current email")

    existing = await user_repo.get_by_email(new_email)
    if existing and existing.id != current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email address is already in use")

    token = auth_service.create_email_verification_token(current_user.id, new_email)
    verify_url = f"{settings.FRONTEND_URL.rstrip('/')}/verify-email?token={urllib.parse.quote(token)}"
    await send_email(
        new_email,
        "Confirm your new LearnFlow AI email address",
        f"Click this single-use verification link (valid 24 hours) to confirm your new email address:\n{verify_url}",
    )
    return SuccessResponse(
        message="Verification link sent to your new email address",
        data={"pending_email": new_email},
    )


@router.post("/password", response_model=SuccessResponse)
@limiter.limit("5/minute")
async def change_password(
    request: Request,
    response: Response,
    password_in: ChangePassword,
    header_token: Optional[str] = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    if not verify_password(password_in.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect current password")

    await user_repo.update(current_user.id, {"password": password_in.new_password})
    tok = extract_bearer_or_cookie_token(request, header_token, enforce_csrf=False)
    if tok:
        await auth_service.revoke_token(tok)
    await auth_service.revoke_all_user_sessions(current_user.id)
    _clear_cookies(response)

    return SuccessResponse(
        message="Password updated successfully. Active sessions have been invalidated — please sign in again.",
        data={"relogin_required": True},
    )


@router.post("/2fa/setup", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def setup_two_factor(
    request: Request,
    current_user: UserInDB = Depends(get_current_user),
):
    secret = generate_totp_secret()
    await user_repo.update(current_user.id, {"totp_secret": secret, "totp_enabled": False})
    label = urllib.parse.quote(current_user.email)
    issuer = urllib.parse.quote("LearnFlow AI")
    otpauth_uri = f"otpauth://totp/{issuer}:{label}?secret={secret}&issuer={issuer}&digits=6&period=30"
    return SuccessResponse(
        message="2FA secret generated. Verify a 6-digit code from your authenticator app to enable.",
        data={"secret": secret, "otpauth_uri": otpauth_uri},
    )


@router.post("/2fa/enable", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def enable_two_factor(
    request: Request,
    body: TwoFactorVerifyCodeRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    secret = getattr(current_user, "totp_secret", None)
    if not secret:
        raise HTTPException(status_code=400, detail="Run 2FA setup before verifying")
    if not verify_totp_code(secret, body.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit verification code")

    raw_codes: List[str] = []
    hashed_codes: List[str] = []
    for _ in range(8):
        raw = secrets.token_hex(4).upper()
        formatted = f"{raw[:4]}-{raw[4:]}"
        raw_codes.append(formatted)
        hashed_codes.append(hash_token(raw))

    await user_repo.update(
        current_user.id,
        {"totp_enabled": True, "totp_backup_codes": hashed_codes},
    )
    try:
        existing_s = await settings_repo.get_by_user(current_user.id, limit=1)
        if existing_s:
            await settings_repo.update(existing_s[0].id, {"two_factor_enabled": True}, user_id=current_user.id)
    except Exception:
        pass

    return SuccessResponse(
        message="Two-factor authentication enabled",
        data={"enabled": True, "backup_codes": raw_codes},
    )


@router.post("/2fa/disable", response_model=SuccessResponse)
@limiter.limit("10/minute")
async def disable_two_factor(
    request: Request,
    body: TwoFactorDisableRequest,
    current_user: UserInDB = Depends(get_current_user),
):
    if not verify_password(body.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect current password")

    await user_repo.update(
        current_user.id,
        {"totp_enabled": False, "totp_secret": None, "totp_backup_codes": []},
    )
    try:
        existing_s = await settings_repo.get_by_user(current_user.id, limit=1)
        if existing_s:
            await settings_repo.update(existing_s[0].id, {"two_factor_enabled": False}, user_id=current_user.id)
    except Exception:
        pass

    return SuccessResponse(message="Two-factor authentication disabled", data={"enabled": False})


@router.get("/sessions", response_model=SuccessResponse)
async def list_active_sessions(
    request: Request,
    header_token: Optional[str] = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    current_sid: Optional[str] = None
    tok = extract_bearer_or_cookie_token(request, header_token, enforce_csrf=False)
    if tok:
        try:
            payload = jwt.decode(tok, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
            current_sid = payload.get("sid")
        except InvalidTokenError:
            pass

    sessions = await auth_service.list_sessions(current_user.id)
    for s in sessions:
        s["is_current"] = bool(current_sid and s.get("id") == current_sid)
    return SuccessResponse(message="Active sessions retrieved", data=sessions)


@router.delete("/sessions/{session_id}", response_model=SuccessResponse)
@limiter.limit("30/minute")
async def revoke_active_session(
    request: Request,
    session_id: str,
    current_user: UserInDB = Depends(get_current_user),
):
    ok = await auth_service.revoke_session(current_user.id, session_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Session not found")
    return SuccessResponse(message="Session revoked successfully")


@router.get("/me/export")
@limiter.limit("5/minute")
async def export_my_data(
    request: Request,
    current_user: UserInDB = Depends(get_current_user),
):
    """Complete GDPR JSON export across all collections owned by the user (excludes password hash & TOTP secret)."""
    db = get_database()
    uid = str(current_user.id)

    from app.api.routers.analytics import _compute_user_analytics

    overview = None
    try:
        overview = await _compute_user_analytics(uid, days=365)
    except Exception:
        pass

    collections_to_export = [
        "settings",
        "documents",
        "chats",
        "chat_messages",
        "quizzes",
        "flashcards",
        "study_plans",
        "notes",
        "mindmaps",
        "mock_tests",
        "subjects",
        "analytics",
        "notifications",
        "activity_events",
    ]
    exported: Dict[str, Any] = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "user": UserResponse(**current_user.model_dump()).model_dump(mode="json"),
        "analytics_overview": overview,
    }

    for cname in collections_to_export:
        try:
            rows = await db[cname].find({"user_id": uid}).to_list(length=5000)
            exported[cname] = jsonable_safe(rows)
        except Exception:
            exported[cname] = []

    return JSONResponse(
        content=exported,
        headers={
            "Content-Disposition": f'attachment; filename="learnflow-export-{datetime.now(timezone.utc).date().isoformat()}.json"'
        },
    )


def jsonable_safe(items: Any) -> Any:
    from fastapi.encoders import jsonable_encoder
    return jsonable_encoder(items)


@router.delete("/me", response_model=SuccessResponse)
@limiter.limit("5/minute")
async def delete_account(
    request: Request,
    response: Response,
    body: Optional[DeleteAccountRequest] = Body(default=None),
    token: str = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    is_oauth_only = bool(getattr(current_user, "oauth_providers", {}))
    if not is_oauth_only:
        supplied_pw = body.current_password if body else None
        if not supplied_pw or not verify_password(supplied_pw, current_user.hashed_password):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is required to permanently delete your account",
            )

    db = get_database()
    uid = str(current_user.id)

    # 1. Revoke bearer token + all active sessions & refresh tokens
    raw_tok = extract_bearer_or_cookie_token(request, token, enforce_csrf=False)
    if raw_tok:
        await auth_service.revoke_token(raw_tok)
    await auth_service.revoke_all_user_sessions(uid)

    # 2. Remove physical uploaded files & ChromaDB vectors
    try:
        docs = await db["documents"].find({"user_id": uid}).to_list(length=5000)
    except Exception:
        docs = []

    from app.services.ai.rag_service import rag_service

    uploads_root = os.path.abspath("uploads")
    for d in docs:
        doc_id = str(d.get("_id") or "")
        sp = d.get("storage_path")
        if sp:
            abs_sp = os.path.abspath(sp)
            if abs_sp.startswith(uploads_root) and os.path.exists(abs_sp):
                try:
                    os.remove(abs_sp)
                except OSError:
                    pass
        if doc_id:
            try:
                await rag_service.delete_document_vectors_async(doc_id, uid)
            except Exception:
                pass

    # 3. Cascade delete all MongoDB data + user record
    user_collections = [
        "documents",
        "chats",
        "chat_messages",
        "quizzes",
        "flashcards",
        "study_plans",
        "notes",
        "mindmaps",
        "mock_tests",
        "subjects",
        "analytics",
        "settings",
        "notifications",
        "activity_events",
        "sessions",
        "refresh_tokens",
    ]
    for cname in user_collections:
        try:
            await db[cname].delete_many({"user_id": uid})
        except Exception:
            pass

    await db["users"].delete_one({"_id": uid})
    _clear_cookies(response)

    return SuccessResponse(message="Account and all associated data permanently deleted")
