"""Shared test setup. The tests NEVER touch your real database and NEVER call Stripe or a real AI model.

How it is kept safe:
1. Before the app is imported, the environment is changed so the app connects to a separate throwaway database
   (AI_CRM_TEST_PYTEST), uses the mock AI, and has no Stripe keys.
2. A session fixture creates that database, builds the tables with the real Alembic migrations (so migrations are
   tested too), and drops it again at the end.
3. Before each test file, every table is emptied and the counters restart, so each file starts from a clean shop.
"""
import os

TEST_DB = "AI_CRM_TEST_PYTEST"

# These must be set BEFORE any `app` module is imported: settings are read once, at import time.
os.environ["DB_NAME"] = TEST_DB
os.environ["LLM_PROVIDER"] = "mock"
os.environ["LLM_API_KEY"] = ""
os.environ["STRIPE_SECRET_KEY"] = ""
os.environ["STRIPE_WEBHOOK_SECRET"] = ""

from pathlib import Path  # noqa: E402

import psycopg2  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.config import settings  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent


def _maintenance_connection():
    conn = psycopg2.connect(
        host=settings.db_host, port=settings.db_port, user=settings.db_user, password=settings.db_password, dbname="postgres",
    )
    conn.autocommit = True
    return conn


@pytest.fixture(scope="session", autouse=True)
def test_database():
    assert settings.db_name == TEST_DB, "refusing to run: the tests are not pointed at the throwaway database"
    conn = _maintenance_connection()
    cur = conn.cursor()
    cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
    cur.execute(f'CREATE DATABASE "{TEST_DB}"')

    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")  # builds every table from the real migrations

    yield

    from app.db.session import engine
    engine.dispose()
    cur.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}" WITH (FORCE)')
    conn.close()


@pytest.fixture(scope="module")
def clean_db(test_database):
    """Empties every table (and restarts the ORD-/INV-/TKT-/LEAD- counters) before each test file."""
    from app.db import base  # noqa: F401  (loads every model)
    from app.db.session import Base, engine

    names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    yield
