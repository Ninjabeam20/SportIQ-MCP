# GAPS.md — Honest audit of weaknesses

> Written 2026-07-07 against v0.3.1 (commit `b7a1392`); status refreshed 2026-07-14 on
> `codex_changes`, **2026-08-13** on `grok_changes`, and **2026-09-02** after the home-server
> flip and GCP teardown (PyPI **0.3.2**). Status snapshot checked against `main`
> on 2026-09-25, and again on **2026-10-22** against branch `opus/remediation` (gate commits
> `79e75ba` … `9313786`, opus remediation plan). The original findings and proposed fixes remain below as audit
> history; do not execute a suggested fix for an item marked resolved. Severity:
> **HIGH / MEDIUM / LOW**.
>
> Context that shapes severity: the **live** hosted instance is the Dell home
> server (`https://sportiq.utkarshgupta.org/mcp`, one Compose replica, no host
> ports, always-on idle, diskcache). Task 9 (2026-09-02) deleted Cloud Run,
> `sportiq-keepwarm`, and Artifact Registry; the GCP billing card is gone.
> Never set `K_SERVICE` on the Dell. Never copy `sportiq-keepwarm`. Product/hosting timeline:
> `docs/wiki/findings/product-hosting-arc.md`. Stdio installs are
> single-user. Hard zero-spend constraint. Several "known limitations" below are
> documented in code comments — they are listed anyway because a future contributor
> must know which ones are load-bearing accepted trade-offs vs. genuine debt.

---

## Status snapshot 2026-12-08 (audit branch `work/audit-2026-11-07`)

Incremental fixes and hardening landed on `work/audit-2026-11-07` ahead of `v0.4.0` (2026-10-22 snapshot kept below):

- **F-01 / Cricket correctness (Gate G1):** live CricAPI role aliases (`Batsman`, `WK-Batsman`, batting/bowling all-rounders) normalized, bowler form scoring and neutral 50 fallback fixed, identical-team guard added, `football-data.org` keyless skip added, F1 championship sim defaults to current UTC year, CI security/Docker workflows hardened (`C01.2`–`C01.5`).
- **F1 model correctness (Gate G2):** pit strategy respects `safe_window_laps` and uses decision-lap weather, undercut models target pitting later with median recent pace (no invented `83.0` lap time), weather impact checks recent rain window, qualifying analysis errors on total lap-fetch failure.
- **Core hardening (Gate G3, `C08.2`–`C08.4`):** HTTP rate limiting (`GAPS #1`) strengthened with IPv6 `/64` prefix collapsing (`core/request_limits.py`) and per-client daily share caps (`max(1, per_day // 4)`) on shared upstream API quotas (`core/ratelimit.py`); single-worker capacity baseline recorded in `docs/wiki/findings/capacity-one-worker.md` via `scripts/load_test_local.py`.
- **Unchanged open items from 2026-10-22:** `#10` (Redis re-probe), `#15` (real per-player cricket form, tracked as `C09.4`), `#16` (MCP SDK v2), `#17` (live CricAPI squads lacking contest credits), `#18` (generated-squad role shortfalls), `#19` (Cricsheet licence confirmation).

## Status snapshot 2026-10-22 (opus remediation, branch `opus/remediation`)

