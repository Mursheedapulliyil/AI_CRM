from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.auth import CustomerOut, CustomerRegister, TokenOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["Customer Auth"])


@router.post("/register", response_model=CustomerOut, status_code=status.HTTP_201_CREATED)
def register(data: CustomerRegister, db: DbSession):
    return auth_service.register_customer(db, data)


@router.post("/login", response_model=TokenOut)
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbSession):
    """In Swagger, type the customer's email in the `username` box."""
    return auth_service.login_customer(db, form.username, form.password)


@router.get("/me", response_model=CustomerOut)
def me(customer: CurrentCustomer):
    return customer
