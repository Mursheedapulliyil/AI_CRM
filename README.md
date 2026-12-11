# AI-Powered CRM + E-commerce

A FastAPI + PostgreSQL online shop with an AI sales and support assistant. Customers can browse, order and pay
(Stripe test mode or cash on delivery), get invoices and warranties, open support tickets, and talk to an AI assistant
that does all of that through a strict, audited set of tools.

## What works today (backend)

| Area | Highlights |
|---|---|
| Accounts | Customer register/login, staff login (roles ADMIN, SUPPORT), Argon2 passwords, JWT |
| Catalog | Categories (tree), brands, products with variants, images, stock with movement history |
| Shopping | Addresses, cart, checkout (card or cash on delivery), order status flow, cancellation |
| Payments | Stripe Checkout with a signed webhook as the only trusted proof of card payment |
| After-sales | Invoices, purchased products, per-unit warranty with a coverage check |
| Support | Tickets with status history, replies, staff-only notes |
| Leads | Customer interest capture, staff follow-up, automatic conversion when the customer orders |
| AI assistant | `POST /chat/messages`: 16 tools, confirmation before ordering, payment verified from the database, full audit log. Model is selectable in `.env`: `mock` (no key), `gemini` (tested live) or `anthropic` (Claude) |
| Quality | 46 pytest tests on a throwaway database; docs in [docs/](docs/README.md) |

Not built yet: real LLM provider, storefront (Next.js), admin panel (React), shipping/tax/email/legal pages, production hardening.

## Documentation

Start at [docs/README.md](docs/README.md): architecture, database (ER diagram), workflows, the AI agent, the generated
API reference and tool list, and testing.

## Setup

Needs Python 3.11+ and PostgreSQL 14+.

```
cd backend
python -m venv crm_env
crm_env\Scripts\activate          (Windows cmd)     # Mac/Linux: source crm_env/bin/activate
pip install -r requirements.txt
```

Create an empty database in pgAdmin or psql:

```sql
CREATE DATABASE "AI_CRM_DB";
```

Configure the environment:

```
copy .env.example .env            # Mac/Linux: cp .env.example .env
```

Open `.env` and set at least `DB_PASSWORD` and a long random `SECRET_KEY` (32+ characters). Optional settings are
explained in `.env.example` (Stripe test keys, company details for invoices, warranty length, AI provider).
`.env` holds secrets and is never committed.

Create the tables and the first admin:

```
alembic upgrade head
python -m scripts.create_admin --email admin@yourstore.com --name "Store Admin"
python -m scripts.seed_categories
```

Run:

```
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs. Customers: **POST /auth/register**, then **Authorize** under *CustomerAuth*.
Staff: **Authorize** under *StaffAuth* with the admin email in `username`. Try the assistant with **POST /chat/messages**.

## Tests

```
python -m pytest
```

Uses its own throwaway database (`AI_CRM_TEST_PYTEST`); your real data is never touched. Details in [docs/testing.md](docs/testing.md).

## Useful commands (run from `backend/`)

| Command | What it does |
|---|---|
| `alembic upgrade head` | Apply database changes (run after pulling new code) |
| `python -m pytest` | Run the test suite |
| `python -m scripts.generate_docs` | Rebuild `docs/api-reference.md` and `docs/ai-prompt-and-tools.md` |
| `python -m scripts.backfill_paid_orders` | One-time: create invoices/warranties for orders paid before that feature existed |

## Folder layout

```
backend/
  app/        api, services, repositories, models, schemas, core, ai
  migrations/ Alembic
  scripts/    admin, seed data, docs generator
  tests/      pytest suite
docs/         documentation + the mentor's PDFs
```

## Rules worth knowing

- Identity always comes from the login token, never from the request or the AI.
- An order becomes paid only through the verified Stripe webhook, or when staff complete a cash-on-delivery order.
- Stock can never go below zero; every change is recorded in `inventory_movements`.
- Catalog prices include VAT; one pricing function is used by checkout and by the AI's order summary.
- Swagger fills forms with placeholders (`"string"`, `0`). Delete the fields you do not need before clicking Execute.
