import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class ChatIn(BaseModel):
    conversation_id: Optional[uuid.UUID] = Field(
        default=None, description="Leave out to start a new conversation; send it back to continue one"
    )
    message: str = Field(min_length=1, max_length=1000)


class ToolUsed(BaseModel):
    name: str
    status: str = Field(description="SUCCESS, FAILED or DENIED")


class ChatOut(BaseModel):
    conversation_id: uuid.UUID
    reply: str
    tools_used: list[ToolUsed] = Field(description="The backend actions the assistant took to answer (useful to show in a demo)")


class WsTicketOut(BaseModel):
    ticket: str = Field(description="One-time pass for opening the live chat connection")
    expires_in: int = Field(description="Seconds the pass stays valid")


class ChatMessageOut(BaseModel):
    role: str = Field(description="user or assistant")
    content: str
    created_at: datetime
