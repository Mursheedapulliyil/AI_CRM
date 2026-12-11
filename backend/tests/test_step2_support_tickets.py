"""End-to-end check of Step 2 (tickets) against the throwaway database (never the real one).

Converted from the step-by-step verification script. Each [N] section is one test; the sections run in order and share
the data created by the earlier ones (that is how a real customer journey works).
"""
import pytest

import datetime as dt


import os


import sys


import uuid


from decimal import Decimal


from fastapi.testclient import TestClient  # noqa: E402


from app.db.session import SessionLocal  # noqa: E402


from app.main import app  # noqa: E402


from app.models.product import Product, ProductVariant  # noqa: E402


from app.models.warranty_record import WarrantyRecord  # noqa: E402


from app.schemas.auth import StaffCreate  # noqa: E402


from app.services import auth_service  # noqa: E402


client = TestClient(app)


def register_and_login(email):
    assert client.post("/auth/register", json={"first_name": "Test", "last_name": email[:1], "email": email, "password": "Passw0rd!x"}).status_code == 201
    t = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def staff_login(email):
    t = client.post("/admin/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def buy_and_pay(headers, variant, qty, admin):
    """Place a COD order and walk it to COMPLETED so the customer owns purchased units."""
    addr = client.post("/addresses", headers=headers, json={"address_line1": "1 Test St", "city": "Dubai"}).json()["address_id"]
    assert client.post("/cart/items", headers=headers, json={"variant_id": variant, "quantity": qty}).status_code == 200
    order = client.post("/orders", headers=headers, json={"shipping_address_id": addr, "payment_method": "COD"}).json()
    oid = client.get(f"/admin/orders?q={order['order_number']}", headers=admin).json()["items"][0]["order_id"]
    for s in ("CONFIRMED", "PROCESSING", "SHIPPED", "COMPLETED"):
        assert client.post(f"/admin/orders/{oid}/status", headers=admin, json={"new_status": s}).status_code == 200
    return order["order_number"]


@pytest.fixture(scope="module", autouse=True)
def world(clean_db):
    _setup()
    yield


def check(label, cond, extra=""):
    assert cond, f"{label}  {extra}"


def _setup():
    """Seed data and log-ins this file needs."""
    global A1, A2, VAR, a_units, admin, alice, b_unit, bob, db, p, support, v
    # ---- seed
    with SessionLocal() as db:
        p = Product(product_name="Laptop Stand", slug="laptop-stand")
        db.add(p); db.flush()
        v = ProductVariant(product_id=p.product_id, sku="STAND-1", unit_price=Decimal("250.00"), stock_quantity=50)
        db.add(v); db.commit()
        VAR = str(v.variant_id)
        auth_service.create_staff(db, StaffCreate(full_name="Ada Admin", email="admin@t.com", password="Passw0rd!x", role="ADMIN"))
        auth_service.create_staff(db, StaffCreate(full_name="Sam Support", email="support@t.com", password="Passw0rd!x", role="SUPPORT"))
    admin = staff_login("admin@t.com")
    support = staff_login("support@t.com")
    alice = register_and_login("alice@t.com")
    bob = register_and_login("bob@t.com")
    buy_and_pay(alice, VAR, 2, admin)   # Alice owns 2 units
    buy_and_pay(bob, VAR, 1, admin)     # Bob owns 1 unit
    a_units = client.get("/customers/me/purchases", headers=alice).json()["items"]
    b_unit = client.get("/customers/me/purchases", headers=bob).json()["items"][0]["purchased_product_id"]
    A1, A2 = a_units[0]["purchased_product_id"], a_units[1]["purchased_product_id"]


def test_1_scenario_2_complaint_ticket():
    """Scenario 2: complaint -> ticket"""
    global TN, body, m, r, t
    body = {"purchased_product_id": A1, "subject": "Laptop stand wobbles", "description": "One leg is loose since the first day.", "category": "DEFECT"}
    r = client.post("/tickets", headers=alice, json=body)
    check("created with 201", r.status_code == 201, r.text)
    t = r.json()
    check("ticket number TKT-000001", t["ticket_number"] == "TKT-000001", t["ticket_number"])
    check("initial status OPEN", t["ticket_status"] == "OPEN")
    check("linked product + order", t["product_name"] == "Laptop Stand" and t["order_number"] is not None and t["warranty_number"] is not None)
    check("one update: created", len(t["updates"]) == 1 and t["updates"][0]["new_status"] == "OPEN" and t["updates"][0]["updated_by"] == "You")
    check("2 messages in order: customer, then system warranty note", [m["sender_type"] for m in t["messages"]] == ["CUSTOMER", "SYSTEM"], str([m["sender_type"] for m in t["messages"]]))
    check("warranty note stored", "Under warranty until" in t["messages"][1]["message_text"], t["messages"][1]["message_text"])
    TN = t["ticket_number"]


def test_2_retry_double_click_does_not_create_a_second_ticket():
    """Retry / double click does not create a second ticket"""
    global r
    r = client.post("/tickets", headers=alice, json=body)
    check("same complaint again -> 200 + same ticket", r.status_code == 200 and r.json()["ticket_number"] == TN, r.text[:150])
    check("still exactly 1 ticket", client.get("/tickets", headers=alice).json()["total"] == 1)
    r = client.post("/tickets", headers=alice, json=dict(body, description="A different problem: the base is cracked."))
    check("a different complaint -> new ticket", r.status_code == 201 and r.json()["ticket_number"] == "TKT-000002", r.text[:150])


def test_3_validation_and_ownership():
    """Validation and ownership"""
    global r
    check("short description -> 422", client.post("/tickets", headers=alice, json=dict(body, description="bad")).status_code == 422)
    check("bad category -> 422", client.post("/tickets", headers=alice, json=dict(body, category="NONSENSE", subject="another subject")).status_code == 422)
    check("another customer's purchase -> 404", client.post("/tickets", headers=alice, json=dict(body, purchased_product_id=b_unit, subject="steal")).status_code == 404)
    check("unknown purchase -> 404", client.post("/tickets", headers=alice, json=dict(body, purchased_product_id=str(uuid.uuid4()), subject="x ghost")).status_code == 404)
    check("no login -> 401", client.post("/tickets", json=body).status_code == 401)
    r = client.post("/tickets", headers=alice, json={"subject": "General question", "description": "I lost my invoice, can you help?"})
    check("ticket without a purchase is allowed", r.status_code == 201 and r.json()["product_name"] is None, r.text[:150])


def test_4_bob_cannot_see_alice_s_tickets():
    """Bob cannot see Alice's tickets"""
    check("Bob GET -> 404", client.get(f"/tickets/{TN}", headers=bob).status_code == 404)
    check("Bob updates -> 404", client.get(f"/tickets/{TN}/updates", headers=bob).status_code == 404)
    check("Bob reply -> 404", client.post(f"/tickets/{TN}/messages", headers=bob, json={"message_text": "hi"}).status_code == 404)
    check("Bob list empty", client.get("/tickets", headers=bob).json()["total"] == 0)
    check("customer cannot use staff API (403/401)", client.get("/admin/tickets", headers=alice).status_code in (401, 403))


def test_5_staff_works_the_ticket():
    """Staff works the ticket"""
    global m, r
    check("support sees all tickets", client.get("/admin/tickets", headers=support).json()["total"] == 3)
    check("search by customer email", client.get("/admin/tickets?q=alice@t.com", headers=support).json()["total"] == 3)
    check("filter by status OPEN", client.get("/admin/tickets?ticket_status=OPEN", headers=support).json()["total"] == 3)
    check("OPEN -> RESOLVED not allowed (409)", client.post(f"/admin/tickets/{TN}/status", headers=support, json={"new_status": "RESOLVED"}).status_code == 409)
    r = client.post(f"/admin/tickets/{TN}/status", headers=support, json={"new_status": "ASSIGNED", "message": "Assigned to our repair team."})
    check("ASSIGNED, assigned to the acting staff member", r.status_code == 200 and r.json()["assigned_to"] == "Sam Support", r.text[:200])
    check("IN_PROGRESS", client.post(f"/admin/tickets/{TN}/status", headers=support, json={"new_status": "IN_PROGRESS"}).status_code == 200)
    r = client.post(f"/admin/tickets/{TN}/messages", headers=support, json={"message_text": "Customer is a repeat buyer - be generous.", "is_internal": True})
    check("internal note saved", r.status_code == 200 and any(m["is_internal"] for m in r.json()["messages"]))
    r = client.post(f"/admin/tickets/{TN}/messages", headers=support, json={"message_text": "Could you send a photo of the loose leg?"})
    check("public reply saved", r.status_code == 200)
    r = client.post(f"/admin/tickets/{TN}/status", headers=support, json={"new_status": "WAITING_FOR_CUSTOMER", "message": "Waiting for your photo."})
    check("WAITING_FOR_CUSTOMER", r.status_code == 200 and r.json()["ticket_status"] == "WAITING_FOR_CUSTOMER")


def test_6_scenario_3_customer_follows_up():
    """Scenario 3: customer follows up"""
    global d, m, r, u
    r = client.get(f"/tickets/{TN}", headers=alice)
    d = r.json()
    check("latest status shown", d["ticket_status"] == "WAITING_FOR_CUSTOMER")
    check("history oldest-first ends with the latest", [u["new_status"] for u in d["updates"]] == ["OPEN", "ASSIGNED", "IN_PROGRESS", "WAITING_FOR_CUSTOMER"], str([u["new_status"] for u in d["updates"]]))
    check("staff updates show 'Support team', not the staff name", d["updates"][1]["updated_by"] == "Support team" and "Sam" not in r.text)
    check("customer does NOT see the internal note", not any("repeat buyer" in m["message_text"] for m in d["messages"]))
    check("customer sees the public reply", any("photo" in m["message_text"] for m in d["messages"]))
    check("staff DOES see the internal note", any("repeat buyer" in m["message_text"] for m in client.get(f"/admin/tickets/{TN}", headers=support).json()["messages"]))
    check("updates endpoint works", len(client.get(f"/tickets/{TN}/updates", headers=alice).json()) == 4)
    check("list filter by status", client.get("/tickets?ticket_status=WAITING_FOR_CUSTOMER", headers=alice).json()["total"] == 1)
    check("unknown ticket number -> 404", client.get("/tickets/TKT-999999", headers=alice).status_code == 404)


def test_7_customer_reply_moves_the_ticket_along():
    """Customer reply moves the ticket along"""
    global r
    r = client.post(f"/tickets/{TN}/messages", headers=alice, json={"message_text": "Here is the photo (sent by email)."})
    check("reply -> back to IN_PROGRESS automatically", r.status_code == 200 and r.json()["ticket_status"] == "IN_PROGRESS", r.text[:200])
    r = client.post(f"/admin/tickets/{TN}/status", headers=support, json={"new_status": "RESOLVED", "message": "Replacement leg sent."})
    check("RESOLVED has resolved_at", r.status_code == 200 and r.json()["resolved_at"] is not None)
    r = client.post(f"/tickets/{TN}/messages", headers=alice, json={"message_text": "It still wobbles after the repair."})
    check("customer reply reopens a RESOLVED ticket", r.json()["ticket_status"] == "OPEN" and r.json()["resolved_at"] is None, r.text[:200])


def test_8_closing():
    """Closing"""
    global s
    for s in ("IN_PROGRESS", "RESOLVED", "CLOSED"):
        assert client.post(f"/admin/tickets/{TN}/status", headers=admin, json={"new_status": s}).status_code == 200
    check("CLOSED", client.get(f"/tickets/{TN}", headers=alice).json()["ticket_status"] == "CLOSED")
    check("customer reply to a closed ticket -> 409", client.post(f"/tickets/{TN}/messages", headers=alice, json={"message_text": "hello?"}).status_code == 409)
    check("staff reply to a closed ticket -> 409", client.post(f"/admin/tickets/{TN}/messages", headers=admin, json={"message_text": "x"}).status_code == 409)
    check("CLOSED -> anything -> 409", client.post(f"/admin/tickets/{TN}/status", headers=admin, json={"new_status": "OPEN"}).status_code == 409)
    check("a closed ticket allows an identical new complaint", client.post("/tickets", headers=alice, json=body).status_code == 201)


def test_9_expired_warranty_still_gets_a_ticket_and_says_so():
    """Expired warranty still gets a ticket (and says so)"""
    global db, m, r, w
    with SessionLocal() as db:
        w = db.query(WarrantyRecord).filter_by(purchased_product_id=uuid.UUID(A2)).one()
        w.warranty_start_date = dt.date.today() - dt.timedelta(days=800); w.warranty_end_date = dt.date.today() - dt.timedelta(days=100)
        db.commit()
    r = client.post("/tickets", headers=alice, json={"purchased_product_id": A2, "subject": "Stand cracked", "description": "The base cracked in two places."})
    check("ticket created even though warranty expired", r.status_code == 201, r.text[:150])
    check("note records 'expired'", any("expired" in m["message_text"] for m in r.json()["messages"]), str(r.json()["messages"]))
