"""A scripted stand-in for a real language model, used for development and automated tests (LLM_PROVIDER=mock).

It is NOT intelligent. It spots a few keywords in the customer's message, asks for the matching tool, and fills a fixed
reply template from the tool's result. It exists so the whole pipeline (chat endpoint, tool loop, security checks,
logging) can be built and tested without an API key or any cost. It speaks exactly the same message format a real
model does, so swapping in a real provider changes nothing else.

What it cannot do: understand free wording, ask clever follow-up questions, or recommend from a vague description.
"""
import json
import re
import uuid

from app.ai.llm_client import LLMReply, ToolCall

COMPLAINT_WORDS = (
    "not working", "broken", "damaged", "defect", "faulty", "wobbl", "complain", "problem with", "issue with", "not charging",
    "stopped working", "doesn't work", "does not work", "warranty", "cracked", "leak", "not turning on", "problem", "issue",
)
SEARCH_WORDS = ("need", "looking for", "want", "buy", "recommend", "show me", "budget", "suggest", "searching", "find me")
LATER_WORDS = (
    "maybe later", "not now", "remind me", "let me think", "think about it", "contact me", "call me", "follow up with me",
    "notify me", "buy later", "decide later", "buy it later", "get back to you",
)
STOP_WORDS = {
    "i", "need", "want", "looking", "for", "a", "an", "the", "with", "budget", "under", "of", "my", "to", "me", "show", "some",
    "good", "please", "buy", "recommend", "suggest", "find", "searching", "below", "within", "up", "upto", "and", "is", "it",
    "that", "can", "you", "would", "like", "have", "something", "about", "any", "aed", "inr", "rs", "usd",
}
AFFIRMATIVE = re.compile(r"^\s*(yes|yeah|yep|sure|ok|okay|confirm|confirmed|go ahead|place it|please do)\b", re.I)
ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "cheapest": 1}
HELP = (
    "Hello! I can help you find and buy products, report a problem with something you bought, or check a support ticket. "
    "What would you like to do?"
)


def _call(name: str, **arguments) -> LLMReply:
    return LLMReply(tool_calls=[ToolCall(id=f"mock_{uuid.uuid4().hex[:10]}", name=name, arguments=arguments)])


def _say(text: str) -> LLMReply:
    return LLMReply(text=text)


def _pretty(status: str) -> str:
    return status.replace("_", " ").title()


