import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, InvalidRequestError, NotFoundError
from app.core.text import unique_slug
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product, ProductImage, ProductVariant
from app.repositories import brand_repo, category_repo, product_repo
from app.schemas.brand import BrandRef
from app.schemas.category import CategoryRef
from app.schemas.common import Page
from app.schemas.product import (
    ImageCreate, ProductAdminOut, ProductCreate, ProductDetail, ProductListItem, ProductUpdate,
    StockAdjust, StockOut, VariantCreate, VariantPublic, VariantUpdate, VariantOut, ImageOut,
)
from app.services import category_service


# --------------------------------------------------------------- helpers
def _check_category_and_brand(db: Session, category_id: Optional[uuid.UUID], brand_id: Optional[uuid.UUID]) -> None:
    if category_id is not None and category_repo.get(db, category_id) is None:
        raise InvalidRequestError("Category not found")
    if brand_id is not None and brand_repo.get(db, brand_id) is None:
        raise InvalidRequestError("Brand not found")


def _admin_out(db: Session, product: Product) -> ProductAdminOut:
    out = ProductAdminOut.model_validate(product)
    out.variants = [VariantOut.model_validate(v) for v in product_repo.variants_of(db, product.product_id)]
    out.images = [ImageOut.model_validate(i) for i in product_repo.images_of(db, product.product_id)]
    return out


def _list_items(db: Session, rows) -> list[ProductListItem]:
    brands = {b.brand_id: b for b in brand_repo.get_many(db, list({r[0].brand_id for r in rows if r[0].brand_id}))}
    cat_ids = {r[0].category_id for r in rows if r[0].category_id}
    categories = {c.category_id: c for c in category_repo.list_all(db) if c.category_id in cat_ids}
    items = []
    for product, price_from, stock, variants_count, currency, image_url in rows:
        items.append(
            ProductListItem(
                product_id=product.product_id, product_code=product.product_code, product_name=product.product_name,
                slug=product.slug, is_active=product.is_active,
                brand=BrandRef.model_validate(brands[product.brand_id]) if product.brand_id else None,
                category=CategoryRef.model_validate(categories[product.category_id]) if product.category_id else None,
                image_url=image_url, price_from=price_from, currency_code=currency,
                in_stock=(stock or 0) > 0, variants_count=variants_count or 0,
            )
        )
    return items


# ------------------------------------------------------------ storefront
def storefront_list(
    db: Session, *, q, category_slug, brand_slug, min_price: Optional[Decimal], max_price: Optional[Decimal],
    in_stock: bool, sort: str, page: int, page_size: int,
) -> Page[ProductListItem]:
    category_ids = category_service.category_ids_for_slug(db, category_slug) if category_slug else None
    brand_id = None
    if brand_slug:
        brand = brand_repo.get_by_slug(db, brand_slug)
        if brand is None or not brand.is_active:
            raise NotFoundError("Brand not found")
        brand_id = brand.brand_id
    rows, total = product_repo.search(
        db, storefront=True, q=q, category_ids=category_ids, brand_id=brand_id, min_price=min_price,
        max_price=max_price, in_stock=in_stock, sort=sort, page=page, page_size=page_size,
    )
    return Page[ProductListItem](items=_list_items(db, rows), total=total, page=page, page_size=page_size)


def storefront_detail(db: Session, slug: str) -> ProductDetail:
    product = product_repo.get_by_slug(db, slug)
    if product is None or not product.is_active:
        raise NotFoundError("Product not found")
    variants = product_repo.variants_of(db, product.product_id, active_only=True)
    if not variants:
        raise NotFoundError("Product not found")
    brand = brand_repo.get(db, product.brand_id) if product.brand_id else None
    category = category_repo.get(db, product.category_id) if product.category_id else None
    breadcrumbs = []
    if category is not None:
        by_id = {c.category_id: c for c in category_repo.list_all(db)}
        breadcrumbs = category_service._breadcrumbs(by_id, category)
    return ProductDetail(
        product_id=product.product_id, product_code=product.product_code, product_name=product.product_name,
        slug=product.slug, description=product.description, specifications=product.specifications,
        brand=BrandRef.model_validate(brand) if brand and brand.is_active else None,
        category=CategoryRef.model_validate(category) if category else None,
        breadcrumbs=breadcrumbs,
        variants=[VariantPublic.model_validate(v) for v in variants],
        images=[ImageOut.model_validate(i) for i in product_repo.images_of(db, product.product_id)],
    )


# ----------------------------------------------------------------- admin
def admin_list(db: Session, *, q, category_id, brand_id, is_active, page: int, page_size: int) -> Page[ProductListItem]:
    rows, total = product_repo.search(
        db, storefront=False, q=q, category_ids=[category_id] if category_id else None, brand_id=brand_id,
        is_active=is_active, sort="newest", page=page, page_size=page_size,
    )
    return Page[ProductListItem](items=_list_items(db, rows), total=total, page=page, page_size=page_size)


def get_product(db: Session, product_id: uuid.UUID) -> Product:
    product = product_repo.get(db, product_id)
    if product is None:
        raise NotFoundError("Product not found")
    return product


def admin_detail(db: Session, product_id: uuid.UUID) -> ProductAdminOut:
    return _admin_out(db, get_product(db, product_id))


