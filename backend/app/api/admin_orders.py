import uuid
"""Orders for staff. Every staff role can look; only ADMIN and SUPPORT can change the status."""
from typing import Optional

from fastapi import APIRouter, Query

from app.api.deps import CurrentStaff, DbSession, OrderStaff
from app.schemas.common import Page
from app.schemas.order import AdminOrderDetail, AdminOrderSummary, OrderStatus, StatusChangeIn
from app.services import order_service

router = APIRouter(prefix="/admin/orders", tags=["Admin Orders"])


@router.get("", response_model=Page[AdminOrderSummary])
def list_orders(
    staff: CurrentStaff,
    db: DbSession,
    status: Optional[OrderStatus] = None,
    payment_status: Optional[str] = Query(None, description="UNPAID, PAID, REFUND_PENDING"),
    q: Optional[str] = Query(None, max_length=100, description="Order number, customer name, email, phone or CUS- number"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return order_service.admin_orders(db, status=status, payment_status=payment_status, q=q, page=page, page_size=page_size)


@router.get("/{order_id}", response_model=AdminOrderDetail)
def get_order(order_id: uuid.UUID, staff: CurrentStaff, db: DbSession):
    return order_service.admin_order(db, order_id)


@router.post("/{order_id}/status", response_model=AdminOrderDetail)
def change_status(order_id: uuid.UUID, body: StatusChangeIn, staff: OrderStaff, db: DbSession):
    """Moves the order along: CONFIRMED -> PROCESSING -> SHIPPED -> COMPLETED, or CANCELLED. Admin and Support only (Sales can look)."""
    return order_service.change_status(db, order_id, body.new_status, body.note, staff.staff_id)
