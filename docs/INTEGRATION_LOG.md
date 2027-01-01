# AssureAI integration log

A record of validating AssureAI against this repository. Each step lists what was actually run
and what happened, including failures. Nothing here is a projected result.

| Step | Status |
|---|---|
| 1. Prepare the integration repository | Done locally, see below |
| 2. Prepare AssureAI for real integration | Done (see below) |
| 3. Observe mode | Done (see below) |
| 4. Enforce mode | Done (see below) |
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

**Still open after PR #1:**
- In Observe mode the merge gate reports `integration_tests`, `api_contract_tests` and
  `behavioral_tests` as missing. Integration evidence must come from CI (Step 6) and behavioral tests
  from a behavioral contract (Step 5). Until then, enforcing this policy would block every PR to
  this repository. Step 4 needs repository-specific required checks.

### Step 3, continued: push-triggered scan and published AI findings (2026-12-29)

**Webhook delivery moved to ngrok.** The Cloudflare quick tunnel registered, but its
`*.trycloudflare.com` hostname never appeared in DNS (NXDOMAIN on 1.1.1.1 and 8.8.8.8, two tunnels,
several minutes). GitHub's deliveries failed with 502 "failed to connect to host", including three
`pull_request edited` events on 2026-12-28. AssureAI now delivers through an ngrok agent
(`docker-compose.ngrok.yml`) on the account's static domain, so the URL no longer changes on restart.
The gateway still forwards only `POST /api/v1/webhooks/github`; from outside, an unsigned POST got 403
and `/healthz` got 404. The App's webhook URL was updated through the App API (`PATCH /app/hook/config`).

**Push-triggered scan:** the push of `3e264bd` to `develop` (this log) first failed at the tunnel
and was redelivered from GitHub's delivery log once ngrok was up. Accepted (200), and a `repo.scan`
job pinned to `3e264bd` built a 53-file snapshot.

**PR #2, "Let customers cancel an order and return its stock"** (`feature/order-cancellation`, not to
be merged). The new `POST /api/orders/{id}/cancel` contains two **deliberately seeded** defects: no
ownership check (any user can cancel any order), and no status guard (cancelling twice returns the
stock twice). Its only test covers the owner's happy path. The PR description does not mention the
defects.

**Defects found and fixed in AssureAI:**

