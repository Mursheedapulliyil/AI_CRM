"""Step 9: live chat over a WebSocket. Same AI agent (mock model here); what is tested is the connection around it:
who may connect, one-time passes, what the client may send, limits, and that the AI rules still apply.
"""
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import settings
from app.core.exceptions import AIUnavailableError
from app.core.security import create_ws_ticket
from app.db.session import SessionLocal
from app.main import app
from app.models.customer import Customer

pytestmark = pytest.mark.usefixtures("clean_db")

client = TestClient(app)
ORIGIN = {"origin": "http://localhost:3000"}


def make_customer():
    email = f"ws_{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/auth/register", json={"first_name": "Live", "last_name": "Chat", "email": email, "password": "Passw0rd!x"})
    assert r.status_code == 201
    token = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"id": r.json()["customer_id"], "headers": {"Authorization": f"Bearer {token}"}, "token": token}


def new_ticket(customer):
    r = client.post("/chat/ws-ticket", headers=customer["headers"])
    assert r.status_code == 200, r.text
    return r.json()["ticket"]


def connect(customer, **kw):
    """Opens a live chat for `customer` and returns the open connection (use as a context manager)."""
    return client.websocket_connect(f"/ws/chat?ticket={new_ticket(customer)}", headers=kw.get("headers", ORIGIN))


def ask(ws, text, **extra):
    ws.send_json({"type": "message", "message": text, **extra})
    assert ws.receive_json() == {"type": "typing"}
    return ws.receive_json()


def test_1_ticket_needs_login_and_has_a_short_life():
    assert client.post("/chat/ws-ticket").status_code == 401
    c = make_customer()
    r = client.post("/chat/ws-ticket", headers=c["headers"])
    assert r.status_code == 200 and r.json()["expires_in"] == settings.ws_ticket_seconds
    claims = jwt.decode(r.json()["ticket"], settings.secret_key, algorithms=[settings.jwt_algorithm])
    assert claims["typ"] == "ws_chat" and claims["exp"] - claims["iat"] == settings.ws_ticket_seconds


def test_2_a_full_conversation_over_the_connection():
    c = make_customer()
    with connect(c) as ws:
        assert ws.receive_json() == {"type": "ready"}
        out = ask(ws, "I am looking for a phone")
        assert out["type"] == "reply" and out["reply"]
        assert "search_products" in [t["name"] for t in out["tools_used"]]
        cid = out["conversation_id"]
        out2 = ask(ws, "thanks", conversation_id=cid)  # same conversation continues
        assert out2["type"] == "reply" and out2["conversation_id"] == cid
    # Everything was saved exactly like the plain HTTP chat
    msgs = client.get(f"/chat/conversations/{cid}/messages", headers=c["headers"]).json()["items"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]


def test_3_no_pass_or_a_fake_pass_is_refused():
    for url in ("/ws/chat", "/ws/chat?ticket=", "/ws/chat?ticket=garbage"):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(url, headers=ORIGIN):
                pass


def test_4_a_pass_works_only_once():
    c = make_customer()
    ticket = new_ticket(c)
    with client.websocket_connect(f"/ws/chat?ticket={ticket}", headers=ORIGIN) as ws:
        assert ws.receive_json()["type"] == "ready"
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/chat?ticket={ticket}", headers=ORIGIN):
            pass


def test_5_login_token_and_pass_are_not_interchangeable():
    c = make_customer()
    with pytest.raises(WebSocketDisconnect):  # a normal login token cannot open the live chat
        with client.websocket_connect(f"/ws/chat?ticket={c['token']}", headers=ORIGIN):
            pass
    ticket = new_ticket(c)  # ... and the pass cannot be used as a login token
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {ticket}"}).status_code == 401


def test_6_an_expired_pass_is_refused(monkeypatch):
    c = make_customer()
    monkeypatch.setattr(settings, "ws_ticket_seconds", -5)  # issues a pass that expired 5 seconds ago
    ticket = create_ws_ticket(uuid.UUID(c["id"]))
    monkeypatch.undo()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/chat?ticket={ticket}", headers=ORIGIN):
            pass


