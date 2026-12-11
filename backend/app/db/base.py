# Import every model here so Alembic autogenerate can see all tables.
from app.db.session import Base  # noqa: F401
from app.models.customer import Customer  # noqa: F401
from app.models.category import Category  # noqa: F401
from app.models.brand import Brand  # noqa: F401
from app.models.product import Product, ProductVariant, ProductImage  # noqa: F401
from app.models.customer_address import CustomerAddress  # noqa: F401
from app.models.customer_auth_session import CustomerAuthSession  # noqa: F401
from app.models.lead import Lead, LeadInteraction  # noqa: F401
from app.models.order import Order, OrderItem, OrderStatusHistory  # noqa: F401
from app.models.payment import Payment  # noqa: F401
from app.models.invoice import Invoice  # noqa: F401
from app.models.purchased_product import PurchasedProduct  # noqa: F401
from app.models.warranty_record import WarrantyRecord  # noqa: F401
from app.models.ticket import SupportTicket, TicketUpdate, TicketMessage  # noqa: F401
from app.models.agent_log import AgentConversation, AgentMessage, AgentToolLog  # noqa: F401
from app.models.cart import Cart, CartItem  # noqa: F401
from app.models.staff_user import StaffUser  # noqa: F401
from app.models.inventory_movement import InventoryMovement  # noqa: F401
from app.models.payment_webhook_event import PaymentWebhookEvent  # noqa: F401
