"""Step 8: the browser (shop website) may call the API, but only from the allowed address."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _preflight(origin: str):
    """What a browser sends first, to ask: may a page from `origin` call this endpoint with a login header?"""
    return client.options(
        "/orders",
        headers={"Origin": origin, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"},
    )


def test_1_the_shop_website_is_allowed():
    r = _preflight("http://localhost:3000")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "authorization" in r.headers["access-control-allow-headers"].lower()


def test_2_another_website_is_not():
    r = _preflight("https://evil.example")
    assert "access-control-allow-origin" not in r.headers  # the browser will block that page from reading answers


def test_3_normal_answers_carry_the_header_for_the_allowed_site():
    r = client.get("/health", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:3000"
    r = client.get("/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


def test_4_no_cookies_are_shared():
    """Login uses a header token, so credentials (cookies) are never allowed across sites."""
    r = _preflight("http://localhost:3000")
    assert r.headers.get("access-control-allow-credentials") != "true"
