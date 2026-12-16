"""Step 12: Admin manages staff accounts (list, change role/name, disable, reset password).

Runs against the throwaway database only (see conftest.py).
"""
import pytest
from fastapi.testclient import TestClient

from app.db.session import SessionLocal
from app.main import app
from app.schemas.auth import StaffCreate
from app.services import auth_service

client = TestClient(app)
PASSWORD = "Passw0rd!x"


def login_response(email, password=PASSWORD):
    return client.post("/admin/auth/login", data={"username": email, "password": password})


def headers(email, password=PASSWORD):
    return {"Authorization": "Bearer " + login_response(email, password).json()["access_token"]}


@pytest.fixture(scope="module")
def world(clean_db):
    with SessionLocal() as db:
        for name, email, role in [("Ada Admin", "admin@t.com", "ADMIN"), ("Bo Admin", "admin2@t.com", "ADMIN"), ("Sam Support", "support@t.com", "SUPPORT")]:
            auth_service.create_staff(db, StaffCreate(full_name=name, email=email, password=PASSWORD, role=role))
    admin = headers("admin@t.com")
    ids = {s["email"]: s["staff_id"] for s in client.get("/admin/staff", headers=admin).json()}
    return {"admin": admin, "admin2": headers("admin2@t.com"), "support": headers("support@t.com"), "ids": ids}


def test_admin_lists_staff(world):
    r = client.get("/admin/staff", headers=world["admin"])
    assert r.status_code == 200
    rows = {s["email"]: s for s in r.json()}
    assert set(rows) == {"admin@t.com", "admin2@t.com", "support@t.com"}
    assert rows["support@t.com"]["role"] == "SUPPORT" and rows["support@t.com"]["is_active"] is True
    assert "password" not in str(r.json()).lower()  # no password or hash ever leaves the server


def test_only_admin_can_list_or_change_staff(world):
    sid = world["ids"]["support@t.com"]
    assert client.get("/admin/staff", headers=world["support"]).status_code == 403
    assert client.patch(f"/admin/staff/{sid}", headers=world["support"], json={"role": "ADMIN"}).status_code == 403
    assert client.get("/admin/staff").status_code == 401


def test_change_role_and_name(world):
    sid = world["ids"]["support@t.com"]
    r = client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"role": "SALES", "full_name": "  Sam Sales  "})
    assert r.status_code == 200 and r.json()["role"] == "SALES" and r.json()["full_name"] == "Sam Sales"
    # the existing login follows the new role at once: Sales has leads, no tickets
    assert client.get("/admin/leads", headers=world["support"]).status_code == 200
    assert client.get("/admin/tickets", headers=world["support"]).status_code == 403


def test_bad_input_is_rejected(world):
    sid = world["ids"]["support@t.com"]
    assert client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={}).status_code == 422
    assert client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"role": "BOSS"}).status_code == 422
    assert client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"new_password": "short"}).status_code == 422
    assert client.patch("/admin/staff/00000000-0000-0000-0000-000000000000", headers=world["admin"], json={"role": "ADMIN"}).status_code == 404


def test_admin_cannot_demote_or_disable_themselves(world):
    me = world["ids"]["admin@t.com"]
    assert client.patch(f"/admin/staff/{me}", headers=world["admin"], json={"role": "SUPPORT"}).status_code == 409
    assert client.patch(f"/admin/staff/{me}", headers=world["admin"], json={"is_active": False}).status_code == 409
    still = client.get("/admin/auth/me", headers=world["admin"]).json()
    assert still["role"] == "ADMIN" and still["is_active"] is True
    # but changing their own name (or "changing" to the same role) is fine
    assert client.patch(f"/admin/staff/{me}", headers=world["admin"], json={"full_name": "Ada The Admin", "role": "ADMIN"}).status_code == 200


def test_disabling_logs_the_person_out_immediately_and_blocks_login(world):
    sid = world["ids"]["support@t.com"]
    old_token = world["support"]
    r = client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"is_active": False})
    assert r.status_code == 200 and r.json()["is_active"] is False
    assert client.get("/admin/leads", headers=old_token).status_code == 403   # the token they already hold stops working
    assert login_response("support@t.com").status_code == 403                  # and they cannot log in again
    r = client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"is_active": True})
    assert r.status_code == 200
    assert login_response("support@t.com").status_code == 200                  # re-enabled


def test_password_reset(world):
    sid = world["ids"]["support@t.com"]
    r = client.patch(f"/admin/staff/{sid}", headers=world["admin"], json={"new_password": "BrandNew#123"})
    assert r.status_code == 200
    assert login_response("support@t.com", PASSWORD).status_code == 401
    assert login_response("support@t.com", "BrandNew#123").status_code == 200


def test_one_admin_can_demote_another_and_an_admin_always_remains(world):
    other = world["ids"]["admin2@t.com"]
    r = client.patch(f"/admin/staff/{other}", headers=world["admin"], json={"role": "SUPPORT"})
    assert r.status_code == 200 and r.json()["role"] == "SUPPORT"
    # the demoted admin lost admin rights at once
    assert client.get("/admin/staff", headers=world["admin2"]).status_code == 403
    # the remaining admin still cannot remove themselves
    me = world["ids"]["admin@t.com"]
    assert client.patch(f"/admin/staff/{me}", headers=world["admin"], json={"is_active": False}).status_code == 409
    assert client.get("/admin/staff", headers=world["admin"]).status_code == 200
