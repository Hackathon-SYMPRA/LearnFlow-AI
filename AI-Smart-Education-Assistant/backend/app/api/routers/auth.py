from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
import jwt
from jwt.exceptions import InvalidTokenError
from pydantic import BaseModel, EmailStr, ValidationError

from app.core.config import settings
from app.core.limiter import limiter
from app.models.token import TokenPayload
from app.models.user import UserCreate, UserResponse, UserInDB, ForgotPassword, ResetPassword
from app.schemas.response import SuccessResponse
from app.services.auth import auth_service
from app.core.security import create_access_token, create_refresh_token
from app.api.deps import get_current_user, oauth2_scheme

router = APIRouter()

@router.post("/register", response_model=SuccessResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def register(request: Request, user_in: UserCreate):
    user = await auth_service.register_user(user_in)
    user_response = UserResponse(**user.model_dump())
    
    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)
    
    return SuccessResponse(message="User registered successfully", data={
        "user": user_response.model_dump(),
        "tokens": {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer"
        }
    })

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

@router.post("/login", response_model=SuccessResponse)
@limiter.limit("20/minute")
async def login(request: Request, login_in: LoginRequest):
    user = await auth_service.authenticate_user(email=str(login_in.email), password=login_in.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
        
    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)
    user_response = UserResponse(**user.model_dump())
    
    return SuccessResponse(message="Login successful", data={
        "user": user_response.model_dump(),
        "tokens": {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer"
        }
    })

@router.post("/token")
@limiter.limit("20/minute")
async def login_oauth2_form(request: Request, form_data: OAuth2PasswordRequestForm = Depends()):
    user = await auth_service.authenticate_user(email=form_data.username, password=form_data.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    access_token = create_access_token(subject=user.id)
    refresh_token = create_refresh_token(subject=user.id)
    return {"access_token": access_token, "refresh_token": refresh_token, "token_type": "bearer"}

@router.post("/logout", response_model=SuccessResponse)
async def logout(
    token: str = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    await auth_service.revoke_token(token)
    return SuccessResponse(message="Logged out successfully")

class RefreshRequest(BaseModel):
    refresh_token: str

@router.post("/refresh", response_model=SuccessResponse)
async def refresh_token(request: RefreshRequest):
    if await auth_service.is_token_revoked(request.refresh_token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked",
        )
    try:
        payload = jwt.decode(
            request.refresh_token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM]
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
        
    new_access_token = create_access_token(subject=user.id)
    new_refresh_token = create_refresh_token(subject=user.id)
    await auth_service.revoke_token(request.refresh_token)
    
    return SuccessResponse(message="Token refreshed", data={
        "access_token": new_access_token,
        "refresh_token": new_refresh_token,
        "token_type": "bearer"
    })

@router.post('/forgot-password', response_model=SuccessResponse)
@limiter.limit("5/minute")
async def forgot_password(request: Request, body: ForgotPassword):
    user = await auth_service.user_repo.get_by_email(str(body.email))
    if not user or getattr(user, "status", "Active") != "Active":
        return SuccessResponse(message='If this email exists, a reset link has been sent.')
        
    reset_token = auth_service.create_password_reset_token(user.id, user.email)
    data = {"reset_token": reset_token} if settings.ENV == "development" else None
    return SuccessResponse(message='If this email exists, a reset link has been sent.', data=data)

@router.post('/reset-password', response_model=SuccessResponse)
@limiter.limit("5/minute")
async def reset_password(request: Request, body: ResetPassword):
    ok = await auth_service.verify_and_reset_password(body.token, body.new_password)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset token",
        )
    return SuccessResponse(message='Password has been reset successfully.')

