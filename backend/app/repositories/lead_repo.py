import uuid
from typing import Optional

from sqlalchemy import Row, func, or_, select
from sqlalchemy.orm import Session

from app.models.customer import Customer
from app.models.lead import Lead, LeadInteraction
from app.models.order import Order
from app.models.product import Product

OPEN_STATUSES = ("NEW", "QUALIFIED")


def add(db: Session, obj):
    db.add(obj)
    db.flush()
    return obj


def lock_by_number(db: Session, lead_number: str, customer_id: Optional[uuid.UUID] = None) -> Optional[Lead]:
    """Finds the lead and locks its row. Pass customer_id for a customer: someone else's lead then looks like a missing one."""
    stmt = select(Lead).where(Lead.lead_number == lead_number)
    if customer_id is not None:
        stmt = stmt.where(Lead.customer_id == customer_id)
    return db.scalar(stmt.with_for_update())


def _rows():
    """Each row: (lead, customer, product name, order number). Customer, product and order can be empty."""
    return (
        select(Lead, Customer, Product.product_name, Order.order_number)
        .outerjoin(Customer, Customer.customer_id == Lead.customer_id)
        .outerjoin(Product, Product.product_id == Lead.product_id)
        .outerjoin(Order, Order.lead_id == Lead.lead_id)
    )


def get_row(db: Session, lead_number: str, customer_id: Optional[uuid.UUID] = None) -> Optional[Row]:
    stmt = _rows().where(Lead.lead_number == lead_number)
    if customer_id is not None:
        stmt = stmt.where(Lead.customer_id == customer_id)
    return db.execute(stmt).first()


def find_open(db: Session, customer_id: uuid.UUID, product_id: Optional[uuid.UUID], summary: Optional[str]) -> Optional[Lead]:
    """The customer's still-open lead for the same product (or, with no product, the very same wording). Locked."""
    if product_id is not None:
        same = Lead.product_id == product_id
    else:
        same = (Lead.product_id.is_(None)) & (Lead.interest_summary == summary)
    return db.scalar(
        select(Lead).where(Lead.customer_id == customer_id, Lead.lead_status.in_(OPEN_STATUSES), same)
        .order_by(Lead.created_at).limit(1).with_for_update()
    )


def open_leads_for_products(db: Session, customer_id: uuid.UUID, product_ids: list[uuid.UUID]) -> list[Lead]:
    return list(db.scalars(
        select(Lead).where(Lead.customer_id == customer_id, Lead.lead_status.in_(OPEN_STATUSES), Lead.product_id.in_(product_ids))
        .order_by(Lead.created_at).with_for_update()
    ))


def list_rows(
    db: Session, *, customer_id: Optional[uuid.UUID] = None, status: Optional[str] = None, q: Optional[str] = None,
    page: int = 1, page_size: int = 20,
) -> tuple[list[Row], int]:
    conditions = []
    if customer_id is not None:
        conditions.append(Lead.customer_id == customer_id)
    if status:
        conditions.append(Lead.lead_status == status)
    if q:
        escaped = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        conditions.append(or_(
            Lead.lead_number.ilike(pattern, escape="\\"),
            Lead.interest_summary.ilike(pattern, escape="\\"),
            Lead.contact_email.ilike(pattern, escape="\\"),
            Lead.contact_name.ilike(pattern, escape="\\"),
            Product.product_name.ilike(pattern, escape="\\"),
            Customer.customer_number.ilike(pattern, escape="\\"),
        ))
    base = _rows().where(*conditions)
    total = db.scalar(select(func.count()).select_from(base.with_only_columns(Lead.lead_id).subquery()))
    rows = db.execute(base.order_by(Lead.lead_seq.desc()).limit(page_size).offset((page - 1) * page_size)).all()
    return list(rows), int(total or 0)


def interactions_of(db: Session, lead_id: uuid.UUID, include_notes: bool = True) -> list[LeadInteraction]:
    """include_notes=False hides the staff's private NOTE entries (that is what a customer gets)."""
    stmt = select(LeadInteraction).where(LeadInteraction.lead_id == lead_id)
    if not include_notes:
        stmt = stmt.where(LeadInteraction.interaction_type != "NOTE")
    return list(db.scalars(stmt.order_by(LeadInteraction.created_at, LeadInteraction.interaction_id)))
