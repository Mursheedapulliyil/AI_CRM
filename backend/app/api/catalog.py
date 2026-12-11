"""Public catalog: anyone can browse, no login needed. Only active items are shown."""
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Query

from app.api.deps import DbSession
from app.repositories import brand_repo
from app.schemas.brand import BrandOut
from app.schemas.category import CategoryDetail, CategoryNode
from app.schemas.common import Page
from app.schemas.product import ProductDetail, ProductListItem
from app.services import category_service, product_service

router = APIRouter(tags=["Catalog"])


@router.get("/categories", response_model=list[CategoryNode])
def category_tree(db: DbSession):
    """Menu tree: top categories with their sub-categories inside."""
    return category_service.public_tree(db)


@router.get("/categories/{slug}", response_model=CategoryDetail)
def category_detail(slug: str, db: DbSession):
    return category_service.public_detail(db, slug)


@router.get("/brands", response_model=list[BrandOut])
def brands(db: DbSession):
    return brand_repo.list_all(db, active_only=True)


@router.get("/products", response_model=Page[ProductListItem])
def products(
    db: DbSession,
    q: Optional[str] = Query(None, max_length=100, description="Search in product name"),
    category: Optional[str] = Query(None, description="Category slug (includes its sub-categories)"),
    brand: Optional[str] = Query(None, description="Brand slug"),
    min_price: Optional[Decimal] = Query(None, ge=0),
    max_price: Optional[Decimal] = Query(None, ge=0),
    in_stock: bool = False,
    sort: Literal["newest", "price_asc", "price_desc", "name_asc"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return product_service.storefront_list(
        db, q=q, category_slug=category, brand_slug=brand, min_price=min_price, max_price=max_price,
        in_stock=in_stock, sort=sort, page=page, page_size=page_size,
    )


@router.get("/products/{slug}", response_model=ProductDetail)
def product_detail(slug: str, db: DbSession):
    return product_service.storefront_detail(db, slug)
