import uuid
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import Row, exists, func, join, or_, select, update
from sqlalchemy.orm import Session

from app.models.brand import Brand
from app.models.inventory_movement import InventoryMovement
from app.models.product import Product, ProductImage, ProductVariant


# ---------------------------------------------------------------- products
def get(db: Session, product_id: uuid.UUID) -> Optional[Product]:
    return db.get(Product, product_id)


def get_by_slug(db: Session, slug: str) -> Optional[Product]:
    return db.scalar(select(Product).where(Product.slug == slug))


def slug_exists(db: Session, slug: str, exclude_id: Optional[uuid.UUID] = None) -> bool:
    stmt = select(exists().where(Product.slug == slug, Product.product_id != exclude_id))
    return bool(db.scalar(stmt))


def add(db: Session, obj) -> None:
    db.add(obj)
    db.flush()


def _like(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search(
    db: Session,
    *,
    storefront: bool,
    q: Optional[str] = None,
    category_ids: Optional[Sequence[uuid.UUID]] = None,
    brand_id: Optional[uuid.UUID] = None,
    is_active: Optional[bool] = None,
    min_price: Optional[Decimal] = None,
    max_price: Optional[Decimal] = None,
    in_stock: bool = False,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Row], int]:
    """Storefront: only active products that have at least one active variant.
    Admin: every product, including inactive ones and ones without variants."""
    v = (
        select(
            ProductVariant.product_id.label("pid"),
            func.min(ProductVariant.unit_price).label("price_from"),
            func.sum(ProductVariant.stock_quantity).label("stock"),
            func.count().label("variants_count"),
            func.max(ProductVariant.currency_code).label("currency_code"),
        )
        .where(ProductVariant.is_active.is_(True))
        .group_by(ProductVariant.product_id)
        .subquery()
    )
    image = (
        select(ProductImage.image_url)
        .where(ProductImage.product_id == Product.product_id)
        .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.image_id)
        .limit(1)
        .scalar_subquery()
    )
    source = join(Product, v, v.c.pid == Product.product_id, isouter=not storefront)

    conditions = []
    if storefront:
        conditions.append(Product.is_active.is_(True))
    elif is_active is not None:
        conditions.append(Product.is_active.is_(is_active))
    if category_ids is not None:
        conditions.append(Product.category_id.in_(category_ids))
    if brand_id is not None:
        conditions.append(Product.brand_id == brand_id)
    if min_price is not None:
        conditions.append(v.c.price_from >= min_price)
    if max_price is not None:
        conditions.append(v.c.price_from <= max_price)
    if in_stock:
        conditions.append(func.coalesce(v.c.stock, 0) > 0)
    if q:
        pattern = _like(q.strip())
        conditions.append(
            or_(
                Product.product_name.ilike(pattern, escape="\\"),
                Product.description.ilike(pattern, escape="\\"),
                Product.brand_id.in_(select(Brand.brand_id).where(Brand.name.ilike(pattern, escape="\\"))),
                Product.product_id.in_(
                    select(ProductVariant.product_id).where(ProductVariant.sku.ilike(pattern, escape="\\"))
                ),
            )
        )

    total = db.scalar(
        select(func.count()).select_from(select(Product.product_id).select_from(source).where(*conditions).subquery())
    )

    order = {
        "price_asc": [v.c.price_from.asc().nulls_last()],
        "price_desc": [v.c.price_from.desc().nulls_last()],
        "name_asc": [func.lower(Product.product_name).asc()],
    }.get(sort, [Product.created_at.desc()])
    rows = db.execute(
        select(Product, v.c.price_from, v.c.stock, v.c.variants_count, v.c.currency_code, image.label("image_url"))
        .select_from(source)
        .where(*conditions)
        .order_by(*order, Product.product_seq.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return list(rows), int(total or 0)


def active_in_categories(db: Session, category_ids: Sequence[uuid.UUID], limit: int = 500) -> list[Product]:
    """Active products of these categories (for scoring). Capped so one request can never read the whole shop."""
    stmt = (
        select(Product).where(Product.is_active.is_(True), Product.category_id.in_(category_ids))
        .order_by(Product.product_seq).limit(limit)
    )
    return list(db.scalars(stmt))


def active_by_ids(db: Session, product_ids: Sequence[uuid.UUID]) -> list[Product]:
    return list(db.scalars(select(Product).where(Product.is_active.is_(True), Product.product_id.in_(product_ids))))


def active_variants_by_product(db: Session, product_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[ProductVariant]]:
    """One query for many products: {product_id: [its active variants, cheapest first]}."""
    grouped: dict[uuid.UUID, list[ProductVariant]] = {pid: [] for pid in product_ids}
    if not product_ids:
        return grouped
    rows = db.scalars(
        select(ProductVariant)
        .where(ProductVariant.product_id.in_(product_ids), ProductVariant.is_active.is_(True))
        .order_by(ProductVariant.unit_price, ProductVariant.sku)
    )
    for variant in rows:
        grouped[variant.product_id].append(variant)
    return grouped


# ---------------------------------------------------------------- variants
def get_variant(db: Session, variant_id: uuid.UUID) -> Optional[ProductVariant]:
    return db.get(ProductVariant, variant_id)


def sku_exists(db: Session, sku: str, exclude_variant_id: Optional[uuid.UUID] = None) -> bool:
    stmt = select(
        exists().where(ProductVariant.sku == sku, ProductVariant.variant_id != exclude_variant_id)
    )
    return bool(db.scalar(stmt))


def variants_of(db: Session, product_id: uuid.UUID, active_only: bool = False) -> list[ProductVariant]:
    stmt = select(ProductVariant).where(ProductVariant.product_id == product_id).order_by(ProductVariant.created_at, ProductVariant.sku)
    if active_only:
        stmt = stmt.where(ProductVariant.is_active.is_(True))
    return list(db.scalars(stmt))


# ------------------------------------------------------------------ images
def get_image(db: Session, image_id: uuid.UUID) -> Optional[ProductImage]:
    return db.get(ProductImage, image_id)


def images_of(db: Session, product_id: uuid.UUID) -> list[ProductImage]:
    return list(
        db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.image_id)
        )
    )


def clear_primary_images(db: Session, product_id: uuid.UUID) -> None:
    db.execute(update(ProductImage).where(ProductImage.product_id == product_id).values(is_primary=False))


def delete_image(db: Session, image: ProductImage) -> None:
    db.delete(image)
    db.flush()


# ------------------------------------------------------------------- stock
def apply_stock_change(db: Session, variant_id: uuid.UUID, delta: int) -> Optional[int]:
    """One atomic UPDATE: stock can never go below zero, even with two admins at once.
    Returns the new stock, or None if the variant is missing or stock would go negative."""
    stmt = (
        update(ProductVariant)
        .where(ProductVariant.variant_id == variant_id, ProductVariant.stock_quantity + delta >= 0)
        .values(stock_quantity=ProductVariant.stock_quantity + delta)
        .returning(ProductVariant.stock_quantity)
    )
    return db.execute(stmt).scalar_one_or_none()


def add_movement(db: Session, movement: InventoryMovement) -> None:
    db.add(movement)
    db.flush()


def movements_of(db: Session, variant_id: uuid.UUID, limit: int = 100) -> list[InventoryMovement]:
    return list(
        db.scalars(
            select(InventoryMovement)
            .where(InventoryMovement.variant_id == variant_id)
            .order_by(InventoryMovement.created_at.desc(), InventoryMovement.movement_id.desc())
            .limit(limit)
        )
    )
