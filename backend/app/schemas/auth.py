import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator


class CustomerRegister(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: Optional[str] = Field(default=None, max_length=80)
    email: EmailStr
    phone: Optional[str] = Field(default=None, pattern=r"^\+?[0-9]{7,20}$")
    password: str = Field(min_length=8, max_length=128)


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    customer_id: uuid.UUID
    customer_number: str
    first_name: str
    last_name: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    customer_status: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds


class StaffCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: Literal["ADMIN", "SUPPORT", "SALES"] = "SUPPORT"


class StaffUpdate(BaseModel):
    """Send only what you want to change."""

    full_name: Optional[str] = Field(default=None, min_length=1, max_length=160)
    role: Optional[Literal["ADMIN", "SUPPORT", "SALES"]] = None
    is_active: Optional[bool] = Field(default=None, description="false = disable the account (they are logged out at once)")
    new_password: Optional[str] = Field(default=None, min_length=8, max_length=128, description="Sets a new password")

    @model_validator(mode="after")
    def _something_to_change(self):
        if self.full_name is None and self.role is None and self.is_active is None and self.new_password is None:
            raise ValueError("Send at least one thing to change")
        return self


class StaffOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    staff_id: uuid.UUID
    full_name: str
    email: str
    role: str
    is_active: bool
    last_login_at: Optional[datetime]
    created_at: datetime
