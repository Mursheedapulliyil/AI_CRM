"""End-to-end check of Step 1 against the throwaway database (never the real one).

Converted from the step-by-step verification script. Each [N] section is one test; the sections run in order and share
the data created by the earlier ones (that is how a real customer journey works).
"""
import pytest

import datetime as dt


import os


import sys


from decimal import Decimal


from fastapi.testclient import TestClient  # noqa: E402


from app.db.session import SessionLocal  # noqa: E402


from app.main import app  # noqa: E402


from app.models.product import Product, ProductVariant  # noqa: E402


from app.models.warranty_record import WarrantyRecord  # noqa: E402


from app.models.payment import Payment  # noqa: E402


from app.schemas.auth import StaffCreate  # noqa: E402


from app.services import auth_service, payment_service  # noqa: E402


client = TestClient(app)


def register_and_login(email):
    r = client.post("/auth/register", json={"first_name": "Test", "last_name": email[:1], "email": email, "password": "Passw0rd!x"})
    assert r.status_code == 201, r.text
    t = client.post("/auth/login", data={"username": email, "password": "Passw0rd!x"}).json()["access_token"]
    return {"Authorization": f"Bearer {t}"}


def place_order(headers, method, lines):
    addr = client.post("/addresses", headers=headers, json={"address_line1": "1 Test St", "city": "Dubai"}).json()["address_id"]
    for variant, qty in lines:
        assert client.post("/cart/items", headers=headers, json={"variant_id": variant, "quantity": qty}).status_code == 200
    r = client.post("/orders", headers=headers, json={"shipping_address_id": addr, "payment_method": method})
    assert r.status_code == 201, r.text
    return r.json()


from app.services import fulfilment_service  # noqa: E402


from app.repositories import order_repo  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def world(clean_db):
    _setup()
    yield


def check(label, cond, extra=""):
    assert cond, f"{label}  {extra}"


def _setup():
    """Seed data and log-ins this file needs."""
    global V1, V2, alice, bob, db, p, staff, v1, v2
    # ---- seed: one product with 2 variants, a staff admin, two customers
    with SessionLocal() as db:
        p = Product(product_name="Storage Rack", slug="storage-rack")
        db.add(p); db.flush()
        v1 = ProductVariant(product_id=p.product_id, sku="RACK-1", unit_price=Decimal("100.00"), stock_quantity=50)
        v2 = ProductVariant(product_id=p.product_id, sku="RACK-2", unit_price=Decimal("30.00"), stock_quantity=50)
        db.add_all([v1, v2]); db.commit()
        V1, V2 = str(v1.variant_id), str(v2.variant_id)
        auth_service.create_staff(db, StaffCreate(full_name="Admin", email="admin@t.com", password="Passw0rd!x", role="ADMIN"))

    staff = {"Authorization": "Bearer " + client.post("/admin/auth/login", data={"username": "admin@t.com", "password": "Passw0rd!x"}).json()["access_token"]}
    alice = register_and_login("alice@t.com")
    bob = register_and_login("bob@t.com")


def test_1_unpaid_orders_get_nothing():
    """Unpaid orders get nothing"""
    global cod, r
    cod = place_order(alice, "COD", [(V1, 2), (V2, 1)])   # 2x100 + 1x30 = 230 -> free shipping
    check("COD order is UNPAID", cod["payment_status"] == "UNPAID")
    r = client.get(f"/orders/{cod['order_number']}/invoice", headers=alice)
    check("no invoice before payment (404)", r.status_code == 404, r.text)
    check("no purchases before payment", client.get("/customers/me/purchases", headers=alice).json()["total"] == 0)


