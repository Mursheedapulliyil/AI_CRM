"""Support tickets: a customer reports a problem, staff work on it, the customer follows the status."""
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, NotFoundError
from app.models.customer import Customer
from app.models.staff_user import StaffUser
from app.models.ticket import SupportTicket, TicketMessage, TicketUpdate
from app.repositories import order_repo, purchase_repo, ticket_repo
from app.schemas.common import Page
from app.schemas.order import CustomerBrief
from app.schemas.ticket import (
    AdminTicketDetail, AdminTicketSummary, StaffMessageOut, TicketCreate, TicketDetail, TicketMessageOut, TicketStatusChangeIn,
    TicketSummary, TicketUpdateOut,
)
from app.services import purchase_service

# What staff may do next. Customers never set the status directly; their replies move it only as shown in add_customer_message.
NEXT_STATUSES = {
    "OPEN": {"ASSIGNED", "IN_PROGRESS", "CLOSED"},
    "ASSIGNED": {"IN_PROGRESS", "WAITING_FOR_CUSTOMER", "RESOLVED", "CLOSED"},
    "IN_PROGRESS": {"WAITING_FOR_CUSTOMER", "RESOLVED", "CLOSED"},
    "WAITING_FOR_CUSTOMER": {"IN_PROGRESS", "RESOLVED", "CLOSED"},
    "RESOLVED": {"IN_PROGRESS", "CLOSED"},  # IN_PROGRESS = reopened by staff
    "CLOSED": set(),
}
DUPLICATE_WINDOW = timedelta(minutes=10)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _log_update(db: Session, ticket: SupportTicket, new_status: str, message: str | None, updated_by: str) -> None:
    ticket_repo.add(db, TicketUpdate(
        ticket_id=ticket.ticket_id, previous_status=ticket.ticket_status if ticket.ticket_status != new_status else None,
        new_status=new_status, update_message=message, updated_by=updated_by[:100], created_at=_now(),
    ))


def _add_message(db: Session, ticket_id: uuid.UUID, sender_type: str, sender_id: str | None, text: str, internal: bool = False) -> None:
    ticket_repo.add(db, TicketMessage(
        ticket_id=ticket_id, sender_type=sender_type, sender_id=sender_id, message_text=text, is_internal=internal,
        created_at=_now(),  # explicit time: rows saved together would otherwise share one timestamp and lose their order
    ))


# ---------------------------------------------------------------- creating
def create_ticket(db: Session, customer: Customer, body: TicketCreate) -> tuple[TicketDetail, bool]:
    """Returns (ticket, created). created is False when this exact complaint was already filed a moment ago."""
    purchase = order_id = warranty = None
    warranty_note = None
    if body.purchased_product_id is not None:
        purchase = purchase_repo.get_owned(db, customer.customer_id, body.purchased_product_id)
        if purchase is None:
            raise NotFoundError("Purchase not found")  # also the answer for someone else's purchase
        order_id = order_repo.get_owned_by_number(db, customer.customer_id, purchase[3]).order_id
        warranty = purchase_repo.warranties_of(db, [body.purchased_product_id]).get(body.purchased_product_id)
        # The warranty result is recorded but never blocks the ticket: an expired warranty can still mean paid service.
        warranty_note = purchase_service.check_warranty(db, customer.customer_id, body.purchased_product_id).reason

    earlier = ticket_repo.find_recent_duplicate(
        db, customer.customer_id, body.purchased_product_id, body.subject, body.description, _now() - DUPLICATE_WINDOW,
    )
    if earlier is not None:
        return _customer_detail(db, earlier.ticket_number, customer.customer_id), False

    ticket = ticket_repo.add(db, SupportTicket(
        ticket_number=f"TMP-{secrets.token_hex(8)}", customer_id=customer.customer_id,
        purchased_product_id=body.purchased_product_id, order_id=order_id,
        warranty_id=warranty.warranty_id if warranty else None,
        subject=body.subject, description=body.description, category=body.category, priority="NORMAL", ticket_status="OPEN",
    ))
    db.refresh(ticket)
    ticket.ticket_number = f"TKT-{ticket.ticket_seq:06d}"  # the counter is known once the row exists
    _log_update(db, ticket, "OPEN", "Ticket created", "CUSTOMER")
    _add_message(db, ticket.ticket_id, "CUSTOMER", str(customer.customer_id), body.description)
    if warranty_note:
        _add_message(db, ticket.ticket_id, "SYSTEM", None, f"Warranty check at creation: {warranty_note}")
    db.commit()
    return _customer_detail(db, ticket.ticket_number, customer.customer_id), True


