import uuid
from typing import Annotated

import jwt
from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.core.exceptions import AuthenticationError, PermissionDeniedError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.customer import Customer
from app.models.staff_user import StaffUser
from app.repositories import customer_repo, staff_repo

DbSession = Annotated[Session, Depends(get_db)]

customer_oauth2 = OAuth2PasswordBearer(tokenUrl="/auth/login", scheme_name="CustomerAuth")
staff_oauth2 = OAuth2PasswordBearer(tokenUrl="/admin/auth/login", scheme_name="StaffAuth")


def _subject(token: str, expected_type: str) -> str:
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise AuthenticationError("Invalid or expired token")
    if payload.get("typ") != expected_type:
        raise AuthenticationError("Invalid or expired token")
    return str(payload["sub"])


def get_current_customer(token: Annotated[str, Depends(customer_oauth2)], db: DbSession) -> Customer:
    try:
        customer_id = uuid.UUID(_subject(token, "customer"))
        customer = customer_repo.get_by_id(db, customer_id)
    except ValueError:
        raise AuthenticationError("Invalid or expired token")
    if customer is None:
        raise AuthenticationError("Invalid or expired token")
    if customer.customer_status != "ACTIVE":
        raise PermissionDeniedError("Account is not active")
    return customer


def get_current_staff(token: Annotated[str, Depends(staff_oauth2)], db: DbSession) -> StaffUser:
    try:
        staff = staff_repo.get_by_id(db, uuid.UUID(_subject(token, "staff")))
    except ValueError:
        raise AuthenticationError("Invalid or expired token")
    if staff is None:
        raise AuthenticationError("Invalid or expired token")
    if not staff.is_active:
        raise PermissionDeniedError("Account is disabled")
    return staff


def require_admin(staff: Annotated[StaffUser, Depends(get_current_staff)]) -> StaffUser:
    """The role is read from the database, not from the token, so a demoted admin loses access at once."""
    if staff.role != "ADMIN":
        raise PermissionDeniedError("Admin access required")
    return staff


def require_roles(*roles: str):
    """Builds a check that lets only the named roles through (the role is read from the database)."""

    def check(staff: Annotated[StaffUser, Depends(get_current_staff)]) -> StaffUser:
        if staff.role not in roles:
            raise PermissionDeniedError("Your role cannot do this")
        return staff

    return check


CurrentCustomer = Annotated[Customer, Depends(get_current_customer)]
CurrentStaff = Annotated[StaffUser, Depends(get_current_staff)]  # any staff role (reading orders and products)
CurrentAdmin = Annotated[StaffUser, Depends(require_admin)]
# Who may do what besides reading: Support handles orders and tickets, Sales handles leads, Admin does everything.
OrderStaff = Annotated[StaffUser, Depends(require_roles("ADMIN", "SUPPORT"))]
TicketStaff = Annotated[StaffUser, Depends(require_roles("ADMIN", "SUPPORT"))]
LeadStaff = Annotated[StaffUser, Depends(require_roles("ADMIN", "SALES"))]
