"""Step 10: rule-based recommendations, product comparison, and the two AI tools built on them.

Proves: the backend (not the model) decides the ranking; hard limits remove products before ranking; a spec the shop
never recorded is reported as 'not listed' and never guessed; odd spec formats ('16 GB', '1 TB', other key names) are
read safely; bad requests are refused; compare needs 2-5 real, active products and shows null for missing values;
the tools take no customer id and are in the allow-list.
Uses the real services and the throwaway database. No language model is involved.
"""
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.ai.tools.definitions import tool_schemas
from app.ai.tools.executor import ToolContext, run_tool
from app.db.session import SessionLocal
from app.main import app
from app.models.brand import Brand
from app.models.category import Category
from app.models.customer import Customer
from app.models.product import Product, ProductVariant
from app.repositories import agent_repo
from app.services import recommendation_service as svc

client = TestClient(app)

STRONG = {"ram_gb": 32, "storage_gb": 1000, "gpu": "NVIDIA RTX 4060", "processor": "Core i9"}


def _product(db, cat, name, specs, price, stock, *, brand=None, active=True):
    p = Product(product_name=name, slug=name.lower().replace(" ", "-"), category_id=cat.category_id, specifications=specs,
                is_active=active, brand_id=brand.brand_id if brand else None)
    db.add(p)
    db.flush()
    db.add(ProductVariant(product_id=p.product_id, sku=f"SKU-{name[:6].upper().replace(' ', '')}", variant_name="Std",
                          unit_price=Decimal(price), stock_quantity=stock))
    db.flush()
    return str(p.product_id)


@pytest.fixture(scope="module")
def world(clean_db):
    ids = {}
    with SessionLocal() as db:
        laptops = Category(name="Laptops", slug="laptops")
        tablets = Category(name="Tablets", slug="tablets")
        db.add_all([laptops, tablets])
        brand = Brand(name="Acme", slug="acme")
        db.add(brand)
        db.flush()
        ids["alpha"] = _product(db, laptops, "Alpha ML", STRONG, "4800.00", 5, brand=brand)
        ids["beta"] = _product(db, laptops, "Beta Office", {"ram_gb": 16, "storage_gb": 512, "gpu": "Integrated", "battery_hours": 10, "weight_kg": 1.4}, "3000.00", 3)
        ids["gamma"] = _product(db, laptops, "Gamma Basic", {"ram_gb": 8, "storage_gb": 256, "gpu": "Intel UHD"}, "1800.00", 10)
        ids["delta"] = _product(db, laptops, "Delta NoSpecs", None, "2500.00", 4)
        ids["echo"] = _product(db, laptops, "Echo Empty Shelf", STRONG, "4000.00", 0)       # strong, but out of stock
        ids["foxtrot"] = _product(db, laptops, "Foxtrot Pricey", STRONG, "9000.00", 2)      # strong, but over budget
        ids["golf"] = _product(db, laptops, "Golf Hidden", STRONG, "4100.00", 2, active=False)  # not for sale
        ids["hotel"] = _product(db, laptops, "Hotel Text Specs", {"RAM": "16 GB", "Storage": "1 TB", "Graphics": "Dedicated GeForce GTX"}, "4500.00", 2)
        ids["tab"] = _product(db, tablets, "Tablet One", {"ram_gb": 4}, "900.00", 5)
        db.commit()
    return ids


def _rec(**body):
    body.setdefault("use_case", "machine_learning")
    return client.post("/recommendations", json=body)


def _names(response):
    return [r["name"] for r in response.json()["recommendations"]]


