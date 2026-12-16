"""Step 11: the SALES staff role, and who may do what.

Admin: everything.  Support: orders (change) + tickets.  Sales: leads + look at orders and products.
Runs against the throwaway database only (see conftest.py).
"""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.main import app
from app.models.product import Product, ProductVariant
from app.models.staff_user import StaffUser
from app.schemas.auth import StaffCreate
from app.services import auth_service

client = TestClient(app)
PASSWORD = "Passw0rd!x"


def login(path, email):
    token = client.post(path, data={"username": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def world(clean_db):
    with SessionLocal() as db:
        product = Product(product_name="Role Test Laptop", slug="role-test-laptop")
        db.add(product)
        db.flush()
        variant = ProductVariant(product_id=product.product_id, sku="ROLE-1", unit_price=Decimal("1000.00"), stock_quantity=50)
        db.add(variant)
        db.commit()
        data = {"product_id": str(product.product_id), "variant_id": str(variant.variant_id)}
        for name, email, role in [("Ada Admin", "admin@t.com", "ADMIN"), ("Sam Support", "support@t.com", "SUPPORT"), ("Sia Sales", "sales@t.com", "SALES")]:
            auth_service.create_staff(db, StaffCreate(full_name=name, email=email, password=PASSWORD, role=role))

    data["admin"] = login("/admin/auth/login", "admin@t.com")
    data["support"] = login("/admin/auth/login", "support@t.com")
    data["sales"] = login("/admin/auth/login", "sales@t.com")

    # a customer with an order, a ticket and a lead
    assert client.post("/auth/register", json={"first_name": "Cora", "email": "cora@t.com", "password": PASSWORD}).status_code == 201
    customer = login("/auth/login", "cora@t.com")
    address = client.post("/addresses", headers=customer, json={"address_line1": "1 Test St", "city": "Dubai"}).json()["address_id"]
    client.post("/cart/items", headers=customer, json={"variant_id": data["variant_id"], "quantity": 1})
    order = client.post("/orders", headers=customer, json={"shipping_address_id": address, "payment_method": "COD"}).json()
    data["order_id"] = client.get(f"/admin/orders?q={order['order_number']}", headers=data["admin"]).json()["items"][0]["order_id"]
    data["ticket"] = client.post("/tickets", headers=customer, json={"subject": "Screen problem", "description": "The screen flickers a lot."}).json()["ticket_number"]
    data["lead"] = client.post("/leads", headers=customer, json={"product_id": data["product_id"], "notes": "Interested, budget 1000"}).json()["lead_number"]
    return data


def test_sales_account_can_be_created_and_logs_in(world):
    me = client.get("/admin/auth/me", headers=world["sales"])
    assert me.status_code == 200 and me.json()["role"] == "SALES"


def test_only_admin_creates_staff_and_unknown_role_is_rejected(world):
    body = {"full_name": "Sid Sales", "email": "sid@t.com", "password": PASSWORD, "role": "SALES"}
    assert client.post("/admin/staff", headers=world["sales"], json=body).status_code == 403
    assert client.post("/admin/staff", headers=world["admin"], json=body).status_code == 201
    assert client.post("/admin/staff", headers=world["admin"], json={**body, "email": "x@t.com", "role": "BOSS"}).status_code == 422


def test_database_accepts_sales_but_still_rejects_other_roles(world):
    # the check constraint itself (not just the API) knows the three roles
    from sqlalchemy.exc import IntegrityError

    with SessionLocal() as db:
        db.add(StaffUser(full_name="Bad", email="bad@t.com", password_hash="x", role="BOSS"))
        with pytest.raises(IntegrityError):
            db.commit()


def test_sales_can_work_leads(world):
    lead, sales = world["lead"], world["sales"]
    assert client.get("/admin/leads", headers=sales).status_code == 200
    assert client.get(f"/admin/leads/{lead}", headers=sales).status_code == 200
    r = client.post(f"/admin/leads/{lead}/interactions", headers=sales, json={"interaction_type": "FOLLOW_UP", "interaction_channel": "PHONE", "interaction_summary": "Called the customer"})
    assert r.status_code == 200
    r = client.patch(f"/admin/leads/{lead}", headers=sales, json={"new_status": "QUALIFIED"})
    assert r.status_code == 200 and r.json()["lead_status"] == "QUALIFIED" and r.json()["assigned_to"] == "Sia Sales"


def test_support_cannot_touch_leads(world):
    lead, support = world["lead"], world["support"]
    assert client.get("/admin/leads", headers=support).status_code == 403
    assert client.get(f"/admin/leads/{lead}", headers=support).status_code == 403
    assert client.patch(f"/admin/leads/{lead}", headers=support, json={"new_status": "LOST"}).status_code == 403
    r = client.post(f"/admin/leads/{lead}/interactions", headers=support, json={"interaction_summary": "hello"})
    assert r.status_code == 403


def test_sales_cannot_touch_tickets(world):
    ticket, sales = world["ticket"], world["sales"]
    assert client.get("/admin/tickets", headers=sales).status_code == 403
    assert client.get(f"/admin/tickets/{ticket}", headers=sales).status_code == 403
    assert client.post(f"/admin/tickets/{ticket}/messages", headers=sales, json={"message_text": "hi"}).status_code == 403
    assert client.post(f"/admin/tickets/{ticket}/status", headers=sales, json={"new_status": "IN_PROGRESS"}).status_code == 403


def test_support_still_handles_tickets(world):
    ticket, support = world["ticket"], world["support"]
    assert client.get("/admin/tickets", headers=support).status_code == 200
    assert client.post(f"/admin/tickets/{ticket}/messages", headers=support, json={"message_text": "We are looking at it"}).status_code == 200
    assert client.post(f"/admin/tickets/{ticket}/status", headers=support, json={"new_status": "IN_PROGRESS"}).status_code == 200


def test_sales_can_look_at_orders_but_not_change_them(world):
    sales, oid = world["sales"], world["order_id"]
    assert client.get("/admin/orders", headers=sales).status_code == 200
    assert client.get(f"/admin/orders/{oid}", headers=sales).status_code == 200
    assert client.post(f"/admin/orders/{oid}/status", headers=sales, json={"new_status": "CONFIRMED"}).status_code == 403
    # and nothing changed
    assert client.get(f"/admin/orders/{oid}", headers=world["admin"]).json()["order_status"] == "PENDING_CONFIRMATION"


def test_support_and_admin_can_change_orders(world):
    oid = world["order_id"]
    assert client.post(f"/admin/orders/{oid}/status", headers=world["support"], json={"new_status": "CONFIRMED"}).status_code == 200
    assert client.post(f"/admin/orders/{oid}/status", headers=world["admin"], json={"new_status": "PROCESSING"}).status_code == 200


def test_sales_sees_catalogue_read_only(world):
    sales, pid, vid = world["sales"], world["product_id"], world["variant_id"]
    assert client.get("/admin/products", headers=sales).status_code == 200
    assert client.get(f"/admin/products/{pid}", headers=sales).status_code == 200
    assert client.get(f"/admin/variants/{vid}/stock/history", headers=sales).status_code == 200
    assert client.post(f"/admin/variants/{vid}/stock", headers=sales, json={"quantity_change": 5}).status_code == 403
    assert client.patch(f"/admin/variants/{vid}", headers=sales, json={"unit_price": "1.00"}).status_code == 403
    assert client.post("/admin/products", headers=sales, json={"product_name": "X", "variants": [{"sku": "X-1", "unit_price": "1.00"}]}).status_code == 403


def test_admin_can_do_everything(world):
    admin = world["admin"]
    assert client.get("/admin/leads", headers=admin).status_code == 200
    assert client.get("/admin/tickets", headers=admin).status_code == 200
    assert client.get("/admin/orders", headers=admin).status_code == 200


def test_role_is_read_from_the_database_not_the_token(world):
    """Change a Sales person into Support: the SAME token loses leads and gains tickets at once."""
    sid = client.post("/admin/staff", headers=world["admin"], json={"full_name": "Switch", "email": "switch@t.com", "password": PASSWORD, "role": "SALES"}).json()["staff_id"]
    token = login("/admin/auth/login", "switch@t.com")
    assert client.get("/admin/leads", headers=token).status_code == 200
    assert client.get("/admin/tickets", headers=token).status_code == 403
    import uuid

    with SessionLocal() as db:
        db.query(StaffUser).filter_by(staff_id=uuid.UUID(sid)).update({"role": "SUPPORT"})
        db.commit()
    assert client.get("/admin/leads", headers=token).status_code == 403
    assert client.get("/admin/tickets", headers=token).status_code == 200


def test_customer_token_is_not_staff(world):
    customer = login("/auth/login", "cora@t.com")
    assert client.get("/admin/leads", headers=customer).status_code == 401
    assert client.get("/admin/orders", headers=customer).status_code == 401
