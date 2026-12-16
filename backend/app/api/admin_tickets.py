"""Ticket handling for staff. ADMIN and SUPPORT only (Sales has no access)."""
from typing import Optional

from fastapi import APIRouter, Query

from app.api.deps import DbSession, TicketStaff
from app.schemas.common import Page
from app.schemas.ticket import AdminTicketDetail, AdminTicketSummary, StaffMessageIn, TicketStatus, TicketStatusChangeIn
from app.services import ticket_service

router = APIRouter(prefix="/admin/tickets", tags=["Admin Tickets"])


@router.get("", response_model=Page[AdminTicketSummary])
def list_tickets(
    staff: TicketStaff,
    db: DbSession,
    ticket_status: Optional[TicketStatus] = None,
    priority: Optional[str] = Query(None, description="LOW, NORMAL, HIGH or URGENT"),
    q: Optional[str] = Query(None, max_length=100, description="Ticket number, subject, customer name, email or CUS- number"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return ticket_service.admin_tickets(db, status=ticket_status, priority=priority, q=q, page=page, page_size=page_size)


@router.get("/{ticket_number}", response_model=AdminTicketDetail)
def get_ticket(ticket_number: str, staff: TicketStaff, db: DbSession):
    """Everything, including private staff notes."""
    return ticket_service.admin_ticket(db, ticket_number)


@router.post("/{ticket_number}/status", response_model=AdminTicketDetail)
def change_status(ticket_number: str, body: TicketStatusChangeIn, staff: TicketStaff, db: DbSession):
    """OPEN -> ASSIGNED -> IN_PROGRESS -> WAITING_FOR_CUSTOMER / RESOLVED -> CLOSED. The message is shown to the customer."""
    return ticket_service.change_status(db, staff, ticket_number, body)


@router.post("/{ticket_number}/messages", response_model=AdminTicketDetail)
def add_message(ticket_number: str, body: StaffMessageIn, staff: TicketStaff, db: DbSession):
    """Reply to the customer, or leave a private note with is_internal = true."""
    return ticket_service.add_staff_message(db, staff, ticket_number, body.message_text, body.is_internal)
