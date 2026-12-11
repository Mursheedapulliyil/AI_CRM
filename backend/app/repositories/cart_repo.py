import uuid
from typing import Optional

from sqlalchemy import Row, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.cart import Cart, CartItem
from app.models.product import Product, ProductImage, ProductVariant


def get_or_create_locked(db: Session, customer_id: uuid.UUID) -> Cart:
    """Returns the customer's cart (creating it if needed) and locks the row until commit,
    so two requests from the same customer cannot change the cart at the same moment."""
    db.execute(pg_insert(Cart).values(customer_id=customer_id).on_conflict_do_nothing(index_elements=["customer_id"]))
    return db.execute(select(Cart).where(Cart.customer_id == customer_id).with_for_update()).scalar_one()


def get_item(db: Session, cart_id: uuid.UUID, cart_item_id: uuid.UUID) -> Optional[CartItem]:
    return db.scalar(select(CartItem).where(CartItem.cart_id == cart_id, CartItem.cart_item_id == cart_item_id))


def get_item_by_variant(db: Session, cart_id: uuid.UUID, variant_id: uuid.UUID) -> Optional[CartItem]:
    return db.scalar(select(CartItem).where(CartItem.cart_id == cart_id, CartItem.variant_id == variant_id))


def add_item(db: Session, item: CartItem) -> CartItem:
    db.add(item)
    db.flush()
    return item


def delete_item(db: Session, item: CartItem) -> None:
    db.delete(item)
    db.flush()


def clear(db: Session, cart_id: uuid.UUID) -> None:
    db.execute(delete(CartItem).where(CartItem.cart_id == cart_id))


def lines(db: Session, cart_id: uuid.UUID) -> list[Row]:
    """Every cart line with its current variant, product and main image."""
    image = (
        select(ProductImage.image_url)
        .where(ProductImage.product_id == Product.product_id)
        .order_by(ProductImage.is_primary.desc(), ProductImage.sort_order, ProductImage.image_id)
        .limit(1)
        .scalar_subquery()
    )
    return list(
        db.execute(
            select(CartItem, ProductVariant, Product, image.label("image_url"))
            .join(ProductVariant, ProductVariant.variant_id == CartItem.variant_id)
            .join(Product, Product.product_id == ProductVariant.product_id)
            .where(CartItem.cart_id == cart_id)
            .order_by(CartItem.added_at, ProductVariant.sku)
        ).all()
    )