6. **The PR was never registered.** The prompt classifier for agent prompts also ran on PR titles and
   classified this one (and PR #1's) as "informational", so no change was created. The webhook job
   crashed on `None` five times and went to the dead letter queue. A pull request is now always a
   coding request. The job was requeued with `retry_dead_letter`.
7. **One defect was published several times.** Six reviewers reported the two defects under seven
   category names (`authorization`, `authorization_boundary`, `security`, `idempotency`,
   `state_machine_contract`, `logic_error`, `business_logic`). Findings of different category
   families are never clustered, so five copies were published: the ownership bug three times
   (FND-809, 812, 813) and the double restock twice (FND-810, 811). Fixes: the AI category is now an
   enum in the structured-output schema; findings on the same symbol with overlapping lines and text
   similarity ≥ 0.50 merge across families (measured here: duplicates 0.49–0.78, distinct defects
   in the same function ≤ 0.44).
8. **Merging lowered the score.** Business impact was read from the representative finding only. The
   merged double-restock finding (FND-823, 5 reviewers) fell to impact 50 and score 77.5, below the
   threshold, where one copy alone had scored 86.3. Impact is now taken from all members; replaying
   the stored raw findings gives 86.5.
9. **The gateway kept the API's old IP.** After the api container was recreated, deliveries failed
   with 502 until the gateway restarted. It now resolves the API through Docker's DNS per request.

**Results:**

| Commit | Result |
|---|---|
| `bf180b1` (before fixes 7–8) | 6 reviewers on Opus 5.5, $0.23. Both defects found by several reviewers. Published 6 inline comments: 5 duplicates of the two defects (scores 83.5–89.7) and a real N+1 (one `UPDATE` per order line, 72.5). Checks: `code-review` and `security` failed, merge gate neutral (observe mode) |
| `1d7d5d9` (empty commit, after fix 7) | $0.25. FND-822, the ownership bug, merged from 4 reviewers (critical, 89.7), **published** as one comment. FND-823, the double restock, merged from 5 reviewers, scored 77.5 (fix 8 came after this run). N+1 kept separate |

Step 3 total spend: $1.01 (PR #1 $0.54, PR #2 $0.47).

**Known gap:** comments from a superseded review stay on the PR. The five duplicates from `bf180b1` are
still there; AssureAI neither updates nor resolves them.

**Still open:** the merge-gate requirements above, before Step 4.

## Step 4: Enforce mode

Run on 2026-12-29.

**Second person.** Enforce mode needs a second approver, for policy weakenings and for pull requests.
The second account is `kabore-platform` (GitHub, write access) linked to a second AssureAI account
(`security_admin`, teams `security-team` and `platform-team`). **Both accounts belong to the
repository owner.** This step therefore tests the mechanics of two-person control, not the
independence of two people. An AI reviewer noticed it on PR #3 (FND-826).

**Defects found and fixed in AssureAI:**

10. **A PR's author could approve it.** PR-governed changes have no AssureAI requester and no AssureAI
    user was linked to a GitHub login, so the separation-of-duties check compared against nothing.
    Users now carry a GitHub login (set by an admin, audited); approving a PR change requires one
    and refuses the PR's author.
11. **Code-owner approvals named only the first owner,** as a team, and any org admin bypassed them.
    With two owners only the first could approve. Now any listed owner may approve, matched by
    GitHub login; being an admin is not ownership.
12. **CI evidence could not reach AssureAI.** GitHub's runners cannot call a private AssureAI. AssureAI
    now pulls the reports of a finished `workflow_run` with the App's Actions read permission (JUnit
    and SARIF), but only from the configured workflow, from this repository (not a fork), for a PR
    that does not change CI configuration. The App was subscribed to `workflow_run`.
13. **Merge commits' CI runs were rejected** as "modifies CI configuration" (the merge commit has no
    recorded content). The check now applies to open changes only.
14. **An approval did not republish the checks.** CHG-1005 became `MERGE_READY` in AssureAI while the
    PR still showed `AWAITING_APPROVAL`, and branch protection kept it blocked.

**Policy and repository setup:**

| What | How |
|---|---|
| Org policy v3: `api_contract_tests` and `behavioral_tests` no longer required at high/critical | Proposed by the admin account, flagged as a weakening (OPA), approved by the second account. Both are produced only by Orchestrate-mode contracts, so a plain PR could never meet them |
| Org policy v4: critical changes need 1 approver instead of 2 | Same flow. With two people, two approvers who are not the author cannot exist |
| Repository policy (`.assureai/policy.yaml`), `@kabore-platform` in CODEOWNERS | PR #3, merged in Observe mode with the security-team approval; the code-owner approval was impossible until then, because owners are read from `develop` |
| SAST (Semgrep 1.190.0) and dependency scan (pip-audit 2.10.1) as SARIF artifacts | PR #4, merged in Observe mode. Its own CI run was rejected as evidence because it changes `ci.yml`. Semgrep 1.95.0 failed first: it needs `pkg_resources`, which current setuptools dropped. Both scanners report 0 findings |
| CI evidence mapping | `junit-postgres` → `integration_tests`, `sast-report` → `sast`, `sca-report` → `sca` |
| Enforce mode | `assureai-admin set-mode --mode enforce` |
| Branch protection on `develop` | Requires `assurance/merge-gate` from the AssureAI App (app id bound), a pull request, no force pushes or deletion; applies to admins. Approvals are given in AssureAI, not as GitHub reviews |

**Results:**

