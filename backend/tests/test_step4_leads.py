"""End-to-end check of Step 4 (leads) against the throwaway database (never the real one).

Converted from the step-by-step verification script. Each [N] section is one test; the sections run in order and share
the data created by the earlier ones (that is how a real customer journey works).
"""
import pytest

import os


import re


import uuid


from decimal import Decimal


from fastapi.testclient import TestClient  # noqa: E402


from app.ai.llm_client import LLMReply, ToolCall  # noqa: E402


from app.ai.orchestration import agent  # noqa: E402


from app.core.config import settings  # noqa: E402


from app.db.session import SessionLocal  # noqa: E402


from app.main import app  # noqa: E402


from app.models.agent_log import AgentToolLog  # noqa: E402


from app.models.customer import Customer  # noqa: E402


from app.models.lead import Lead, LeadInteraction  # noqa: E402


from app.models.order import Order  # noqa: E402


from app.models.product import Product, ProductVariant  # noqa: E402


from app.schemas.auth import StaffCreate  # noqa: E402


from app.services import auth_service  # noqa: E402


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
    def __init__(self, *steps):
        self.steps = list(steps)

    def generate(self, system, messages, tool_list):
        return self.steps.pop(0)


def call(name, **args):
    return LLMReply(tool_calls=[ToolCall(id=f"t_{uuid.uuid4().hex[:8]}", name=name, arguments=args)])


@pytest.fixture(scope="module", autouse=True)
def world(clean_db):
    _setup()
    yield


def check(label, cond, extra=""):
    assert cond, f"{label}  {extra}"


def _setup():
    """Seed data and log-ins this file needs."""
    global PID, a, addr, alice, b, bob, c, d, db, staff
    settings.chat_messages_per_minute = 1000














    # ---- seed
    with SessionLocal() as db:
        a = Product(product_name="Student Laptop", slug="student-laptop")
        b = Product(product_name="Pro Laptop", slug="pro-laptop")
        c = Product(product_name="Smart Phone", slug="smart-phone")
        d = Product(product_name="Old Radio", slug="old-radio", is_active=False)
        db.add_all([a, b, c, d]); db.flush()
        db.add_all([
            ProductVariant(product_id=a.product_id, sku="SL-1", variant_name="8GB", unit_price=Decimal("500.00"), stock_quantity=20),
            ProductVariant(product_id=b.product_id, sku="PL-1", variant_name="16GB", unit_price=Decimal("800.00"), stock_quantity=20),
            ProductVariant(product_id=c.product_id, sku="PH-1", variant_name="128GB", unit_price=Decimal("300.00"), stock_quantity=20),
        ])
        db.commit()
        PID = {"student": str(a.product_id), "pro": str(b.product_id), "phone": str(c.product_id), "radio": str(d.product_id)}
        auth_service.create_staff(db, StaffCreate(full_name="Ada Admin", email="admin@t.com", password="Passw0rd!x", role="ADMIN"))
    staff = {"Authorization": "Bearer " + client.post("/admin/auth/login", data={"username": "admin@t.com", "password": "Passw0rd!x"}).json()["access_token"]}
    alice = register_and_login("alice@t.com")
    bob = register_and_login("bob@t.com")
    addr = client.post("/addresses", headers=alice, json={"address_line1": "1 Test St", "city": "Dubai"}).json()["address_id"]


