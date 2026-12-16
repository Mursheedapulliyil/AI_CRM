import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import (
    addresses, admin_auth, admin_catalog, admin_leads, admin_orders, admin_tickets, auth, cart, catalog, chat, chat_ws,
    invoices, leads, orders, purchases, recommendations, tickets, webhooks,
)
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.db import base  # noqa: F401  (loads every model so SQLAlchemy knows all tables)
from app.db.session import get_db
from app.services import payment_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Starts the small background job that cancels card orders nobody paid for."""
    stop = threading.Event()
    if settings.expire_job_enabled and settings.stripe_secret_key:
        threading.Thread(target=payment_service.run_expire_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title=settings.app_name, lifespan=lifespan)
register_exception_handlers(app)

# Without this a browser refuses to let the shop website (another address) read the API's answers.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth.router)
app.include_router(admin_auth.router)
app.include_router(catalog.router)
app.include_router(recommendations.router)
app.include_router(admin_catalog.router)
app.include_router(addresses.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(admin_orders.router)
app.include_router(invoices.router)
app.include_router(purchases.router)
app.include_router(tickets.router)
app.include_router(admin_tickets.router)
app.include_router(leads.router)
app.include_router(admin_leads.router)
app.include_router(chat.router)
app.include_router(chat_ws.router)
app.include_router(webhooks.router)


@app.get("/health", tags=["Health"])
def health():
    return {"status": "ok"}


@app.get("/health/db", tags=["Health"])
def health_db(db: Session = Depends(get_db)):
    try:
        name = db.execute(text("SELECT current_database()")).scalar_one()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database connection failed")
    return {"status": "ok", "database": name}