class MockLLM:
    # ------------------------------------------------------------ reading the conversation
    @staticmethod
    def _latest(messages: list[dict], tool_name: str) -> dict | None:
        for m in reversed(messages):
            if m["role"] == "tool" and m.get("name") == tool_name:
                return json.loads(m["content"])
        return None

    @staticmethod
    def _last_assistant_text(messages: list[dict]) -> str:
        for m in reversed(messages[:-1]):  # skip the customer's newest message
            if m["role"] == "assistant" and m.get("content"):
                return m["content"].lower()
        return ""

    @staticmethod
    def _user_texts(messages: list[dict]) -> list[str]:
        return [m["content"] for m in messages if m["role"] == "user"]

    @staticmethod
    def _pick_index(text: str, count: int) -> int | None:
        t = text.lower()
        m = re.search(r"(?:option|number|no\.?|#|variant|item)\s*(\d+)", t) or re.fullmatch(r"\s*(\d+)\s*[.!]?\s*", t)
        index = int(m.group(1)) if m else next((n for word, n in ORDINALS.items() if word in t), None)
        if "last" in t and index is None:
            index = count
        return index if index and 1 <= index <= count else None

    @staticmethod
    def _quantity(text: str) -> int:
        m = re.search(r"(\d+)\s*(?:x|pcs|pieces|units|items|of)\b", text.lower()) or re.search(r"quantity\s*(\d+)", text.lower())
        return max(1, min(int(m.group(1)), 50)) if m else 1

    @staticmethod
    def _budget(text: str) -> float | None:
        m = re.search(
            r"(?:under|below|budget(?:\s+of)?|up\s*to|upto|within|max(?:imum)?)\s*(?:aed|inr|₹|rs\.?|\$)?\s*([\d,]+(?:\.\d+)?)",
            text.lower(),
        )
        return float(m.group(1).replace(",", "")) if m else None

    @staticmethod
    def _keyword(text: str) -> str | None:
        words = [w for w in re.findall(r"[a-z]+", text.lower()) if w not in STOP_WORDS and len(w) >= 3]
        return words[0] if words else None

    # ------------------------------------------------------------------- entry point
    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMReply:
        last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
        text = messages[last_user]["content"]
        if messages[-1]["role"] == "tool":  # a tool just answered: decide the next step or write the reply
            return self._after_tool(messages, messages[-1]["name"], json.loads(messages[-1]["content"]), text)
        return self._new_message(messages, text)

    # ------------------------------------------------------------ a new customer message
    def _new_message(self, messages: list[dict], text: str) -> LLMReply:
        t = text.lower()
        before = self._last_assistant_text(messages)

        if m := re.search(r"tkt-\d+", t):
            return _call("get_ticket_status", ticket_number=m.group(0).upper())
        if (m := re.search(r"ord-\d+", t)) and any(w in t for w in ("paid", "payment", "pay", "invoice", "status")):
            return _call("check_payment_status", order_number=m.group(0).upper())

        if AFFIRMATIVE.match(text):
            if "reply yes to place the order" in before:
                return _call("place_order")
            if "reply yes to create the ticket" in before:
                return self._create_ticket_from_history(messages)

        if any(w in t for w in LATER_WORDS) and not any(w in t for w in ("ticket", "complaint")):
            return self._save_interest_from_history(messages, text, before)

        if "card or cash on delivery" in before and re.search(r"\b(card|cash|cod)\b", t):
            return self._prepare_from_history(messages, "CARD" if "card" in t else "COD")

        if "reply 'variant" in before and (details := self._latest(messages, "get_product_details")):
            variants = [v for v in details["variants"] if v["in_stock"]]
            if (n := self._pick_index(text, len(variants))):
                return _call("add_to_cart", variant_id=variants[n - 1]["variant_id"], quantity=self._quantity(text))

        if "which item is this about" in before and (found := self._latest(messages, "list_my_purchases")):
            if (n := self._pick_index(text, len(found["purchases"]))):
                return _call("check_warranty", purchased_product_id=found["purchases"][n - 1]["purchased_product_id"])

        if "which one you'd like" in before and (found := self._latest(messages, "search_products")):
            if (n := self._pick_index(text, len(found["products"]))):
                return _call("get_product_details", slug=found["products"][n - 1]["slug"])

        if "which ticket" in before and (found := self._latest(messages, "list_my_tickets")):
            if (n := self._pick_index(text, len(found["tickets"]))):
                return _call("get_ticket_status", ticket_number=found["tickets"][n - 1]["ticket_number"])

        if ("status" in t or "update" in t or "follow" in t) and any(w in t for w in ("ticket", "complaint", "problem", "issue")):
            return _call("list_my_tickets")
        if "my tickets" in t:
            return _call("list_my_tickets")

        if any(w in t for w in COMPLAINT_WORDS):
            return _call("list_my_purchases")

        if any(w in t for w in ("i paid", "payment done", "paid already", "check payment", "payment status", "have paid")):
            placed = self._latest(messages, "place_order")
            if placed:
                return _call("check_payment_status", order_number=placed["order_number"])
            return _say("Which order do you mean? Please send me the order number (it looks like ORD-000012).")

        if any(w in t for w in SEARCH_WORDS):
            args: dict = {}
            if keyword := self._keyword(text):
                args["query"] = keyword
            if (budget := self._budget(text)) is not None:
                args["max_price"] = budget
            return _call("search_products", **args)

        return _say(HELP)

    # ------------------------------------------------- multi-step flows that restart from history
    def _prepare_from_history(self, messages: list[dict], method: str) -> LLMReply:
        found = self._latest(messages, "list_my_addresses")
        shipping = [a for a in (found or {}).get("addresses", []) if a["type"] == "SHIPPING"]
        if not shipping:
            return _say("I could not find a shipping address on your account. Please add one first.")
        chosen = next((a for a in shipping if a["is_default"]), shipping[0])
        return _call("prepare_order", shipping_address_id=chosen["address_id"], payment_method=method)

    def _save_interest_from_history(self, messages: list[dict], text: str, before: str) -> LLMReply:
        """The customer likes something but will decide later. Which product? The one they just picked, if any."""
        args: dict = {"notes": text[:1000]}
        found = self._latest(messages, "search_products")
        details = self._latest(messages, "get_product_details")
        if "which one you'd like" in before and found and (n := self._pick_index(text, len(found["products"]))):
            args["product_slug"] = found["products"][n - 1]["slug"]
        elif "variant" in before and details:
            args["product_slug"] = details["slug"]
        if len(args["notes"].strip()) < 5:
            return _say("Could you tell me a little more about what you are interested in?")
        return _call("save_interest", **args)

    def _create_ticket_from_history(self, messages: list[dict]) -> LLMReply:
        warranty = self._latest(messages, "check_warranty")
        complaint = next((u for u in reversed(self._user_texts(messages)) if any(w in u.lower() for w in COMPLAINT_WORDS)), "")
        if warranty is None:
            return _say("I need to know which item this is about first. Could you tell me which product has the problem?")
        if len(complaint) < 10:
            return _say("Could you describe the problem in a little more detail (what is wrong and since when)?")
        return _call(
            "create_support_ticket", purchased_product_id=warranty["purchased_product_id"],
            subject=f"Problem with {warranty['product_name']}"[:200], description=complaint[:2000],
        )

    # --------------------------------------------------------------- after a tool answered
    def _after_tool(self, messages: list[dict], name: str, data: dict, user_text: str) -> LLMReply:
        if "error" in data:
            if name == "get_payment_link":
                placed = self._latest(messages, "place_order") or {}
                return _say(f"Your order {placed.get('order_number', '')} was placed, but I could not get the payment link: {data['error']}")
            return _say(f"Sorry, I could not complete that: {data['error']}")

        handler = getattr(self, f"_then_{name}", None)
        return handler(messages, data, user_text) if handler else _say("Done.")

    # ---- Scenario 1
    def _then_search_products(self, messages, data, user_text):
        products = data["products"]
        if not products:
            return _say("I could not find matching products in stock. Would you like to try a different product or budget?")
        lines = [f"{i}. {p['name']} - from {p['currency']} {p['price_from']}" for i, p in enumerate(products, 1)]
        return _say("Here is what I found:\n" + "\n".join(lines) + "\nTell me which one you'd like (for example: option 1).")

    def _then_save_interest(self, messages, data, user_text):
        what = f" in {data['product_name']}" if data["product_name"] else ""
        if data["already_existed"]:
            return _say(f"I have added this to your existing interest{what} ({data['lead_number']}). Our team may get in touch. This is not an order.")
        return _say(
            f"Your interest{what} is saved ({data['lead_number']}). Our team may get in touch with you. "
            "This is not an order, and nothing is reserved. Just message me when you are ready to buy."
        )

    def _then_get_product_details(self, messages, data, user_text):
        variants = [v for v in data["variants"] if v["in_stock"]]
        if not variants:
            return _say(f"Sorry, {data['name']} is currently out of stock.")
        if len(variants) == 1:
            return _call("add_to_cart", variant_id=variants[0]["variant_id"], quantity=self._quantity(user_text))
        lines = [f"{i}. {v['variant_name'] or v['sku']} - {v['currency_code']} {v['unit_price']}" for i, v in enumerate(variants, 1)]
        return _say(f"{data['name']} comes in these options:\n" + "\n".join(lines) + "\nReply 'variant 1', 'variant 2', ... to choose.")

    def _then_add_to_cart(self, messages, data, user_text):
        return _call("list_my_addresses")

    def _then_list_my_addresses(self, messages, data, user_text):
        shipping = [a for a in data["addresses"] if a["type"] == "SHIPPING"]
        if not shipping:
            return _say("Your item is in the cart, but you have no shipping address yet. Please add one to your account, then tell me and I will continue.")
        said = " ".join(self._user_texts(messages)).lower()
        if re.search(r"\b(card)\b", said):
            return self._prepare_from_history(messages, "CARD")
        if re.search(r"\b(cash|cod)\b", said):
            return self._prepare_from_history(messages, "COD")
        return _say("The item is in your cart. Would you like to pay by card or cash on delivery?")

    def _then_view_cart(self, messages, data, user_text):
        if not data["items"]:
            return _say("Your cart is empty.")
        lines = [f"- {i['quantity']} x {i['product_name']} ({data['currency']} {i['unit_price']})" for i in data["items"]]
        return _say("In your cart:\n" + "\n".join(lines) + f"\nSubtotal: {data['currency']} {data['subtotal']}")

    def _then_prepare_order(self, messages, data, user_text):
        lines = [f"- {i['quantity']} x {i['product_name']} ({data['currency']} {i['unit_price']} each)" for i in data["items"]]
        method = "card" if data["payment_method"] == "CARD" else "cash on delivery"
        return _say(
            "Here is your order summary:\n" + "\n".join(lines)
            + f"\nSubtotal: {data['currency']} {data['subtotal']}\nShipping: {data['currency']} {data['shipping']}"
            + f"\nTotal: {data['currency']} {data['grand_total']} (VAT included: {data['vat_included']})"
            + f"\nShip to: {data['ship_to']}\nPayment: {method}\nReply yes to place the order."
        )

    def _then_place_order(self, messages, data, user_text):
        if data["payment_method"] == "CARD":
            return _call("get_payment_link", order_number=data["order_number"])
        return _say(
            f"Your order {data['order_number']} has been placed. Total: {data['currency']} {data['grand_total']}. "
            "You will pay when it is delivered."
        )

    def _then_get_payment_link(self, messages, data, user_text):
        return _say(
            f"Your order {data['order_number']} is placed. Please pay securely here: {data['payment_url']} "
            "After you pay, tell me and I will check the payment."
        )

    def _then_check_payment_status(self, messages, data, user_text):
        if data["is_paid"]:
            return _call("get_invoice", order_number=data["order_number"])
        return _say(
            f"Order {data['order_number']}: the payment status is {_pretty(data['payment_status'])}. "
            "I cannot confirm a payment yet, so the order is not marked as paid."
        )

    def _then_get_invoice(self, messages, data, user_text):
        return _say(
            f"Your payment is confirmed. Invoice {data['invoice_number']} for order {data['order_number']} "
            f"(total {data['currency']} {data['grand_total']}) is ready."
        )

    # ---- Scenario 2
    def _then_list_my_purchases(self, messages, data, user_text):
        purchases = data["purchases"]
        if not purchases:
            return _say("I could not find any purchases on your account, so I cannot check a warranty. Please contact support.")
        complaint = user_text.lower()
        matches = [p for p in purchases if any(w in complaint for w in re.findall(r"[a-z]{4,}", p["product_name"].lower()))]
        if len(matches) == 1 or (not matches and len(purchases) == 1):
            return _call("check_warranty", purchased_product_id=(matches or purchases)[0]["purchased_product_id"])
        lines = [f"{i}. {p['product_name']} (order {p['order_number']}, bought {p['purchase_date']})" for i, p in enumerate(purchases, 1)]
        return _say("Which item is this about? Reply with its number:\n" + "\n".join(lines))

    def _then_check_warranty(self, messages, data, user_text):
        return _say(
            f"{data['product_name']}: {data['reason']} "
            "Reply yes to create the ticket for this problem, or tell me more about what is wrong."
        )

    def _then_create_support_ticket(self, messages, data, user_text):
        if data["already_existed"]:
            return _say(f"You already have this ticket open: {data['ticket_number']}. Its current status is {_pretty(data['status'])}.")
        return _say(
            f"Your support ticket has been created successfully. Your ticket number is {data['ticket_number']}. "
            f"The current status is {_pretty(data['status'])}."
        )

    # ---- Scenario 3
    def _then_list_my_tickets(self, messages, data, user_text):
        tickets = data["tickets"]
        if not tickets:
            return _say("You do not have any support tickets. Would you like to report a problem?")
        if len(tickets) == 1:
            return _call("get_ticket_status", ticket_number=tickets[0]["ticket_number"])
        lines = [f"{i}. {t['ticket_number']} - {t['subject']} ({_pretty(t['status'])})" for i, t in enumerate(tickets, 1)]
        return _say("Which ticket do you mean? Reply with its number:\n" + "\n".join(lines))

    def _then_get_ticket_status(self, messages, data, user_text):
        text = f"Ticket {data['ticket_number']} ({data['subject']}) is currently {_pretty(data['status'])}."
        latest = next((u for u in reversed(data["updates"]) if u["message"]), None)
        if latest:
            text += f" Latest update: {latest['message']}"
        return _say(text)