def test_1_customer_creates_a_lead():
    """Customer creates a lead"""
    global L1, db, r, row
    check("no login -> 401", client.post("/leads", json={"notes": "hello there"}).status_code == 401)
    r = client.post("/leads", headers=alice, json={"product_id": PID["student"], "notes": "Need it for college, budget 600"})
    L1 = r.json()
    check("created (201) with number LEAD-000001, NEW", r.status_code == 201 and L1["lead_number"] == "LEAD-000001" and L1["lead_status"] == "NEW", r.text)
    check("product name shown, source WEBSITE, wording kept", L1["product_name"] == "Student Laptop" and L1["source"] == "WEBSITE" and "college" in L1["interest_summary"])
    check("one first interaction recorded by CUSTOMER", len(L1["interactions"]) == 1 and L1["interactions"][0]["created_by"] == "CUSTOMER" and L1["interactions"][0]["interaction_type"] == "ENQUIRY")
    check("no order yet", L1["order_number"] is None)
    with SessionLocal() as db:
        row = db.query(Lead).filter_by(lead_number="LEAD-000001").one()
        check("contact details copied from the account (not typed by the client)", row.contact_email == "alice@t.com" and row.customer_id is not None)
    check("no product and no notes -> 422", client.post("/leads", headers=alice, json={}).status_code == 422)
    check("notes too short -> 422", client.post("/leads", headers=alice, json={"notes": "hi"}).status_code == 422)
    check("customer_id in the body is ignored/not accepted as identity", client.post("/leads", headers=alice, json={"notes": "something nice please", "customer_id": str(uuid.uuid4())}).json()["lead_number"] == "LEAD-000002")
    check("unknown product -> 404", client.post("/leads", headers=alice, json={"product_id": str(uuid.uuid4())}).status_code == 404)
    check("inactive product -> 404", client.post("/leads", headers=alice, json={"product_id": PID["radio"]}).status_code == 404)


def test_2_no_duplicate_leads():
    """No duplicate leads"""
    global db, r
    r = client.post("/leads", headers=alice, json={"product_id": PID["student"]})
    check("same product again -> 200 and the SAME lead", r.status_code == 200 and r.json()["lead_number"] == "LEAD-000001", r.text)
    check("no extra interaction when no new wording", len(r.json()["interactions"]) == 1)
    r = client.post("/leads", headers=alice, json={"product_id": PID["student"], "notes": "Also want a bag with it"})
    check("new wording is added to the existing lead", r.status_code == 200 and len(r.json()["interactions"]) == 2 and r.json()["lead_number"] == "LEAD-000001")
    r = client.post("/leads", headers=alice, json={"product_id": PID["student"], "notes": "Also want a bag with it"})
    check("a double click adds nothing", len(r.json()["interactions"]) == 2)
    r = client.post("/leads", headers=alice, json={"notes": "something nice please"})
    check("notes-only lead: same wording -> same lead", r.status_code == 200 and r.json()["lead_number"] == "LEAD-000002", r.text)
    r = client.post("/leads", headers=bob, json={"product_id": PID["student"]})
    check("another customer gets their own lead for the same product", r.status_code == 201 and r.json()["lead_number"] == "LEAD-000003", r.text)
    with SessionLocal() as db:
        check("3 leads in total", db.query(Lead).count() == 3)


def test_3_privacy_and_customer_follow_up():
    """Privacy and customer follow-up"""
    global i, mine, r
    mine = client.get("/leads", headers=alice).json()
    check("Alice lists only her 2 leads", mine["total"] == 2 and {i["lead_number"] for i in mine["items"]} == {"LEAD-000001", "LEAD-000002"}, str(mine))
    check("status filter works", client.get("/leads?lead_status=LOST", headers=alice).json()["total"] == 0)
    check("Bob cannot read Alice's lead (404)", client.get("/leads/LEAD-000001", headers=bob).status_code == 404)
    check("Bob cannot see her interactions (404)", client.get("/leads/LEAD-000001/interactions", headers=bob).status_code == 404)
    check("Bob cannot add to her lead (404)", client.post("/leads/LEAD-000001/interactions", headers=bob, json={"interaction_summary": "hello"}).status_code == 404)
    check("an unknown lead number looks the same (404)", client.get("/leads/LEAD-999999", headers=alice).status_code == 404)
    r = client.post("/leads/LEAD-000001/interactions", headers=alice, json={"interaction_type": "FOLLOW_UP", "interaction_summary": "Is it still in stock?"})
    check("Alice adds a follow-up", r.status_code == 200 and r.json()["interactions"][-1]["interaction_summary"] == "Is it still in stock?")
    check("customers cannot write system types (422)", client.post("/leads/LEAD-000001/interactions", headers=alice, json={"interaction_type": "STATUS_CHANGE", "interaction_summary": "hack"}).status_code == 422)
    check("invalid channel -> 422", client.post("/leads/LEAD-000001/interactions", headers=alice, json={"interaction_channel": "FAX", "interaction_summary": "hello"}).status_code == 422)
    check("interactions list oldest first", [i["interaction_summary"] for i in client.get("/leads/LEAD-000001/interactions", headers=alice).json()][-1] == "Is it still in stock?")


