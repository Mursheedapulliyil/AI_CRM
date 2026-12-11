import uuid
"""Admin catalog management. Staff (ADMIN or SUPPORT) can read; only ADMIN can change."""
from typing import Optional

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentAdmin, CurrentStaff, DbSession
from app.repositories import brand_repo, category_repo
from app.schemas.brand import BrandCreate, BrandOut, BrandUpdate
from app.schemas.category import CategoryCreate, CategoryOut, CategoryUpdate
from app.schemas.common import Page
from app.schemas.product import (
    ImageCreate, ImageOut, MovementOut, ProductAdminOut, ProductCreate, ProductListItem, ProductUpdate,
    StockAdjust, StockOut, VariantCreate, VariantOut, VariantUpdate,
)
from app.services import brand_service, category_service, product_service

router = APIRouter(prefix="/admin", tags=["Admin Catalog"])


# ------------------------------------------------------------ categories
@router.get("/categories", response_model=list[CategoryOut])
def list_categories(staff: CurrentStaff, db: DbSession):
    return category_repo.list_all(db)


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(body: CategoryCreate, admin: CurrentAdmin, db: DbSession):
    return category_service.create_category(db, body)


@router.get("/categories/{category_id}", response_model=CategoryOut)
def get_category(category_id: uuid.UUID, staff: CurrentStaff, db: DbSession):
    return category_service.get_category(db, category_id)


@router.patch("/categories/{category_id}", response_model=CategoryOut)
def update_category(category_id: uuid.UUID, body: CategoryUpdate, admin: CurrentAdmin, db: DbSession):
    return category_service.update_category(db, category_id, body)


@router.delete("/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: uuid.UUID, admin: CurrentAdmin, db: DbSession):
    category_service.delete_category(db, category_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- brands
@router.get("/brands", response_model=list[BrandOut])
def list_brands(staff: CurrentStaff, db: DbSession):
    return brand_repo.list_all(db)


@router.post("/brands", response_model=BrandOut, status_code=status.HTTP_201_CREATED)
def create_brand(body: BrandCreate, admin: CurrentAdmin, db: DbSession):
    return brand_service.create_brand(db, body)


@router.get("/brands/{brand_id}", response_model=BrandOut)
def get_brand(brand_id: uuid.UUID, staff: CurrentStaff, db: DbSession):
    return brand_service.get_brand(db, brand_id)


@router.patch("/brands/{brand_id}", response_model=BrandOut)
def update_brand(brand_id: uuid.UUID, body: BrandUpdate, admin: CurrentAdmin, db: DbSession):
    return brand_service.update_brand(db, brand_id, body)


@router.delete("/brands/{brand_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_brand(brand_id: uuid.UUID, admin: CurrentAdmin, db: DbSession):
    brand_service.delete_brand(db, brand_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# -------------------------------------------------------------- products
@router.get("/products", response_model=Page[ProductListItem])
def list_products(
    staff: CurrentStaff,
    db: DbSession,
    q: Optional[str] = Query(None, max_length=100),
    category_id: Optional[uuid.UUID] = None,
    brand_id: Optional[uuid.UUID] = None,
    is_active: Optional[bool] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return product_service.admin_list(
        db, q=q, category_id=category_id, brand_id=brand_id, is_active=is_active, page=page, page_size=page_size
    )


@router.post("/products", response_model=ProductAdminOut, status_code=status.HTTP_201_CREATED)
def create_product(body: ProductCreate, admin: CurrentAdmin, db: DbSession):
    return product_service.create_product(db, body, admin.staff_id)


@router.get("/products/{product_id}", response_model=ProductAdminOut)
def get_product(product_id: uuid.UUID, staff: CurrentStaff, db: DbSession):
    return product_service.admin_detail(db, product_id)


@router.patch("/products/{product_id}", response_model=ProductAdminOut)
def update_product(product_id: uuid.UUID, body: ProductUpdate, admin: CurrentAdmin, db: DbSession):
    return product_service.update_product(db, product_id, body)


# -------------------------------------------------------------- variants
@router.post("/products/{product_id}/variants", response_model=VariantOut, status_code=status.HTTP_201_CREATED)
def add_variant(product_id: uuid.UUID, body: VariantCreate, admin: CurrentAdmin, db: DbSession):
    return product_service.add_variant(db, product_id, body, admin.staff_id)


@router.patch("/variants/{variant_id}", response_model=VariantOut)
def update_variant(variant_id: uuid.UUID, body: VariantUpdate, admin: CurrentAdmin, db: DbSession):
    return product_service.update_variant(db, variant_id, body)


# ---------------------------------------------------------------- images
@router.post("/products/{product_id}/images", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
def add_image(product_id: uuid.UUID, body: ImageCreate, admin: CurrentAdmin, db: DbSession):
    return product_service.add_image(db, product_id, body)


@router.delete("/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(image_id: uuid.UUID, admin: CurrentAdmin, db: DbSession):
    product_service.delete_image(db, image_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------- inventory
@router.post("/variants/{variant_id}/stock", response_model=StockOut)
def adjust_stock(variant_id: uuid.UUID, body: StockAdjust, admin: CurrentAdmin, db: DbSession):
    """Add or remove stock. Positive = stock came in, negative = removed (damage, correction)."""
    return product_service.adjust_stock(db, variant_id, body, admin.staff_id)


@router.get("/variants/{variant_id}/stock/history", response_model=list[MovementOut])
def stock_history(variant_id: uuid.UUID, staff: CurrentStaff, db: DbSession):
    return product_service.stock_history(db, variant_id)
