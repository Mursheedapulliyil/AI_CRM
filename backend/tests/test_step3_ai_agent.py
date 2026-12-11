"""End-to-end check of Step 3 (AI agent + mock model) against the throwaway database (never the real one).

Converted from the step-by-step verification script. Each [N] section is one test; the sections run in order and share
the data created by the earlier ones (that is how a real customer journey works).
"""
import pytest

import json


import os


import re


import sys


import uuid


from decimal import Decimal


from fastapi.testclient import TestClient  # noqa: E402


from app.ai.llm_client import LLMReply, ToolCall  # noqa: E402


from app.ai.orchestration import agent  # noqa: E402


from app.core.config import settings  # noqa: E402


from app.core.exceptions import AIUnavailableError  # noqa: E402


from app.db.session import SessionLocal  # noqa: E402


from app.main import app  # noqa: E402


from app.models.agent_log import AgentConversation, AgentMessage, AgentToolLog  # noqa: E402


from app.models.customer import Customer  # noqa: E402


from app.models.product import Product, ProductVariant  # noqa: E402


from app.schemas.auth import StaffCreate  # noqa: E402


from app.services import auth_service, payment_service  # noqa: E402


client = TestClient(app)


def register_and_login(email):
    assert client.post("/auth/register", json={"first_name": "Test", "last_name": email[:1], "email": email, "password": "Passw0rd!x"}).status_code == 201
    t = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def say(headers, text, cid=None):
    body = {"message": text}
    if cid:
        body["conversation_id"] = cid
    r = client.post("/chat/messages", headers=headers, json=body)
    assert r.status_code == 200, f"{r.status_code} {r.text}"
    return r.json()


def tools(out):
    return [t["name"] for t in out["tools_used"]]


class Scripted:
    """A deliberately misbehaving 'model' that does exactly what a test tells it to."""
    def __init__(self, *steps):
        self.steps = list(steps)

    def generate(self, system, messages, tool_list):
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def call(name, **args):
    return LLMReply(tool_calls=[ToolCall(id=f"t_{uuid.uuid4().hex[:8]}", name=name, arguments=args)])


def orders_count(h):
    return client.get("/orders", headers=h).json()["total"]


@pytest.fixture(scope="module", autouse=True)
def world(clean_db):
    _setup()
    yield


def check(label, cond, extra=""):
    assert cond, f"{label}  {extra}"


def _setup():
    """Seed data and log-ins this file needs."""
    global a, addr, alice, b, bob, c, db, staff
    # Stripe must never be called for real from a test: replace the one function that does it.
    payment_service.stripe_client.create_checkout_session = lambda **kw: {"id": "cs_test_fake_1", "url": "https://pay.example/test-checkout"}

    settings.chat_messages_per_minute = 1000   # this test sends many messages quickly; the limit itself is tested in [7]














    # ---- seed
    with SessionLocal() as db:
        a = Product(product_name="Student Laptop", slug="student-laptop"); b = Product(product_name="Pro Laptop", slug="pro-laptop")
        c = Product(product_name="Smart Phone", slug="smart-phone")
        db.add_all([a, b, c]); db.flush()
        db.add_all([
            ProductVariant(product_id=a.product_id, sku="SL-1", variant_name="8GB", unit_price=Decimal("500.00"), stock_quantity=20),
            ProductVariant(product_id=b.product_id, sku="PL-1", variant_name="16GB", unit_price=Decimal("800.00"), stock_quantity=20),
            ProductVariant(product_id=b.product_id, sku="PL-2", variant_name="32GB", unit_price=Decimal("900.00"), stock_quantity=20),
            ProductVariant(product_id=c.product_id, sku="PH-1", variant_name="128GB", unit_price=Decimal("300.00"), stock_quantity=20),
        ])
        db.commit()
        auth_service.create_staff(db, StaffCreate(full_name="Ada Admin", email="admin@t.com", password="Passw0rd!x", role="ADMIN"))
    staff = {"Authorization": "Bearer " + client.post("/admin/auth/login", data={"username": "admin@t.com", "password": "Passw0rd!x"}).json()["access_token"]}
    alice = register_and_login("alice@t.com")
    bob = register_and_login("bob@t.com")
    addr = client.post("/addresses", headers=alice, json={"address_line1": "1 Test St", "city": "Dubai"}).json()["address_id"]


