"""Step 7: the assistant's list_my_orders tool ("my last order").

Proves: newest first, only the logged-in customer's orders, limits enforced, no way to pass a customer id.
Uses the real services and the throwaway database; no AI model is involved (the tool is called directly).
"""
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.ai.tools.executor import ToolContext, run_tool
from app.ai.tools.definitions import tool_schemas
from app.db.session import SessionLocal
from app.main import app
from app.models.customer import Customer
from app.models.product import Product, ProductVariant
from app.repositories import agent_repo

client = TestClient(app)


def _register(email):
    assert client.post("/auth/register", json={"first_name": "T", "last_name": email[:1], "email": email, "password": "Passw0rd!x"}).status_code == 201
    token = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _order(headers, variant_id, address_id, method="COD"):
    assert client.post("/cart/items", headers=headers, json={"variant_id": variant_id, "quantity": 1}).status_code == 200
    r = client.post("/orders", headers=headers, json={"shipping_address_id": address_id, "payment_method": method})
    assert r.status_code == 201, r.text
    return r.json()["order_number"]


@pytest.fixture(scope="module")
def world(clean_db):
    with SessionLocal() as db:
        p = Product(product_name="Lamp", slug="lamp")
        db.add(p)
        db.flush()
        v = ProductVariant(product_id=p.product_id, sku="LMP-1", variant_name="Std", unit_price=Decimal("50.00"), stock_quantity=50)
        db.add(v)
        db.commit()
        variant_id = str(v.variant_id)
    alice, bob = _register("alice7@t.com"), _register("bob7@t.com")
    addr = {}
    for name, h in (("alice", alice), ("bob", bob)):
        addr[name] = client.post("/addresses", headers=h, json={"address_line1": "1 St", "city": "Dubai"}).json()["address_id"]
    a1 = _order(alice, variant_id, addr["alice"], "COD")
    a2 = _order(alice, variant_id, addr["alice"], "CARD")
    b1 = _order(bob, variant_id, addr["bob"], "COD")
    return {"alice": "alice7@t.com", "bob": "bob7@t.com", "a1": a1, "a2": a2, "b1": b1}


def _call(email, args):
    with SessionLocal() as db:
        customer = db.query(Customer).filter(Customer.email == email).one()
        conv = agent_repo.create_conversation(db, customer.customer_id)
        db.commit()
        ctx = ToolContext(db=db, customer=customer, conversation=conv, user_seq=1)
        return run_tool(ctx, "list_my_orders", args)


def test_1_newest_first_and_only_my_orders(world):
    result, status, _ = _call(world["alice"], {})
    assert status == "SUCCESS"
    assert result["total_orders"] == 2
    assert [o["order_number"] for o in result["orders"]] == [world["a2"], world["a1"]]  # newest first
    assert world["b1"] not in str(result)  # bob's order never appears
    first = result["orders"][0]
    assert first["payment_status"] == "UNPAID" and first["payment_method"] == "CARD" and first["grand_total"] == "65.00"  # 50.00 item + 15.00 shipping (free only from 200)
    assert first["currency"] == "AED" and first["item_count"] == 1


def test_2_another_customer_sees_only_theirs(world):
    result, status, _ = _call(world["bob"], {})
    assert status == "SUCCESS" and [o["order_number"] for o in result["orders"]] == [world["b1"]]
    assert world["a1"] not in str(result) and world["a2"] not in str(result)


def test_3_limit_is_applied_but_total_is_honest(world):
    result, status, _ = _call(world["alice"], {"limit": 1})
    assert status == "SUCCESS" and len(result["orders"]) == 1 and result["total_orders"] == 2
    assert result["orders"][0]["order_number"] == world["a2"]


def test_4_model_cannot_choose_whose_orders(world):
    for bad in ({"customer_id": str(uuid.uuid4())}, {"email": "bob7@t.com"}, {"limit": 99}, {"limit": 0}):
        _, status, _ = _call(world["alice"], bad)
        assert status != "SUCCESS", f"{bad} should have been rejected"


def test_5_customer_with_no_orders_gets_an_empty_list(world):
    _register("carol7@t.com")
    result, status, _ = _call("carol7@t.com", {})
    assert status == "SUCCESS" and result == {"total_orders": 0, "orders": []}


def test_6_tool_is_in_the_allow_list():
    names = [t["name"] for t in tool_schemas()]
    assert "list_my_orders" in names and len(names) == 19
