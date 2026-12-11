import uuid
from typing import Optional, Sequence

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.brand import Brand
from app.models.product import Product


def get(db: Session, brand_id: uuid.UUID) -> Optional[Brand]:
    return db.get(Brand, brand_id)


def get_by_slug(db: Session, slug: str) -> Optional[Brand]:
    return db.scalar(select(Brand).where(Brand.slug == slug))


def get_many(db: Session, brand_ids: Sequence[uuid.UUID]) -> list[Brand]:
    if not brand_ids:
        return []
    return list(db.scalars(select(Brand).where(Brand.brand_id.in_(brand_ids))))


def name_exists(db: Session, name: str, exclude_id: Optional[uuid.UUID] = None) -> bool:
    stmt = select(exists().where(func.lower(Brand.name) == name.lower(), Brand.brand_id != exclude_id))
    return bool(db.scalar(stmt))


def slug_exists(db: Session, slug: str, exclude_id: Optional[uuid.UUID] = None) -> bool:
    stmt = select(exists().where(Brand.slug == slug, Brand.brand_id != exclude_id))
    return bool(db.scalar(stmt))


def list_all(db: Session, active_only: bool = False) -> list[Brand]:
    stmt = select(Brand).order_by(Brand.name)
    if active_only:
        stmt = stmt.where(Brand.is_active.is_(True))
    return list(db.scalars(stmt))


def has_products(db: Session, brand_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(exists().where(Product.brand_id == brand_id))))


def add(db: Session, brand: Brand) -> Brand:
    db.add(brand)
    db.flush()
    return brand


def delete(db: Session, brand: Brand) -> None:
    db.delete(brand)
    db.flush()