def test_1_scenario_1_cash_on_delivery_enquiry_order_payment_check_invoice():
    """Scenario 1 (cash on delivery): enquiry -> order -> payment check -> invoice"""
    global CID, ORDER, db, o, oid, pend, s
    o = say(alice, "I need a laptop with a budget of 700")
    CID = o["conversation_id"]
    check("search tool used", tools(o) == ["search_products"], str(o))
    check("budget filter applied by the BACKEND (Pro Laptop from 800 is not offered)", "Student Laptop" in o["reply"] and "Pro Laptop" not in o["reply"], o["reply"])
    check("price comes from the catalogue", "AED 500.00" in o["reply"], o["reply"])
    o = say(alice, "option 1", CID)
    check("picked product -> details + cart + addresses", tools(o) == ["get_product_details", "add_to_cart", "list_my_addresses"], str(tools(o)))
    check("asks for the payment method", "card or cash on delivery" in o["reply"].lower(), o["reply"])
    o = say(alice, "cash on delivery please", CID)
    check("order summary prepared", tools(o) == ["prepare_order"] and "Reply yes to place the order" in o["reply"] and "AED 500.00" in o["reply"], o["reply"])
    check("NO order exists before confirmation", orders_count(alice) == 0)
    o = say(alice, "yes", CID)
    check("order placed after explicit yes", tools(o) == ["place_order"] and "ORD-" in o["reply"], o["reply"])
    ORDER = re.search(r"ORD-\d+", o["reply"]).group(0)
    check("order exists in the database, UNPAID", orders_count(alice) == 1 and client.get(f"/orders/{ORDER}", headers=alice).json()["payment_status"] == "UNPAID")
    o = say(alice, "I have paid already", CID)
    check("customer's word is NOT accepted as payment", tools(o) == ["check_payment_status"] and "not marked as paid" in o["reply"], o["reply"])
    check("order still UNPAID in the database", client.get(f"/orders/{ORDER}", headers=alice).json()["payment_status"] == "UNPAID")
    oid = client.get(f"/admin/orders?q={ORDER}", headers=staff).json()["items"][0]["order_id"]
    for s in ("CONFIRMED", "PROCESSING", "SHIPPED", "COMPLETED"):
        assert client.post(f"/admin/orders/{oid}/status", headers=staff, json={"new_status": s}).status_code == 200
    o = say(alice, f"please check payment for {ORDER}", CID)
    check("after real payment: invoice shown", tools(o) == ["check_payment_status", "get_invoice"] and "INV-000001" in o["reply"] and "confirmed" in o["reply"], o["reply"])
    with SessionLocal() as db:
        pend = db.get(AgentConversation, uuid.UUID(CID)).pending_order
    check("pending confirmation cleared after the order", pend is None, str(pend))


def test_2_scenario_1_card_payment_link_then_verification():
    """Scenario 1 (card): payment link, then verification"""
    global C2, ORDER2, amount, db, o, pay
    o = say(alice, "I want a phone")
    C2 = o["conversation_id"]
    say(alice, "the first one", C2)
    o = say(alice, "card", C2)
    check("summary for card order", "Payment: card" in o["reply"], o["reply"])
    check("total uses the shop's own rule (free shipping from 200): 300.00", "Total: AED 300.00" in o["reply"] and "Shipping: AED 0.00" in o["reply"], o["reply"])
    o = say(alice, "yes", C2)
    check("card order -> payment link given", tools(o) == ["place_order", "get_payment_link"] and "https://pay.example/test-checkout" in o["reply"], o["reply"])
    ORDER2 = re.search(r"ORD-\d+", o["reply"]).group(0)
    o = say(alice, "I paid", C2)
    check("card: customer claim is not enough", tools(o) == ["check_payment_status"] and "not marked as paid" in o["reply"], o["reply"])
    with SessionLocal() as db:   # what Stripe's verified webhook would do
        from app.models.payment import Payment
        pay = db.query(Payment).filter_by(provider="STRIPE").one()
        amount = int(pay.amount * 100); pay.provider_payment_id = "cs_test_fake_1"; db.commit()
        payment_service._mark_paid(db, {"id": "cs_test_fake_1", "payment_status": "paid", "amount_total": amount, "currency": "aed", "payment_intent": "pi_1"}); db.commit()
    o = say(alice, "check payment", C2)
    check("after the verified payment: invoice shown", "get_invoice" in tools(o) and "INV-000002" in o["reply"], o["reply"])


