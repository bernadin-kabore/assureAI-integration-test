# AssureAI integration log

A record of validating AssureAI against this repository. Each step lists what was actually run
and what happened, including failures. Nothing here is a projected result.

| Step | Status |
|---|---|
| 1. Prepare the integration repository | Done locally, see below |
| 2. Prepare AssureAI for real integration | Done (see below) |
| 3. Observe mode | In progress (see below) |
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

## Step 2: prepare AssureAI for real integration

**Done and verified (local stack, 2026-12-26):**

| Check | Result |
|---|---|
| App authentication (JWT) and a real installation token | pass; token valid ~1 hour, never logged |
| The token is refused for a private repository outside the installation | pass (404) |
| Real non-demo org created, in observe mode; installation bound; this repository linked | pass |
| Demo and real data separate (orgs, repositories, installation binding; a demo admin gets 404/403 on the real org's repository, login and installation) | pass |
| Webhook endpoint: unsigned, wrong-secret and tampered deliveries rejected (401) | pass |
| Webhook replay: same delivery ID, and same signed body under a forged delivery ID, both ignored | pass, after a fix (below) |
| Webhook gateway: only `POST /api/v1/webhooks/github` with GitHub headers is forwarded; UI, API, metrics and health return 404 | pass (tested inside Docker, not publicly) |
| Secret values absent from both working trees, git, build contexts and container logs | pass |
| AssureAI suite: SQLite 85 passed (7 PostgreSQL-only skipped); PostgreSQL 92 passed | pass |

**Defects found and fixed in AssureAI:**

1. A repository was never linked to its installation if the `installation` webhook came before the
   admin bound the installation, which is the normal order, so scans and PR processing would fail.
   Added installation sync.
2. Webhook replay with a fresh `X-GitHub-Delivery` header was accepted, because the header is not
   covered by GitHub's signature. Fixed by deduplicating on the signed body too.
3. That replay rejection then failed with 500 on PostgreSQL. The audit write ran without a tenant
   under row-level security, and would have restarted the org's audit chain. Fixed.
4. Repository code could have run in the same process and container as the GitHub App key (the
   subprocess sandbox). It is now refused there; PR verification needs the docker sandbox.
5. Scans of GitHub repositories now record the real head commit, not a content hash.

**Live GitHub results (after the webhook was configured and `develop` was pushed):**

| Check | Result |
|---|---|
| GitHub's ping, through the Cloudflare tunnel and gateway, signed with a stale secret | rejected, 401 (correct) |
| The same ping redelivered after the secret was set | accepted, 200, processed |
| `installation`, `push` and `check_suite` deliveries after the push | accepted, 200; routed to the real org |
| The push to `develop`, now GitHub's default branch | first ignored: AssureAI still had `main` as default. Fixed: AssureAI now follows GitHub's default branch and audits the change |
| Real scan of `develop` | pinned to commit `92cdb16` (matches the local commit); 53 files, 8 services, 59 dependency edges, 113 symbols; frameworks fastapi, pytest, sqlalchemy |
| Risk classification | payments, auth, models and migrations critical. First scan rated `requirements*.txt` as low-risk documentation and left CODEOWNERS, the compose file and the entrypoint unclassified. Fixed in the scanner (new `dependencies` classification, high); org policy tightened to v2 through the policy-change flow (OPA: ALLOW, no weakening); forced rescan applied it |

**Owner decisions:** the App installation keeps access to six other repositories, and its extra
permissions (Actions read, Deployments read, Commit statuses write) are kept. AssureAI links only
this repository (`bind-installation --only`). Deliveries for the other repositories are recorded and
ignored.

**Not yet exercised live:** a push-triggered scan (the first push predates the default-branch fix),
pull request processing, check publication.

## Step 3: Observe mode

Run on 2026-12-26 against PR #1, "Reject cart quantities above available stock"
(`feature/cart-stock-limit` into `develop`), commits `3b5744b` and `1335aec`. Not merged.

**Setup:**
- The worker now runs the **docker sandbox** (owner approval: the worker gets the Docker socket,
  which is root-equivalent on this workstation). Repository code runs in a separate container
  with no network, a read-only filesystem, no capabilities, uid 1000 and CPU/memory/process limits;
  the GitHub App key and the Anthropic key are not mounted into it.
- The sandbox image for this repository (`assureai/verification-sandbox:integration-test`) pins the
  dependencies from this repository's reviewed baseline. It never installs anything from the PR.
- The Anthropic API key is mounted into AssureAI as a secret. The first two commits were reviewed
  with external LLM processing **off** (static mode, labelled that way). The owner then approved
  sending this repository's code to Anthropic, and external processing was enabled for the
  `assureai-it` org only, with Anthropic as the only allowed provider (audited; the demo org is
  unchanged).

**Defects found and fixed in AssureAI:**
1. The docker sandbox could not read its workspace (`PermissionError` on `/work`): the root worker
   created it 0700 and the sandbox runs as uid 1000. The workspace is now handed to uid 1000.
2. Check runs published to GitHub were not in the audit log, only publication failures. Each
   publication is now audited (`github.checks_published`, with every check's conclusion and the
   merge-gate decision).

**Results:**

| Check | Result |
|---|---|
| Sandbox self-test from the worker | shop suite 37 passed, 1 skipped (Postgres-only); probe confirmed no network, no secrets, uid 1000; workspace removed afterwards |
| `pull_request` webhooks (opened, synchronize) | accepted through the tunnel and gateway, routed to the real org; PR became change CHG-1001 (not demo) |
| Pushes to the feature branch | recorded and ignored (not the default branch), as designed |
| Risk classification | HIGH: `app/cart/routes.py` is in the public API and touches the database, with a wide dependency blast radius. Required checks: unit, secret scan, integration, API contract, behavioral tests; code-owner approval |
| Verification | ran in the docker sandbox on each commit (VER-101, VER-102): 38 passed, 1 skipped |
| Review (static mode) | 5 raw findings on the first commit, all docstring nits, all suppressed as linter-level. Second commit: 3, matched to the existing findings (same keys, `last_seen` moved); the 2 fixed by the commit were not raised again |
| Checks on GitHub | 6 `assurance/*` checks from the App on each commit; merge gate **neutral**, "AWAITING_VERIFICATION (observe mode)"; summary comment posted and updated in place |
| Audit | registration, state transitions, the settings change and each check publication recorded; chain valid (24 events) |
| Demo separation | `demo-shop` gained no changes or events from GitHub |

**AI review** (two empty "re-run" commits on the same PR, so the reviewed diff is unchanged):

| Commit | Result |
|---|---|
| `5a2e142` | 6 reviewers in hybrid mode on `claude-opus-5-5` (the HIGH-risk route): $0.26, 25 s. One substantive AI finding, from the test reviewer: no test covers a cart line whose product sells out after it was added. **AssureAI rejected it** as "symbol `set_quantity` not found in tests/test_cart.py": the finding pointed at the test file and quoted the code under test. A false rejection of a valid finding (fix 3 below) |
| `99757de` (after the fix) | $0.29, 26 s. 3 AI findings, none rejected, all accurate: the new 409 test does not check the PUT error message (score 54.2); no test that a sold-out line can still be removed (44.5); a missing product would be reported as "only 0 in stock" (409) instead of 404, possible only in theory because a product in a cart cannot be deleted (44.1). All low severity and below the publication threshold (60), so **suppressed, not posted** to GitHub, as the policy intends |

Total spend for this step: 12 Opus 5.5 calls, $0.54. No prompt-cache hits: the six reviewers each
send about 7,000 input tokens and none of it is cached.

**More defects found and fixed in AssureAI:**
3. AI findings had to cite a code excerpt and symbol from the file they point at. A missing-test
   finding points at the test file and quotes the code under test, so every such finding was
   rejected. The excerpt may now come from another file reviewed in the same commit, which is
   recorded as evidence. An excerpt found nowhere in the commit is still rejected as fabricated.
4. Each rejected finding was stored twice in the raw-findings record: once marked valid and once
   rejected. It is now stored once, with the rejection reason.
5. The audit event for changing organization settings recorded only which keys changed. It now
   records the old and new values. The event for enabling Anthropic (seq 18) was written before
   this fix and, as audit events are immutable, still shows only `keys: ["llm"]`.

**Not yet validated:**
- A published AI finding and an inline review comment on GitHub: every AI finding so far scored
  below the publication threshold. This is correct for these findings, but the publication path
  for AI findings has not run live.
- In Observe mode the merge gate reports `integration_tests`, `api_contract_tests` and
  `behavioral_tests` as missing. Integration evidence must come from CI (Step 6) and behavioral tests
  from a behavioral contract (Step 5). Until then, enforcing this policy would block every PR to
  this repository. Step 4 needs repository-specific required checks.
