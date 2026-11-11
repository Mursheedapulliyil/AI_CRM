from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import SLUG_PATTERN


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    parent_id: Optional[int] = None
    slug: Optional[str] = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    description: Optional[str] = None
    image_url: Optional[str] = None
    sort_order: int = 0
    is_active: bool = True


class CategoryUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    parent_id: Optional[int] = None
    slug: Optional[str] = Field(default=None, max_length=140, pattern=SLUG_PATTERN)
    description: Optional[str] = None
    image_url: Optional[str] = None
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class CategoryOut(BaseModel):
    """Full record, for the admin panel."""

    model_config = ConfigDict(from_attributes=True)

    category_id: int
    parent_id: Optional[int]
    name: str
    slug: str
    description: Optional[str]
    image_url: Optional[str]
    sort_order: int
    is_active: bool


class CategoryRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category_id: int
    name: str
    slug: str


class CategoryNode(BaseModel):
    """One node of the public category tree."""

    category_id: int
    name: str
    slug: str
    description: Optional[str] = None
    image_url: Optional[str] = None
    children: list["CategoryNode"] = []


class CategoryDetail(BaseModel):
    category_id: int
    name: str
    slug: str
    description: Optional[str]
    image_url: Optional[str]
    breadcrumbs: list[CategoryRef]
    children: list[CategoryRef]