def test_3_scenario_2_complaint_warranty_ticket():
    """Scenario 2: complaint -> warranty -> ticket"""
    global C3, o, t
    o = say(alice, "My laptop is not charging. Is it under warranty?")
    C3 = o["conversation_id"]
    check("purchases + warranty tools used", tools(o) == ["list_my_purchases", "check_warranty"], str(tools(o)))
    check("warranty answer comes from stored records", "Student Laptop: Under warranty until" in o["reply"] and "Reply yes to create the ticket" in o["reply"], o["reply"])
    check("no ticket yet", client.get("/tickets", headers=alice).json()["total"] == 0)
    o = say(alice, "yes", C3)
    check("ticket created through the agent", tools(o) == ["create_support_ticket"] and "TKT-000001" in o["reply"] and "status is Open" in o["reply"], o["reply"])
    t = client.get("/tickets/TKT-000001", headers=alice).json()
    check("ticket is really in the database, linked to the laptop, with the customer's words", t["product_name"] == "Student Laptop" and "not charging" in t["description"], str(t)[:200])


def test_4_scenario_3_ticket_status():
    """Scenario 3: ticket status"""
    global o
    o = say(alice, "What is the status of my complaint?")
    check("single ticket found automatically", tools(o) == ["list_my_tickets", "get_ticket_status"] and "currently Open" in o["reply"], o["reply"])
    assert client.post("/admin/tickets/TKT-000001/status", headers=staff, json={"new_status": "ASSIGNED", "message": "Assigned to the repair team."}).status_code == 200
    o = say(alice, "any update on TKT-000001?")
    check("latest status + latest update from the database", "currently Assigned" in o["reply"] and "Assigned to the repair team." in o["reply"], o["reply"])
    o = say(bob, "what is the status of TKT-000001?")
    check("another customer gets nothing (and no leak)", "Ticket not found" in o["reply"] and "Student Laptop" not in o["reply"] and "wobbl" not in o["reply"], o["reply"])


def test_5_safety_a_misbehaving_model_cannot_break_the_rules():
    """Safety: a misbehaving model cannot break the rules"""
    global _, before, cid_c, cust, db, ok, out, out1, out2, phone_variant, r, t
    # 5a: prepare + place in the SAME turn
    assert client.post("/cart/items", headers=alice, json={"variant_id": client.get("/products/smart-phone").json()["variants"][0]["variant_id"], "quantity": 1}).status_code == 200
    before = orders_count(alice)
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="alice@t.com").one()
        out = agent.handle_message(db, cust, "buy it", None, llm=Scripted(call("prepare_order", shipping_address_id=addr, payment_method="COD"), call("place_order"), LLMReply(text="done")))
    check("5a: place_order in the same turn as the summary is refused", [t.status for t in out.tools_used] == ["SUCCESS", "FAILED"] and orders_count(alice) == before, str(out.tools_used))
    # 5b: place without any summary (new conversation)
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="alice@t.com").one()
        out = agent.handle_message(db, cust, "just do it", None, llm=Scripted(call("place_order"), LLMReply(text="ok")))
    check("5b: place_order with no summary is refused", out.tools_used[0].status == "FAILED" and orders_count(alice) == before)
    # 5c: cart changes between summary and confirmation
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="alice@t.com").one()
        out1 = agent.handle_message(db, cust, "summary please", None, llm=Scripted(call("prepare_order", shipping_address_id=addr, payment_method="COD"), LLMReply(text="Please confirm")))
        cid_c = str(out1.conversation_id)
    phone_variant = client.get("/products/smart-phone").json()["variants"][0]["variant_id"]
    assert client.post("/cart/items", headers=alice, json={"variant_id": phone_variant, "quantity": 1}).status_code == 200   # price/qty changes after the summary
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="alice@t.com").one()
        out2 = agent.handle_message(db, cust, "yes", uuid.UUID(cid_c), llm=Scripted(call("place_order"), LLMReply(text="ok")))
    check("5c: cart changed after the summary -> order refused", out2.tools_used[0].status == "FAILED" and orders_count(alice) == before, str(out2.tools_used))
    # 5d: the model tries to pass a customer id / an unknown tool / bad arguments
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        out = agent.handle_message(db, cust, "hack", None, llm=Scripted(
            call("list_my_purchases", customer_id=str(uuid.uuid4())), call("delete_everything"),
            call("get_ticket_status", ticket_number="TKT-000001; DROP TABLE"), call("get_ticket_status", ticket_number="TKT-000001"), LLMReply(text="x")))
    check("5d: extra customer_id argument rejected", out.tools_used[0].status == "FAILED")
    check("5d: unknown tool rejected (DENIED)", out.tools_used[1].status == "DENIED")
    check("5d: malformed argument rejected", out.tools_used[2].status == "FAILED")
    check("5d: someone else's ticket via the model: not found", out.tools_used[3].status == "FAILED")
    # 5e: a model stuck in a loop is stopped
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        out = agent.handle_message(db, cust, "loop", None, llm=Scripted(*[call("view_cart") for _ in range(20)]))
    check("5e: endless tool calls are cut off with a safe reply", len(out.tools_used) == settings.llm_max_tool_rounds and "could not finish" in out.reply, out.reply)
    # 5f: model provider crashes
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        try:
            agent.handle_message(db, cust, "hi", None, llm=Scripted(RuntimeError("provider exploded with secret sk-123")))
            ok = False
        except AIUnavailableError as e:
            ok = "sk-123" not in e.message and e.status_code == 503
    check("5f: provider crash -> safe 503 message, no secret leaked", ok)
    settings.llm_provider = "openai"
    r = client.post("/chat/messages", headers=bob, json={"message": "hello"})
    check("5g: unknown provider -> 503", r.status_code == 503, r.text)
    settings.llm_provider = "mock"


