import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base


class AgentConversation(Base):
    __tablename__ = "agent_conversations"
    __table_args__ = (
        CheckConstraint("session_status IN ('ACTIVE','ENDED')", name="ck_agent_conversations_status"),
    )

    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid, ForeignKey("customers.customer_id")
    )
    session_status: Mapped[str] = mapped_column(String(20), nullable=False, default="ACTIVE", server_default="ACTIVE")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # An order summary shown to the customer that still waits for their 'yes'. See ai/tools/executor.py.
    pending_order: Mapped[Optional[dict]] = mapped_column(JSONB)


class AgentMessage(Base):
    """One line of a conversation: what the customer said, what the assistant answered, and the tool results in between."""

    __tablename__ = "agent_messages"
    __table_args__ = (
        CheckConstraint("role IN ('user','assistant','tool')", name="ck_agent_messages_role"),
        UniqueConstraint("conversation_id", "seq", name="uq_agent_messages_conversation_seq"),
    )

    message_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_conversations.conversation_id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 1, 2, 3... the order inside the conversation
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[Optional[str]] = mapped_column(Text)
    tool_calls: Mapped[Optional[list]] = mapped_column(JSONB)  # set on an assistant message that asks for tools
    tool_call_id: Mapped[Optional[str]] = mapped_column(String(100))  # set on a tool message: which request it answers
    tool_name: Mapped[Optional[str]] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AgentToolLog(Base):
    __tablename__ = "agent_tool_logs"
    __table_args__ = (
        CheckConstraint("result_status IN ('SUCCESS','FAILED','DENIED')", name="ck_agent_tool_logs_status"),
    )

    tool_log_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("agent_conversations.conversation_id"), nullable=False, index=True
    )
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    request_summary: Mapped[Optional[dict]] = mapped_column(JSONB)
    result_status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_code: Mapped[Optional[str]] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
