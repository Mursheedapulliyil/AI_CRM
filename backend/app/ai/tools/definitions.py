"""The allow-list of tools the model may call, and the exact arguments each one accepts.

Rules every tool follows:
- There is NO customer_id argument anywhere. The system knows who is logged in; the model cannot choose.
- Unknown arguments are rejected (extra="forbid"), so the model cannot smuggle in extra instructions.
- The descriptions below are sent to the model, so they say WHEN to use the tool as well as what it does.
"""
import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.recommendation import UseCase
from app.schemas.ticket import TicketCategory, TicketStatus


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class SearchProductsArgs(_Args):
    query: Optional[str] = Field(default=None, max_length=100, description="Words from the product name, e.g. 'laptop'")
    min_price: Optional[Decimal] = Field(default=None, ge=0)
    max_price: Optional[Decimal] = Field(default=None, ge=0, description="The customer's budget")
    category: Optional[str] = Field(default=None, max_length=100, description="Category slug, if known")
    in_stock_only: bool = True
    limit: int = Field(default=5, ge=1, le=10)


class GetProductDetailsArgs(_Args):
    slug: str = Field(min_length=1, max_length=220, description="The product's slug from search_products")


class RecommendProductsArgs(_Args):
    use_case: UseCase = Field(description="What the customer will use it for")
    max_price: Optional[Decimal] = Field(default=None, ge=0, description="The customer's budget, if they gave one")
    min_price: Optional[Decimal] = Field(default=None, ge=0)
    minimum_ram_gb: Optional[int] = Field(default=None, ge=1, le=1024, description="Only if the customer asked for at least this much RAM")
    preferred_storage_gb: Optional[int] = Field(default=None, ge=1, le=100000)
    gpu_required: bool = Field(default=False, description="True only if the customer needs a dedicated graphics card")
    in_stock_only: bool = True
    limit: int = Field(default=3, ge=1, le=5)


class CompareProductsArgs(_Args):
    slugs: list[str] = Field(min_length=2, max_length=5, description="2 to 5 product slugs from search_products or recommend_products")
    criteria: Optional[list[str]] = Field(default=None, max_length=10, description="Specs to compare, e.g. ram_gb, storage_gb, gpu. Leave empty for the usual ones.")


class AddToCartArgs(_Args):
    variant_id: uuid.UUID = Field(description="From get_product_details")
    quantity: int = Field(default=1, ge=1, le=50)


class PrepareOrderArgs(_Args):
    shipping_address_id: uuid.UUID = Field(description="From list_my_addresses")
    payment_method: Literal["CARD", "COD"] = Field(description="CARD = pay online, COD = cash on delivery")


class SaveInterestArgs(_Args):
    product_slug: Optional[str] = Field(default=None, min_length=1, max_length=220, description="Slug of the product they like, from search_products")
    notes: str = Field(min_length=5, max_length=1000, description="What they want, their budget, and that they will decide later - in the customer's words")


class ListOrdersArgs(_Args):
    limit: int = Field(default=5, ge=1, le=10, description="How many of the most recent orders to return")


class OrderNumberArgs(_Args):
    order_number: str = Field(pattern=r"^ORD-\d{1,12}$", description="Like ORD-000012")


class CheckWarrantyArgs(_Args):
    purchased_product_id: uuid.UUID = Field(description="From list_my_purchases")


class CreateTicketArgs(_Args):
    purchased_product_id: Optional[uuid.UUID] = Field(default=None, description="The item concerned, from list_my_purchases")
    subject: str = Field(min_length=3, max_length=200, description="Short title of the problem")
    description: str = Field(min_length=10, max_length=2000, description="What is wrong and since when, in the customer's words")
    category: Optional[TicketCategory] = None


class ListTicketsArgs(_Args):
    ticket_status: Optional[TicketStatus] = None


class TicketNumberArgs(_Args):
    ticket_number: str = Field(pattern=r"^TKT-\d{1,12}$", description="Like TKT-000001")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]


