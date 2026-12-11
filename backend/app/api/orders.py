"""Customer orders. Customer login required; a customer only ever sees their own orders."""
from fastapi import APIRouter, Query, status

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.common import Page
from app.schemas.order import CheckoutIn, OrderDetail, OrderSummary, PaymentLinkOut
from app.services import order_service,payment_service

router = APIRouter(prefix="/orders", tags=["Customer Orders"])


@router.post("", response_model=OrderDetail, status_code=status.HTTP_201_CREATED)
def checkout(body: CheckoutIn, customer: CurrentCustomer, db: DbSession):
    """Turns your cart into an order: locks the prices, takes the stock and empties the cart."""
    return order_service.checkout(db, customer, body)


@router.get("", response_model=Page[OrderSummary])
def my_orders(
    customer: CurrentCustomer,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return order_service.my_orders(db, customer.customer_id, page, page_size)


@router.get("/{order_number}", response_model=OrderDetail)
def my_order(order_number: str, customer: CurrentCustomer, db: DbSession):
    return order_service.my_order(db, customer.customer_id, order_number)


@router.post("/{order_number}/cancel", response_model=OrderDetail)
def cancel_order(order_number: str, customer: CurrentCustomer, db: DbSession):
    """Only while the order is not confirmed or paid yet. The stock goes back on sale."""
    return order_service.cancel_my_order(db, customer.customer_id, order_number)


@router.post("/{order_number}/pay", response_model=PaymentLinkOut)
def pay_order(order_number: str, customer: CurrentCustomer, db: DbSession):
    """Card orders only: returns the Stripe page where the customer pays. Calling it again gives the same page."""
    return payment_service.start_payment(db, customer, order_number)