# ------------------------------------------------------------------ ranking
def test_1_ranked_by_the_rulebook_with_hard_limits_applied_first(world):
    r = _rec(budget={"min": "0", "max": "5000.00", "currency": "AED"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert _names(r) == ["Alpha ML", "Hotel Text Specs", "Beta Office", "Gamma Basic", "Delta NoSpecs"]
    assert [x["score"] for x in body["recommendations"]] == [100, 90, 50, 0, 0]
    assert body["criteria_version"] == "laptop-rules-v1"
    assert body["considered"] == 7  # 7 active laptops; the hidden one and the tablet are not looked at
    assert body["excluded"] == {"out_of_stock": 1, "outside_budget": 1}
    assert world["foxtrot"] not in r.text and world["echo"] not in r.text and world["golf"] not in r.text


def test_2_reasons_come_from_stored_specs_and_only_the_best_tier_is_shown(world):
    top = _rec(budget={"max": "5000"}).json()["recommendations"][0]
    assert top["name"] == "Alpha ML" and top["match_level"] == "excellent" and top["brand"] == "Acme"
    assert "Within budget" in top["matched_criteria"]
    assert "32 GB or more RAM (room for larger models)" in top["matched_criteria"]
    assert "16 GB or more RAM" not in top["matched_criteria"]  # 32 GB implies it; only the better line is shown
    assert top["trade_offs"] == [] and top["missing_information"] == []


def test_3_trade_offs_are_stated(world):
    beta = next(x for x in _rec(budget={"max": "5000"}).json()["recommendations"] if x["name"] == "Beta Office")
    assert any("Integrated graphics only" in t for t in beta["trade_offs"])
    assert beta["match_level"] == "fair"


def test_4_unknown_specs_are_never_guessed(world):
    delta = next(x for x in _rec(budget={"max": "5000"}).json()["recommendations"] if x["name"] == "Delta NoSpecs")
    assert delta["score"] == 0 and delta["match_level"] == "weak"
    assert delta["matched_criteria"] == ["Within budget"]
    assert {"RAM not listed", "Storage not listed", "Graphics card not listed"} <= set(delta["missing_information"])


def test_5_text_values_and_other_key_names_are_read(world):
    hotel = next(x for x in _rec(budget={"max": "5000"}).json()["recommendations"] if x["name"] == "Hotel Text Specs")
    assert hotel["score"] == 90  # '16 GB' RAM 30 + '1 TB' storage 20 + 'Dedicated GeForce GTX' 40
    assert "512 GB or more storage" in hotel["matched_criteria"] and hotel["missing_information"] == []


def test_6_same_request_same_answer(world):
    assert _rec(budget={"max": "5000"}).json() == _rec(budget={"max": "5000"}).json()


def test_7_a_different_use_case_ranks_differently(world):
    r = _rec(use_case="office", budget={"max": "5000"})
    assert _names(r)[0] == "Beta Office" and r.json()["recommendations"][0]["score"] == 100


def test_8_limit_is_applied(world):
    assert len(_rec(limit=2, budget={"max": "5000"}).json()["recommendations"]) == 2


# ------------------------------------------------------------- hard limits
def test_9_gpu_required_keeps_only_verified_dedicated_graphics(world):
    r = _rec(budget={"max": "5000"}, preferences={"gpu_required": True})
    assert sorted(_names(r)) == ["Alpha ML", "Hotel Text Specs"]
    ex = r.json()["excluded"]
    assert ex["no_dedicated_gpu"] == 2 and ex["gpu_not_verifiable"] == 1  # Beta+Gamma are integrated; Delta has no spec


def test_10_minimum_ram_is_a_hard_limit(world):
    r = _rec(budget={"max": "5000"}, preferences={"minimum_ram_gb": 16})
    assert sorted(_names(r)) == ["Alpha ML", "Beta Office", "Hotel Text Specs"]
    ex = r.json()["excluded"]
    assert ex["below_minimum_ram"] == 1 and ex["ram_not_verifiable"] == 1


def test_11_stock_rule_can_be_switched_off(world):
    r = _rec(budget={"max": "5000"}, constraints={"must_be_in_stock": False})
    echo = next(x for x in r.json()["recommendations"] if x["name"] == "Echo Empty Shelf")
    assert echo["availability"] == "out_of_stock" and echo["score"] == 100
    assert _names(r)[0] == "Echo Empty Shelf"  # same score as Alpha, but cheaper


def test_12_budget_floor_is_respected(world):
    r = _rec(budget={"min": "4000", "max": "5000"})
    assert sorted(_names(r)) == ["Alpha ML", "Hotel Text Specs"]


def test_13_preferred_storage_is_a_small_bonus_not_a_limit(world):
    def beta(storage):
        return next(x for x in _rec(budget={"max": "5000"}, preferences={"preferred_storage_gb": storage}).json()["recommendations"] if x["name"] == "Beta Office")
    ok, short = beta(512), beta(2000)
    assert ok["score"] == 55 and "Has the storage you prefer (512 GB or more)" in ok["matched_criteria"]
    assert short["score"] == 50 and "Less storage than the 2000 GB you prefer" in short["trade_offs"]


def test_14_no_budget_means_no_price_limit(world):
    r = _rec(limit=10)
    assert "Foxtrot Pricey" in _names(r)  # 9000 AED is fine when the customer gave no budget
    assert all("Within budget" not in x["matched_criteria"] for x in r.json()["recommendations"])
    assert "outside_budget" not in r.json()["excluded"]


# -------------------------------------------------------------- bad input
@pytest.mark.parametrize("body", [
    {"use_case": "cooking"},
    {"use_case": "gaming", "budget": {"min": "500", "max": "100"}},
    {"use_case": "gaming", "budget": {"max": "-5"}},
    {"use_case": "gaming", "budget": {"max": "500", "currency": "USD"}},
    {"use_case": "gaming", "limit": 0},
    {"use_case": "gaming", "limit": 11},
    {"use_case": "gaming", "colour": "red"},
    {"use_case": "gaming", "category": "tablets"},
    {"use_case": "gaming", "preferences": {"minimum_ram_gb": 0}},
    {},
])
def test_15_bad_requests_are_refused(world, body):
    assert client.post("/recommendations", json=body).status_code == 422


def test_16_category_without_rules_says_what_to_do(world):
    r = client.post("/recommendations", json={"use_case": "gaming", "category": "tablets"})
    assert r.status_code == 422 and "laptops" in r.json()["detail"] and "search" in r.json()["detail"]


def test_17_unknown_category_is_refused(world):
    r = client.post("/recommendations", json={"use_case": "gaming", "category": "no-such-category"})
    assert r.status_code == 422


# ----------------------------------------------------------------- compare
def test_18_compare_shows_stored_values_and_null_for_missing(world):
    ids = [world["beta"], world["alpha"], world["delta"]]
    r = client.post("/products/compare", json={"product_ids": ids})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [p["name"] for p in body["products"]] == ["Beta Office", "Alpha ML", "Delta NoSpecs"]  # the order asked for
    beta, alpha, delta = body["products"]
    assert beta["specifications"]["ram_gb"] == 16 and alpha["specifications"]["ram_gb"] == 32
    assert delta["specifications"] == {"ram_gb": None, "storage_gb": None, "processor": None, "gpu": None}
    assert beta["specifications"]["processor"] is None  # Beta has no processor recorded: null, not guessed
    assert alpha["unit_price"] == "4800.00" and alpha["brand"] == "Acme" and alpha["availability"] == "in_stock"
    assert body["criteria"] == ["price", "ram_gb", "storage_gb", "processor", "gpu"]


def test_19_compare_with_chosen_criteria_and_text_specs(world):
    r = client.post("/products/compare", json={"product_ids": [world["hotel"], world["alpha"]], "criteria": ["ram_gb", "storage_gb"]})
    hotel, alpha = r.json()["products"]
    assert hotel["specifications"] == {"ram_gb": "16 GB", "storage_gb": "1 TB"}  # shown exactly as stored
    assert alpha["specifications"] == {"ram_gb": 32, "storage_gb": 1000}


@pytest.mark.parametrize("make", [
    lambda w: {"product_ids": [w["alpha"]]},                                        # one product
    lambda w: {"product_ids": [w["alpha"], w["alpha"]]},                            # duplicate
    lambda w: {"product_ids": [str(uuid.uuid4()) for _ in range(6)]},               # too many
    lambda w: {"product_ids": [w["alpha"], w["beta"]], "criteria": ["colour"]},     # not allow-listed
    lambda w: {"product_ids": [w["alpha"], "not-a-uuid"]},
    lambda w: {"product_ids": [w["alpha"], w["beta"]], "extra": 1},
])
def test_20_bad_compare_requests_are_refused(world, make):
    assert client.post("/products/compare", json=make(world)).status_code == 422


def test_21_compare_hides_missing_and_hidden_products(world):
    assert client.post("/products/compare", json={"product_ids": [world["alpha"], str(uuid.uuid4())]}).status_code == 404
    assert client.post("/products/compare", json={"product_ids": [world["alpha"], world["golf"]]}).status_code == 404  # inactive


def test_22_existing_product_routes_still_work(world):
    assert client.get("/products/alpha-ml").status_code == 200  # POST /products/compare does not steal GET /products/{slug}
    assert client.get("/products").status_code == 200


# ------------------------------------------------------------ pure helpers
def test_23_number_reading():
    assert svc._number(16, "ram_gb") == 16 and svc._number("16", "ram_gb") == 16 and svc._number("16 GB", "ram_gb") == 16
    assert svc._number("1 TB", "storage_gb") == 1000 and svc._number("512GB", "storage_gb") == 512
    assert svc._number("1,024 GB", "storage_gb") == 1024 and svc._number("10 hours", "battery_hours") == 10
    for unknown in (None, "", "lots", True, [], {}):
        assert svc._number(unknown, "ram_gb") is None


def test_24_graphics_reading():
    assert svc._is_dedicated_gpu("NVIDIA RTX 4060 8GB") is True and svc._is_dedicated_gpu("Dedicated") is True
    assert svc._is_dedicated_gpu("Integrated") is False and svc._is_dedicated_gpu("Intel UHD Graphics") is False
    assert svc._is_dedicated_gpu("No dedicated GPU") is False  # the word 'dedicated' must not turn a no into a yes
    assert svc._is_dedicated_gpu("Radeon Graphics") is None and svc._is_dedicated_gpu(None) is None and svc._is_dedicated_gpu("") is None


# --------------------------------------------------------------- AI tools
def _tool(name, args):
    with SessionLocal() as db:
        customer = db.query(Customer).first()
        if customer is None:
            assert client.post("/auth/register", json={"first_name": "T", "last_name": "T", "email": "tool10@t.com", "password": "Passw0rd!x"}).status_code == 201
            customer = db.query(Customer).first()
        conv = agent_repo.create_conversation(db, customer.customer_id)
        db.commit()
        return run_tool(ToolContext(db=db, customer=customer, conversation=conv, user_seq=1), name, args)


def test_25_recommend_tool_returns_the_backend_result(world):
    result, status, _ = _tool("recommend_products", {"use_case": "machine_learning", "max_price": "5000"})
    assert status == "SUCCESS"
    names = [r["name"] for r in result["recommendations"]]
    assert names == ["Alpha ML", "Hotel Text Specs", "Beta Office"]  # tool default is the best 3
    assert result["rules_version"] == "laptop-rules-v1" and result["recommendations"][0]["slug"] == "alpha-ml"
    assert "Never add specifications" in result["next_step"]


def test_26_recommend_tool_with_no_match_says_so(world):
    result, status, _ = _tool("recommend_products", {"use_case": "gaming", "max_price": "100"})
    assert status == "SUCCESS" and result["recommendations"] == [] and "Nothing matched" in result["next_step"]


def test_27_recommend_tool_rejects_bad_arguments(world):
    for bad in ({"use_case": "cooking"}, {"use_case": "gaming", "customer_id": str(uuid.uuid4())},
                {"use_case": "gaming", "limit": 50}, {"use_case": "gaming", "max_price": "-1"}, {}):
        assert _tool("recommend_products", bad)[1] != "SUCCESS", bad
    result, status, _ = _tool("recommend_products", {"use_case": "gaming", "min_price": "900", "max_price": "100"})
    assert status == "FAILED" and "minimum price" in result["error"]


def test_28_compare_tool_uses_slugs(world):
    result, status, _ = _tool("compare_products", {"slugs": ["alpha-ml", "beta-office"], "criteria": ["ram_gb", "gpu"]})
    assert status == "SUCCESS"
    assert result["products"][0]["specifications"] == {"ram_gb": 32, "gpu": "NVIDIA RTX 4060"}
    assert result["products"][1]["specifications"] == {"ram_gb": 16, "gpu": "Integrated"}
    assert "not listed" in result["next_step"]


def test_29_compare_tool_refuses_unknown_hidden_or_too_few(world):
    for slugs in (["alpha-ml", "no-such-thing"], ["alpha-ml", "golf-hidden"], ["alpha-ml"]):
        assert _tool("compare_products", {"slugs": slugs})[1] != "SUCCESS", slugs


def test_30_tools_are_in_the_allow_list_and_take_no_customer_id():
    schemas = {t["name"]: t for t in tool_schemas()}
    assert len(schemas) == 19
    for name in ("recommend_products", "compare_products"):
        assert name in schemas
        assert "customer_id" not in str(schemas[name]["parameters"])
