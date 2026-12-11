"""Cancel card orders that were not paid in time (the app also does this by itself every few minutes).

Run from the backend folder:
    python -m scripts.expire_unpaid_orders
"""
from app.db.base import Base  # noqa: F401  (loads every model)
from app.db.session import SessionLocal
from app.services import payment_service


def main() -> None:
    with SessionLocal() as db:
        count = payment_service.expire_unpaid_orders(db)
    print(f"Cancelled {count} unpaid card order(s)")


if __name__ == "__main__":
    main()