def test_2_cod_staff_walks_the_order_to_completed_cash_collected_paid():
    """COD: staff walks the order to COMPLETED -> cash collected -> paid"""
    global oid, r, s
    oid = client.get("/admin/orders", headers=staff).json()["items"][0]["order_id"]
    for s in ("CONFIRMED", "PROCESSING", "SHIPPED"):
        assert client.post(f"/admin/orders/{oid}/status", headers=staff, json={"new_status": s}).status_code == 200
    check("still no invoice while SHIPPED", client.get(f"/orders/{cod['order_number']}/invoice", headers=alice).status_code == 404)
    r = client.post(f"/admin/orders/{oid}/status", headers=staff, json={"new_status": "COMPLETED"})
    check("order COMPLETED + PAID", r.status_code == 200 and r.json()["order_status"] == "COMPLETED" and r.json()["payment_status"] == "PAID", r.text)


def test_3_invoice():
    """Invoice"""
    global inv, r
    r = client.get(f"/orders/{cod['order_number']}/invoice", headers=alice)
    check("invoice exists after payment", r.status_code == 200, r.text)
    inv = r.json()
    check("invoice number is INV-000001", inv["invoice_number"] == "INV-000001", inv["invoice_number"])
    check("grand total 230.00", Decimal(inv["grand_total"]) == Decimal("230.00"))
    check("net + VAT = total", Decimal(inv["net_total"]) + Decimal(inv["vat_included"]) == Decimal(inv["grand_total"]), f'{inv["net_total"]} + {inv["vat_included"]}')
    check("2 invoice lines, with names", len(inv["items"]) == 2 and inv["items"][0]["description"] == "Storage Rack")
    check("same invoice by number", client.get(f"/invoices/{inv['invoice_number']}", headers=alice).json()["order_number"] == cod["order_number"])
    check("invoice list has 1", client.get("/invoices", headers=alice).json()["total"] == 1)


def test_3b_running_the_hook_again_must_not_duplicate_anything():
    """Running the hook again must not duplicate anything"""
    global db, order
    with SessionLocal() as db:
        order = order_repo.get(db, __import__("uuid").UUID(oid), for_update=True)
        fulfilment_service.on_order_paid(db, order); db.commit()
    check("still exactly 1 invoice", client.get("/invoices", headers=alice).json()["total"] == 1)
    check("still exactly 3 purchased units", client.get("/customers/me/purchases", headers=alice).json()["total"] == 3)


def test_4_purchases_warranty():
    """Purchases + warranty"""
    global i, pid, pur, w, x
    pur = client.get("/customers/me/purchases", headers=alice).json()
    check("3 units (2 racks + 1 other)", pur["total"] == 3, str(pur["total"]))
    pid = pur["items"][0]["purchased_product_id"]
    check("each unit shows warranty ACTIVE", all(i["warranty_status"] == "ACTIVE" for i in pur["items"]))
    w = client.get(f"/warranties/check?purchase_id={pid}", headers=alice).json()
    check("covered = True", w["covered"] is True, str(w))
    check("reason mentions 'Under warranty until'", w["reason"].startswith("Under warranty until"), w["reason"])
    check("~12 months left", 360 <= w["warranty"]["days_remaining"] <= 366, str(w["warranty"]["days_remaining"]))
    check("warranty numbers are unique", len({x["purchased_product_id"] for x in pur["items"]}) == 3)
    check("single purchase endpoint works", client.get(f"/purchases/{pid}", headers=alice).status_code == 200)
    check("warranty endpoint works", client.get(f"/purchases/{pid}/warranty", headers=alice).json()["warranty_number"].startswith("WAR-000001-"))


def test_5_expired_warranty():
    """Expired warranty"""
    global db, row, w
    with SessionLocal() as db:
        row = db.query(WarrantyRecord).filter_by(purchased_product_id=__import__("uuid").UUID(pid)).one()
        row.warranty_start_date = dt.date.today() - dt.timedelta(days=800)
        row.warranty_end_date = dt.date.today() - dt.timedelta(days=100)
        db.commit()
    w = client.get(f"/warranties/check?purchase_id={pid}", headers=alice).json()
    check("covered = False", w["covered"] is False)
    check("status EXPIRED + reason", w["warranty"]["warranty_status"] == "EXPIRED" and "expired on" in w["reason"], w["reason"])


