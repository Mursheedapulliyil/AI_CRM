"""Issue invoices and warranties for orders that were paid BEFORE this feature existed.

Safe to run many times: orders that already have an invoice are skipped.
Run from the backend folder:
    python -m scripts.backfill_paid_orders
"""
from sqlalchemy import select

from app.db.base import Base  # noqa: F401  (loads every model)
from app.db.session import SessionLocal
from app.models.order import Order
from app.repositories import order_repo
from app.services import fulfilment_service


def main() -> None:
    done = 0
    with SessionLocal() as db:
        paid_ids = list(db.scalars(select(Order.order_id).where(Order.payment_status == "PAID")))
        for order_id in paid_ids:
            order = order_repo.get(db, order_id, for_update=True)
            fulfilment_service.on_order_paid(db, order)
            db.commit()
            done += 1
    print(f"Checked {done} paid order(s)")


if __name__ == "__main__":
    main()
