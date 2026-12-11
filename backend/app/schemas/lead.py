import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.order import CustomerBrief

LeadStatus = Literal["NEW", "QUALIFIED", "CONVERTED", "LOST"]
Channel = Literal["CHAT", "WEBSITE", "EMAIL", "PHONE"]
# What a customer may record themselves, and what staff may record. ORDER_PLACED / STATUS_CHANGE are written by the system only.
CustomerInteractionType = Literal["ENQUIRY", "FOLLOW_UP"]
StaffInteractionType = Literal["ENQUIRY", "RECOMMENDATION", "FOLLOW_UP", "NOTE"]


# ------------------------------------------------------------ what comes in
class LeadCreate(BaseModel):
    product_id: Optional[uuid.UUID] = Field(default=None, description="The product they are interested in, if any")
    notes: Optional[str] = Field(default=None, min_length=5, max_length=1000, description="Needs, budget, questions")

    @model_validator(mode="after")
    def _needs_something(self):
        if self.product_id is None and not self.notes:
            raise ValueError("Tell us which product you are interested in, or describe what you are looking for")
        return self


class InteractionIn(BaseModel):
    interaction_type: CustomerInteractionType = "ENQUIRY"
    interaction_channel: Channel = "WEBSITE"
    interaction_summary: str = Field(min_length=3, max_length=1000)


class StaffInteractionIn(BaseModel):
    interaction_type: StaffInteractionType = "FOLLOW_UP"
    interaction_channel: Channel = "PHONE"
    interaction_summary: str = Field(min_length=3, max_length=1000)


class LeadStatusChangeIn(BaseModel):
    new_status: Literal["NEW", "QUALIFIED", "LOST"] = Field(description="CONVERTED is set automatically when the customer orders")
    note: Optional[str] = Field(default=None, max_length=1000)
    assigned_to: Optional[str] = Field(default=None, max_length=100, description="Leave out to keep the current owner")


# ----------------------------------------------------------- what goes out
class InteractionOut(BaseModel):
    interaction_type: str
    interaction_channel: str
    interaction_summary: str
    created_by: Optional[str]
    created_at: datetime


class LeadSummary(BaseModel):
    lead_number: str
    lead_status: str
    product_name: Optional[str]
    source: Optional[str]
    interest_summary: Optional[str]
    created_at: datetime
    updated_at: datetime


class LeadOut(LeadSummary):
    order_number: Optional[str] = Field(description="Set once the lead became an order")
    interactions: list[InteractionOut] = Field(description="Oldest first")


class AdminLeadSummary(LeadSummary):
    customer_number: Optional[str]
    customer_name: Optional[str]
    assigned_to: Optional[str]


class AdminLeadOut(LeadOut):
    customer: Optional[CustomerBrief]
    assigned_to: Optional[str]
