"""Leads for customers: record interest in a product, follow it up. Login required; a customer only ever sees their own."""
from typing import Optional

from fastapi import APIRouter, Query, Response, status

from app.api.deps import CurrentCustomer, DbSession
from app.schemas.common import Page
from app.schemas.lead import InteractionIn, InteractionOut, LeadCreate, LeadOut, LeadStatus, LeadSummary
from app.services import lead_service

router = APIRouter(prefix="/leads", tags=["Customer Leads"])


@router.post("", response_model=LeadOut, status_code=status.HTTP_201_CREATED)
def create_lead(body: LeadCreate, response: Response, customer: CurrentCustomer, db: DbSession):
    """Tell the shop what you are interested in. Contact details come from your account.

    If you already have an open lead for the same product you get that lead back (status 200) and your notes are added to it.
    """
    lead, created = lead_service.create_lead(db, customer, body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return lead


@router.get("", response_model=Page[LeadSummary])
def my_leads(
    customer: CurrentCustomer,
    db: DbSession,
    lead_status: Optional[LeadStatus] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return lead_service.my_leads(db, customer.customer_id, lead_status, page, page_size)


@router.get("/{lead_number}", response_model=LeadOut)
def my_lead(lead_number: str, customer: CurrentCustomer, db: DbSession):
    return lead_service.my_lead(db, customer.customer_id, lead_number)


@router.get("/{lead_number}/interactions", response_model=list[InteractionOut])
def my_lead_interactions(lead_number: str, customer: CurrentCustomer, db: DbSession):
    """The history of this enquiry, oldest first."""
    return lead_service.my_lead_interactions(db, customer.customer_id, lead_number)


@router.post("/{lead_number}/interactions", response_model=LeadOut)
def add_interaction(lead_number: str, body: InteractionIn, customer: CurrentCustomer, db: DbSession):
    """Add a question or follow-up. If the lead had been marked LOST, it is reopened."""
    return lead_service.add_customer_interaction(db, customer, lead_number, body)
