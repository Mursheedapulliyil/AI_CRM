"""Lead follow-up for staff. ADMIN and SALES only (Support has no access)."""
from typing import Optional

from fastapi import APIRouter, Query

from app.api.deps import DbSession, LeadStaff
from app.schemas.common import Page
from app.schemas.lead import AdminLeadOut, AdminLeadSummary, LeadStatus, LeadStatusChangeIn, StaffInteractionIn
from app.services import lead_service

router = APIRouter(prefix="/admin/leads", tags=["Admin Leads"])


@router.get("", response_model=Page[AdminLeadSummary])
def list_leads(
    staff: LeadStaff,
    db: DbSession,
    lead_status: Optional[LeadStatus] = None,
    q: Optional[str] = Query(None, max_length=100, description="Lead number, product, wording, contact name or email, CUS- number"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return lead_service.admin_leads(db, status=lead_status, q=q, page=page, page_size=page_size)


@router.get("/{lead_number}", response_model=AdminLeadOut)
def get_lead(lead_number: str, staff: LeadStaff, db: DbSession):
    return lead_service.admin_lead(db, lead_number)


@router.patch("/{lead_number}", response_model=AdminLeadOut)
def update_lead(lead_number: str, body: LeadStatusChangeIn, staff: LeadStaff, db: DbSession):
    """NEW -> QUALIFIED -> LOST (and LOST -> NEW to reopen). CONVERTED happens by itself when the customer orders the product."""
    return lead_service.change_status(db, staff, lead_number, body)


@router.post("/{lead_number}/interactions", response_model=AdminLeadOut)
def add_interaction(lead_number: str, body: StaffInteractionIn, staff: LeadStaff, db: DbSession):
    """Record a call, an email, a recommendation or a private note."""
    return lead_service.add_staff_interaction(db, staff, lead_number, body)
