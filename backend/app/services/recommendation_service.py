"""Recommend and compare products using fixed rules, not a language model.

The order is always the same, so the same request gives the same answer:
  1. Take the active products of the category.
  2. Throw away what cannot be bought (out of stock, outside the budget, below a hard limit the customer set).
  3. Give every survivor marks from the rulebook (recommendation_rules.py), using only the specs stored in the database.
  4. Sort by marks, then by price, and return the best few with the reasons.

A spec the shop did not record is reported as "not listed". It is never guessed, and it never counts as a pass.
"""
import re
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import InvalidRequestError, NotFoundError
from app.models.product import Product, ProductVariant
from app.repositories import brand_repo, product_repo
from app.schemas.recommendation import (
    CompareData, CompareIn, CompareProduct, RecommendationData, RecommendationIn, RecommendationItem,
)
from app.services import category_service
from app.services import recommendation_rules as rulebook
from app.services.recommendation_rules import Profile, Rule

PREFERRED_STORAGE_BONUS = 5
DEFAULT_COMPARE_CRITERIA = ["price", "ram_gb", "storage_gb", "processor", "gpu"]
ALWAYS_SHOWN = {"price", "brand", "availability"}  # these are part of every compared product already


# ------------------------------------------------------------ reading specs
def _raw(specs: Any, spec: str) -> Any:
    """The stored value for a spec, trying the standard name and the common alternative names. None if not recorded."""
    if not isinstance(specs, dict):
        return None
    lowered = {str(k).lower(): v for k, v in specs.items()}
    for name in rulebook.SPEC_ALIASES.get(spec, (spec,)):
        value = lowered.get(name)
        if value is not None and value != "":
            return value
    return None


_NUMBER = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*([a-zA-Z]*)")


