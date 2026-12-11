"""Talk to the AI assistant. Customer login required: the assistant acts only for the logged-in customer."""
import uuid

from fastapi import APIRouter, Query

from app.ai.orchestration import agent
from app.api.deps import CurrentCustomer, DbSession
from app.schemas.chat import ChatIn, ChatMessageOut, ChatOut
from app.schemas.common import Page

router = APIRouter(prefix="/chat", tags=["AI Assistant"])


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
