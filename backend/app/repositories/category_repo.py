import uuid
from typing import Optional

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.product import Product


def get(db: Session, category_id: uuid.UUID) -> Optional[Category]:
    return db.get(Category, category_id)


def get_by_slug(db: Session, slug: str) -> Optional[Category]:
    return db.scalar(select(Category).where(Category.slug == slug))


def slug_exists(db: Session, slug: str, exclude_id: Optional[uuid.UUID] = None) -> bool:
    stmt = select(exists().where(Category.slug == slug, Category.category_id != exclude_id))
    return bool(db.scalar(stmt))


def list_all(db: Session, active_only: bool = False) -> list[Category]:
    stmt = select(Category).order_by(Category.sort_order, Category.name, Category.category_id)
    if active_only:
        stmt = stmt.where(Category.is_active.is_(True))
    return list(db.scalars(stmt))


def has_children(db: Session, category_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(exists().where(Category.parent_id == category_id))))


def has_products(db: Session, category_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(exists().where(Product.category_id == category_id))))


def add(db: Session, category: Category) -> Category:
    db.add(category)
    db.flush()
    return category


def delete(db: Session, category: Category) -> None:
    db.delete(category)
    db.flush()