def create_product(db: Session, body: ProductCreate, staff_id: uuid.UUID) -> ProductAdminOut:
    _check_category_and_brand(db, body.category_id, body.brand_id)
    skus = [v.sku.strip() for v in body.variants]
    if len(set(skus)) != len(skus):
        raise ConflictError("Two variants in this request have the same SKU")
    for sku in skus:
        if product_repo.sku_exists(db, sku):
            raise ConflictError(f"SKU '{sku}' is already used by another variant")
    if body.slug and product_repo.slug_exists(db, body.slug):
        raise ConflictError("This slug is already used by another product")

    slug = body.slug or unique_slug(body.product_name, lambda s: product_repo.slug_exists(db, s), 220)
    product = Product(
        product_name=body.product_name.strip(), slug=slug, category_id=body.category_id, brand_id=body.brand_id,
        description=body.description, specifications=body.specifications, is_active=body.is_active,
    )
    try:
        product_repo.add(db, product)
        for v in body.variants:
            variant = ProductVariant(
                product_id=product.product_id, sku=v.sku.strip(), variant_name=v.variant_name, options=v.options,
                unit_price=v.unit_price, currency_code=v.currency_code, stock_quantity=v.stock_quantity,
                is_active=v.is_active,
            )
            product_repo.add(db, variant)
            if v.stock_quantity > 0:
                product_repo.add_movement(db, InventoryMovement(
                    variant_id=variant.variant_id, quantity_change=v.stock_quantity, reason="RESTOCK",
                    staff_id=staff_id, note="Initial stock",
                ))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("A SKU or slug is already in use")
    db.refresh(product)
    return _admin_out(db, product)


def update_product(db: Session, product_id: uuid.UUID, body: ProductUpdate) -> ProductAdminOut:
    product = get_product(db, product_id)
    data = body.model_dump(exclude_unset=True)
    for field in ("product_name", "slug", "is_active"):
        if field in data and data[field] is None:
            raise InvalidRequestError(f"{field} cannot be empty")
    _check_category_and_brand(db, data.get("category_id"), data.get("brand_id"))
    if "slug" in data and product_repo.slug_exists(db, data["slug"], exclude_id=product_id):
        raise ConflictError("This slug is already used by another product")
    for field, value in data.items():
        setattr(product, field, value.strip() if field == "product_name" else value)
    db.commit()
    db.refresh(product)
    return _admin_out(db, product)


def add_variant(db: Session, product_id: uuid.UUID, body: VariantCreate, staff_id: uuid.UUID) -> ProductVariant:
    get_product(db, product_id)
    sku = body.sku.strip()
    if product_repo.sku_exists(db, sku):
        raise ConflictError(f"SKU '{sku}' is already used by another variant")
    variant = ProductVariant(
        product_id=product_id, sku=sku, variant_name=body.variant_name, options=body.options,
        unit_price=body.unit_price, currency_code=body.currency_code, stock_quantity=body.stock_quantity,
        is_active=body.is_active,
    )
    try:
        product_repo.add(db, variant)
        if body.stock_quantity > 0:
            product_repo.add_movement(db, InventoryMovement(
                variant_id=variant.variant_id, quantity_change=body.stock_quantity, reason="RESTOCK",
                staff_id=staff_id, note="Initial stock",
            ))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ConflictError("This SKU is already in use")
    db.refresh(variant)
    return variant


def update_variant(db: Session, variant_id: uuid.UUID, body: VariantUpdate) -> ProductVariant:
    variant = product_repo.get_variant(db, variant_id)
    if variant is None:
        raise NotFoundError("Variant not found")
    data = body.model_dump(exclude_unset=True)
    for field in ("sku", "unit_price", "currency_code", "is_active"):
        if field in data and data[field] is None:
            raise InvalidRequestError(f"{field} cannot be empty")
    if "sku" in data:
        data["sku"] = data["sku"].strip()
        if product_repo.sku_exists(db, data["sku"], exclude_variant_id=variant_id):
            raise ConflictError(f"SKU '{data['sku']}' is already used by another variant")
    for field, value in data.items():
        setattr(variant, field, value)
    db.commit()
    db.refresh(variant)
    return variant


def add_image(db: Session, product_id: uuid.UUID, body: ImageCreate) -> ProductImage:
    get_product(db, product_id)
    if body.variant_id is not None:
        variant = product_repo.get_variant(db, body.variant_id)
        if variant is None or variant.product_id != product_id:
            raise InvalidRequestError("That variant does not belong to this product")
    if body.is_primary:
        product_repo.clear_primary_images(db, product_id)
    image = ProductImage(
        product_id=product_id, variant_id=body.variant_id, image_url=body.image_url.strip(),
        alt_text=body.alt_text, sort_order=body.sort_order, is_primary=body.is_primary,
    )
    product_repo.add(db, image)
    db.commit()
    db.refresh(image)
    return image


def delete_image(db: Session, image_id: uuid.UUID) -> None:
    image = product_repo.get_image(db, image_id)
    if image is None:
        raise NotFoundError("Image not found")
    product_repo.delete_image(db, image)
    db.commit()


def adjust_stock(db: Session, variant_id: uuid.UUID, body: StockAdjust, staff_id: uuid.UUID) -> StockOut:
    if product_repo.get_variant(db, variant_id) is None:
        raise NotFoundError("Variant not found")
    new_stock = product_repo.apply_stock_change(db, variant_id, body.quantity_change)
    if new_stock is None:
        db.rollback()
        raise ConflictError("Not enough stock: this change would take the stock below zero")
    product_repo.add_movement(db, InventoryMovement(
        variant_id=variant_id, quantity_change=body.quantity_change, reason=body.reason,
        staff_id=staff_id, note=body.note,
    ))
    db.commit()
    return StockOut(variant_id=variant_id, stock_quantity=new_stock)


def stock_history(db: Session, variant_id: uuid.UUID) -> list[InventoryMovement]:
    if product_repo.get_variant(db, variant_id) is None:
        raise NotFoundError("Variant not found")
    return product_repo.movements_of(db, variant_id)
