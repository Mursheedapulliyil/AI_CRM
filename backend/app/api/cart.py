import uuid
"""Shopping cart. Customer login required; every customer has exactly one cart."""
from fastapi import APIRouter

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.cart import CartItemAdd, CartItemUpdate, CartOut
from app.services import cart_service

router = APIRouter(prefix="/cart", tags=["Cart"])


@router.get("", response_model=CartOut)
def view_cart(customer: CurrentCustomer, db: DbSession):
    return cart_service.view_cart(db, customer.customer_id)


@router.post("/items", response_model=CartOut)
def add_item(body: CartItemAdd, customer: CurrentCustomer, db: DbSession):
    """Adds the item, or increases the quantity if it is already in the cart."""
    return cart_service.add_item(db, customer.customer_id, body.variant_id, body.quantity)


@router.patch("/items/{cart_item_id}", response_model=CartOut)
def set_quantity(cart_item_id: uuid.UUID, body: CartItemUpdate, customer: CurrentCustomer, db: DbSession):
    """Sets the quantity to this exact number."""
    return cart_service.set_quantity(db, customer.customer_id, cart_item_id, body.quantity)


@router.delete("/items/{cart_item_id}", response_model=CartOut)
def remove_item(cart_item_id: uuid.UUID, customer: CurrentCustomer, db: DbSession):
    return cart_service.remove_item(db, customer.customer_id, cart_item_id)


@router.delete("", response_model=CartOut)
def clear_cart(customer: CurrentCustomer, db: DbSession):
    return cart_service.clear_cart(db, customer.customer_id)
