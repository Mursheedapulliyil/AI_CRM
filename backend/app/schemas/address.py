import uuid
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class AddressCreate(BaseModel):
    address_type: Literal["SHIPPING", "BILLING"] = "SHIPPING"
    address_line1: str = Field(min_length=1, max_length=200)
    address_line2: Optional[str] = Field(default=None, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    state_region: Optional[str] = Field(default=None, max_length=100, description="Emirate / state")
    postal_code: Optional[str] = Field(default=None, max_length=20)
    country_code: str = Field(default="AE", pattern=r"^[A-Z]{2}$", description="2-letter country code, e.g. AE")
    is_default: bool = False


class AddressUpdate(BaseModel):
    address_line1: Optional[str] = Field(default=None, min_length=1, max_length=200)
    address_line2: Optional[str] = Field(default=None, max_length=200)
    city: Optional[str] = Field(default=None, min_length=1, max_length=100)
    state_region: Optional[str] = Field(default=None, max_length=100)
    postal_code: Optional[str] = Field(default=None, max_length=20)
    country_code: Optional[str] = Field(default=None, pattern=r"^[A-Z]{2}$")
    is_default: Optional[bool] = None


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    address_id: uuid.UUID
    address_type: str
    address_line1: str
    address_line2: Optional[str]
    city: str
    state_region: Optional[str]
    postal_code: Optional[str]
    country_code: str
    is_default: bool
