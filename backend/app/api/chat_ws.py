"""Live chat with the AI assistant over a WebSocket.

How to use it (the website does this):
    1. POST /chat/ws-ticket with the normal login token  -> {"ticket": "...", "expires_in": 30}
    2. Open  ws://host/ws/chat?ticket=<ticket>
    3. The server sends   {"type": "ready"}
    4. Client sends       {"type": "message", "message": "Do you have phones?", "conversation_id": "<optional>"}
       Server sends       {"type": "typing"}   then   {"type": "reply", "conversation_id", "reply", "tools_used": [...]}
       or on a problem    {"type": "error", "code", "message"}   (the connection stays open for most errors)
    5. Client may send    {"type": "ping"}  -> {"type": "pong"}   to keep an idle connection alive

The AI itself is exactly the same as the plain POST /chat/messages: same agent, same tools, same safety rules. Only the
way messages travel is different. Who the customer is comes ONLY from the pass; anything else the client sends
(such as a customer_id) is ignored.
"""
import asyncio
import json
import logging
import time
import uuid

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.ai.orchestration import agent
from app.core.config import settings
from app.core.exceptions import AppError, AuthenticationError
from app.db.session import SessionLocal
from app.repositories import customer_repo
from app.schemas.chat import ChatIn, ChatOut
from app.services import ws_ticket_service

log = logging.getLogger(__name__)

router = APIRouter(tags=["AI Assistant"])

POLICY_VIOLATION = 1008  # standard close code: "you are not allowed"
MESSAGE_TOO_BIG = 1009

# Error code shown to the website, chosen from the kind of problem. Messages come from our own services.
_ERROR_CODES = {429: "rate_limited", 503: "ai_unavailable", 404: "not_found", 409: "busy"}


def _active_customer(customer_id: uuid.UUID):
    """Loads the customer fresh from the database (so a disabled account is noticed) in its own short session."""
    db = SessionLocal()
    try:
        customer = customer_repo.get_by_id(db, customer_id)
        return customer is not None and customer.customer_status == "ACTIVE"
    finally:
        db.close()


def _ask_agent(customer_id: uuid.UUID, body: ChatIn) -> ChatOut:
    """Runs one message through the agent. Blocking code, so it is called in a worker thread."""
    db = SessionLocal()
    try:
        customer = customer_repo.get_by_id(db, customer_id)
        if customer is None or customer.customer_status != "ACTIVE":
            raise AuthenticationError("Account is not active")
        return agent.handle_message(db, customer, body.message, body.conversation_id)
    finally:
        db.close()


async def _send_error(ws: WebSocket, code: str, message: str) -> None:
    await ws.send_json({"type": "error", "code": code, "message": message})


@router.websocket("/ws/chat")
async def live_chat(ws: WebSocket, ticket: str = Query(default="")):
    # 1. Only our own website may open the connection from a browser. (Tools without an Origin header, such as scripts,
    #    still need a valid one-time pass below.)
    origin = ws.headers.get("origin")
    if origin is not None and origin not in settings.cors_origin_list:
        await ws.close(code=POLICY_VIOLATION)
        return

    # 2. The one-time pass proves who this is. Refused before the connection is even accepted.
    customer_id = ws_ticket_service.redeem(ticket)
    if customer_id is None or not await run_in_threadpool(_active_customer, customer_id):
        await ws.close(code=POLICY_VIOLATION)
        return

    await ws.accept()
    await ws.send_json({"type": "ready"})
    started = last_activity = time.monotonic()
    max_age = settings.ws_max_session_minutes * 60

    try:
        while True:
            remaining = max_age - (time.monotonic() - started)
            if remaining <= 0:
                await _send_error(ws, "session_expired", "This chat session has ended. Please reconnect.")
                await ws.close(code=1000)
                return
            try:
                event = await asyncio.wait_for(ws.receive(), timeout=min(settings.ws_idle_timeout_seconds, remaining))
            except asyncio.TimeoutError:
                if time.monotonic() - last_activity >= settings.ws_idle_timeout_seconds:
                    await _send_error(ws, "idle_timeout", "Disconnected because the chat was idle. Please reconnect.")
                    await ws.close(code=1000)
                    return
                continue  # not idle yet: the loop top checks whether the whole session is over
            if event["type"] == "websocket.disconnect":
                return
            last_activity = time.monotonic()  # any message or ping counts as activity

            raw = event.get("text")
            if raw is None:
                await _send_error(ws, "text_only", "Please send text messages only.")
                continue
            if len(raw.encode("utf-8")) > settings.ws_max_frame_bytes:
                await _send_error(ws, "too_big", "That message is too large.")
                await ws.close(code=MESSAGE_TOO_BIG)
                return

            try:
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                await _send_error(ws, "bad_json", "Messages must be JSON objects like {\"type\": \"message\", \"message\": \"...\"}.")
                continue

            kind = data.get("type")
            if kind == "ping":
                await ws.send_json({"type": "pong"})
                continue
            if kind != "message":
                await _send_error(ws, "unknown_type", "Unknown message type. Use \"message\" or \"ping\".")
                continue

            try:
                # Only these two fields are read. A client-supplied customer_id, role etc. is simply never looked at.
                body = ChatIn.model_validate({"message": data.get("message"), "conversation_id": data.get("conversation_id")})
            except ValidationError:
                await _send_error(ws, "invalid_message", "A message needs text of 1 to 1000 characters, and a valid conversation_id if given.")
                continue

            await ws.send_json({"type": "typing"})
            try:
                result = await run_in_threadpool(_ask_agent, customer_id, body)
            except AuthenticationError:
                await _send_error(ws, "not_allowed", "This account can no longer use the chat.")
                await ws.close(code=POLICY_VIOLATION)
                return
            except AppError as exc:
                await _send_error(ws, _ERROR_CODES.get(exc.status_code, "error"), exc.message)
                continue
            except Exception:
                log.exception("Live chat message failed")
                await _send_error(ws, "error", "Something went wrong. Please try again.")
                continue

            await ws.send_json({
                "type": "reply",
                "conversation_id": str(result.conversation_id),
                "reply": result.reply,
                "tools_used": [t.model_dump() for t in result.tools_used],
            })
    except (WebSocketDisconnect, RuntimeError):
        return  # the customer closed the page, or the connection dropped
