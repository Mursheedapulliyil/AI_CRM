from decimal import ROUND_HALF_UP, Decimal

from app.core.config import settings

CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def vat_included(gross: Decimal) -> Decimal:
    """The VAT part inside a price that already includes VAT (5% VAT: 105.00 holds 5.00 of VAT)."""
    return money(gross * settings.vat_rate / (1 + settings.vat_rate))


def shipping_for(subtotal: Decimal) -> Decimal:
    return Decimal("0.00") if subtotal >= settings.free_shipping_threshold else money(settings.shipping_fee)
    

def price_order(line_totals: list[Decimal]) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """(subtotal, shipping, vat_included, grand_total) for an order whose prices already include VAT.

    The ONE place these sums are worked out: checkout uses it to charge, and the AI agent uses it to show the
    order summary, so the two can never disagree.
    """
    subtotal = sum(line_totals, Decimal("0"))
    shipping = shipping_for(subtotal)
    vat = sum((vat_included(line) for line in line_totals), Decimal("0")) + vat_included(shipping)
    return subtotal, shipping, vat, subtotal + shipping


def to_minor_units(amount: Decimal) -> int:
    """AED 114.80 -> 11480 (fils). Stripe wants whole minor units."""
    return int((money(amount) * 100).to_integral_value())