def test_6_conversations_privacy_validation_logs():
    """Conversations: privacy, validation, logs"""
    global db, kinds, l, logs, m, msgs, r, summary_ok
    check("no login -> 401", client.post("/chat/messages", json={"message": "hi"}).status_code == 401)
    check("empty message -> 422", client.post("/chat/messages", headers=bob, json={"message": ""}).status_code == 422)
    check("1001 characters -> 422", client.post("/chat/messages", headers=bob, json={"message": "x" * 1001}).status_code == 422)
    r = client.post("/chat/messages", headers=bob, json={"message": "hi", "conversation_id": CID})
    check("Bob cannot continue Alice's conversation (404)", r.status_code == 404, r.text)
    check("Bob cannot read Alice's conversation (404)", client.get(f"/chat/conversations/{CID}/messages", headers=bob).status_code == 404)
    msgs = client.get(f"/chat/conversations/{CID}/messages", headers=alice).json()
    check("Alice reads her chat: only user + assistant lines, in order", {m["role"] for m in msgs["items"]} == {"user", "assistant"} and msgs["items"][0]["content"].startswith("I need a laptop"), str(msgs["items"][:2]))
    with SessionLocal() as db:
        kinds = {r[0] for r in db.query(AgentMessage.role).all()}
        logs = db.query(AgentToolLog.tool_name, AgentToolLog.result_status).all()
        summary_ok = all("customer" not in (l.request_summary or {}) for l in db.query(AgentToolLog).all())
    check("tool messages are stored internally too", kinds == {"user", "assistant", "tool"})
    check("every tool call is logged with its status", ("place_order", "SUCCESS") in logs and ("place_order", "FAILED") in logs and ("delete_everything", "DENIED") in logs, str(sorted(set(logs))[:6]))
    check("help text for unrelated chatter", "What would you like to do" in say(bob, "hello there")["reply"])


def test_7_rate_limit():
    """Rate limit"""
    global _, carol, codes, r
    carol = register_and_login("carol@t.com")   # a fresh customer, so the count starts at zero
    settings.chat_messages_per_minute = 3
    codes = [client.post("/chat/messages", headers=carol, json={"message": "hello"}).status_code for _ in range(5)]
    check("first 3 allowed, then 429", codes == [200, 200, 200, 429, 429], str(codes))
    r = client.post("/chat/messages", headers=carol, json={"message": "hello"})
    check("429 message is friendly", "too fast" in r.json()["detail"], r.text)
    settings.chat_messages_per_minute = 1000
