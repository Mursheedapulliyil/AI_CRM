"""Card payments with Stripe: start a payment, handle Stripe's webhook, cancel orders nobody paid for."""
import json
import logging
import threading
from datetime import datetime, timedelta, timezone

import stripe
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.exceptions import AppError, ConflictError, NotFoundError
from app.core.money import to_minor_units
from app.db.session import SessionLocal
from app.models.customer import Customer
from app.repositories import order_repo, payment_repo
from app.schemas.order import PaymentLinkOut
from app.services import fulfilment_service, order_service, stripe_client

log = logging.getLogger(__name__)

PAID_EVENTS = {"checkout.session.completed", "checkout.session.async_payment_succeeded"}
FAILED_EVENTS = {"checkout.session.expired", "checkout.session.async_payment_failed"}


class BadWebhookError(AppError):
    status_code = 400


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------ start paying
def start_payment(db: Session, customer: Customer, order_number: str) -> PaymentLinkOut:
    owned = order_repo.get_owned_by_number(db, customer.customer_id, order_number)
    if owned is None:
        raise NotFoundError("Order not found")
    order = order_repo.get(db, owned.order_id, for_update=True)  # lock: a double click cannot open two payment pages
    payment = payment_repo.get_stripe_payment(db, order.order_id)
    if order.order_status != "PAYMENT_PENDING" or payment is None or payment.payment_status != "CREATED":
        db.rollback()
        raise ConflictError("This order does not need an online payment")

    window = timedelta(minutes=settings.payment_timeout_minutes)
    if payment.payment_link:  # already opened: give back the same page while it is still valid
        valid_until = payment.updated_at + window
        if valid_until <= _now():
            db.rollback()
            raise ConflictError("The payment time is over. Please place the order again.")
        db.rollback()
        return PaymentLinkOut(order_number=order.order_number, payment_url=payment.payment_link, expires_at=valid_until)

    expires = _now() + window + timedelta(minutes=1)  # Stripe needs at least 30 minutes ahead
    customer_row = order_repo.customer_of(db, order.customer_id)
    try:
        session = stripe_client.create_checkout_session(
            order_number=order.order_number, order_id=str(order.order_id),
            amount_minor=to_minor_units(payment.amount), currency=payment.currency_code,
            email=customer_row.email, expires_at=int(expires.timestamp()),
            idempotency_key=f"order-{order.order_id}",
        )
    except AppError:
        db.rollback()
        raise
    payment.provider_payment_id = session["id"]
    payment.payment_link = session["url"]
    db.commit()
    db.refresh(payment)
    return PaymentLinkOut(order_number=order.order_number, payment_url=session["url"], expires_at=expires)


# ---------------------------------------------------------------- webhook
def handle_webhook(db: Session, payload: bytes, signature: str | None) -> None:
    if not signature:
        raise BadWebhookError("Missing Stripe-Signature header")
    try:
        stripe_client.construct_event(payload, signature)  # proves the message really came from Stripe
        event = json.loads(payload)
    except (ValueError, stripe.SignatureVerificationError):
        raise BadWebhookError("Invalid webhook signature")

    row = payment_repo.record_event(db, event["id"], event["type"], event)
    if row.processed:
        return  # Stripe sent it twice: nothing more to do
    row = payment_repo.lock_event(db, row.event_id)
    if row.processed:
        db.rollback()
        return
    try:
        problem = _process(db, event["type"], event["data"]["object"])
        row.processed = True
        row.processed_at = _now()
        row.error_message = problem
        db.commit()
    except Exception as exc:
        db.rollback()
        row = payment_repo.lock_event(db, row.event_id)
        row.error_message = f"{type(exc).__name__}: {exc}"[:1000]
        db.commit()
        raise  # answer 500 so Stripe tries again later


def _process(db: Session, event_type: str, obj: dict) -> str | None:
    """Returns a short problem text for the event log, or None when everything was fine."""
    if event_type in PAID_EVENTS:
        if obj.get("payment_status") != "paid":
            return None  # e.g. a bank payment that is still on its way
        return _mark_paid(db, obj)
    if event_type in FAILED_EVENTS:
        return _mark_failed(db, obj)
    return None  # an event type we do not use


def _locked_order_for_session(db: Session, session_id: str):
    payment = payment_repo.get_by_provider_id(db, session_id)
    if payment is None:
        return None, None
    order = order_repo.get(db, payment.order_id, for_update=True)
    db.refresh(payment)
    return order, payment


def _mark_paid(db: Session, obj: dict) -> str | None:
    order, payment = _locked_order_for_session(db, obj["id"])
    if order is None:
        return "Unknown payment session"
    if payment.payment_status == "SUCCEEDED":
        return None
    if obj.get("amount_total") != to_minor_units(payment.amount) or str(obj.get("currency", "")).upper() != payment.currency_code.upper():
        return "Amount or currency does not match the order - check in Stripe"
    payment.payment_status = "SUCCEEDED"
    payment.verified_at = _now()
    payment.provider_response_reference = {"checkout_session": obj["id"], "payment_intent": obj.get("payment_intent")}
    if order.order_status == "PAYMENT_PENDING":
        order_service.record_history(db, order, "PAID", None, "Card payment received")
        order.order_status = "PAID"
        order.payment_status = "PAID"
    elif order.order_status == "CANCELLED":  # paid after the order was cancelled: the money must go back
        order_service.record_history(db, order, "CANCELLED", None, "Card payment arrived after cancellation - refund needed")
        order.payment_status = "REFUND_PENDING"
    else:
        order.payment_status = "PAID"
    if order.payment_status == "PAID":  # not for the cancelled-then-paid case, which needs a refund instead
        fulfilment_service.on_order_paid(db, order)  # invoice + purchased units + warranties, saved with the payment
    return None


def _mark_failed(db: Session, obj: dict) -> str | None:
    order, payment = _locked_order_for_session(db, obj["id"])
    if order is None:
        return "Unknown payment session"
    if order.order_status == "PAYMENT_PENDING" and payment.payment_status == "CREATED":
        order_service.cancel_locked(db, order, None, "Card payment was not completed")
    return None


# ------------------------------------------------- orders nobody paid for
def expire_unpaid_orders(db: Session) -> int:
    """Cancels card orders that were not paid in time and puts the stock back. Returns how many."""
    cutoff = _now() - timedelta(minutes=settings.payment_timeout_minutes + 5)
    candidates = payment_repo.stale_card_orders(db, cutoff)
    db.rollback()
    done = 0
    for order_id, session_id in candidates:
        if session_id and stripe_client.expire_session(session_id) != "expired":
            continue  # already paid (the webhook will handle it) or Stripe unreachable: try next round
        order = order_repo.get(db, order_id, for_update=True)
        if order is not None and order.order_status == "PAYMENT_PENDING":
            order_service.cancel_locked(db, order, None, "Payment not received in time")
            db.commit()
            done += 1
        else:
            db.rollback()
    return done


def run_expire_loop(stop: threading.Event) -> None:
    while not stop.wait(settings.expire_job_interval_seconds):
        try:
            with SessionLocal() as db:
                count = expire_unpaid_orders(db)
            if count:
                log.info("Cancelled %s unpaid card orders", count)
        except Exception:
            log.exception("Unpaid-order cleanup failed")