def _number(value: Any, spec: str) -> Optional[float]:
    """16, 16.0, '16', '16 GB' -> 16.  '1 TB' -> 1000 (for RAM and storage).  Anything else -> None (unknown)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = _NUMBER.match(value)
        if not match:
            return None
        number = float(match.group(1).replace(",", ""))
        unit = match.group(2).lower()
        if spec in ("ram_gb", "storage_gb"):
            if unit == "tb":
                number *= 1000
            elif unit == "mb":
                number /= 1000
        return number
    return None


_NOT_DEDICATED = ("integrated", "no dedicated", "not dedicated", "onboard", "shared", "intel uhd", "iris", "none")
_DEDICATED = ("nvidia", "geforce", "rtx", "gtx", "quadro", "radeon rx", "radeon pro", "dedicated", "discrete", "arc a")


def _is_dedicated_gpu(value: Any) -> Optional[bool]:
    """True / False when the text makes it clear, None when it does not (for example just 'Radeon Graphics')."""
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if any(word in text for word in _NOT_DEDICATED):  # checked first, so "No dedicated GPU" is not mistaken for a yes
        return False
    if any(word in text for word in _DEDICATED):
        return True
    return None


def _passes(rule: Rule, specs: Any) -> Optional[bool]:
    """True = the product meets the rule, False = it does not, None = the shop did not record this spec."""
    raw = _raw(specs, rule.spec)
    if rule.test == "dedicated_gpu":
        return _is_dedicated_gpu(raw)
    number = _number(raw, rule.spec)
    if number is None:
        return None
    return number >= rule.value if rule.test == "min" else number <= rule.value


# ------------------------------------------------------------------ scoring
def _highest_tier(rules: list[Rule]) -> list[Rule]:
    """If a product passes both 'RAM 16' and 'RAM 32', show only the better one in the reasons (the marks still add up)."""
    best: dict[tuple[str, str], Rule] = {}
    for rule in rules:
        key = (rule.spec, rule.test)
        current = best.get(key)
        if current is None or (rule.value is not None and (
            rule.value > current.value if rule.test == "min" else rule.value < current.value
        )):
            best[key] = rule
    return [r for r in rules if best[(r.spec, r.test)] is r]


def _score(product: Product, rules: tuple[Rule, ...], request: RecommendationIn) -> tuple[int, list[str], list[str], list[str]]:
    earned = 0
    passed: list[Rule] = []
    trade_offs: list[str] = []
    missing: list[str] = []
    for rule in rules:
        result = _passes(rule, product.specifications)
        if result is True:
            earned += rule.marks
            passed.append(rule)
        elif result is False:
            if rule.tradeoff and rule.tradeoff not in trade_offs:
                trade_offs.append(rule.tradeoff)
        else:
            note = f"{rulebook.SPEC_LABELS.get(rule.spec, rule.spec)} not listed"
            if note not in missing:
                missing.append(note)
    matched = [r.matched for r in _highest_tier(passed)]

    wanted = request.preferences.preferred_storage_gb
    if wanted is not None:
        storage = _number(_raw(product.specifications, "storage_gb"), "storage_gb")
        if storage is None:
            if "Storage not listed" not in missing:
                missing.append("Storage not listed")
        elif storage >= wanted:
            earned += PREFERRED_STORAGE_BONUS
            matched.append(f"Has the storage you prefer ({wanted} GB or more)")
        else:
            trade_offs.append(f"Less storage than the {wanted} GB you prefer")
    return min(earned, 100), matched, trade_offs, missing


def _match_level(score: int) -> str:
    if score >= 90:
        return "excellent"
    if score >= 70:
        return "good"
    if score >= 50:
        return "fair"
    return "weak"


# ------------------------------------------------------------ helper: price
def _cheapest(variants: list[ProductVariant], *, in_stock_only: bool, currency: str = "AED",
              low: Decimal = Decimal("0"), high: Optional[Decimal] = None) -> Optional[ProductVariant]:
    """The cheapest active variant that can be bought and fits the price range. Variants come sorted cheapest first."""
    for variant in variants:
        if variant.currency_code != currency:
            continue
        if in_stock_only and variant.stock_quantity <= 0:
            continue
        if variant.unit_price < low or (high is not None and variant.unit_price > high):
            continue
        return variant
    return None


def _brand_names(db: Session, products: list[Product]) -> dict:
    ids = list({p.brand_id for p in products if p.brand_id})
    return {b.brand_id: b.name for b in brand_repo.get_many(db, ids)} if ids else {}


# ---------------------------------------------------------- recommendations
def recommend(db: Session, request: RecommendationIn) -> RecommendationData:
    profile: Optional[Profile] = rulebook.PROFILES.get(request.category)
    if profile is None:
        raise InvalidRequestError(
            f"There are no recommendation rules for '{request.category}'. Categories with rules: "
            f"{', '.join(rulebook.PROFILES)}. For other categories browse with the product search instead."
        )
    rules = profile.use_cases.get(request.use_case)
    if rules is None:
        raise InvalidRequestError(f"'{request.use_case}' is not a use case for {request.category}. Choose one of: {', '.join(profile.use_cases)}.")
    budget = request.budget
    currency = budget.currency.upper() if budget else rulebook.CURRENCY
    if currency != rulebook.CURRENCY:
        raise InvalidRequestError(f"Only {rulebook.CURRENCY} is supported.")

    products = product_repo.active_in_categories(db, category_service.category_ids_for_slug(db, request.category))
    variants = product_repo.active_variants_by_product(db, [p.product_id for p in products])
    brands = _brand_names(db, products)
    low = budget.min if budget else Decimal("0")
    high = budget.max if budget else None

    excluded: dict[str, int] = {}

    def leave_out(reason: str) -> None:
        excluded[reason] = excluded.get(reason, 0) + 1

    results: list[RecommendationItem] = []
    for product in products:
        own = variants[product.product_id]
        if not own:
            leave_out("no_active_variant")
            continue
        # 1. hard limits: anything that fails one of these is never shown
        if request.constraints.must_be_in_stock and _cheapest(own, in_stock_only=True, currency=currency) is None:
            leave_out("out_of_stock")
            continue
        chosen = _cheapest(own, in_stock_only=request.constraints.must_be_in_stock, currency=currency, low=low, high=high)
        if chosen is None:
            leave_out("outside_budget")
            continue
        if request.preferences.gpu_required:
            dedicated = _is_dedicated_gpu(_raw(product.specifications, "gpu"))
            if dedicated is not True:
                leave_out("no_dedicated_gpu" if dedicated is False else "gpu_not_verifiable")
                continue
        minimum_ram = request.preferences.minimum_ram_gb
        if minimum_ram is not None:
            ram = _number(_raw(product.specifications, "ram_gb"), "ram_gb")
            if ram is None:
                leave_out("ram_not_verifiable")
                continue
            if ram < minimum_ram:
                leave_out("below_minimum_ram")
                continue

        # 2. marks from the rulebook
        score, matched, trade_offs, missing = _score(product, rules, request)
        if budget is not None:
            matched.insert(0, "Within budget")
        results.append(RecommendationItem(
            product_id=product.product_id, slug=product.slug, name=product.product_name,
            brand=brands.get(product.brand_id), unit_price=chosen.unit_price, currency=chosen.currency_code,
            availability="in_stock" if chosen.stock_quantity > 0 else "out_of_stock",
            score=score, match_level=_match_level(score), matched_criteria=matched, trade_offs=trade_offs,
            missing_information=missing,
        ))

    results.sort(key=lambda r: (-r.score, r.unit_price, r.name))
    return RecommendationData(
        use_case=request.use_case, category=request.category, recommendations=results[:request.limit],
        criteria_version=profile.version, considered=len(products), excluded=excluded,
    )


# ------------------------------------------------------------------ compare
def compare(db: Session, request: CompareIn) -> CompareData:
    criteria = request.criteria or DEFAULT_COMPARE_CRITERIA
    allowed = rulebook.compare_criteria()
    unknown = [c for c in criteria if c not in allowed]
    if unknown:
        raise InvalidRequestError(f"Cannot compare on: {', '.join(unknown)}. Allowed: {', '.join(allowed)}.")

    found = {p.product_id: p for p in product_repo.active_by_ids(db, request.product_ids)}
    variants = product_repo.active_variants_by_product(db, list(found))
    if any(pid not in found or not variants[pid] for pid in request.product_ids):
        raise NotFoundError("One or more of these products was not found")  # same answer for 'missing', 'inactive' and 'no variants'
    brands = _brand_names(db, list(found.values()))

    spec_criteria = [c for c in criteria if c not in ALWAYS_SHOWN]
    products = []
    for pid in request.product_ids:  # keep the order the caller asked for
        product, own = found[pid], variants[pid]
        cheapest = own[0]  # sorted cheapest first
        products.append(CompareProduct(
            product_id=pid, slug=product.slug, name=product.product_name, brand=brands.get(product.brand_id),
            unit_price=cheapest.unit_price, currency=cheapest.currency_code,
            availability="in_stock" if any(v.stock_quantity > 0 for v in own) else "out_of_stock",
            specifications={c: _raw(product.specifications, c) for c in spec_criteria},  # stored value as-is, or null
        ))
    return CompareData(products=products, criteria=list(criteria))
