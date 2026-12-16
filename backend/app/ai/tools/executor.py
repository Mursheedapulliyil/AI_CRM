"""Runs a tool the model asked for, by calling the same services the normal API uses.

The important guarantees live here, in code the model cannot talk its way around:
- The customer is ALWAYS the logged-in one (ctx.customer). No tool takes a customer id.
- Every service call applies its own ownership checks, so a guessed order/ticket/purchase id of someone else gives 'not found'.
- An order is placed only from a summary (prepare_order) that the customer has answered in a LATER message,
  and only if the cart and prices still match that summary.
- Whatever goes wrong, the model gets a short safe error message and never a stack trace or a secret.
"""
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from app.ai.tools.definitions import (
    TOOLS, AddToCartArgs, CheckWarrantyArgs, CompareProductsArgs, CreateTicketArgs, GetProductDetailsArgs, ListOrdersArgs,
    ListTicketsArgs, NoArgs, OrderNumberArgs, PrepareOrderArgs, RecommendProductsArgs, SaveInterestArgs, SearchProductsArgs,
    TicketNumberArgs,
)
from app.core.exceptions import (
    AppError, AuthenticationError, ConflictError, InvalidRequestError, NotFoundError, PermissionDeniedError,
)
from app.core.money import price_order
from app.models.agent_log import AgentConversation
from app.models.customer import Customer
from app.repositories import address_repo, invoice_repo, product_repo
from app.schemas.lead import LeadCreate
from app.schemas.order import CheckoutIn
from app.schemas.recommendation import Budget, CompareIn, Constraints, Preferences, RecommendationIn
from app.schemas.ticket import TicketCreate
from app.services import (
    address_service, cart_service, invoice_service, lead_service, order_service, payment_service, product_service,
    purchase_service, recommendation_service, ticket_service,
)

log = logging.getLogger(__name__)


@dataclass
class ToolContext:
    db: Session
    customer: Customer              # who is logged in; set by the API from the login token
    conversation: AgentConversation
    user_seq: int                   # position of the customer's current message in the conversation


def _dump(model: BaseModel) -> dict:
    return model.model_dump(mode="json")  # Decimals and dates become plain text, safe for JSON


# ------------------------------------------------------------ Scenario 1
def _search_products(ctx: ToolContext, a: SearchProductsArgs) -> dict:
    page = product_service.storefront_list(
        ctx.db, q=a.query, category_slug=a.category, brand_slug=None, min_price=a.min_price, max_price=a.max_price,
        in_stock=a.in_stock_only, sort="price_asc", page=1, page_size=a.limit,
    )
    return {
        "total_matches": page.total,
        "products": [
            {"slug": p.slug, "name": p.product_name, "brand": p.brand.name if p.brand else None,
             "category": p.category.name if p.category else None, "price_from": str(p.price_from),
             "currency": p.currency_code, "in_stock": p.in_stock}
            for p in page.items
        ],
    }


def _recommend_products(ctx: ToolContext, a: RecommendProductsArgs) -> dict:
    try:
        budget = Budget(min=a.min_price or 0, max=a.max_price) if (a.min_price is not None or a.max_price is not None) else None
        request = RecommendationIn(
            use_case=a.use_case, budget=budget, limit=a.limit,
            preferences=Preferences(minimum_ram_gb=a.minimum_ram_gb, preferred_storage_gb=a.preferred_storage_gb, gpu_required=a.gpu_required),
            constraints=Constraints(must_be_in_stock=a.in_stock_only),
        )
    except ValidationError:
        raise InvalidRequestError("The minimum price is higher than the maximum price. Ask the customer for a sensible budget.")
    data = recommendation_service.recommend(ctx.db, request)
    result = {
        "use_case": data.use_case, "rules_version": data.criteria_version, "products_checked": data.considered,
        "recommendations": [
            {"slug": r.slug, "name": r.name, "brand": r.brand, "price": str(r.unit_price), "currency": r.currency,
             "availability": r.availability, "score": r.score, "match_level": r.match_level,
             "matched": r.matched_criteria, "trade_offs": r.trade_offs, "not_listed": r.missing_information}
            for r in data.recommendations
        ],
    }
    if data.recommendations:
        result["next_step"] = ("Explain these results in your own words, best first, using only what is listed here. "
                               "The scores come from the shop's fixed rules. Never add specifications that are not listed.")
    else:
        result["next_step"] = ("Nothing matched. Say so plainly. Offer to widen the budget or relax a requirement, or look with "
                               "search_products. If they want to decide later, use save_interest.")
    return result


