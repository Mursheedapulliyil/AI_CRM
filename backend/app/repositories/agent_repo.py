import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.agent_log import AgentConversation, AgentMessage, AgentToolLog


def get_conversation(db: Session, customer_id: uuid.UUID, conversation_id: uuid.UUID) -> Optional[AgentConversation]:
    """The customer_id is part of the query: someone else's conversation looks exactly like a missing one."""
    return db.scalar(
        select(AgentConversation).where(
            AgentConversation.conversation_id == conversation_id, AgentConversation.customer_id == customer_id
        )
    )


def create_conversation(db: Session, customer_id: uuid.UUID) -> AgentConversation:
    conversation = AgentConversation(customer_id=customer_id)
    db.add(conversation)
    db.flush()
    return conversation


def add_message(
    db: Session, conversation_id: uuid.UUID, role: str, content: Optional[str] = None, *,
    tool_calls: Optional[list] = None, tool_call_id: Optional[str] = None, tool_name: Optional[str] = None,
) -> AgentMessage:
    """Appends to the conversation. seq is max+1; the unique (conversation_id, seq) constraint stops two parallel
    requests from writing the same position."""
    last = db.scalar(select(func.max(AgentMessage.seq)).where(AgentMessage.conversation_id == conversation_id))
    message = AgentMessage(
        conversation_id=conversation_id, seq=(last or 0) + 1, role=role, content=content,
        tool_calls=tool_calls, tool_call_id=tool_call_id, tool_name=tool_name,
    )
    db.add(message)
    db.flush()
    return message


def recent_messages(db: Session, conversation_id: uuid.UUID, limit: int) -> list[AgentMessage]:
    """The newest `limit` messages, returned oldest first."""
    rows = db.scalars(
        select(AgentMessage).where(AgentMessage.conversation_id == conversation_id)
        .order_by(AgentMessage.seq.desc()).limit(limit)
    )
    return list(reversed(list(rows)))


def visible_messages(db: Session, conversation_id: uuid.UUID, page: int, page_size: int) -> tuple[list[AgentMessage], int]:
    """What the customer sees: their own messages and the assistant's replies (not the internal tool traffic)."""
    visible = (
        AgentMessage.conversation_id == conversation_id, AgentMessage.role.in_(("user", "assistant")),
        AgentMessage.content.is_not(None),
    )
    total = db.scalar(select(func.count()).select_from(AgentMessage).where(*visible))
    rows = db.scalars(
        select(AgentMessage).where(*visible).order_by(AgentMessage.seq).limit(page_size).offset((page - 1) * page_size)
    )
    return list(rows), int(total or 0)


def count_user_messages_since(db: Session, customer_id: uuid.UUID, since: datetime) -> int:
    """For the rate limit: how many messages this customer sent across all their conversations since `since`."""
    return int(db.scalar(
        select(func.count())
        .select_from(AgentMessage)
        .join(AgentConversation, AgentConversation.conversation_id == AgentMessage.conversation_id)
        .where(AgentConversation.customer_id == customer_id, AgentMessage.role == "user", AgentMessage.created_at >= since)
    ) or 0)


def add_tool_log(
    db: Session, conversation_id: uuid.UUID, tool_name: str, request_summary: Optional[dict], result_status: str,
    error_code: Optional[str] = None,
) -> None:
    db.add(AgentToolLog(
        conversation_id=conversation_id, tool_name=tool_name, request_summary=request_summary,
        result_status=result_status, error_code=error_code,
    ))
    db.flush()