def test_4_staff_follow_up():
    """Staff follow-up"""
    global al, cust_view, d, i, r, texts
    check("customer token cannot use admin leads", client.get("/admin/leads", headers=alice).status_code in (401, 403))
    check("no token -> 401", client.get("/admin/leads").status_code == 401)
    al = client.get("/admin/leads", headers=staff).json()
    check("staff see all 3 leads, newest first", al["total"] == 3 and al["items"][0]["lead_number"] == "LEAD-000003", str(al))
    check("search by customer email-less words works (product name)", client.get("/admin/leads?q=student", headers=staff).json()["total"] == 2)
    check("filter by status", client.get("/admin/leads?lead_status=NEW", headers=staff).json()["total"] == 3)
    d = client.get("/admin/leads/LEAD-000001", headers=staff).json()
    check("staff detail shows the customer and contact", d["customer"]["email"] == "alice@t.com" and d["assigned_to"] is None, str(d)[:300])
    r = client.patch("/admin/leads/LEAD-000001", headers=staff, json={"new_status": "QUALIFIED", "note": "Called, serious buyer"})
    check("NEW -> QUALIFIED; assigned to the staff member", r.status_code == 200 and r.json()["lead_status"] == "QUALIFIED" and r.json()["assigned_to"] == "Ada Admin", r.text)
    check("the change is in the history, by the staff member", r.json()["interactions"][-1]["created_by"] == "STAFF:Ada Admin" and "Called" in r.json()["interactions"][-1]["interaction_summary"])
    check("QUALIFIED -> NEW is refused (409)", client.patch("/admin/leads/LEAD-000001", headers=staff, json={"new_status": "NEW"}).status_code == 409)
    check("CONVERTED cannot be set by hand (422)", client.patch("/admin/leads/LEAD-000001", headers=staff, json={"new_status": "CONVERTED"}).status_code == 422)
    check("unknown lead -> 404", client.patch("/admin/leads/LEAD-999999", headers=staff, json={"new_status": "LOST"}).status_code == 404)
    r = client.post("/admin/leads/LEAD-000001/interactions", headers=staff, json={"interaction_type": "NOTE", "interaction_channel": "PHONE", "interaction_summary": "PRIVATE: customer sounds unsure about price"})
    check("staff add a private note", r.status_code == 200 and r.json()["interactions"][-1]["interaction_type"] == "NOTE")
    r = client.post("/admin/leads/LEAD-000001/interactions", headers=staff, json={"interaction_type": "RECOMMENDATION", "interaction_channel": "EMAIL", "interaction_summary": "Suggested the 16GB model"})
    check("staff add a recommendation", r.status_code == 200)
    cust_view = client.get("/leads/LEAD-000001", headers=alice).json()
    texts = " ".join(i["interaction_summary"] for i in cust_view["interactions"])
    check("customer does NOT see the private note", "PRIVATE" not in texts)
    check("customer sees the recommendation, but the staff name is hidden", "Suggested the 16GB" in texts and all("Ada" not in (i["created_by"] or "") for i in cust_view["interactions"]) and any(i["created_by"] == "Sales team" for i in cust_view["interactions"]))
    check("staff DO see the note and the name", "PRIVATE" in str(client.get("/admin/leads/LEAD-000001", headers=staff).json()) and "STAFF:Ada Admin" in str(client.get("/admin/leads/LEAD-000001", headers=staff).json()))


