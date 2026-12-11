"""The only file that talks to Stripe. Tests replace these functions with fakes."""
import logging
from typing import Optional

import stripe

from app.core.config import settings
from app.core.exceptions import AppError

log = logging.getLogger(__name__)


class PaymentUnavailableError(AppError):
    status_code = 503


def _ready() -> None:
    if not settings.stripe_secret_key:
        raise PaymentUnavailableError("Card payments are not available right now")
    stripe.api_key = settings.stripe_secret_key
    stripe.max_network_retries = 1


def create_checkout_session(*, order_number: str, order_id: str, amount_minor: int, currency: str,
                            email: Optional[str], expires_at: int, idempotency_key: str) -> dict:
    _ready()
    base = settings.frontend_url.rstrip("/")
    try:
        session = stripe.checkout.Session.create(
            mode="payment",
            line_items=[{
                "quantity": 1,
                "price_data": {"currency": currency.lower(), "unit_amount": amount_minor,
                               "product_data": {"name": f"Order {order_number}"}},
            }],
            customer_email=email or None,
            client_reference_id=order_number,
            metadata={"order_id": order_id, "order_number": order_number},
            payment_intent_data={"metadata": {"order_id": order_id, "order_number": order_number}},
            success_url=f"{base}/orders/{order_number}?payment=success",
            cancel_url=f"{base}/orders/{order_number}?payment=cancelled",
            expires_at=expires_at,
            idempotency_key=idempotency_key,
        )
    except stripe.StripeError as exc:
        log.error("Stripe could not create a checkout session: %s", exc)
        raise PaymentUnavailableError("Could not start the card payment. Please try again.")
    return {"id": session.id, "url": session.url}


def construct_event(payload: bytes, signature: str):
    """Checks the Stripe signature. Raises stripe.SignatureVerificationError / ValueError if it is not genuine."""
    return stripe.Webhook.construct_event(payload, signature, settings.stripe_webhook_secret)


def expire_session(session_id: str) -> str:
    """Closes an unpaid checkout page. Returns 'expired', 'paid' (already paid, do not cancel) or 'error'."""
    try:
        _ready()
        stripe.checkout.Session.expire(session_id)
        return "expired"
    except PaymentUnavailableError:
        return "error"
    except stripe.StripeError as exc:
        try:
            session = stripe.checkout.Session.retrieve(session_id)
            if session.payment_status == "paid":
                return "paid"
            if session.status == "expired":
                return "expired"
        except stripe.StripeError:
            pass
        log.warning("Could not expire Stripe session %s: %s", session_id, exc)
        return "error"