# ----------------------------------------------------------------- reading
def _by(raw: str, staff_view: bool) -> str:
    """Updates store who made them ('CUSTOMER', 'SYSTEM' or 'STAFF:<name>'). Customers just see 'Support team'."""
    if staff_view:
        return raw
    if raw == "CUSTOMER":
        return "You"
    return "System" if raw == "SYSTEM" else "Support team"


def _updates(db: Session, ticket_id: uuid.UUID, staff_view: bool) -> list[TicketUpdateOut]:
    return [
        TicketUpdateOut(previous_status=u.previous_status, new_status=u.new_status, message=u.update_message,
                        updated_by=_by(u.updated_by, staff_view), created_at=u.created_at)
        for u in ticket_repo.updates_of(db, ticket_id)
    ]


def _summary_fields(row) -> dict:
    ticket, _, product_name, order_number, _ = row
    return dict(
        ticket_number=ticket.ticket_number, subject=ticket.subject, category=ticket.category, priority=ticket.priority,
        ticket_status=ticket.ticket_status, product_name=product_name, order_number=order_number,
        created_at=ticket.created_at, updated_at=ticket.updated_at,
    )


def _detail_fields(row) -> dict:
    ticket, _, _, _, warranty_number = row
    return dict(**_summary_fields(row), description=ticket.description, warranty_number=warranty_number, resolved_at=ticket.resolved_at)


def _customer_detail(db: Session, ticket_number: str, customer_id: uuid.UUID) -> TicketDetail:
    row = ticket_repo.get_row(db, ticket_number, customer_id)
    if row is None:
        raise NotFoundError("Ticket not found")
    ticket = row[0]
    return TicketDetail(
        **_detail_fields(row), updates=_updates(db, ticket.ticket_id, staff_view=False),
        messages=[  # internal staff notes are filtered out here, at the database query
            TicketMessageOut(sender_type=m.sender_type, message_text=m.message_text, created_at=m.created_at)
            for m in ticket_repo.messages_of(db, ticket.ticket_id, include_internal=False)
        ],
    )


def my_tickets(db: Session, customer_id: uuid.UUID, status: str | None, page: int, page_size: int) -> Page[TicketSummary]:
    rows, total = ticket_repo.list_rows(db, customer_id=customer_id, status=status, page=page, page_size=page_size)
    return Page[TicketSummary](items=[TicketSummary(**_summary_fields(r)) for r in rows], total=total, page=page, page_size=page_size)


def my_ticket(db: Session, customer_id: uuid.UUID, ticket_number: str) -> TicketDetail:
    return _customer_detail(db, ticket_number, customer_id)


def my_ticket_updates(db: Session, customer_id: uuid.UUID, ticket_number: str) -> list[TicketUpdateOut]:
    return my_ticket(db, customer_id, ticket_number).updates


# ----------------------------------------------------- customer replies
def add_customer_message(db: Session, customer: Customer, ticket_number: str, text: str) -> TicketDetail:
    ticket = ticket_repo.lock_by_number(db, ticket_number, customer.customer_id)
    if ticket is None:
        db.rollback()
        raise NotFoundError("Ticket not found")
    if ticket.ticket_status == "CLOSED":
        db.rollback()
        raise ConflictError("This ticket is closed. Please open a new ticket.")
    _add_message(db, ticket.ticket_id, "CUSTOMER", str(customer.customer_id), text)
    if ticket.ticket_status == "WAITING_FOR_CUSTOMER":  # the customer answered the question staff were waiting for
        _log_update(db, ticket, "IN_PROGRESS", "Customer replied", "CUSTOMER")
        ticket.ticket_status = "IN_PROGRESS"
    elif ticket.ticket_status == "RESOLVED":  # the customer says it is not solved
        _log_update(db, ticket, "OPEN", "Reopened by the customer's reply", "CUSTOMER")
        ticket.ticket_status = "OPEN"
        ticket.resolved_at = None
    ticket.updated_at = _now()
    db.commit()
    return _customer_detail(db, ticket_number, customer.customer_id)


