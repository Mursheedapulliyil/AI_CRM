"""Support tickets for customers. Login required; a customer only ever sees their own tickets."""
from typing import Optional

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.common import Page
from app.schemas.ticket import TicketCreate, TicketDetail, TicketMessageIn, TicketStatus, TicketSummary, TicketUpdateOut
from app.services import ticket_service

router = APIRouter(prefix="/tickets", tags=["Customer Tickets"])


@router.post("", response_model=TicketDetail, status_code=status.HTTP_201_CREATED)
def create_ticket(body: TicketCreate, response: Response, customer: CurrentCustomer, db: DbSession):
    """Report a problem. The ticket gets its own number (TKT-000001...) and starts as OPEN.

    If you send the very same complaint twice within 10 minutes you get the first ticket back (status 200), not a second one.
    """
    ticket, created = ticket_service.create_ticket(db, customer, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return ticket


@router.get("", response_model=Page[TicketSummary])
def my_tickets(
    customer: CurrentCustomer,
    db: DbSession,
    ticket_status: Optional[TicketStatus] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return ticket_service.my_tickets(db, customer.customer_id, ticket_status, page, page_size)


@router.get("/{ticket_number}", response_model=TicketDetail)
def my_ticket(ticket_number: str, customer: CurrentCustomer, db: DbSession):
    """The latest status, the full status history and the conversation."""
    return ticket_service.my_ticket(db, customer.customer_id, ticket_number)


@router.get("/{ticket_number}/updates", response_model=list[TicketUpdateOut])
def my_ticket_updates(ticket_number: str, customer: CurrentCustomer, db: DbSession):
    """Status history only, oldest first."""
    return ticket_service.my_ticket_updates(db, customer.customer_id, ticket_number)


@router.post("/{ticket_number}/messages", response_model=TicketDetail)
def add_message(ticket_number: str, body: TicketMessageIn, customer: CurrentCustomer, db: DbSession):
    """Add a reply. Answering a 'waiting for customer' ticket puts it back to IN_PROGRESS; replying to a RESOLVED one reopens it."""
    return ticket_service.add_customer_message(db, customer, ticket_number, body.message_text)
