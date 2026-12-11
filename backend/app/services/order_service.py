import secrets
import uuid
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, InvalidRequestError, NotFoundError
from app.core.money import price_order, vat_included
from app.models.customer import Customer
from app.models.inventory_movement import InventoryMovement
from app.models.order import Order, OrderItem, OrderStatusHistory
from app.models.payment import Payment
from app.repositories import address_repo, cart_repo, order_repo, product_repo
from app.services import fulfilment_service, lead_service, stripe_client
from app.schemas.address import AddressOut
from app.schemas.common import Page
from app.schemas.order import (
    AdminOrderDetail, AdminOrderSummary, CheckoutIn, CustomerBrief, OrderDetail, OrderItemOut, OrderSummary,
    PaymentBrief, StaffStatusEvent, StatusEvent,
)

# What staff may do next. PAID is set by the payment system (Step 6), never by hand.
NEXT_STATUSES = {
    "PENDING_CONFIRMATION": {"CONFIRMED", "CANCELLED"},
    "CONFIRMED": {"PROCESSING", "CANCELLED"},
    "PAYMENT_PENDING": {"CANCELLED"},
    "PAID": {"PROCESSING", "CANCELLED"},
    "PROCESSING": {"SHIPPED", "CANCELLED"},
    "SHIPPED": {"COMPLETED"},
    "COMPLETED": set(),
    "CANCELLED": set(),
}
CUSTOMER_CAN_CANCEL = {"PENDING_CONFIRMATION", "PAYMENT_PENDING"}



def _open_stripe_sessions(db: Session, order_id: uuid.UUID) -> list[str]:
    return [
        p.provider_payment_id for p in order_repo.payments_of(db, order_id)
        if p.provider == "STRIPE" and p.payment_status == "CREATED" and p.provider_payment_id
    ]


def _close_stripe_pages(session_ids: list[str]) -> None:
    """After a cancel, close the card page so nobody can pay for a cancelled order. Best effort."""
    for session_id in session_ids:
        stripe_client.expire_session(session_id)

def record_history(db: Session, order: Order, new_status: str, staff_id: uuid.UUID | None, note: str | None) -> None:
    order_repo.add(db, OrderStatusHistory(
        order_id=order.order_id, previous_status=order.order_status if order.order_status != new_status else None,
        new_status=new_status, changed_by_staff_id=staff_id, note=note,
    ))


# ---------------------------------------------------------------- checkout
def checkout(db: Session, customer: Customer, body: CheckoutIn) -> OrderDetail:
    cart = cart_repo.get_or_create_locked(db, customer.customer_id)  # locks the cart: a double click cannot make two orders
    rows = cart_repo.lines(db, cart.cart_id)
    if not rows:
        db.rollback()
        raise ConflictError("Your cart is empty")

    shipping = address_repo.get_owned(db, customer.customer_id, body.shipping_address_id)
    if shipping is None or shipping.address_type != "SHIPPING":
        db.rollback()
        raise InvalidRequestError("Choose one of your shipping addresses")
    billing = shipping
    if body.billing_address_id is not None:
        billing = address_repo.get_owned(db, customer.customer_id, body.billing_address_id)
        if billing is None:
            db.rollback()
            raise InvalidRequestError("Billing address not found")

    currencies = {variant.currency_code for _, variant, _, _ in rows}
    if len(currencies) > 1:
        db.rollback()
        raise ConflictError("Items with different currencies cannot be ordered together")
    for item, variant, product, _ in rows:
        if not (product.is_active and variant.is_active):
            db.rollback()
            raise ConflictError(f"'{product.product_name}' is no longer available. Remove it from your cart.")

    subtotal, shipping_total, tax_total, grand_total = price_order(
        [variant.unit_price * item.quantity for item, variant, _, _ in rows]
    )
    line_vat = {item.cart_item_id: vat_included(variant.unit_price * item.quantity) for item, variant, _, _ in rows}

    order_id = uuid.uuid4()
    order = Order(
        order_id=order_id, order_number=f"TMP-{secrets.token_hex(8)}", customer_id=customer.customer_id,
        billing_address_id=billing.address_id, shipping_address_id=shipping.address_id,
        order_status="PENDING_CONFIRMATION" if body.payment_method == "COD" else "PAYMENT_PENDING",
        payment_status="UNPAID", subtotal=subtotal, discount_total=Decimal("0"), shipping_total=shipping_total,
        tax_total=tax_total, grand_total=grand_total, currency_code=currencies.pop(),
        customer_confirmed_at=None,
    )
    order_repo.add(db, order)
    db.refresh(order)
    order.order_number = f"ORD-{order.order_seq:06d}"  # the counter is known once the row exists
    order.customer_confirmed_at = order.created_at  # placing the order is the customer's confirmation

    # Take stock. Sorted by variant so two checkouts can never wait on each other in a circle.
    for item, variant, product, _ in sorted(rows, key=lambda r: r[1].variant_id):
        left = product_repo.apply_stock_change(db, variant.variant_id, -item.quantity)
        if left is None:
            db.rollback()
            raise ConflictError(f"Not enough stock for '{product.product_name}'. Please lower the quantity.")
        product_repo.add_movement(db, InventoryMovement(
            variant_id=variant.variant_id, quantity_change=-item.quantity, reason="SALE", order_id=order_id,
            note=f"Order {order.order_number}",
        ))
    for item, variant, product, _ in rows:
        order_repo.add(db, OrderItem(
            order_id=order_id, variant_id=variant.variant_id, product_id=product.product_id, product_name_snapshot=product.product_name,
            sku_snapshot=variant.sku, unit_price=variant.unit_price, quantity=item.quantity,
            discount_amount=Decimal("0"), tax_amount=line_vat[item.cart_item_id],
            line_total=variant.unit_price * item.quantity,
        ))

    if grand_total > 0:
        order_repo.add(db, Payment(
            order_id=order_id, provider="COD" if body.payment_method == "COD" else "STRIPE",
            payment_method="CASH_ON_DELIVERY" if body.payment_method == "COD" else "CARD",
            amount=grand_total, currency_code=order.currency_code,
            payment_status="PENDING" if body.payment_method == "COD" else "CREATED",
        ))
    order_repo.add(db, OrderStatusHistory(order_id=order_id, previous_status=None, new_status=order.order_status, note="Order placed"))
    lead_service.on_order_placed(db, order, [product.product_id for _, _, product, _ in rows])  # open leads for these products -> CONVERTED
    cart_repo.clear(db, cart.cart_id)
    db.commit()
    return _detail(db, order)