# ------------------------------------------------------------------ staff
def admin_tickets(db: Session, *, status, priority, q, page: int, page_size: int) -> Page[AdminTicketSummary]:
    rows, total = ticket_repo.list_rows(db, status=status, priority=priority, q=q, page=page, page_size=page_size)
    items = [
        AdminTicketSummary(
            **_summary_fields(r), customer_number=r[1].customer_number,
            customer_name=f"{r[1].first_name} {r[1].last_name or ''}".strip(), assigned_to=r[0].assigned_to,
        )
        for r in rows
    ]
    return Page[AdminTicketSummary](items=items, total=total, page=page, page_size=page_size)


def admin_ticket(db: Session, ticket_number: str) -> AdminTicketDetail:
    row = ticket_repo.get_row(db, ticket_number)
    if row is None:
        raise NotFoundError("Ticket not found")
    ticket, customer = row[0], row[1]
    return AdminTicketDetail(
        **_detail_fields(row), assigned_to=ticket.assigned_to,
        customer=CustomerBrief(
            customer_id=customer.customer_id, customer_number=customer.customer_number,
            name=f"{customer.first_name} {customer.last_name or ''}".strip(), email=customer.email, phone=customer.phone,
        ),
        updates=_updates(db, ticket.ticket_id, staff_view=True),
        messages=[
            StaffMessageOut(sender_type=m.sender_type, message_text=m.message_text, created_at=m.created_at,
                            sender_id=m.sender_id, is_internal=m.is_internal)
            for m in ticket_repo.messages_of(db, ticket.ticket_id, include_internal=True)
        ],
    )


def change_status(db: Session, staff: StaffUser, ticket_number: str, body: TicketStatusChangeIn) -> AdminTicketDetail:
    ticket = ticket_repo.lock_by_number(db, ticket_number)
    if ticket is None:
        db.rollback()
        raise NotFoundError("Ticket not found")
    allowed = NEXT_STATUSES.get(ticket.ticket_status, set())
    if body.new_status not in allowed:
        db.rollback()
        options = ", ".join(sorted(allowed)) or "none (this ticket is closed)"
        raise ConflictError(f"Cannot change from {ticket.ticket_status} to {body.new_status}. Allowed: {options}")

    if body.new_status == "ASSIGNED":
        ticket.assigned_to = body.assigned_to or staff.full_name
    elif body.assigned_to:
        ticket.assigned_to = body.assigned_to
    if body.new_status == "RESOLVED":
        ticket.resolved_at = _now()
    elif ticket.ticket_status == "RESOLVED":  # reopened
        ticket.resolved_at = None
    _log_update(db, ticket, body.new_status, body.message, f"STAFF:{staff.full_name}")
    ticket.ticket_status = body.new_status
    ticket.updated_at = _now()
    db.commit()
    return admin_ticket(db, ticket_number)


def add_staff_message(db: Session, staff: StaffUser, ticket_number: str, text: str, internal: bool) -> AdminTicketDetail:
    ticket = ticket_repo.lock_by_number(db, ticket_number)
    if ticket is None:
        db.rollback()
        raise NotFoundError("Ticket not found")
    if ticket.ticket_status == "CLOSED":
        db.rollback()
        raise ConflictError("This ticket is closed")
    _add_message(db, ticket.ticket_id, "SUPPORT_AGENT", str(staff.staff_id), text, internal)
    ticket.updated_at = _now()
    db.commit()
    return admin_ticket(db, ticket_number)