| Test | Result |
|---|---|
| PR #2 (seeded defects), updated with `develop` | Merge gate **failure** (`BLOCKED`), GitHub `mergeable_state: blocked`. Reasons: code-owner approval, FND-831 (ownership), FND-832 (double restock), and two checks from v2 (see the gap below) |
| PR #5, "Reject cart additions beyond the line limit instead of capping them" (high) | Trusted passing evidence pulled from CI: `integration_tests`, `sast`, `sca`, plus AssureAI's own `secret_scan`. Merge gate `AWAITING_APPROVAL` |
| PR #5 approved by its author's AssureAI account | Refused: 403 "separation of duties: the author of a pull request cannot approve it" |
| PR #5 approved by the second account (code owner) | Merge gate **success** (`AUTHORIZED`), `mergeable_state: clean`; merged, recorded as an authorized merge (CHG-1005) |

**Known gaps:**
- Verification requirements only accumulate on a change. PR #2, opened under v2, still requires
  `api_contract_tests` and `behavioral_tests` after v3 removed them.
- A PR that changes CI configuration never gets CI evidence, so in Enforce mode it needs a policy
  exception (or Observe mode, as PR #4 used).
- Observe-mode merges against a BLOCKED decision are recorded as authorized (not enforced), not as
  gate bypasses.


## Step 5: Orchestrate mode

Run from 2026-12-29 to 2027-01-01.

**Governed agent.** A headless Claude Code session, run from this repository with AssureAI's hooks in
`.claude/settings.json`, a local `CLAUDE.md`, and AssureAI's MCP server configured outside the
repository. Its credential is an AssureAI agent token ("claude-code (integration test)"). The task was
the order cancellation of PR #2, done again under governance: CHG-1007, PR #8
(`agent/order-cancellation`).

**Flow validated live:**

| Stage | Result |
|---|---|
| Prompt | The prompt hook registered CHG-1007; a later prompt naming the change joined it instead of creating a new one (after fix 16) |
| Plan | The agent explored read-only, submitted a plan, revised it on blocking plan findings and stopped at human approval. A material plan change (v2 → v3) invalidated the earlier approval |
| Contract | A person waived the contract invariants that do not apply, with a reason, and approved contract v3 |
| Implementation | The agent got an ALLOW grant and implemented within the approved paths (drift: in scope), committed and submitted |
| Verification | The worker verified `df218c4` in the docker sandbox: repository tests 47 passed, 3 PostgreSQL-only skipped, BC-006 included |
| CI evidence | Pulled from the PR's CI run: `junit-postgres` → `integration_tests`, `sast-report` → `sast`, `sca-report` → `sca`, `junit-concurrency` → `concurrency_tests`, `junit-idempotency` → `idempotency_tests` (PR #9 split the last two) |
| Approvals | Critical risk: plan (payment-service-owner), contract, then code approvals on `df218c4` from payment-service-owner and a code owner, all from the second account. Each approval is a separate row on the change's Approvals tab |
| Merge | Merge gate `AUTHORIZED`, `mergeable_state: clean`; PR #8 merged on 2027-01-01 (`1355386`), CHG-1007 `MERGED` |

PR #7 (`governance/assurance-harness`) added `assurance_harness.py` and protects it; PR #9 split the
CI reports. PR #2 was closed, superseded by PR #8.

**Defects found and fixed in AssureAI:**

15. **Agent tokens were rejected on PostgreSQL.** The agent row is under row-level security and was
    read before the tenant was set.
16. **A prompt naming the session's change was registered as a new change.**
17. **Inapplicable contract invariants could not be set aside.** A person can now waive a non-critical
    invariant, with a reason. Retry and migration triggers ignore negated mentions ("no retries").
18. **The API refused to verify.** It ran verification in-process and, holding credentials without a
    docker sandbox, refused to run repository code. It now hands the pipeline to the worker.
19. **Without `assurance_harness.py`, tests failed to generate.** The invariant now shows "no automated
    test"; pytest continues past collection errors.
20. **A repository policy undid org relaxations.** It merged built-in defaults for settings it never
    stated.
21. **Dropped policy requirements stayed on open changes.** They are now removed when the active policy
    no longer asks for them. This closes the Step 4 gap where PR #2 kept requirements v3 had removed.
22. **A PR mentioning a change key was attached to that change.** A PR now joins a change only by
    naming it and carrying its submitted commit.
23. **A required check could not be excepted.** An exception can now exempt a required check without
    evidence (`CHECK:<name>`), never a failed check or the secret scan. The console lists and decides
    exceptions, and the Approvals page shows pending ones.
24. **An excepted check turned `assurance/behavioral-verification` red.**
25. **Standard-library imports were undeclared dependencies** (`tempfile`). The review now uses the
    interpreter's full module list.

**Operational notes:**
- On 2026-12-30 every Actions run in this repository stayed queued for over an hour, with no incident
  on githubstatus.com; they ran later the same day and passed.
- On 2027-01-01 the merge's webhooks (`push`, `pull_request closed`, `check_suite`, `workflow_run`) got
  404 because the ngrok agent, behind a compose profile, had not been started with the stack. They were
  redelivered through the App API (`POST /app/hook/deliveries/{id}/attempts`) once it was up.
- Four dead-letter jobs from 2026-12-29 (a webhook replay, a manual re-run, two publishes before the
  branch existed) are kept as a record: the engine can retry a dead-letter job but not dismiss one.

**Known gaps:**
- Contract invariants are chosen from templates by keywords, not derived from the plan's declared
  behavior.
- `PLAN_INVALID` lists the failing fields, but the MCP tool result shows only the message, so the
  agent fetched the schema to find the field.
- Comments from superseded reviews still stay on the PR (Step 3).

**Next:** Step 6, a release of `main` evaluated by AssureAI and a local canary.

## Step 6: CI/CD release evaluation and canary

Run on 2027-01-01.

**Setup:**

| What | How |
|---|---|
| Release route exposed | The webhook gateway forwards only `POST /api/v1/releases/evaluate`, and only with a pipeline token (`Bearer aai_p…`). Through ngrok: 403 without one; every other path 404 |
| Pipeline credential | "release pipeline (integration test)", repository-bound, scopes `release.evaluate`, `deployment.report`, `runtime.report` (no `evidence.publish`: CI evidence still arrives by the pull model), expires 2027-01-15. Created by the org admin |
| GitHub environment `release` | Secret `ASSUREAI_PIPELINE_TOKEN`, variable `ASSUREAI_URL`; deployments from `main` only; `kabore-platform` must approve each run, self-review prevented. A PR can never read the token |
| Release workflow | `.github/workflows/release.yml` and `.github/scripts/release_evaluate.py`, PR #11 = CHG-1012, merged with a `CHECK:INTEGRATION_TESTS` exception (it changes CI configuration). On push to `main`: build, push to GHCR (one manifest), ask AssureAI for a decision, fail on DENY, attach AssureAI's DSSE attestation with `cosign attach attestation`. It runs on `push`, not `workflow_run`: a `workflow_run` job runs on the default branch (`develop`), which the environment refuses. It retries while the only reasons are missing release evidence |
| Local production | `examples/local-canary` in the AssureAI repository: `shop-stable` and `shop-canary` on one database behind an nginx split, toxiproxy in front of the canary only, a load generator measuring every response by track |

**Releases:**

| Release | Result |
|---|---|
| PR #12 = CHG-1013, `develop` -> `main`, merged as `e69d71f` | Release run 53188637541: **ALLOW** on the first request. Changes CHG-1007 (critical), CHG-1011, CHG-1012, CHG-1013, all merge-authorized; `sast` and `sca` passed. Attestation attached |
| PR #14 = CHG-1015, merged as `3da2b61` | Release run 53197135186: **ALLOW** (CHG-1014, CHG-1015; `sast`, `sca` passed) for `sha256:3e4674ff…9bf4c`. Attestation attached |

The expected DENY for Observe-mode merges (PR #3) was not exercised: that merge predates `main`.

**Canary results:**

| Deployment | Result |
|---|---|
| `6dca9200`, image of `e69d71f` | Healthy (error rate 0, p95 ratio ~1.03) but **HOLD** three times: "missing telemetry: payments_duplicate_charge_total, payments_reconciliation_mismatch_total". CHG-1007's contract names them; nothing emitted them. Stopped at 10%, traffic returned to stable |
| `0a9d8e9a`, image of `3da2b61` (after fixes 29 and 30 and PR #13) | **PROMOTE** at 10, 25 and 50% (error rate 0; p95 ratio 1.07, 1.03, 1.05; both payment signals 0 while the canary took 145 payments), promoted to 100%. CHG-1007 and CHG-1011 to CHG-1015 **COMPLETED** |
| `469d9fe3`, the same image with a 400 ms latency fault in front of the canary | **PAUSE** at 10%: "Regression detected in latency_p95_seconds" (canary 487 ms, stable 32 ms, ratio 15.3 > 1.25; error rate 0). Incident `93942d4f`, critical, requires business recovery. Rolled back in the console by a person, with a reason; the controller moved all traffic to stable within seconds. The console shows the business-recovery note on the incident ("Rollback restores code, not data…"), and it stays there after the rollback |

**Shop change:** PR #13 = CHG-1014 (critical) exports the payment contract's signals:
`payments_duplicate_charge_total` (a charge for an order the ledger or provider shows as charged before) and
`payments_reconciliation_mismatch_total` (the provider's record of an attempt disagrees with the ledger's).
Recording them can never fail a payment. AssureAI's review of it found three real problems below the
publishing threshold (FND-892, 893, 894), fixed before merge.

**Defect found in the shop, not fixed:** every payment attempt has its own idempotency key, so a charge lost to
a provider timeout (`charge_then_timeout`) and then retried charges the customer twice. A test shows both new
counters firing on that path. The fix (one key per order, reused on retry) needs its own change.

**Defects found and fixed in AssureAI:**

26. **A pipeline credential always got every scope for 90 days,** including `evidence.publish`: the console's
    form sent neither scopes nor expiry. It now offers both.
27. **Exceptions could be decided in the console but only requested through the API.** A change's Approvals
    tab now has a request form.
28. **A release PR's CI evidence was rejected.** PR #12 carries CHG-1012's workflow, so its diff touches
    `.github/workflows`, and both its CI run and `develop`'s own push run were rejected as "the change modifies
    CI configuration". A run is now accepted when its commit is on the default branch (GitHub compare:
    identical or behind); any other answer or an error still rejects.
29. **A contract's runtime signals had no source.** Canary analysis could only receive them through
    `runtime.report`; the Prometheus client queried error rate and latency alone. It now queries each counter
    a contract names, per track. The service, track and metric names are validated before they go into PromQL
    (the service name, from the analyze request, was interpolated unchecked).
30. **The load generator never paid for an order** (harness), so zero duplicate charges would have proved
    nothing. About 2% of its requests are now checkouts; it tops up stock in the example's database, since the
    shop has no restock API.

**Operational notes:**
- The ngrok agent is behind a compose profile and was not started with the stack: the merge of PR #8 got 404s,
  redelivered through the App API once it was up (Step 5).
- The Anthropic key the stack reads is the secret file, not `.env`; the old key got 401 and the first AI review
  of PR #10 failed until it was replaced.
- Rebuilding one service with `docker compose up -d --build web` also recreated Postgres; the worker could not
  resolve it, exited, and, with no restart policy, stayed down for about 40 minutes. Rebuild with `--no-deps`.

**Known gaps:**
- **A PR-governed change gets no behavioral contract,** so the bad canary of CHG-1014, which changes payment
  code, was checked on error rate and latency only; no payment signal was required.
- The incident stays open after the rollback.
- The console's sidebar shows the organization's adoption mode (`observe`), not the repository's
  (`orchestrate`, which is what AssureAI enforced), so it reads as if nothing were enforced.
- Deployment `6dca9200` (the first attempt) is still `in_progress` at 10% in AssureAI; it was never rolled back.
- The latency regression is an infrastructure fault; a code regression and `auto_rollback: true` (ROLLBACK
  without a person) were not tried.
- p95 rose from ~7 ms to ~26 ms on both tracks during the healthy run, most likely because the load users
  accumulate orders that `GET /api/orders` returns. It affects both cohorts, so the ratio test is unaffected.

**Not covered:** a real Kubernetes cluster with AssureAI's Argo Rollouts controller, and Kyverno admission.
