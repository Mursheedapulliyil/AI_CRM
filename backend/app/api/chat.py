"""Talk to the AI assistant. Customer login required: the assistant acts only for the logged-in customer."""
import uuid

from fastapi import APIRouter, Query

from app.ai.orchestration import agent
from app.api.deps import CurrentCustomer, DbSession
from app.core.config import settings
from app.schemas.chat import ChatIn, ChatMessageOut, ChatOut, WsTicketOut
from app.schemas.common import Page
from app.services import ws_ticket_service

router = APIRouter(prefix="/chat", tags=["AI Assistant"])


@router.post("/ws-ticket", response_model=WsTicketOut)
def live_chat_ticket(customer: CurrentCustomer):
    """Step 1 of the live chat: get a one-time pass, then open the WebSocket at /ws/chat?ticket=<pass> within a few seconds."""
    return WsTicketOut(ticket=ws_ticket_service.issue(customer.customer_id), expires_in=settings.ws_ticket_seconds)


@router.post("/messages", response_model=ChatOut)
def send_message(body: ChatIn, customer: CurrentCustomer, db: DbSession):
    """Send one message. The first reply returns a conversation_id: send it back to keep talking in the same conversation."""
    return agent.handle_message(db, customer, body.message, body.conversation_id)


@router.get("/conversations/{conversation_id}/messages", response_model=Page[ChatMessageOut])
def conversation_messages(
    conversation_id: uuid.UUID,
    customer: CurrentCustomer,
    db: DbSession,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
):
    """The customer's own messages and the assistant's replies, oldest first."""
    return agent.conversation_messages(db, customer, conversation_id, page, page_size)