def test_5_lost_and_reopening():
    """LOST and reopening"""
    global r
    check("LEAD-000003 (Bob) -> LOST", client.patch("/admin/leads/LEAD-000003", headers=staff, json={"new_status": "LOST"}).json()["lead_status"] == "LOST")
    r = client.post("/leads", headers=bob, json={"product_id": PID["student"]})
    check("a LOST lead is not reused: a new lead is created", r.status_code == 201 and r.json()["lead_number"] == "LEAD-000004", r.text)
    check("LEAD-000002 (Alice) -> LOST by staff", client.patch("/admin/leads/LEAD-000002", headers=staff, json={"new_status": "LOST"}).status_code == 200)
    r = client.post("/leads/LEAD-000002/interactions", headers=alice, json={"interaction_summary": "I am interested again"})
    check("customer follow-up reopens a LOST lead to NEW", r.status_code == 200 and r.json()["lead_status"] == "NEW", r.text)


def test_6_lead_order_converted():
    """Lead -> order (CONVERTED)"""
    global ORDER, db, i, l1, order, phone_variant, r, variant
    # Alice has open leads: LEAD-000001 (student laptop, QUALIFIED), LEAD-000002 (no product).  Add a LOST one for the phone.
    client.post("/leads", headers=alice, json={"product_id": PID["pro"]})  # LEAD-000005, stays open, she will NOT order it
    client.post("/leads", headers=alice, json={"product_id": PID["phone"]})  # LEAD-000006
    client.patch("/admin/leads/LEAD-000006", headers=staff, json={"new_status": "LOST"})
    with SessionLocal() as db:
        variant = db.query(ProductVariant).filter_by(sku="SL-1").one().variant_id
        phone_variant = db.query(ProductVariant).filter_by(sku="PH-1").one().variant_id
    client.post("/cart/items", headers=alice, json={"variant_id": str(variant), "quantity": 1})
    client.post("/cart/items", headers=alice, json={"variant_id": str(phone_variant), "quantity": 1})
    r = client.post("/orders", headers=alice, json={"shipping_address_id": addr, "payment_method": "COD"})
    check("order placed", r.status_code == 201, r.text)
    ORDER = r.json()["order_number"]
    l1 = client.get("/leads/LEAD-000001", headers=alice).json()
    check("the lead for an ordered product became CONVERTED and shows the order", l1["lead_status"] == "CONVERTED" and l1["order_number"] == ORDER, str(l1)[:300])
    check("an ORDER_PLACED line is in its history", any(i["interaction_type"] == "ORDER_PLACED" and ORDER in i["interaction_summary"] for i in l1["interactions"]))
    check("a lead for a product NOT ordered stays open", client.get("/leads/LEAD-000005", headers=alice).json()["lead_status"] == "NEW")
    check("a LOST lead is not converted by an order", client.get("/leads/LEAD-000006", headers=alice).json()["lead_status"] == "LOST")
    check("a no-product lead is not touched", client.get("/leads/LEAD-000002", headers=alice).json()["lead_status"] == "NEW")
    with SessionLocal() as db:
        order = db.query(Order).filter_by(order_number=ORDER).one()
        check("orders.lead_id points to the lead", order.lead_id is not None and db.get(Lead, order.lead_id).lead_number == "LEAD-000001")
    check("staff cannot change a CONVERTED lead (409)", client.patch("/admin/leads/LEAD-000001", headers=staff, json={"new_status": "LOST"}).status_code == 409)


