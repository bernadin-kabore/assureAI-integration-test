# Shop

A small e-commerce service: accounts, a product catalog, a cart, orders and payments through a
**mock** payment provider. It is the test target for validating
[AssureAI](https://github.com/bernadin-kabore/assureAI) against a real GitHub repository, and it
runs on its own with no dependency on AssureAI.

No real payment network is ever contacted. `app/payments/provider.py` simulates a card API
(idempotency keys, declines, timeouts, outages) in memory.

## Features

| Area | What it does |
|---|---|
| Auth | Register, sign in, `GET /api/auth/me`. PBKDF2-SHA256 password hashes; HMAC-signed bearer tokens with expiry. |
| Catalog | List (paginated, filter by category), get one product, list categories. Public. |
| Cart | Add (merges quantities), set quantity, remove, clear. Per user. |
| Orders | Place an order from the cart: prices are captured as line items, stock is reserved atomically, and the whole order rolls back if any item is out of stock. |
| Payments | Pay an order through the mock provider. Declines and outages mark the order `payment_failed`; it can be paid again. Paying twice is refused. |
| Frontend | A single page (`app/static/`) served at `/`: catalog, cart, orders, sign-in. Plain JavaScript, no build step. |
| Ops | `/healthz`, `/readyz` (checks the database), `/metrics` (Prometheus), security headers on every response. |

## Run it

### Locally (SQLite)

```bash
python -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
alembic upgrade head            # creates ./shop.db
python -m app.seed              # optional sample catalog
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. API docs are at `/api/docs` (disabled when `SHOP_ENV=production`).

### Docker (PostgreSQL)

```bash
cp .env.example .env            # optional; defaults work for local use
docker compose up --build
```

The shop listens on http://127.0.0.1:8080 (change with `SHOP_HOST_PORT`). The container applies
migrations on start and loads the sample catalog. Stop with `docker compose down`; add `-v` to
delete the database volume.

## Tests

```bash
ruff check . && ruff format --check .
pytest                                    # SQLite
SHOP_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/shop_test pytest
```

`SHOP_TEST_DATABASE_URL` must point at a disposable database: the tests drop and recreate every
table. The concurrent-oversell test only runs on PostgreSQL. `tests/test_migrations.py` checks that
the Alembic migrations produce exactly the schema the models describe.

CI (`.github/workflows/ci.yml`) runs lint, the tests on SQLite and on PostgreSQL 16 (including a
migration upgrade/drift-check/downgrade cycle), then builds the image, starts the compose stack and
smoke-tests it.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `SHOP_ENV` | `development` | `production` requires `SHOP_SECRET_KEY` and hides the API docs. |
| `SHOP_DATABASE_URL` | `sqlite:///./shop.db` | SQLAlchemy URL, e.g. `postgresql+psycopg://…`. |
| `SHOP_SECRET_KEY` | dev-only value | Signs tokens. 32+ characters, required in production. |
| `SHOP_TOKEN_TTL_SECONDS` | `3600` | Token lifetime. |
| `SHOP_SEED_SAMPLE_DATA` | `0` | Docker only: `1` loads the sample catalog on start. |

## Layout

```
app/
  auth/        registration, sign-in, token checks
  catalog/     products and categories
  cart/        per-user cart
  orders/      order placement and stock reservation
  payments/    payment service and the mock provider
  static/      frontend
  config.py  db.py  models.py  main.py  seed.py
migrations/    Alembic migrations (the only way the schema is created)
tests/
docker/        container entrypoint
```

## Known limitations

These are deliberate for a test application, not oversights to copy:

- Payments are mocked; there is no webhook from a real provider and no refunds.
- Tokens cannot be revoked before they expire, and there is no rate limiting on sign-in.
- `/metrics` is unauthenticated; restrict it at the network layer if this is ever exposed.
- No admin interface: products are loaded with `python -m app.seed` or directly in the database.

See [docs/INTEGRATION_LOG.md](docs/INTEGRATION_LOG.md) for the AssureAI validation record.
