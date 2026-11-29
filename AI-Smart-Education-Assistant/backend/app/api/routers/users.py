from fastapi import APIRouter, Depends, HTTPException, status
from app.models.user import UserResponse, UserUpdate, UserInDB, ChangePassword
from app.schemas.response import SuccessResponse
from app.api.deps import get_current_user, oauth2_scheme
from app.repositories.user import user_repo
from app.core.security import verify_password
from app.services.auth import auth_service

router = APIRouter()

@router.get("/me", response_model=SuccessResponse)
async def read_user_me(current_user: UserInDB = Depends(get_current_user)):
    user_response = UserResponse(**current_user.model_dump())
    return SuccessResponse(message="User profile retrieved successfully", data=user_response)

@router.patch("/profile", response_model=SuccessResponse)
async def update_user(
    user_in: UserUpdate,
    current_user: UserInDB = Depends(get_current_user)
):
    update_data = user_in.model_dump(exclude_unset=True)
    if not update_data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No valid fields provided to update",
        )

    if "email" in update_data and update_data["email"]:
        existing = await user_repo.get_by_email(str(update_data["email"]))
        if existing and existing.id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email address is already in use",
            )
    
    updated_user = await user_repo.update(current_user.id, update_data)
    if not updated_user:
        raise HTTPException(status_code=404, detail="User not found")
        
    user_response = UserResponse(**updated_user.model_dump())
    return SuccessResponse(message="User profile updated successfully", data=user_response)

@router.delete("/me", response_model=SuccessResponse)
async def delete_account(
    token: str = Depends(oauth2_scheme),
    current_user: UserInDB = Depends(get_current_user),
):
    updated_user = await user_repo.update(current_user.id, {"status": "Deleted"})
    if not updated_user:
        raise HTTPException(status_code=404, detail="User not found")
    await auth_service.revoke_token(token)
    
    return SuccessResponse(message="Account deleted successfully")

@router.post('/password', response_model=SuccessResponse)
async def change_password(
    password_in: ChangePassword,
    current_user: UserInDB = Depends(get_current_user)
):
    if not verify_password(password_in.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail='Incorrect current password')
        
    await user_repo.update(current_user.id, {'password': password_in.new_password})
    
    return SuccessResponse(message='Password updated successfully')