def _compare_products(ctx: ToolContext, a: CompareProductsArgs) -> dict:
    ids = []
    for slug in a.slugs:
        product = product_repo.get_by_slug(ctx.db, slug)
        if product is None or not product.is_active:
            raise NotFoundError(f"The product '{slug}' was not found. Use slugs from search_products or recommend_products.")
        ids.append(product.product_id)
    data = recommendation_service.compare(ctx.db, CompareIn(product_ids=ids, criteria=a.criteria))
    return {
        "criteria": data.criteria,
        "products": [
            {"slug": p.slug, "name": p.name, "brand": p.brand, "price": str(p.unit_price), "currency": p.currency,
             "availability": p.availability, "specifications": p.specifications}
            for p in data.products
        ],
        "next_step": "Compare using only these values. A null value means the shop has not recorded it: say 'not listed', never guess.",
    }


def _get_product_details(ctx: ToolContext, a: GetProductDetailsArgs) -> dict:
    d = product_service.storefront_detail(ctx.db, a.slug)
    return {
        "slug": d.slug, "name": d.product_name, "description": d.description, "specifications": d.specifications,
        "variants": [_dump(v) for v in d.variants],
    }


def _save_interest(ctx: ToolContext, a: SaveInterestArgs) -> dict:
    product_id = None
    if a.product_slug:
        product = product_repo.get_by_slug(ctx.db, a.product_slug)
        if product is None or not product.is_active:
            raise NotFoundError("That product was not found. Use a slug from search_products, or save the interest without a product.")
        product_id = product.product_id
    lead, created = lead_service.create_lead(
        ctx.db, ctx.customer, LeadCreate(product_id=product_id, notes=a.notes), source="AI_ASSISTANT", channel="CHAT", actor="AI_ASSISTANT",
    )
    return {
        "lead_number": lead.lead_number, "status": lead.lead_status, "product_name": lead.product_name, "already_existed": not created,
        "next_step": "Tell the customer their interest is saved and the team may follow up. This is not an order.",
    }


def _cart_json(cart) -> dict:
    return {
        "items": [
            {"variant_id": str(i.variant_id), "product_name": i.product_name, "variant_name": i.variant_name,
             "unit_price": str(i.unit_price), "quantity": i.quantity, "line_total": str(i.line_total), "issue": i.issue}
            for i in cart.items
        ],
        "item_count": cart.item_count, "subtotal": str(cart.subtotal), "currency": cart.currency_code,
        "has_issues": cart.has_issues,
    }


def _add_to_cart(ctx: ToolContext, a: AddToCartArgs) -> dict:
    return _cart_json(cart_service.add_item(ctx.db, ctx.customer.customer_id, a.variant_id, a.quantity))


def _view_cart(ctx: ToolContext, a: NoArgs) -> dict:
    return _cart_json(cart_service.view_cart(ctx.db, ctx.customer.customer_id))


def _address_text(address) -> str:
    return ", ".join(p for p in (address.address_line1, address.address_line2, address.city, address.state_region) if p)


def _list_my_addresses(ctx: ToolContext, a: NoArgs) -> dict:
    return {"addresses": [
        {"address_id": str(x.address_id), "type": x.address_type, "address": _address_text(x), "is_default": x.is_default}
        for x in address_service.list_addresses(ctx.db, ctx.customer.customer_id)
    ]}


def _fingerprint(cart, address_id: str, payment_method: str, grand_total) -> str:
    """A short ID of exactly what the customer was shown. If the cart, price, address or method changes, it changes."""
    lines = sorted([str(i.variant_id), i.quantity, str(i.unit_price)] for i in cart.items)
    return hashlib.sha256(json.dumps([lines, address_id, payment_method, str(grand_total)]).encode()).hexdigest()


def _prepare_order(ctx: ToolContext, a: PrepareOrderArgs) -> dict:
    cart = cart_service.view_cart(ctx.db, ctx.customer.customer_id)
    if not cart.items:
        raise ConflictError("The cart is empty. Add a product first.")
    if cart.has_issues:
        problems = "; ".join(f"{i.product_name}: {i.issue}" for i in cart.items if i.issue)
        raise ConflictError(f"Some items cannot be ordered as they are: {problems}")
    address = address_repo.get_owned(ctx.db, ctx.customer.customer_id, a.shipping_address_id)
    if address is None or address.address_type != "SHIPPING":
        raise InvalidRequestError("Choose one of the customer's own shipping addresses (see list_my_addresses).")

    subtotal, shipping, vat, grand = price_order([i.line_total for i in cart.items])  # same formula as the real checkout
    ctx.conversation.pending_order = {
        "fingerprint": _fingerprint(cart, str(address.address_id), a.payment_method, grand),
        "after_seq": ctx.user_seq,  # place_order must come from a message AFTER this one
        "shipping_address_id": str(address.address_id), "payment_method": a.payment_method,
    }
    ctx.db.commit()
    return {
        "items": _cart_json(cart)["items"], "subtotal": str(subtotal), "shipping": str(shipping),
        "vat_included": str(vat), "grand_total": str(grand), "currency": cart.currency_code,
        "ship_to": _address_text(address), "payment_method": a.payment_method,
        "next_step": "Show this summary to the customer and ask them to confirm. Do NOT call place_order until they reply.",
    }