File:line evidence checked against the working tree on 2026-10-22. The 2026-09-25 snapshot
below is kept as history.

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Hosted per-client rate limit | **FIXED** (deployed) | `core/request_limits.py:62` `RequestLimitMiddleware`; wired in `server.py:131-137` (`build_http_app`). Edge rule runbook (D13): `docs/wiki/findings/product-hosting-arc.md` |
| 2 | Peek→fetch quota race | **FIXED** | `core/ratelimit.py:52` `reserve()`, `:81` `refund()`; `core/cache.py:166` `incr_counter_if_below`; used at `core/fallback.py:153,191`. Counter TTL now `touch(key, expire=…)` (`cache.py:163,209`), not the purge-everything `expire()` |
| 3 | Uncaught `NotFoundError` | **FIXED** | `cricket/tools.py:47,80,112,187,222,260`; `football/tools.py:42-207` and `f1/tools.py:58-211` catch `(AllSourcesFailedError, NotFoundError)` |
| 4 | Relative `Location` redirects | **FIXED** | `core/http.py:89` `urljoin(str(response.request.url), location)` |
| 5 | Per-process state × N instances | **PARTIAL** | One uvicorn worker in one container is now a written invariant (PROJECT.md + CLAUDE.md single-worker gotcha, opus cook12 T12.3). State it protects: `core/fallback.py:80` `_key_locks`, `core/tool_telemetry.py:65` expensive-tool semaphore, the seeded sim memo, diskcache counters. Redis still absent |
| 6 | sdist leak | **FIXED** | `pyproject.toml:68-75` sdist `include` allowlist; `scripts/check_release_build.py:103` rejects non-allowlisted members |
| 7 | Dead server semaphore | **FIXED** | No `_SERVER_SEMAPHORE`; the only semaphore is `core/tool_telemetry.py:65`, acquired at `:83` |
| 8 | Envelope vs Pydantic rule | **FIXED** (documentation) | `.claude/rules/fastmcp-conventions.md:12`; `core/tool_response.py:6` |
| 9 | Stale conftest docstring | **FIXED** | `tests/conftest.py:28-34` |
| 10 | Redis downgrade never re-probes | **OPEN (LOW)** | `core/cache.py:69` `_downgrade_to_disk`; deferred to the roadmap (opus-cook14) until Redis exists |
| 11 | Odds filter drops sibling keys | **FIXED** | `football/tools.py:215`, `cricket/tools.py:273` mutate `result.value["events"]` in place |
| 12 | `server.json` version drift | **FIXED** | `scripts/check_release_build.py:58-71` `check_server_json` |
| 13 | `server.py` HTTP wiring / coverage | **PARTIAL** | `build_http_app()` (`server.py:91`), `/healthz` (`:85`) and the app-shutdown lifespan are now tested (`tests/unit/test_server_lifecycle.py`, `tests/unit/test_server_stateless_concurrency.py`). `server.py` is **still in the coverage omit** (`pyproject.toml:103-107`); recommendation below |
| 15 | Real per-player cricket form | **DEFERRED** (D17) | `cricket/intel_tools.py:47,93-94` neutral default, labelled `form_source: "default_neutral"`; real form = roadmap (opus-cook14) |
| 16 | MCP SDK v2 | **DEFERRED** (D9) | `pyproject.toml:21` `mcp>=1.30.0,<2`; ADR-0013 (proposed) |
| 17 | Live CricAPI squads have no contest credits | **OPEN (LOW)** | `cricket/intel_tools.py:118-143` excludes credit-less players (`meta.excluded_missing_credits`), so a live-CricAPI Dream11 pool returns `INVALID_INPUT` |
| 18 | Generated-squad role shortfalls | **OPEN (LOW)** | `src/sportiq/cricket/data/squads.json` (generated by `scripts/build_cricket_squads.py`) |
| 19 | Cricsheet licence unconfirmed | **OPEN (owner)** | `scripts/build_cricket_squads.py`, `scripts/build_cricket_priors.py:7` |

## Status snapshot 2026-09-25

| # | Item | Status |
|---|---|---|
| 1 | Hosted per-client rate limit | **DEPLOYED** on the Dell (one Compose replica, `SPORTIQ_TRUST_CLOUDFLARE=1`); Cloud Run revision is historical |
| 2 | Peek→fetch quota race | **RESOLVED IN TREE** — `reserve()` / `refund()` + `incr_counter_if_below` |
| 3 | Uncaught `NotFoundError` | **RESOLVED** (football/F1 2026-07-14; cricket RAW 2026-09-11; api_football standings/scorers empty guards 2026-09-11) |
| 4 | Relative `Location` redirects | **RESOLVED** 2026-07-14 |
| 5 | Per-process state × N instances | **GUARDRAIL DEPLOYED** (Dell Compose one replica). Redis still absent |
| 6 | sdist leak | **RESOLVED** — allowlist, not a blocklist |
| 7 | Dead server semaphore | **RESOLVED** 2026-07-14 |
| 8 | Envelope vs Pydantic rule | **RESOLVED AS DOCUMENTATION** |
| 9 | Stale conftest docstring | **RESOLVED** 2026-07-14 |
| 10 | Redis downgrade never re-probes | **OPEN (LOW)** — defer until Redis exists |
| 11 | Odds filter drops sibling keys | **RESOLVED IN TREE** 2026-08-13 |
| 12 | `server.json` version drift | **RESOLVED IN TREE** — `check_release_build.py` asserts versions |
| 13 | `server.py` HTTP wiring | **PARTIAL** — middleware-order test added; file still coverage-omitted |

