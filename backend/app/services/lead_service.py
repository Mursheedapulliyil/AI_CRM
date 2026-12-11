"""Leads: a customer showed interest in something but has not bought it (yet).

A lead is created by the customer (website) or by the AI assistant on the customer's behalf. Staff follow it up and mark it
QUALIFIED or LOST. When the customer later orders the product, the lead becomes CONVERTED automatically.
"""
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.customer import Customer
from app.models.lead import Lead, LeadInteraction
from app.models.order import Order
from app.models.staff_user import StaffUser
from app.repositories import lead_repo, product_repo
from app.schemas.common import Page
from app.schemas.lead import (
    AdminLeadOut, AdminLeadSummary, InteractionIn, InteractionOut, LeadCreate, LeadOut, LeadStatusChangeIn, LeadSummary,
    StaffInteractionIn,
)
from app.schemas.order import CustomerBrief

# What staff may do next. CONVERTED is never set by hand: it happens when the customer places an order for the product.
NEXT_STATUSES = {
    "NEW": {"QUALIFIED", "LOST"},
    "QUALIFIED": {"LOST"},
    "LOST": {"NEW"},  # reopened
    "CONVERTED": set(),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _full_name(c: Customer) -> str:
    return f"{c.first_name} {c.last_name or ''}".strip()


def _interaction(db: Session, lead_id: uuid.UUID, kind: str, channel: str, summary: str, by: str) -> None:
    lead_repo.add(db, LeadInteraction(
        lead_id=lead_id, interaction_type=kind, interaction_channel=channel, interaction_summary=summary, created_by=by[:100],
        created_at=_now(),  # explicit time: rows saved together would otherwise share one timestamp and lose their order
    ))


# ---------------------------------------------------------------- creating
def create_lead(
    db: Session, customer: Customer, body: LeadCreate, *, source: str = "WEBSITE", channel: str = "WEBSITE", actor: str = "CUSTOMER",
) -> tuple[LeadOut, bool]:
    """Returns (lead, created). created is False when the customer already has an open lead for the same thing:
    then the new wording is added to it as an interaction instead of making a second lead."""
    product = None
    if body.product_id is not None:
        product = product_repo.get(db, body.product_id)
        if product is None or not product.is_active:
            raise NotFoundError("Product not found")

    summary = body.notes or f"Interested in {product.product_name}"
    existing = lead_repo.find_open(db, customer.customer_id, body.product_id, summary)
    if existing is not None:
        last = lead_repo.interactions_of(db, existing.lead_id)
        if body.notes and (not last or last[-1].interaction_summary != body.notes):  # a double click adds nothing
            _interaction(db, existing.lead_id, "ENQUIRY", channel, body.notes, actor)
            existing.updated_at = _now()
        db.commit()
        return _customer_lead(db, existing.lead_number, customer.customer_id), False

    lead = lead_repo.add(db, Lead(
        lead_number=f"TMP-{secrets.token_hex(8)}", customer_id=customer.customer_id,
        contact_name=_full_name(customer), contact_email=customer.email, contact_phone=customer.phone,
        product_id=body.product_id, source=source, lead_status="NEW", interest_summary=summary,
    ))
    db.refresh(lead)
    lead.lead_number = f"LEAD-{lead.lead_seq:06d}"  # the counter is known once the row exists
    _interaction(db, lead.lead_id, "ENQUIRY", channel, summary, actor)
    db.commit()
    return _customer_lead(db, lead.lead_number, customer.customer_id), True


# ----------------------------------------------------------------- reading
def _interactions(db: Session, lead_id: uuid.UUID, staff_view: bool) -> list[InteractionOut]:
    out = []
    for i in lead_repo.interactions_of(db, lead_id, include_notes=staff_view):  # private notes are filtered in the query
        by = i.created_by
        if not staff_view and by and by.startswith("STAFF:"):
            by = "Sales team"  # customers never see staff names
        out.append(InteractionOut(
            interaction_type=i.interaction_type, interaction_channel=i.interaction_channel,
            interaction_summary=i.interaction_summary, created_by=by, created_at=i.created_at,
        ))
    return out


def _summary_fields(row) -> dict:
    lead, _, product_name, _ = row
    return dict(
        lead_number=lead.lead_number, lead_status=lead.lead_status, product_name=product_name, source=lead.source,
        interest_summary=lead.interest_summary, created_at=lead.created_at, updated_at=lead.updated_at,
    )


def _customer_lead(db: Session, lead_number: str, customer_id: uuid.UUID) -> LeadOut:
    row = lead_repo.get_row(db, lead_number, customer_id)
    if row is None:
        raise NotFoundError("Lead not found")
    return LeadOut(**_summary_fields(row), order_number=row[3], interactions=_interactions(db, row[0].lead_id, staff_view=False))


def my_leads(db: Session, customer_id: uuid.UUID, status: str | None, page: int, page_size: int) -> Page[LeadSummary]:
    rows, total = lead_repo.list_rows(db, customer_id=customer_id, status=status, page=page, page_size=page_size)
    return Page[LeadSummary](items=[LeadSummary(**_summary_fields(r)) for r in rows], total=total, page=page, page_size=page_size)


def my_lead(db: Session, customer_id: uuid.UUID, lead_number: str) -> LeadOut:
    return _customer_lead(db, lead_number, customer_id)


def my_lead_interactions(db: Session, customer_id: uuid.UUID, lead_number: str) -> list[InteractionOut]:
    return my_lead(db, customer_id, lead_number).interactions


# --------------------------------------------------------- customer follow-up
def add_customer_interaction(
    db: Session, customer: Customer, lead_number: str, body: InteractionIn, *, actor: str = "CUSTOMER",
) -> LeadOut:
    lead = lead_repo.lock_by_number(db, lead_number, customer.customer_id)
    if lead is None:
        db.rollback()
        raise NotFoundError("Lead not found")
    _interaction(db, lead.lead_id, body.interaction_type, body.interaction_channel, body.interaction_summary, actor)
    if lead.lead_status == "LOST":  # the customer is interested again
        _interaction(db, lead.lead_id, "STATUS_CHANGE", body.interaction_channel, "Reopened: the customer got in touch again", "SYSTEM")
        lead.lead_status = "NEW"
    lead.updated_at = _now()
    db.commit()
    return _customer_lead(db, lead_number, customer.customer_id)


# ------------------------------------------------------------------ staff
def admin_leads(db: Session, *, status, q, page: int, page_size: int) -> Page[AdminLeadSummary]:
    rows, total = lead_repo.list_rows(db, status=status, q=q, page=page, page_size=page_size)
    items = [
        AdminLeadSummary(
            **_summary_fields(r), customer_number=r[1].customer_number if r[1] else None,
            customer_name=_full_name(r[1]) if r[1] else r[0].contact_name, assigned_to=r[0].assigned_to,
        )
        for r in rows
    ]
    return Page[AdminLeadSummary](items=items, total=total, page=page, page_size=page_size)


def admin_lead(db: Session, lead_number: str) -> AdminLeadOut:
    row = lead_repo.get_row(db, lead_number)
    if row is None:
        raise NotFoundError("Lead not found")
    lead, customer = row[0], row[1]
    return AdminLeadOut(
        **_summary_fields(row), order_number=row[3], assigned_to=lead.assigned_to,
        customer=CustomerBrief(
            customer_id=customer.customer_id, customer_number=customer.customer_number, name=_full_name(customer),
            email=customer.email, phone=customer.phone,
        ) if customer else None,
        interactions=_interactions(db, lead.lead_id, staff_view=True),
    )


def change_status(db: Session, staff: StaffUser, lead_number: str, body: LeadStatusChangeIn) -> AdminLeadOut:
    lead = lead_repo.lock_by_number(db, lead_number)
    if lead is None:
        db.rollback()
        raise NotFoundError("Lead not found")
    allowed = NEXT_STATUSES.get(lead.lead_status, set())
    if body.new_status not in allowed:
        db.rollback()
        options = ", ".join(sorted(allowed)) or "none (this lead became an order)"
        raise ConflictError(f"Cannot change from {lead.lead_status} to {body.new_status}. Allowed: {options}")
    summary = f"Status changed from {lead.lead_status} to {body.new_status}" + (f": {body.note}" if body.note else "")
    _interaction(db, lead.lead_id, "STATUS_CHANGE", "WEBSITE", summary, f"STAFF:{staff.full_name}")
    lead.lead_status = body.new_status
    lead.assigned_to = body.assigned_to or lead.assigned_to or staff.full_name
    lead.updated_at = _now()
    db.commit()
    return admin_lead(db, lead_number)


def add_staff_interaction(db: Session, staff: StaffUser, lead_number: str, body: StaffInteractionIn) -> AdminLeadOut:
    lead = lead_repo.lock_by_number(db, lead_number)
    if lead is None:
        db.rollback()
        raise NotFoundError("Lead not found")
    _interaction(db, lead.lead_id, body.interaction_type, body.interaction_channel, body.interaction_summary, f"STAFF:{staff.full_name}")
    lead.updated_at = _now()
    db.commit()
    return admin_lead(db, lead_number)


# ------------------------------------------------------------ from checkout
def on_order_placed(db: Session, order: Order, product_ids: list[uuid.UUID]) -> None:
    """Called by checkout inside its transaction: the customer's open leads for products in this order become CONVERTED.

    An order has room for one lead link, so the oldest lead is linked to it; any others are closed with a note that names the order.
    """
    leads = lead_repo.open_leads_for_products(db, order.customer_id, product_ids)
    for n, lead in enumerate(leads):
        if n == 0:
            order.lead_id = lead.lead_id
        _interaction(db, lead.lead_id, "ORDER_PLACED", "WEBSITE", f"The customer placed order {order.order_number}", "SYSTEM")
        lead.lead_status = "CONVERTED"
        lead.updated_at = _now()
