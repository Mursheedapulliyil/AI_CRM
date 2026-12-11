import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.cart import Cart, CartItem
from app.repositories import cart_repo, product_repo
from app.schemas.cart import MAX_PER_LINE, CartItemOut, CartOut


def _issue(item: CartItem, variant, product) -> str | None:
    if not (product.is_active and variant.is_active):
        return "This item is no longer available"
    if variant.stock_quantity <= 0:
        return "Out of stock"
    if item.quantity > variant.stock_quantity:
        return f"Only {variant.stock_quantity} left"
    return None


def _build(db: Session, cart: Cart) -> CartOut:
    items, subtotal, count, currency = [], Decimal("0"), 0, "AED"
    for item, variant, product, image_url in cart_repo.lines(db, cart.cart_id):
        line_total = variant.unit_price * item.quantity
        subtotal += line_total
        count += item.quantity
        currency = variant.currency_code
        items.append(
            CartItemOut(
                cart_item_id=item.cart_item_id, variant_id=variant.variant_id, product_name=product.product_name,
                product_slug=product.slug, sku=variant.sku, variant_name=variant.variant_name, image_url=image_url,
                unit_price=variant.unit_price, currency_code=variant.currency_code, quantity=item.quantity,
                line_total=line_total, issue=_issue(item, variant, product),
            )
        )
    return CartOut(
        items=items, item_count=count, subtotal=subtotal, currency_code=currency,
        has_issues=any(i.issue for i in items),
    )


def view_cart(db: Session, customer_id: uuid.UUID) -> CartOut:
    cart = cart_repo.get_or_create_locked(db, customer_id)
    out = _build(db, cart)
    db.commit()
    return out


def add_item(db: Session, customer_id: uuid.UUID, variant_id: uuid.UUID, quantity: int) -> CartOut:
    cart = cart_repo.get_or_create_locked(db, customer_id)
    variant = product_repo.get_variant(db, variant_id)
    product = product_repo.get(db, variant.product_id) if variant else None
    if variant is None or product is None or not variant.is_active or not product.is_active:
        db.rollback()
        raise NotFoundError("Product not found")

    existing = cart_repo.get_item_by_variant(db, cart.cart_id, variant_id)
    wanted = quantity + (existing.quantity if existing else 0)
    if wanted > MAX_PER_LINE:
        db.rollback()
        raise ConflictError(f"You can buy at most {MAX_PER_LINE} of the same item")
    if wanted > variant.stock_quantity:
        db.rollback()
        left = variant.stock_quantity
        raise ConflictError("Out of stock" if left <= 0 else f"Only {left} left in stock")

    # One currency per cart.
    for _, other_variant, _, _ in cart_repo.lines(db, cart.cart_id):
        if other_variant.currency_code != variant.currency_code:
            db.rollback()
            raise ConflictError("Items with different currencies cannot be in the same cart")
        break

    if existing:
        existing.quantity = wanted
    else:
        cart_repo.add_item(db, CartItem(cart_id=cart.cart_id, variant_id=variant_id, quantity=quantity))
    db.flush()
    out = _build(db, cart)
    db.commit()
    return out


def set_quantity(db: Session, customer_id: uuid.UUID, cart_item_id: uuid.UUID, quantity: int) -> CartOut:
    cart = cart_repo.get_or_create_locked(db, customer_id)
    item = cart_repo.get_item(db, cart.cart_id, cart_item_id)
    if item is None:
        db.rollback()
        raise NotFoundError("Cart item not found")
    variant = product_repo.get_variant(db, item.variant_id)
    if quantity > variant.stock_quantity:
        db.rollback()
        left = variant.stock_quantity
        raise ConflictError("Out of stock" if left <= 0 else f"Only {left} left in stock")
    item.quantity = quantity
    db.flush()
    out = _build(db, cart)
    db.commit()
    return out


def remove_item(db: Session, customer_id: uuid.UUID, cart_item_id: uuid.UUID) -> CartOut:
    cart = cart_repo.get_or_create_locked(db, customer_id)
    item = cart_repo.get_item(db, cart.cart_id, cart_item_id)
    if item is None:
        db.rollback()
        raise NotFoundError("Cart item not found")
    cart_repo.delete_item(db, item)
    out = _build(db, cart)
    db.commit()
    return out


def clear_cart(db: Session, customer_id: uuid.UUID) -> CartOut:
    cart = cart_repo.get_or_create_locked(db, customer_id)
    cart_repo.clear(db, cart.cart_id)
    out = _build(db, cart)
    db.commit()
    return out
