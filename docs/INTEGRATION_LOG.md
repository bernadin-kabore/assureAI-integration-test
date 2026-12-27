# AssureAI integration log

A record of validating AssureAI against this repository. Each step lists what was actually run
and what happened, including failures. Nothing here is a projected result.

| Step | Status |
|---|---|
| 1. Prepare the integration repository | Done locally, see below |
| 2. Prepare AssureAI for real integration | Not started |
| 3. Observe mode | Not started |
| 4. Enforce mode | Not started |
| 5. Orchestrate mode | Not started |
| 6. CI/CD integration | Not started |

## Step 1: prepare the integration repository

**Source.** The application was extracted from AssureAI's `examples/ecommerce` demo app. Reused:
the module layout, the models, the auth, catalog, cart, order and payment code, and the mock payment
provider (unchanged). Not copied: the demo `scenarios/` and `assurance_harness.py`, which only
serve AssureAI's seeded demo, and the placeholder team names in `CODEOWNERS`.

**Changed to make it a standalone application:**

- The schema now comes from Alembic migrations; the demo created tables at startup.
- New: order line items with captured prices, atomic stock reservation, order listing, cart
  quantity updates and merging, `/api/auth/me`, categories, `/readyz`, security headers, input
  validation, a production check on the signing secret, and the frontend.
- All API routes moved under `/api/` so the frontend can be served at `/`.

**Defect found while testing in a browser.** Registering and then signing in immediately failed
with 401. The request-scoped database session committed after the response had been sent, so a
fast follow-up request could run before the write was visible, and a failed commit would still have
returned 2xx. The demo app has the same flaw. Fixed by using a function-scoped session
(`DbSession` in `app/db.py`), which commits before responding. `tests/test_transactions.py` fails
on the old code and passes on the fix.

**Results (local, Windows, Docker Desktop):**

| Check | Result |
|---|---|
| `ruff check`, `ruff format --check` | clean |
| `pytest` on SQLite | 37 passed, 1 skipped (PostgreSQL-only) |
| `pytest` on PostgreSQL 16 | 38 passed |
| Concurrent last-unit race (PostgreSQL) | exactly one 201 and one 409, 5 of 5 runs |
| `alembic upgrade`, `check`, `downgrade`, `upgrade` on PostgreSQL | clean, no drift |
| `docker compose up`: app and db healthy, migrations applied, catalog seeded, app runs as uid 10001 | pass |
| Browser end-to-end (Edge, headless) against the compose stack: sign up, filter, cart, order, pay, sign out | pass, no console errors |

**Not yet verified:** the GitHub Actions workflow has not run, because nothing has been pushed.
