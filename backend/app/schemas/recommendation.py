"""Request and response shapes for POST /recommendations and POST /products/compare (see the API contract, 5.3 and 5.4)."""
import uuid
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

UseCase = Literal["machine_learning", "programming", "office", "gaming", "graphic_design", "video_editing"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt field is an error, not silently ignored


class Budget(_Strict):
    min: Decimal = Field(default=Decimal("0"), ge=0)
    max: Optional[Decimal] = Field(default=None, ge=0)
    currency: str = Field(default="AED", min_length=3, max_length=3)

    @model_validator(mode="after")
    def _min_not_above_max(self):
        if self.max is not None and self.min > self.max:
            raise ValueError("budget.min cannot be higher than budget.max")
        return self


class Preferences(_Strict):
    minimum_ram_gb: Optional[int] = Field(default=None, ge=1, le=1024)        # a hard limit: smaller RAM is left out
    preferred_storage_gb: Optional[int] = Field(default=None, ge=1, le=100000)  # a small bonus, not a limit
    gpu_required: bool = False                                                # a hard limit: only dedicated graphics


class Constraints(_Strict):
    must_be_in_stock: bool = True


class RecommendationIn(_Strict):
    use_case: UseCase
    category: str = Field(default="laptops", max_length=100, description="Category slug that has a rulebook")
    budget: Optional[Budget] = None
    preferences: Preferences = Preferences()
    constraints: Constraints = Constraints()
    limit: int = Field(default=5, ge=1, le=10)


class RecommendationItem(BaseModel):
    product_id: uuid.UUID
    slug: str
    name: str
    brand: Optional[str]
    unit_price: Decimal
    currency: str
    availability: Literal["in_stock", "out_of_stock"]
    score: int
    match_level: Literal["excellent", "good", "fair", "weak"]
    matched_criteria: list[str]
    trade_offs: list[str]
    missing_information: list[str]


class RecommendationData(BaseModel):
    use_case: str
    category: str
    recommendations: list[RecommendationItem]
    criteria_version: str
    considered: int                      # how many products of this category were looked at
    excluded: dict[str, int]             # why products were left out, with counts


class CompareIn(_Strict):
    product_ids: list[uuid.UUID] = Field(min_length=2, max_length=5)
    criteria: Optional[list[str]] = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _unique_ids(self):
        if len(set(self.product_ids)) != len(self.product_ids):
            raise ValueError("product_ids must be different from each other")
        return self


class CompareProduct(BaseModel):
    product_id: uuid.UUID
    slug: str
    name: str
    brand: Optional[str]
    unit_price: Decimal
    currency: str
    availability: Literal["in_stock", "out_of_stock"]
    specifications: dict[str, Any]  # one entry per asked-for spec; null when the shop has no value


class CompareData(BaseModel):
    products: list[CompareProduct]
    criteria: list[str]
    note: str = "Unavailable specifications are null."