_SPECS = [
    # ---- Scenario 1: buying
    ToolSpec("search_products",
             "Search the shop's catalogue by words and/or budget. Use it whenever the customer describes what they want. "
             "Returns names, slugs, starting prices and availability.", SearchProductsArgs),
    ToolSpec("recommend_products",
             "Rank LAPTOPS for a use case (machine_learning, programming, office, gaming, graphic_design, video_editing) "
             "and an optional budget. The shop's fixed rules decide the scores from stored specifications; you only explain "
             "the result. Use it when the customer asks which laptop to buy or says what they need it for. For other kinds "
             "of product use search_products.", RecommendProductsArgs),
    ToolSpec("compare_products",
             "Show 2 to 5 products side by side with their stored specifications and prices. Use it when the customer "
             "asks how products differ or which of them is better. A value of null means the shop has not recorded it.",
             CompareProductsArgs),
    ToolSpec("get_product_details",
             "Get full details of one product: description, specifications and its variants with exact prices and "
             "variant ids. Use it after the customer picks a product, before add_to_cart.", GetProductDetailsArgs),
    ToolSpec("save_interest",
             "Record the customer's interest so the sales team can follow up. Use it ONLY when the customer is interested but "
             "does not want to order now (for example 'maybe later', 'remind me', 'let me think', 'please contact me'). "
             "Never use it when they are ordering. Returns a lead number; report it only from this result.", SaveInterestArgs),
    ToolSpec("add_to_cart", "Put a product variant into the customer's cart.", AddToCartArgs),
    ToolSpec("view_cart", "Show what is currently in the customer's cart.", NoArgs),
    ToolSpec("list_my_addresses", "List the customer's saved addresses. Needed to choose where to ship.", NoArgs),
    ToolSpec("prepare_order",
             "Work out the order summary (items, shipping, total) from the cart WITHOUT placing the order. Show the result "
             "to the customer and ask them to confirm. Never skip this step.", PrepareOrderArgs),
    ToolSpec("place_order",
             "Place the order for the summary the customer was shown. It only works after the customer has replied to "
             "your summary with a new message. Never call it in the same turn as prepare_order.", NoArgs),
    ToolSpec("get_payment_link",
             "Get the online payment link for a CARD order the customer has placed. Not for cash-on-delivery orders.",
             OrderNumberArgs),
    ToolSpec("list_my_orders",
             "List the customer's own orders, newest first, with order number, date, order status, payment status and "
             "total. Use it when the customer talks about an order without giving its number ('my last order', 'my order'), "
             "then use the number from this result.", ListOrdersArgs),
    ToolSpec("check_payment_status",
             "Check the TRUSTED backend record for an order: order status, payment status and invoice number. Use it "
             "whenever the customer says they paid or asks about payment. An order is paid only if payment_status is PAID.",
             OrderNumberArgs),
    ToolSpec("get_invoice", "Get the invoice of an order. It exists only after payment is verified.", OrderNumberArgs),
    # ---- Scenario 2: complaint
    ToolSpec("list_my_purchases",
             "List the products the customer has bought, with warranty end dates. Use it to find the item a complaint is about.",
             NoArgs),
    ToolSpec("check_warranty",
             "Check whether one purchased item is under warranty today. Returns covered (true/false) and a reason.",
             CheckWarrantyArgs),
    ToolSpec("create_support_ticket",
             "Create a support ticket for a problem. Only call it once you know what is wrong. Returns the ticket number "
             "and status. Report them only from this result.", CreateTicketArgs),
    # ---- Scenario 3: ticket status
    ToolSpec("list_my_tickets", "List the customer's support tickets with their current status.", ListTicketsArgs),
    ToolSpec("get_ticket_status",
             "Get the latest status, status history and replies of one of the customer's tickets.", TicketNumberArgs),
]

TOOLS: dict[str, ToolSpec] = {spec.name: spec for spec in _SPECS}


def tool_schemas() -> list[dict]:
    """The list sent to the model, in a provider-neutral shape (each provider adapter reshapes it)."""
    return [
        {"name": s.name, "description": s.description, "parameters": s.args_model.model_json_schema()} for s in _SPECS
    ]
