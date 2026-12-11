import uuid
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import SLUG_PATTERN


class BrandCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: Optional[str] = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    description: Optional[str] = None
    logo_url: Optional[str] = None
    is_active: bool = True


class BrandUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    slug: Optional[str] = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    description: Optional[str] = None
    logo_url: Optional[str] = None
    is_active: Optional[bool] = None


class BrandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brand_id: uuid.UUID
    name: str
    slug: str
    description: Optional[str]
    logo_url: Optional[str]
    is_active: bool


class BrandRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    brand_id: uuid.UUID
    name: str
    slug: str
