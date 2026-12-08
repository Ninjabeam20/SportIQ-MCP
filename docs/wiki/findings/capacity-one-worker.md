---
title: Single-worker capacity baseline and scaling triggers
type: finding
tags: [capacity, load-test, performance, single-worker, scaling]
sources: [scripts/load_test_local.py, 0012-hosted-abuse-controls]
last_updated: 2026-12-08
related: [[0012-hosted-abuse-controls]], [[product-hosting-arc]], [[stateless-lifespan-teardown]]
---

# Single-worker capacity baseline and scaling triggers

Local in-process load baseline for the single-worker HTTP server (`524 req/s` cheap tools, `5.5 req/s` queued Monte Carlo tools, hard admission caps at 60/client/min and 300/global/min) and the exact triggers before scaling beyond one container.

## Measurement setup

Measured locally via `uv run --offline --no-sync python scripts/load_test_local.py` (macOS dev machine, Python 3.13, `httpx.ASGITransport` against `build_http_app()`, isolated temporary `diskcache`, `SPORTIQ_TRUST_CLOUDFLARE=1`, pre-warmed `football:fixtures` / `f1:standings` / `f1:schedule` cache entries, zero upstream network calls).

| Workload | Requests | Concurrency | HTTP 200 | HTTP 429 | Tool errors | Wall time | Throughput | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `healthz` (`GET /healthz`) | 100 | 20 | 100 | 0 | 0 | 0.01 s | 11,025.8/s | 0.1 | 0.1 | 0.2 |
| `cheap_tools` (`sportiq_health`, `football_get_groups`) | 80 | 10 | 80 | 0 | 0 | 0.15 s | 524.2/s | 17.7 | 18.6 | 18.8 |
| `heavy_tools` (4 × `football_simulate_group`, 4 × `f1_simulate_championship`) | 8 | 8 | 8 | 0 | 0 | 1.45 s | 5.5/s | 1,166.3 | 1,450.3 | 1,450.3 |
| `client_cap_60rpm` (1 client IP) | 65 | 1 | 60 | 5 | 0 | 0.13 s | 493.3/s | 2.1 | 2.4 | 2.5 |
| `global_cap_300rpm` (10 client IPs) | 305 | 10 | 300 | 5 | 0 | 0.58 s | 526.0/s | 17.4 | 19.3 | 30.8 |

## Where single-worker limits bite first

1. **Global HTTP admission cap (300 POST `/mcp` per minute = 5.0 req/s sustained):** Configured by `http_global_rate_limit_per_minute` (`RequestLimitMiddleware`). Cheap cached tools run at >500 req/s in-process, so traffic above 5 req/s hits the intentional 429 ceiling long before Python/ASGI CPU saturates.
2. **Per-client HTTP cap (60 POST `/mcp` per minute, IPv6 `/64` bucket):** Verified exact cut-off at request 61 (`60 × 200`, `5 × 429`).
3. **2-slot expensive-tool concurrency semaphore (`core/tool_telemetry.py`):** Caps simultaneous heavy Monte Carlo / ILP / strategy runs at 2 so CPU-bound calls cannot starve cheap requests; 8 concurrent heavy calls finish in ~1.45 s (p95 ~1.45 s).

## When to scale and what must move first

Scale out only if production telemetry shows **either**:
- Sustained legitimate HTTP `429` responses from `global rate limit exceeded` (> 300 req/min across distinct clients), **or**
- Heavy-tool `p95` latency exceeding **5.0 s** under legitimate concurrent load.

**Hard prerequisite before adding a second worker or container:** per-process state (`FallbackChain._key_locks`, the `core/tool_telemetry.py` expensive-tool semaphore, simulation memoization, and `diskcache` rate/quota counters) must move to shared Redis first (see [[0012-hosted-abuse-controls]]). Never add `--workers` or replicas while on `diskcache`.