# ----------------------------------------------------------------- reading
def _item_out(i: OrderItem) -> OrderItemOut:
    return OrderItemOut(
        order_item_id=i.order_item_id, product_name=i.product_name_snapshot, sku=i.sku_snapshot,
        unit_price=i.unit_price, quantity=i.quantity, line_total=i.line_total,
    )


def _addresses(db: Session, order: Order):
    def one(address_id):
        a = address_repo.get_any(db, address_id) if address_id else None
        return AddressOut.model_validate(a) if a else None
    return one(order.shipping_address_id), one(order.billing_address_id)


def _detail(db: Session, order: Order, admin: bool = False):
    count, method = order_repo.item_count_and_method(db, order.order_id)
    shipping, billing = _addresses(db, order)
    common = dict(
        order_number=order.order_number, order_date=order.order_date, order_status=order.order_status,
        payment_status=order.payment_status, payment_method=method, item_count=count, grand_total=order.grand_total,
        currency_code=order.currency_code, items=[_item_out(i) for i in order_repo.items_of(db, order.order_id)],
        subtotal=order.subtotal, shipping_total=order.shipping_total, discount_total=order.discount_total,
        vat_included=order.tax_total, shipping_address=shipping, billing_address=billing,
    )
    history = order_repo.history_of(db, order.order_id)
    if not admin:
        return OrderDetail(**common, history=[StatusEvent(status=h.new_status, created_at=h.created_at) for h in history])
    customer = order_repo.customer_of(db, order.customer_id)
    return AdminOrderDetail(
        **common, order_id=order.order_id,
        customer=CustomerBrief(
            customer_id=customer.customer_id, customer_number=customer.customer_number,
            name=f"{customer.first_name} {customer.last_name or ''}".strip(), email=customer.email, phone=customer.phone,
        ),
        payments=[
            PaymentBrief(payment_id=p.payment_id, provider=p.provider, payment_method=p.payment_method,
                         payment_status=p.payment_status, amount=p.amount, created_at=p.created_at)
            for p in order_repo.payments_of(db, order.order_id)
        ],
        history=[
            StaffStatusEvent(status=h.new_status, created_at=h.created_at, changed_by_staff_id=h.changed_by_staff_id, note=h.note)
            for h in history
        ],
    )


def my_orders(db: Session, customer_id: uuid.UUID, page: int, page_size: int) -> Page[OrderSummary]:
    rows, total = order_repo.list_orders(db, customer_id=customer_id, page=page, page_size=page_size)
    items = [
        OrderSummary(
            order_number=o.order_number, order_date=o.order_date, order_status=o.order_status,
            payment_status=o.payment_status, payment_method=method, item_count=int(count), grand_total=o.grand_total,
            currency_code=o.currency_code,
        )
        for o, _, count, method in rows
    ]
    return Page[OrderSummary](items=items, total=total, page=page, page_size=page_size)