---

## 1. HIGH — No per-client rate limiting on the hosted endpoint; shared upstream quotas are a public DoS surface

- **Status 2026-09-25: DEPLOYED** on the Dell; Cloud Run revision
  `sportiq-mcp-00035-vam` (2026-07-14) is historical. Pure-ASGI admission enforces 1 MiB POST bodies,
  60 requests/client/minute, and 300 requests/process/minute. Client keys are hashed.
  Forwarded IPs: Cloud Run trusts rightmost `X-Forwarded-For` only when `K_SERVICE` is set;
  home-server Compose sets `SPORTIQ_TRUST_CLOUDFLARE=1` and keys on `CF-Connecting-IP`
  (never set `K_SERVICE` on the Dell — that would trust spoofable XFF). See ADR-0012.

- **What:** The Cloud Run deployment serves `/mcp` with no authentication and no per-client
  throttling. Server-side keys are configured on the host (CRICAPI_KEY was added 2026-07-03;
  CricAPI = 100 req/day hard cap, The Odds API = ~16/day slice). Per-source budgets
  (`core/ratelimit.py`) protect the *upstream* from the *server*, but nothing protects the
  server's quota pool from a single abusive or merely enthusiastic client. One user scripting
  `cricket_get_live_matches` in a loop exhausts CricAPI for every hosted user until midnight
  reset; the chain then degrades to scrapers-off → stale → `ALL_SOURCES_FAILED`.
- **Where:** `src/sportiq/server.py` (HTTP branch of `main()`), absence of any middleware in
  `src/sportiq/core/` doing per-client accounting. `ClientInfoMiddleware`
  (`src/sportiq/core/client_info.py`) already extracts client identity but only logs it.
- **Why it matters:** availability of the flagship live tools for all hosted users hinges on the
  politeness of each individual anonymous client. This is the highest-leverage gap because the
  caching layer makes it invisible until the day it isn't.
- **Suggested fix (single task):** add a pure-ASGI (NOT BaseHTTPMiddleware — see PROJECT.md §6.2)
  middleware that keys a token bucket on the validated rightmost `X-Forwarded-For` IP appended
  by Cloud Run, using the existing cache-backed counters in `core/ratelimit.py` (e.g. 60 req/min
  per IP), and returns 429 with `Retry-After` beyond it. Wire it in `server.py` next to the other two
  middlewares, HTTP transport only. Unit-test like `tests/unit/test_path_compat_middleware.py`.

## 2. HIGH — Rate-limit counters are non-atomic (read-modify-write) and the peek→consume gap allows double-spend

- **Status 2026-08-13: RESOLVED IN TREE.** `reserve()` atomically admits before fetch;
  `refund()` returns the token if fetch fails. `incr_counter_if_below` is transactional on
  diskcache and Lua on Redis. Failed/missing-key calls still burn no quota. The old peek→fetch
  race is gone; remaining risk is GAPS #5 (N Cloud Run instances).

- **What:** `has_budget()` and `consume()` in `src/sportiq/core/ratelimit.py` do
  `get → compare/add → set`. Two concurrent requests both peek "1 token left", both fetch, both
  consume — counter says 1 spent, upstream saw 2 calls. `consume()` itself is also
  get-then-set, so concurrent increments can lose updates (undercounting = quota overspend).
  The docstring acknowledges this "as a documented local-dev limitation" — but the hosted HTTP
  deployment is concurrent by nature, so the limitation applies exactly where budgets matter most.
