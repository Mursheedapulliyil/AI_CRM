from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import admin_auth, admin_catalog, auth, catalog
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.db import base  # noqa: F401  (loads every model so SQLAlchemy knows all tables)
from app.db.session import get_db

app = FastAPI(title=settings.app_name)
register_exception_handlers(app)

app.include_router(auth.router)
app.include_router(admin_auth.router)
app.include_router(catalog.router)
app.include_router(admin_catalog.router)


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