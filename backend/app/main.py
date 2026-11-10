from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db

app = FastAPI(title=settings.app_name)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/health/db")
def health_db(db: Session = Depends(get_db)):
    try:
        name = db.execute(text("SELECT current_database()")).scalar_one()
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database connection failed")
    return {"status": "ok", "database": name}