def test_7_the_ai_assistant_records_interest_mock_model():
    """The AI assistant records interest (mock model)"""
    global CID, LEAD, _, carol, db, lc, logs, n_before, o, s
    carol = register_and_login("carol@t.com")
    o = say(carol, "I need a laptop with a budget of 900")
    CID = o["conversation_id"]
    check("search offered options", tools(o) == ["search_products"] and "Pro Laptop" in o["reply"], o["reply"])
    o = say(carol, "option 2 looks good but maybe later", CID) if "2. " in o["reply"] else say(carol, "option 1 looks good but maybe later", CID)
    check("save_interest tool used (not add_to_cart)", tools(o) == ["save_interest"], str(tools(o)) + o["reply"])
    check("reply carries the lead number and says it is NOT an order", re.search(r"LEAD-\d+", o["reply"]) and "not an order" in o["reply"], o["reply"])
    LEAD = re.search(r"LEAD-\d+", o["reply"]).group(0)
    lc = client.get(f"/leads/{LEAD}", headers=carol).json()
    check("lead stored for Carol with the product, source AI_ASSISTANT", lc["product_name"] in ("Student Laptop", "Pro Laptop") and lc["source"] == "AI_ASSISTANT", str(lc))
    check("first interaction: by AI_ASSISTANT through CHAT", lc["interactions"][0]["created_by"] == "AI_ASSISTANT" and lc["interactions"][0]["interaction_channel"] == "CHAT")
    check("no order and nothing in the cart", client.get("/orders", headers=carol).json()["total"] == 0 and client.get("/cart", headers=carol).json()["item_count"] == 0)
    o = say(carol, "remind me later about it, let me think", CID)
    check("the same interest again does not create a second lead", tools(o) == ["save_interest"] and client.get("/leads", headers=carol).json()["total"] == 2, str(client.get("/leads", headers=carol).json()["total"]) + o["reply"])
    o = say(carol, "not now, call me next week about the phone deals")
    check("interest without a product is saved too", tools(o) == ["save_interest"] and "LEAD-" in o["reply"], o["reply"])
    with SessionLocal() as db:
        logs = db.query(AgentToolLog.tool_name, AgentToolLog.result_status).filter_by(tool_name="save_interest").all()
    check("tool calls are logged as SUCCESS", len(logs) >= 3 and all(s == "SUCCESS" for _, s in logs), str(logs))
    n_before = client.get("/leads", headers=carol).json()["total"]
    o = say(carol, "I want to buy a phone, my budget is 400")
    check("an ordinary buying message does NOT create a lead", tools(o) == ["search_products"] and client.get("/leads", headers=carol).json()["total"] == n_before)


def test_8_misbehaving_model_cannot_abuse_the_tool():
    """Misbehaving model cannot abuse the tool"""
    global after, before, cust, db, inactive_failed, out
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        before = db.query(Lead).count()
        out = agent.handle_message(db, cust, "x", None, llm=Scripted(call("save_interest", notes="sneaky lead here", customer_id=str(uuid.uuid4())), LLMReply(text="ok")))
    check("an extra customer_id argument is rejected", out.tools_used[0].status == "FAILED")
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        out = agent.handle_message(db, cust, "x", None, llm=Scripted(call("save_interest", notes="sneaky lead here", product_slug="no-such-product"), LLMReply(text="ok")))
    check("an invented product slug fails", out.tools_used[0].status == "FAILED")
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        out = agent.handle_message(db, cust, "x", None, llm=Scripted(call("save_interest", notes="ab"), LLMReply(text="ok")))
    check("too-short notes are rejected", out.tools_used[0].status == "FAILED")
    with SessionLocal() as db:
        cust = db.query(Customer).filter_by(email="bob@t.com").one()
        out = agent.handle_message(db, cust, "x", None, llm=Scripted(call("save_interest", product_slug="old-radio", notes="the old radio please"), LLMReply(text="ok")))
        inactive_failed = out.tools_used[0].status == "FAILED"
        after = db.query(Lead).count()
    check("a product that is switched off cannot be saved as interest", inactive_failed)
    check("no lead was created by any of the failed calls", after == before, f"{before} -> {after}")
