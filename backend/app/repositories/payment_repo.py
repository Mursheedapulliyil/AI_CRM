import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.order import Order
from app.models.payment import Payment
from app.models.payment_webhook_event import PaymentWebhookEvent


def get_stripe_payment(db: Session, order_id: uuid.UUID) -> Optional[Payment]:
    return db.scalar(
        select(Payment).where(Payment.order_id == order_id, Payment.provider == "STRIPE")
        .order_by(Payment.created_at.desc(), Payment.payment_id).limit(1)
    )


def get_by_provider_id(db: Session, provider_payment_id: str) -> Optional[Payment]:
    return db.scalar(select(Payment).where(Payment.provider_payment_id == provider_payment_id))


def record_event(db: Session, provider_event_id: str, event_type: str, payload: dict) -> PaymentWebhookEvent:
    """Stores the event once. Stripe sends the same event again if we answer slowly: the unique id makes that harmless."""
    db.execute(
        insert(PaymentWebhookEvent).values(
            event_id=uuid.uuid4(), provider="STRIPE", provider_event_id=provider_event_id,
            event_type=event_type, payload=payload,
        ).on_conflict_do_nothing(index_elements=["provider_event_id"])
    )
    db.commit()
    return db.scalar(select(PaymentWebhookEvent).where(PaymentWebhookEvent.provider_event_id == provider_event_id))


def lock_event(db: Session, event_id: uuid.UUID) -> PaymentWebhookEvent:
    return db.scalar(select(PaymentWebhookEvent).where(PaymentWebhookEvent.event_id == event_id).with_for_update())


def stale_card_orders(db: Session, cutoff: datetime) -> list[tuple[uuid.UUID, Optional[str]]]:
    """Card orders still waiting for payment whose payment page is older than the cutoff: (order_id, stripe session id)."""
    rows = db.execute(
        select(Order.order_id, Payment.provider_payment_id)
        .join(Payment, Payment.order_id == Order.order_id)
        .where(
            Order.order_status == "PAYMENT_PENDING", Payment.provider == "STRIPE",
            Payment.payment_status == "CREATED", Payment.updated_at < cutoff,
        )
        .order_by(Payment.updated_at)
    ).all()
    return [(r[0], r[1]) for r in rows]