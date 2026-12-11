"""Stripe calls this URL by itself when a payment succeeds or a payment page expires. Not for customers or staff."""
from typing import Optional

from fastapi import APIRouter, Header, Request
from fastapi.concurrency import run_in_threadpool

from app.api.deps import DbSession
from app.services import payment_service

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


@router.post("/stripe")
async def stripe_webhook(request: Request, db: DbSession, stripe_signature: Optional[str] = Header(None, alias="Stripe-Signature")):
    payload = await request.body()  # the exact bytes Stripe signed
    await run_in_threadpool(payment_service.handle_webhook, db, payload, stripe_signature)
    return {"received": True}