def my_order(db: Session, customer_id: uuid.UUID, order_number: str) -> OrderDetail:
    order = order_repo.get_owned_by_number(db, customer_id, order_number)
    if order is None:
        raise NotFoundError("Order not found")
    return _detail(db, order)


def admin_orders(db: Session, *, status, payment_status, q, page: int, page_size: int) -> Page[AdminOrderSummary]:
    rows, total = order_repo.list_orders(db, status=status, payment_status=payment_status, q=q, page=page, page_size=page_size)
    items = [
        AdminOrderSummary(
            order_id=o.order_id, order_number=o.order_number, order_date=o.order_date, order_status=o.order_status,
            payment_status=o.payment_status, payment_method=method, item_count=int(count), grand_total=o.grand_total,
            currency_code=o.currency_code, customer_number=c.customer_number,
            customer_name=f"{c.first_name} {c.last_name or ''}".strip(),
        )
        for o, c, count, method in rows
    ]
    return Page[AdminOrderSummary](items=items, total=total, page=page, page_size=page_size)


def admin_order(db: Session, order_id: uuid.UUID) -> AdminOrderDetail:
    order = order_repo.get(db, order_id)
    if order is None:
        raise NotFoundError("Order not found")
    return _detail(db, order, admin=True)


# ------------------------------------------------------------ changing status
def cancel_locked(db: Session, order: Order, staff_id: uuid.UUID | None, note: str | None) -> None:
    """Puts the stock back and closes open payments. The order row must already be locked."""
    for item in sorted(order_repo.items_of(db, order.order_id), key=lambda i: i.variant_id):
        product_repo.apply_stock_change(db, item.variant_id, item.quantity)
        product_repo.add_movement(db, InventoryMovement(
            variant_id=item.variant_id, quantity_change=item.quantity, reason="CANCELLATION", order_id=order.order_id,
            staff_id=staff_id, note=f"Order {order.order_number} cancelled",
        ))
    for payment in order_repo.payments_of(db, order.order_id):
        if payment.payment_status in ("CREATED", "PENDING"):
            payment.payment_status = "CANCELLED"
    if order.payment_status == "PAID":
        order.payment_status = "REFUND_PENDING"  # money was taken: a refund is needed
    record_history(db, order, "CANCELLED", staff_id, note)
    order.order_status = "CANCELLED"


def cancel_my_order(db: Session, customer_id: uuid.UUID, order_number: str) -> OrderDetail:
    owned = order_repo.get_owned_by_number(db, customer_id, order_number)
    if owned is None:
        raise NotFoundError("Order not found")
    order = order_repo.get(db, owned.order_id, for_update=True)
    if order.order_status not in CUSTOMER_CAN_CANCEL:
        db.rollback()
        raise ConflictError("This order can no longer be cancelled online. Please contact support.")
    sessions = _open_stripe_sessions(db, order.order_id)
    cancel_locked(db, order, None, "Cancelled by customer")
    db.commit()
    _close_stripe_pages(sessions)
    return _detail(db, order)


def change_status(db: Session, order_id: uuid.UUID, new_status: str, note: str | None, staff_id: uuid.UUID) -> AdminOrderDetail:
    order = order_repo.get(db, order_id, for_update=True)
    if order is None:
        db.rollback()
        raise NotFoundError("Order not found")
    allowed = NEXT_STATUSES.get(order.order_status, set())
    if new_status not in allowed:
        db.rollback()
        options = ", ".join(sorted(allowed)) or "none (this order is finished)"
        raise ConflictError(f"Cannot change from {order.order_status} to {new_status}. Allowed: {options}")

    sessions: list[str] = []
    if new_status == "CANCELLED":
        sessions = _open_stripe_sessions(db, order.order_id)
        cancel_locked(db, order, staff_id, note)
    else:
        record_history(db, order, new_status, staff_id, note)
        order.order_status = new_status
        if new_status == "COMPLETED":  # cash is collected at delivery
            for payment in order_repo.payments_of(db, order_id):
                if payment.provider == "COD" and payment.payment_status == "PENDING":
                    payment.payment_status = "SUCCEEDED"
                    order.payment_status = "PAID"
            if order.payment_status == "PAID":
                fulfilment_service.on_order_paid(db, order)  # cash collected: issue invoice + warranties now
    db.commit()
    _close_stripe_pages(sessions)
    return _detail(db, order, admin=True)