def _place_order(ctx: ToolContext, a: NoArgs) -> dict:
    pending = ctx.conversation.pending_order
    if not pending:
        raise ConflictError("No order summary is waiting for confirmation. Call prepare_order and show it to the customer first.")
    if ctx.user_seq <= pending["after_seq"]:
        raise ConflictError("The customer has not answered the summary yet. Show it, then wait for their reply.")
    cart = cart_service.view_cart(ctx.db, ctx.customer.customer_id)
    _, _, _, grand = price_order([i.line_total for i in cart.items])
    if cart.items and _fingerprint(cart, pending["shipping_address_id"], pending["payment_method"], grand) != pending["fingerprint"]:
        ctx.conversation.pending_order = None
        ctx.db.commit()
        raise ConflictError("The cart or the prices changed after the summary. Call prepare_order again and ask the customer to confirm again.")
    if not cart.items:
        ctx.conversation.pending_order = None
        ctx.db.commit()
        raise ConflictError("The cart is empty, so there is nothing to order.")

    order = order_service.checkout(
        ctx.db, ctx.customer,
        CheckoutIn(shipping_address_id=uuid.UUID(pending["shipping_address_id"]), payment_method=pending["payment_method"]),
    )
    ctx.conversation.pending_order = None
    ctx.db.commit()
    return {
        "order_number": order.order_number, "order_status": order.order_status, "payment_status": order.payment_status,
        "payment_method": order.payment_method, "grand_total": str(order.grand_total), "currency": order.currency_code,
        "next_step": "CARD order: call get_payment_link. COD order: tell the customer they pay on delivery.",
    }


def _get_payment_link(ctx: ToolContext, a: OrderNumberArgs) -> dict:
    link = payment_service.start_payment(ctx.db, ctx.customer, a.order_number)
    return {"order_number": link.order_number, "payment_url": link.payment_url, "expires_at": link.expires_at.isoformat()}


def _list_my_orders(ctx: ToolContext, a: ListOrdersArgs) -> dict:
    page = order_service.my_orders(ctx.db, ctx.customer.customer_id, 1, a.limit)  # the customer id comes from the login
    return {"total_orders": page.total, "orders": [
        {"order_number": o.order_number, "order_date": o.order_date.date().isoformat(), "order_status": o.order_status,
         "payment_status": o.payment_status, "payment_method": o.payment_method, "item_count": o.item_count,
         "grand_total": str(o.grand_total), "currency": o.currency_code}
        for o in page.items
    ]}


def _check_payment_status(ctx: ToolContext, a: OrderNumberArgs) -> dict:
    order = order_service.my_order(ctx.db, ctx.customer.customer_id, a.order_number)
    invoice = invoice_repo.get_owned_for_order(ctx.db, ctx.customer.customer_id, a.order_number)
    return {
        "order_number": order.order_number, "order_status": order.order_status, "payment_status": order.payment_status,
        "payment_method": order.payment_method, "is_paid": order.payment_status == "PAID",
        "invoice_number": invoice.invoice_number if invoice else None,
        "note": "Only payment_status PAID means the money is confirmed. Anything else is not paid.",
    }


def _get_invoice(ctx: ToolContext, a: OrderNumberArgs) -> dict:
    inv = invoice_service.invoice_for_my_order(ctx.db, ctx.customer.customer_id, a.order_number)
    return {
        "invoice_number": inv.invoice_number, "status": inv.invoice_status, "issue_date": str(inv.issue_date),
        "order_number": inv.order_number,
        "items": [{"description": i.description, "quantity": i.quantity, "unit_price": str(i.unit_price),
                   "line_total": str(i.line_total)} for i in inv.items],
        "shipping_total": str(inv.shipping_total), "vat_included": str(inv.vat_included),
        "grand_total": str(inv.grand_total), "currency": inv.currency_code,
    }


# ------------------------------------------------------------ Scenario 2
def _list_my_purchases(ctx: ToolContext, a: NoArgs) -> dict:
    page = purchase_service.my_purchases(ctx.db, ctx.customer.customer_id, 1, 50)
    return {"purchases": [
        {"purchased_product_id": str(p.purchased_product_id), "product_name": p.product_name, "order_number": p.order_number,
         "purchase_date": p.purchase_date.date().isoformat(), "warranty_status": p.warranty_status,
         "warranty_end_date": str(p.warranty_end_date) if p.warranty_end_date else None}
        for p in page.items
    ]}


