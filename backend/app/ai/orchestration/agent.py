"""The conversation loop: customer message -> model -> (tools -> model)* -> reply.

    1. Save what the customer wrote.
    2. Ask the model what to do. It either answers, or asks for tools.
    3. Run each requested tool through the executor (which enforces identity and the business rules), save the result,
       and ask the model again, now that it has the facts.
    4. Repeat until the model writes a final answer, or the round limit is hit.

Every message and every tool call is stored, so a conversation can be replayed and audited.
"""
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai.llm_client import LLMClient, get_llm_client
from app.ai.prompts.system_prompt import SYSTEM_PROMPT
from app.ai.tools.definitions import tool_schemas
from app.ai.tools.executor import ToolContext, run_tool, summarize_args
from app.core.config import settings
from app.core.exceptions import AIUnavailableError, AppError, ConflictError, NotFoundError, RateLimitError
from app.models.agent_log import AgentMessage
from app.models.customer import Customer
from app.repositories import agent_repo
from app.schemas.chat import ChatMessageOut, ChatOut, ToolUsed
from app.schemas.common import Page

log = logging.getLogger(__name__)

GIVE_UP_TEXT = "Sorry, I could not finish that. Please try again, or contact our support team."


def _to_history(rows: list[AgentMessage]) -> list[dict]:
    """Stored rows -> the neutral message list the model reads. It always starts at a customer message."""
    history: list[dict] = []
    for r in rows:
        if r.role == "user":
            history.append({"role": "user", "content": r.content})
        elif r.role == "assistant":
            history.append({"role": "assistant", "content": r.content, "tool_calls": r.tool_calls or []})
        else:
            history.append({"role": "tool", "tool_call_id": r.tool_call_id, "name": r.tool_name, "content": r.content})
    while history and history[0]["role"] != "user":  # the history window may start in the middle of a tool exchange
        history.pop(0)
    return history


def _check_rate_limit(db: Session, customer: Customer) -> None:
    since = datetime.now(timezone.utc) - timedelta(minutes=1)
    if agent_repo.count_user_messages_since(db, customer.customer_id, since) >= settings.chat_messages_per_minute:
        raise RateLimitError("You are sending messages too fast. Please wait a moment and try again.")


def _save_user_message(db: Session, conversation_id: uuid.UUID, text: str) -> AgentMessage:
    try:
        message = agent_repo.add_message(db, conversation_id, "user", text)
        db.commit()
        return message
    except IntegrityError:  # two requests wrote the same position in the same conversation
        db.rollback()
        raise ConflictError("Another message in this conversation is still being processed. Please wait a moment.")


def handle_message(
    db: Session, customer: Customer, text: str, conversation_id: Optional[uuid.UUID] = None, llm: Optional[LLMClient] = None,
) -> ChatOut:
    _check_rate_limit(db, customer)
    llm = llm or get_llm_client()  # fails early, before anything is saved, if the AI is not available

    if conversation_id is None:
        conversation = agent_repo.create_conversation(db, customer.customer_id)
    else:
        conversation = agent_repo.get_conversation(db, customer.customer_id, conversation_id)
        if conversation is None:
            raise NotFoundError("Conversation not found")
    cid = conversation.conversation_id
    user_message = _save_user_message(db, cid, text)
    user_seq = user_message.seq

    history = _to_history(agent_repo.recent_messages(db, cid, settings.llm_history_messages))
    schemas = tool_schemas()
    used: list[ToolUsed] = []

    for _ in range(settings.llm_max_tool_rounds):
        try:
            reply = llm.generate(SYSTEM_PROMPT, history, schemas)
        except AppError:
            raise
        except Exception:
            log.exception("The language model call failed")
            raise AIUnavailableError("The assistant is temporarily unavailable. Please try again in a moment.")

        if not reply.tool_calls:
            answer = (reply.text or "").strip() or GIVE_UP_TEXT
            agent_repo.add_message(db, cid, "assistant", answer)
            db.commit()
            return ChatOut(conversation_id=cid, reply=answer, tools_used=used)

        calls = [
            {"id": c.id, "name": c.name, "arguments": c.arguments, **({"signature": c.signature} if c.signature else {})}
            for c in reply.tool_calls
        ]
        agent_repo.add_message(db, cid, "assistant", reply.text, tool_calls=calls)
        db.commit()
        history.append({"role": "assistant", "content": reply.text, "tool_calls": calls})

        ctx = ToolContext(db=db, customer=customer, conversation=agent_repo.get_conversation(db, customer.customer_id, cid), user_seq=user_seq)
        for call in reply.tool_calls:
            result, status, error_code = run_tool(ctx, call.name, call.arguments)
            content = json.dumps(result, default=str)
            agent_repo.add_message(db, cid, "tool", content, tool_call_id=call.id, tool_name=call.name)
            agent_repo.add_tool_log(db, cid, call.name, summarize_args(call.arguments), status, error_code)
            db.commit()
            history.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": content})
            used.append(ToolUsed(name=call.name, status=status))

    agent_repo.add_message(db, cid, "assistant", GIVE_UP_TEXT)  # the model kept asking for tools: stop it
    db.commit()
    return ChatOut(conversation_id=cid, reply=GIVE_UP_TEXT, tools_used=used)


def conversation_messages(
    db: Session, customer: Customer, conversation_id: uuid.UUID, page: int, page_size: int
) -> Page[ChatMessageOut]:
    if agent_repo.get_conversation(db, customer.customer_id, conversation_id) is None:
        raise NotFoundError("Conversation not found")
    rows, total = agent_repo.visible_messages(db, conversation_id, page, page_size)
    return Page[ChatMessageOut](
        items=[ChatMessageOut(role=r.role, content=r.content, created_at=r.created_at) for r in rows],
        total=total, page=page, page_size=page_size,
    )
