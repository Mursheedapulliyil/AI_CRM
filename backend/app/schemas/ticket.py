import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.schemas.order import CustomerBrief

TicketStatus = Literal["OPEN", "ASSIGNED", "IN_PROGRESS", "WAITING_FOR_CUSTOMER", "RESOLVED", "CLOSED"]
TicketCategory = Literal["NOT_WORKING", "DEFECT", "DAMAGED", "MISSING_PARTS", "WARRANTY_CLAIM", "OTHER"]


# ------------------------------------------------------------ what comes in
class TicketCreate(BaseModel):
    purchased_product_id: Optional[uuid.UUID] = Field(
        default=None, description="The item the complaint is about (from GET /customers/me/purchases)"
    )
    subject: str = Field(min_length=3, max_length=200)
    description: str = Field(min_length=10, max_length=2000, description="What is wrong, and since when")
    category: Optional[TicketCategory] = None


class TicketMessageIn(BaseModel):
    message_text: str = Field(min_length=1, max_length=2000)


class StaffMessageIn(TicketMessageIn):
    is_internal: bool = Field(default=False, description="True = a private note the customer never sees")


class TicketStatusChangeIn(BaseModel):
    new_status: TicketStatus
    message: Optional[str] = Field(default=None, max_length=1000, description="Shown to the customer in the ticket updates")
    assigned_to: Optional[str] = Field(default=None, max_length=100, description="Leave out to assign to yourself")


# ----------------------------------------------------------- what goes out
class TicketUpdateOut(BaseModel):
    previous_status: Optional[str]
    new_status: str
    message: Optional[str]
    updated_by: str
    created_at: datetime


class TicketMessageOut(BaseModel):
    sender_type: str
    message_text: str
    created_at: datetime


class TicketSummary(BaseModel):
    ticket_number: str
    subject: str
    category: Optional[str]
    priority: str
    ticket_status: str
    product_name: Optional[str]
    order_number: Optional[str]
    created_at: datetime
    updated_at: datetime


class TicketOut(TicketSummary):
    description: str
    warranty_number: Optional[str]
    resolved_at: Optional[datetime]


class TicketDetail(TicketOut):
    updates: list[TicketUpdateOut] = Field(description="Status history, oldest first. The last item is the latest.")
    messages: list[TicketMessageOut]


# ---------------------------------------------------------------- staff
class StaffMessageOut(TicketMessageOut):
    sender_id: Optional[str]
    is_internal: bool


class AdminTicketSummary(TicketSummary):
    customer_number: str
    customer_name: str
    assigned_to: Optional[str]


class AdminTicketDetail(TicketOut):
    customer: CustomerBrief
    assigned_to: Optional[str]
    updates: list[TicketUpdateOut]
    messages: list[StaffMessageOut]