def _check_warranty(ctx: ToolContext, a: CheckWarrantyArgs) -> dict:
    c = purchase_service.check_warranty(ctx.db, ctx.customer.customer_id, a.purchased_product_id)
    return {
        "purchased_product_id": str(c.purchased_product_id), "product_name": c.product_name, "covered": c.covered,
        "reason": c.reason, "warranty_end_date": str(c.warranty.warranty_end_date) if c.warranty else None,
    }


def _create_support_ticket(ctx: ToolContext, a: CreateTicketArgs) -> dict:
    ticket, created = ticket_service.create_ticket(ctx.db, ctx.customer, TicketCreate(
        purchased_product_id=a.purchased_product_id, subject=a.subject, description=a.description, category=a.category,
    ))
    return {
        "ticket_number": ticket.ticket_number, "status": ticket.ticket_status, "subject": ticket.subject,
        "product_name": ticket.product_name, "already_existed": not created,
    }


# ------------------------------------------------------------ Scenario 3
def _list_my_tickets(ctx: ToolContext, a: ListTicketsArgs) -> dict:
    page = ticket_service.my_tickets(ctx.db, ctx.customer.customer_id, a.ticket_status, 1, 20)
    return {"tickets": [
        {"ticket_number": t.ticket_number, "subject": t.subject, "status": t.ticket_status, "product_name": t.product_name,
         "last_updated": t.updated_at.isoformat()}
        for t in page.items
    ]}


def _get_ticket_status(ctx: ToolContext, a: TicketNumberArgs) -> dict:
    t = ticket_service.my_ticket(ctx.db, ctx.customer.customer_id, a.ticket_number)
    return {
        "ticket_number": t.ticket_number, "subject": t.subject, "status": t.ticket_status, "product_name": t.product_name,
        "created_at": t.created_at.isoformat(),
        "updates": [{"from": u.previous_status, "to": u.new_status, "message": u.message, "by": u.updated_by,
                     "at": u.created_at.isoformat()} for u in t.updates],
        "recent_messages": [{"from": m.sender_type, "text": m.message_text[:300]} for m in t.messages[-5:]],
    }


HANDLERS: dict[str, Callable[[ToolContext, Any], dict]] = {
    "search_products": _search_products, "recommend_products": _recommend_products, "compare_products": _compare_products,
    "get_product_details": _get_product_details, "save_interest": _save_interest,
    "add_to_cart": _add_to_cart,
    "view_cart": _view_cart, "list_my_addresses": _list_my_addresses, "prepare_order": _prepare_order,
    "place_order": _place_order, "list_my_orders": _list_my_orders, "get_payment_link": _get_payment_link, "check_payment_status": _check_payment_status,
    "get_invoice": _get_invoice, "list_my_purchases": _list_my_purchases, "check_warranty": _check_warranty,
    "create_support_ticket": _create_support_ticket, "list_my_tickets": _list_my_tickets,
    "get_ticket_status": _get_ticket_status,
}
assert set(HANDLERS) == set(TOOLS), "every tool in the allow-list needs a handler, and the other way round"


# ------------------------------------------------------------------- entry
def summarize_args(raw: Any) -> dict:
    """What we keep in the tool log: the arguments, with long text cut short."""
    if not isinstance(raw, dict):
        return {}
    return {k: (v[:200] if isinstance(v, str) else v) for k, v in raw.items()}


def run_tool(ctx: ToolContext, name: str, raw_args: Any) -> tuple[dict, str, str | None]:
    """Returns (result for the model, 'SUCCESS' | 'FAILED' | 'DENIED', error code)."""
    spec = TOOLS.get(name)
    if spec is None:
        return {"error": "That tool does not exist."}, "DENIED", "unknown_tool"
    try:
        args = spec.args_model.model_validate(raw_args or {})
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors())
        return {"error": f"Invalid arguments - {problems}"}, "FAILED", "invalid_arguments"
    try:
        return HANDLERS[name](ctx, args), "SUCCESS", None
    except AppError as exc:  # a controlled business error: its message is written to be shown
        ctx.db.rollback()
        denied = isinstance(exc, (AuthenticationError, PermissionDeniedError))
        return {"error": exc.message}, ("DENIED" if denied else "FAILED"), type(exc).__name__
    except Exception:
        ctx.db.rollback()
        log.exception("Tool %s crashed", name)
        return {"error": "Something went wrong on our side. Please try again later."}, "FAILED", "internal_error"