def test_6_privacy_bob_cannot_see_alice_s_records():
    """Privacy: Bob cannot see Alice's records"""
    check("Bob: Alice's invoice -> 404", client.get(f"/invoices/{inv['invoice_number']}", headers=bob).status_code == 404)
    check("Bob: Alice's order invoice -> 404", client.get(f"/orders/{cod['order_number']}/invoice", headers=bob).status_code == 404)
    check("Bob: Alice's purchase -> 404", client.get(f"/purchases/{pid}", headers=bob).status_code == 404)
    check("Bob: Alice's warranty check -> 404", client.get(f"/warranties/check?purchase_id={pid}", headers=bob).status_code == 404)
    check("Bob lists nothing", client.get("/customers/me/purchases", headers=bob).json()["total"] == 0 and client.get("/invoices", headers=bob).json()["total"] == 0)
    check("no login -> 401", client.get("/invoices").status_code == 401)


def test_7_card_order_paid_through_the_stripe_webhook_path():
    """CARD order: paid through the Stripe webhook path"""
    global amount_minor, bad, card, db, obj, pay, problem, r
    card = place_order(bob, "CARD", [(V1, 1)])   # 100 + 15 shipping = 115
    check("card order not invoiced while unpaid", client.get(f"/orders/{card['order_number']}/invoice", headers=bob).status_code == 404)
    with SessionLocal() as db:
        pay = db.query(Payment).filter_by(provider="STRIPE").one()
        pay.provider_payment_id = "cs_test_fake"; db.commit()
        amount_minor = int(pay.amount * 100)
    obj = {"id": "cs_test_fake", "payment_status": "paid", "amount_total": amount_minor, "currency": "aed", "payment_intent": "pi_x"}
    with SessionLocal() as db:
        # a wrong amount must NOT pay the order
        bad = dict(obj, amount_total=1)
        problem = payment_service._mark_paid(db, bad); db.rollback()
    check("wrong amount is rejected (no invoice)", problem is not None and client.get(f"/orders/{card['order_number']}/invoice", headers=bob).status_code == 404, str(problem))
    with SessionLocal() as db:
        payment_service._mark_paid(db, obj); db.commit()
    with SessionLocal() as db:
        payment_service._mark_paid(db, obj); db.commit()   # Stripe sends the event twice
    r = client.get(f"/orders/{card['order_number']}/invoice", headers=bob)
    check("card invoice issued after verified payment", r.status_code == 200, r.text)
    check("card invoice is INV-000002 (shipping counted)", r.json()["invoice_number"] == "INV-000002" and Decimal(r.json()["grand_total"]) == Decimal("115.00"), r.text[:200])
    check("Bob has exactly 1 invoice + 1 purchase after duplicate event", client.get("/invoices", headers=bob).json()["total"] == 1 and client.get("/customers/me/purchases", headers=bob).json()["total"] == 1)


def test_8_cancelled_then_paid_must_not_issue_an_invoice_needs_a_refund_instead():
    """Cancelled then paid must NOT issue an invoice (needs a refund instead)"""
    global amt, db, late, lid, pay
    late = place_order(alice, "CARD", [(V2, 1)])
    lid = client.get("/admin/orders?q=" + late["order_number"], headers=staff).json()["items"][0]["order_id"]
    assert client.post(f"/admin/orders/{lid}/status", headers=staff, json={"new_status": "CANCELLED"}).status_code == 200
    with SessionLocal() as db:
        pay = db.query(Payment).filter(Payment.provider == "STRIPE", Payment.provider_payment_id.is_(None)).one()
        pay.provider_payment_id = "cs_test_late"; amt = int(pay.amount * 100); db.commit()
    with SessionLocal() as db:
        payment_service._mark_paid(db, {"id": "cs_test_late", "payment_status": "paid", "amount_total": amt, "currency": "aed", "payment_intent": "pi_y"}); db.commit()
    check("no invoice for cancelled order", client.get(f"/orders/{late['order_number']}/invoice", headers=alice).status_code == 404)
    check("order flagged REFUND_PENDING", client.get(f"/orders/{late['order_number']}", headers=alice).json()["payment_status"] == "REFUND_PENDING")
