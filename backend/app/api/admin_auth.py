from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentAdmin, CurrentStaff, DbSession
from app.schemas.auth import StaffCreate, StaffOut, TokenOut
from app.services import auth_service

router = APIRouter(prefix="/admin", tags=["Admin Auth"])


@router.post("/auth/login", response_model=TokenOut)
def staff_login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    """In Swagger, type the staff member's email in the `username` box."""
    return auth_service.login_staff(db, form.username, form.password)


@router.get("/auth/me", response_model=StaffOut)
def staff_me(staff: CurrentStaff):
    return staff


@router.post("/staff", response_model=StaffOut, status_code=status.HTTP_201_CREATED)
def create_staff(data: StaffCreate, admin: CurrentAdmin, db: DbSession):
    """Admin only. Creates an Admin or Support account."""
    return auth_service.create_staff(db, data)