def test_7_only_the_shop_website_may_connect_from_a_browser():
    c = make_customer()
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/chat?ticket={new_ticket(c)}", headers={"origin": "https://evil.example"}):
            pass
    with client.websocket_connect(f"/ws/chat?ticket={new_ticket(c)}", headers=ORIGIN) as ws:
        assert ws.receive_json()["type"] == "ready"


def test_8_identity_comes_only_from_the_pass():
    a, b = make_customer(), make_customer()
    b_cid = client.post("/chat/messages", headers=b["headers"], json={"message": "I am looking for a phone"}).json()["conversation_id"]
    with connect(a) as ws:
        assert ws.receive_json()["type"] == "ready"
        # A claims to be B and asks to continue B's conversation: ignored fields, and the conversation is not A's
        out = ask(ws, "show me my last order", customer_id=b["id"], conversation_id=b_cid)
        assert out["type"] == "error" and out["code"] == "not_found"
        # the connection is still usable, and is still A
        assert ask(ws, "I am looking for a phone", customer_id=b["id"])["type"] == "reply"
    db = SessionLocal()
    try:
        from app.models.agent_log import AgentConversation
        owners = {str(r.customer_id) for r in db.query(AgentConversation).all() if str(r.conversation_id) != b_cid}
        assert a["id"] in owners and b["id"] not in owners
    finally:
        db.close()


def test_9_bad_input_gets_an_error_and_the_connection_survives():
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        ws.send_text("this is not json")
        assert ws.receive_json()["code"] == "bad_json"
        ws.send_text("[1, 2]")
        assert ws.receive_json()["code"] == "bad_json"
        ws.send_json({"type": "dance"})
        assert ws.receive_json()["code"] == "unknown_type"
        ws.send_json({"type": "message", "message": ""})
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_json({"type": "message", "message": "x" * 1001})
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_json({"type": "message", "message": "hi", "conversation_id": "not-a-uuid"})
        assert ws.receive_json()["code"] == "invalid_message"
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["code"] == "text_only"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_10_a_huge_frame_closes_the_connection(monkeypatch):
    monkeypatch.setattr(settings, "ws_max_frame_bytes", 300)
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        ws.send_text("y" * 400)
        assert ws.receive_json()["code"] == "too_big"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_11_the_message_rate_limit_still_applies(monkeypatch):
    monkeypatch.setattr(settings, "chat_messages_per_minute", 2)
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        assert ask(ws, "I am looking for a phone")["type"] == "reply"
        assert ask(ws, "hello")["type"] == "reply"
        out = ask(ws, "hello again")
        assert out["type"] == "error" and out["code"] == "rate_limited"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}  # still connected


def test_12_when_the_ai_is_down_the_customer_is_told_and_stays_connected(monkeypatch):
    from app.ai.orchestration import agent

    def broken():
        raise AIUnavailableError("The assistant is temporarily unavailable. Please try again in a moment.")

    monkeypatch.setattr(agent, "get_llm_client", broken)
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        out = ask(ws, "hello")
        assert out["type"] == "error" and out["code"] == "ai_unavailable"
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_13_a_blocked_account_cannot_keep_chatting():
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        assert ask(ws, "I am looking for a phone")["type"] == "reply"
        db = SessionLocal()
        try:
            db.query(Customer).filter(Customer.customer_id == uuid.UUID(c["id"])).update({"customer_status": "BLOCKED"})
            db.commit()
        finally:
            db.close()
        out = ask(ws, "hello")
        assert out["type"] == "error" and out["code"] == "not_allowed"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):  # and cannot open a new connection either
        with client.websocket_connect(f"/ws/chat?ticket={create_ws_ticket(uuid.UUID(c['id']))}", headers=ORIGIN):
            pass


def test_14_idle_connections_are_closed(monkeypatch):
    monkeypatch.setattr(settings, "ws_idle_timeout_seconds", 1)
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        assert ws.receive_json()["code"] == "idle_timeout"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_15_a_session_has_a_maximum_age(monkeypatch):
    monkeypatch.setattr(settings, "ws_max_session_minutes", 0.02)  # about 1 second
    c = make_customer()
    with connect(c) as ws:
        ws.receive_json()
        assert ws.receive_json()["code"] == "session_expired"
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