- **Where:** `src/sportiq/core/ratelimit.py:18-63`; consumers in
  `src/sportiq/core/fallback.py:124-143,190-191`.
- **Why it matters:** the entire quota-protection design ("burning quota = whole tool dies for
  everyone", `.claude/rules/api-budgets.md`) rests on these counters. Overspend on CricAPI's
  100/day or The Odds API's 16/day slice defeats the design silently.
- **Suggested fix (single task):** add an atomic `incr(key, ttl)` to `Cache`
  (`src/sportiq/core/cache.py`) — `INCR`+`EXPIRE` on the Redis path, `diskcache.Cache.incr()`
  (which is transactional) on the disk path — and rewrite `consume()` to use it. That fixes lost
  increments outright. The peek→consume race window remains but shrinks to over-by-in-flight-count;
  note it in the docstring. Extend `tests/unit/` with a concurrent-consume test using
  `asyncio.gather`.

## 3. MEDIUM — `NotFoundError` from chains is uncaught in football and F1 raw/intel tools (latent envelope-contract crash)

- **Status 2026-07-14 (`codex_changes`): RESOLVED** for football/F1 boundaries; **2026-09-11 (`bot`):**
  cricket RAW tools (`live_matches`, `schedule`, `squad`, `live_odds`) now catch
  `NotFoundError` like scorecard/points_table (regression tests in
  `tests/tools/test_cricket_raw_tools.py`).

- **What (historical):** Before 2026-07-14, football/F1 tool boundaries could leak raw
  `NotFoundError` exceptions. That sport-level gap is closed. On `bot` (2026-09-11), the
  remaining cricket RAW gap (live/schedule/squad/odds) is also closed; scorecard/points_table
  already caught `NotFoundError` since 2026-08-13.
- **Where (adapter empty-payload guards):** Football standings/scorers tools already catch
  `(AllSourcesFailedError, NotFoundError)` — adding api_football / football-data.org empty
  guards does **not** require a `tools.py` change. Mirror the fixtures empty-`response`
  `NotFoundError` pattern when touching other adapters in those chains.

## 4. MEDIUM — Redirect handling in the shared HTTP client breaks on relative `Location` headers

- **Status 2026-07-14 (`codex_changes`): RESOLVED.** Relative locations are resolved against the
  request URL and the full scheme/host/port origin is checked before the one-hop follow.

- **What:** `_fetch_json_once()` (`src/sportiq/core/http.py:72-103`) follows redirects manually.
  A relative `Location` (e.g. `/v4/competitions/WC`) has an empty `netloc`, passes the same-host
  check, and is then passed to `client.get(location)` — but the shared client has no `base_url`,
  so httpx raises `InvalidURL`/`UnsupportedProtocol` instead of following. Relative Locations are
  legal (RFC 7231 §7.1.2) and common.
- **Where:** `src/sportiq/core/http.py:82-97`.
- **Why it matters:** any upstream that starts answering with a relative-redirect (CDN or API
  version migration — exactly the situation redirects exist for) makes that adapter hard-fail
  with a confusing transport error rather than following one hop. Given fallback chains, the
  symptom would be a silent shift to a lower-priority source — hard to notice, quota-relevant.
- **Suggested fix (single task):** resolve `location` against `str(response.request.url)` with
  `urllib.parse.urljoin` before the host check and the follow-up GET. Add a respx test with a
  relative-Location 302 in `tests/unit/test_s6_http_hardening.py`.

## 5. MEDIUM — Stampede guard and cache/rate-limit state are per-process; a second replica would multiply quota burn

- **Status 2026-10-22: PARTIAL.** The single-worker invariant is now written down (PROJECT.md and the
  CLAUDE.md/AGENTS.md gotchas, opus cook12 T12.3): HTTP runs one uvicorn worker in one container,
  and `_key_locks`, the expensive-tool semaphore, the seeded sim memo and the diskcache counters all
  rely on it. Never add `--workers`, replicas or a second container without moving that state to
  Redis first. Still no Redis.

- **Status 2026-09-02: GUARDRAIL DEPLOYED on Dell.** One Compose replica
  (`container_name: sportiq`, no `deploy.replicas`). Cloud Run `maxScale: 1` was the
  old guardrail; that service is deleted. Scaling above one still requires shared
  admission/cache state (Redis). No Redis was added (zero-spend). Do not start a
  second compose project for the same image.

- **What (historical multi-instance risk):** three pieces of state assume one process: `FallbackChain._key_locks`
  (`src/sportiq/core/fallback.py:74,101-113`) serializes concurrent misses per key;
  the diskcache backend (`src/sportiq/core/cache.py`) is a per-container filesystem; and the
  rate-limit counters live in that cache. Cloud Run can scale to N instances (and replaces
  instances on deploy), so each instance keeps its own cache, its own counters, and its own
  stampede locks. Effective upstream spend = configured budget × live instances, and cold
  instances re-fetch everything.
- **Where:** `src/sportiq/core/fallback.py`, `src/sportiq/core/cache.py`,
  `src/sportiq/core/ratelimit.py`; deployment config in `cloudbuild.yaml` / Cloud Run service.
- **Why it matters:** effective upstream spend = configured budget × live instances, and cold
  instances re-fetch everything. On Cloud Run, multi-instance fanout risked multiplying quota
  usage invisibly.
- **Suggested fix (single task):** on Dell Compose, one replica (`container_name: sportiq`,
  no replica scaling) is the operational pin; Cloud Run `--max-instances=1` (`cloud.md:77`) is
  historical. Shared admission/cache state (Redis) is needed only if a second replica is ever
  added.

## 6. LOW — sdist safety is an allowlist (was a blocklist; resolved)

- **Status 2026-08-13: RESOLVED.** `[tool.hatch.build.targets.sdist] include` is an allowlist;
  `scripts/check_release_build.py` rejects any member not on it, plus `server.json` version
  drift and a Dockerfile `--frozen` / `uv.lock` pin.

- **What:** hatchling's sdist includes the whole tree minus `[tool.hatch.build.targets.sdist]
  exclude` (`pyproject.toml:68-93`), and the CI gate (`scripts/check_release_build.py`) checks a
  parallel, *manually duplicated* substring blocklist. The repo root accumulates business-private
  docs constantly (`sponsor-ledger.md`, `monetization-*.md`, `free-rollback-plan.md`,
  `v2a-testing-checklist.md`, `launch.md`, …); each new one must be remembered in up to three
  places (.gitignore, pyproject exclude, check script). `BACKERS.md`, `cloud.md`, `dev.md`,
  `LEARNING-GUIDE.md`, `dashboard.html`, `glama.json`, `datasets/`, `done/` are examples of files
  currently shipping (or shippable) in the sdist that no PyPI consumer needs. This very audit
  (`GAPS.md`) would ship too.
- **Where:** `pyproject.toml` (sdist excludes), `scripts/check_release_build.py`
  (SENSITIVE_PATTERNS).
- **Why it matters:** the failure mode is silent one-way disclosure — a forgotten
  `sponsor-notes.md` lands on PyPI forever. Two blocklists that must be kept in sync is exactly
  the kind of thing that drifts.
- **Suggested fix (single task):** flip the sdist definition to an **allowlist**:
  `[tool.hatch.build.targets.sdist] include = ["src/", "README.md", "LICENSE", "pyproject.toml", "SECURITY.md"]`
  (plus whatever the registry marker needs). Keep `check_release_build.py` as the independent
  verifier, but change its logic to "fail on any member NOT under the allowlist" so new files are
  excluded-by-default. Verify with `uv run python scripts/check_release_build.py`.

## 7. LOW — Dead code: `_SERVER_SEMAPHORE` is created and never used

- **Status 2026-07-14 (`codex_changes`): RESOLVED.** The dead semaphore is gone. Tool telemetry
  now applies one concurrency-two semaphore to the five CPU-heavy flagship/simulation paths.

- **What:** `src/sportiq/server.py:28` creates `asyncio.Semaphore(20)` with a comment
  "not wired into tools yet; available when fan-out is added." Nothing imports or acquires it.
  It also creates the semaphore at import time, outside any running event loop.
- **Where:** `src/sportiq/server.py:27-28`.
- **Why it matters:** it advertises a concurrency cap that does not exist — a reader (or a
  smaller model) will assume the server is bounded at 20 concurrent calls. Half-built
  affordances are worse than absent ones.
- **Suggested fix (single task):** delete the two lines (it is recoverable from git history), or
  wire it into `core/tool_telemetry.instrument_tools()`'s wrapper (`async with _SERVER_SEMAPHORE:`)
  if the cap is actually wanted. Deleting is the simpler, rule-compliant option.

## 8. LOW — Envelope is an untyped open `TypedDict`, contradicting the project's own FastMCP convention

- **Status 2026-07-14 (`codex_changes`): RESOLVED AS DOCUMENTATION.** The FastMCP rule now names
  `Envelope` as the sanctioned structured-return exception and preserves the uniform contract.

- **What:** `.claude/rules/fastmcp-conventions.md` says "Pydantic models preferred for structured
  returns" and bans untyped dicts, but every tool returns `Envelope`
  (`src/sportiq/core/tool_response.py:6-26`) whose `data`/`meta`/`error` are open
  `dict[str, Any] | None`. The docstring explains why (per-tool fields pass through
  unconstrained, and FastMCP null-fills absent keys), so this is a *deliberate* deviation — but
  the rule file doesn't record the exception, so the codebase disagrees with itself on paper.
- **Where:** `src/sportiq/core/tool_response.py`, `.claude/rules/fastmcp-conventions.md`.
- **Why it matters:** a future contributor following the rules verbatim will "fix" tools toward
  per-tool Pydantic returns, breaking envelope uniformity and the outputSchema-null dance the
  TypedDict comment documents.
- **Suggested fix (single task):** add two sentences to `fastmcp-conventions.md`: return type is
  always `Envelope` (the sanctioned exception to "Pydantic preferred"), and why. No code change.

## 9. LOW — Stale docstring in `tests/conftest.py` claims healthchecks make live HTTP calls

- **Status 2026-07-14 (`codex_changes`): RESOLVED.** The fixture rationale now describes the
  real risk: credentials loaded from `.env` could let an unmocked adapter fetch hit an upstream.

- **What:** `no_live_credentials`' docstring (`tests/conftest.py:29-36`) justifies itself with
  "Some healthchecks (e.g. CricAPILiveMatchesAdapter) make a live HTTP call when their key is
  truthy". That was true once; healthchecks are now key-presence-only precisely to avoid quota
  burn (`src/sportiq/cricket/adapters/cricapi.py:54-58`). The fixture is still essential (adapter
  `fetch()` paths would hit live APIs), but its stated rationale is wrong.
- **Where:** `tests/conftest.py:27-46`.
- **Why it matters:** misleading rationale invites someone to "simplify" the fixture away after
  checking healthchecks and finding them harmless, silently re-enabling live HTTP in tests when a
  `.env` key is present — violating the hardest testing rule in the repo.
- **Suggested fix (single task):** rewrite the docstring: the guard exists because `settings`
  loads the developer's `.env` and any test that exercises a real adapter `fetch()` (or forgets a
  respx mock) would otherwise hit live upstreams and burn quota. One-file comment edit.

## 10. LOW — Redis downgrade is permanent per process, with no re-probe

- **What:** on the first Redis error, `Cache._downgrade_to_disk()`
  (`src/sportiq/core/cache.py:72-79`) switches the backend to diskcache for the life of the
  process — a Redis blip (restart, failover) permanently silences it until the server restarts.
  Deliberate ("never crash tools over cache"), but there is no path back and no health surfacing
  beyond `cache_backend` in `sportiq_health`.
- **Where:** `src/sportiq/core/cache.py:72-79`.
- **Why it matters:** low today (no environment actually runs Redis), but if Redis is ever
  introduced for gap #5, a 1-second network blip degrades the shared cache/counters to
  per-instance and re-opens the quota multiplication problem invisibly.
- **Suggested fix (single task):** record a `downgraded_at` timestamp; in `get`/`set`, re-attempt
  `_init_backend()` at most once every N minutes (e.g. 5). Keep the fail-open semantics. Add a
  unit test alongside `tests/unit/test_cache.py`. Defer until Redis is actually deployed.

## 11. LOW — `football_get_odds` team filter rebuilds the payload and drops any sibling keys

- **Status 2026-08-13: RESOLVED IN TREE.** Both football and cricket odds tools mutate
  `result.value["events"]` in place. Regression: `tests/tools/test_odds_tools.py` sibling-key cases.

- **What:** `src/sportiq/football/tools.py:201-202` replaces the whole value with
  `{"events": [...]}` when a team filter is applied. Today the odds payload only has `events`,
  so nothing is lost — but if the adapter ever adds a sibling key (e.g. `fetched_at`,
  `bookmaker_count`), the filtered path silently drops it while the unfiltered path keeps it,
  and the divergence won't be caught by shape tests that only assert `events`.
- **Where:** `src/sportiq/football/tools.py:200-203`.
- **Suggested fix (single task):** mutate in place instead:
  `result.value["events"] = _filter_events_by_team(result.value["events"], team)`.
  One-line change; existing tests in `tests/tools/test_odds_tools.py` still pass.

## 12. LOW — Version must be bumped by hand in `server.json` (process gap, already bit once)

- **Status 2026-08-13: RESOLVED IN TREE.** `scripts/check_release_build.py` asserts
  `server.json` top-level and `packages[0].version` equal `pyproject.toml`. FastMCP
  `serverInfo.version` is bound to `sportiq.__version__` in `server.py`.

- **What:** the MCP registry manifest `server.json` carries its own version string, disconnected
  from `pyproject.toml`. It has already drifted two minors behind once (0.2.1 vs 0.3.0) before
  being caught. `__init__.__version__` was fixed to read package metadata dynamically; the
  manifest was not, because the registry requires a literal.
- **Where:** `server.json`; release flow documented in the publish-pipeline memory and
  `.github/workflows/release.yml` (which does not touch server.json).
- **Suggested fix (single task):** add a check to `scripts/check_release_build.py` (which already
  runs in CI and in the release workflow) asserting `server.json`'s version equals
  `pyproject.toml`'s — fail the build on drift instead of relying on memory.

## 13. LOW — Coverage blind spots remain in generator scripts

- **Status 2026-10-22: PARTIAL.** Opus cook1 extracted `build_http_app()` and added tests for it, the
  app-shutdown lifespan and `/healthz` (`tests/unit/test_server_lifecycle.py`,
  `tests/unit/test_server_stateless_concurrency.py`); cook9 added a generator unit test
  (`tests/unit/test_build_cricket_squads.py`), and Gate D re-runs every changed generator and checks
  byte-identical output. **Choice: kept the `server.py` omit** in this release (`pyproject.toml`
  belongs to another task here, and removing the omit changes the CI coverage baseline).
  **Recommendation:** remove `src/sportiq/server.py` from `[tool.coverage.run] omit` and mark only the
  blocking stdio `mcp.run()` call `# pragma: no cover`; the HTTP path is now covered.

- **Status 2026-09-25: PARTIAL.** `tests/unit/test_server_http_wiring.py` monkeypatches
  `uvicorn.run`, asserts `LegacyKeyPathMiddleware` is outermost, and checks bind host/port.
  `server.py` stays in the coverage omit list (stdio branch blocks forever). `scripts/` generators
  remain untested except via committed JSON invariants.

- **What remains:** `server.py` is still excluded from coverage because the stdio
  branch blocks by design, but HTTP bind settings and middleware order have a
  direct regression test. The "don't use `mcp.run('streamable-http')`" invariant
  still depends on that wiring test and production smoke checks.
  `scripts/build_wc2026_*.py` regenerate committed data files with only downstream
  validation (`test_bracket_data.py` checks invariants of the artifact, not the generator).
- **Where:** `src/sportiq/server.py`, `pyproject.toml` coverage omit list, `scripts/`.
- **Remaining fix, if pursued:** test the bracket data generator against a
  checked-in fixture or source-independent expectations before replacing its
  committed JSON output. The HTTP wiring test is already present.

## 14. INFO — Accepted risks worth restating so nobody "fixes" them

Not debt, but each looks like a bug to fresh eyes:
- **diskcache pickle CVE (CVE-2025-69872) is deliberately ignored** in pip-audit
  (`.github/workflows/security.yml`) — the cache is local-only, values are self-produced JSON.
- **DNS-rebinding protection disabled** on HTTP transport (`server.py:109-111`, in `build_http_app`) — required for
  custom Host headers; live perimeter is Cloudflare Tunnel + Caddy. Not a hole to "fix".
- **`time_budget_s=12` cannot preempt sync-blocking adapters** (fastf1) — documented in
  `fallback.py:66-70`.
- **Scrapers ship disabled** (ADR-0007) and must stay opt-in via env flags.
- **Elo seed is frozen** (D1 finding) — do not re-tune it; use `SPORTIQ_FOOTBALL_LIVE_ELO` walk.
- **Local dev/prod host run diskcache, not Redis** — a healthy state, not degradation.

## 15. LOW — Default cricket form is neutral, not per-player (DEFERRED, D17)

- **Status 2026-10-22: DEFERRED** by owner decision D17. Real per-player form costs about 22 CricAPI
  calls per uncached match against a 100/day cap.
- **What:** captain/differential/Dream11 projections use a neutral form score
  (`cricket/intel_tools.py:47` `_DEFAULT_FORM_SCORE = 55.0`) and now say so in meta
  (`form_source: "default_neutral"`, `:93-94`).
- **Fix (roadmap):** opus-cook14. Needs a quota plan before wiring.

## 16. LOW — MCP SDK v2 not adopted (DEFERRED, D9)

- **Status 2026-10-22: DEFERRED.** `mcp` stays `>=1.30.0,<2` (`pyproject.toml:21`). SDK v2 makes
  `opentelemetry-api` a hard dependency with tracing on by default, which conflicts with the frozen
  "no OpenTelemetry" stack, and renames the internals `core/tool_telemetry.py` and `core/param_docs.py`
  reach into. ADR-0013 (proposed) records the breaking points; guard tests (opus cook12 T12.1) fail
  loudly if those internals move. 1.x receives security fixes only, so revisit after 2026-12-06 and
  before March 2027.

## 17. LOW — Live CricAPI squads carry no contest credits, so live Dream11 is unavailable

- **Status 2026-10-22: OPEN.** Introduced deliberately by opus cook8 T8.6: missing credits stay `None`
  instead of `0.0`, and credit-less players are excluded (`cricket/intel_tools.py:118-143`,
  `meta.excluded_missing_credits`). A pool built from live CricAPI squads is therefore entirely
  excluded and the solver returns `INVALID_INPUT` (fewer than 11 candidates). The static seed has
  formula credits, so seeded fixtures still solve.
- **Fix (single task, roadmap):** join live squads to the generated seed by `player_id` (kept since
  cook8 T8.1) to borrow formula credits, labelled `credits_source: "formula"`.

## 18. LOW — Generated IPL squads have role shortfalls for four franchises

- **Status 2026-10-22: OPEN (reported, not hand-fixed).** `scripts/build_cricket_squads.py` infers roles
  from IPL 2026 appearances. LSG has no `WK-BAT` (its keeper made no stumpings, so he reads as `BAT`),
  and LSG, DC, GT and RCB have no `ALL`. The six pairings among those four teams are infeasible and
  return the cook8 role-shortfall error; other pairings (e.g. CSK–LSG, PBKS–LSG) solve.
- **Fix (single task):** improve keeper inference in the generator (Cricsheet `keeper`/catches data, or a
  sourced keeper list with provenance). Never hand-edit `squads.json`.

## 19. INFO — Cricsheet licence not re-confirmed

- **Status 2026-10-22: OPEN (owner).** The opus plan assumed ODC-By; `scripts/build_cricket_priors.py:7`
  says the data carries no explicit licence and uses aggregate-only data with attribution. The cook9
  check of the downloads page found only a link to `cricsheet.org/licensing`. Owner: confirm the
  licence there and align both generator docstrings and `squads.json` `_meta`.
