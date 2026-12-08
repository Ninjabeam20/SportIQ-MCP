#!/usr/bin/env python3
"""Local single-worker capacity and admission-limit load test (C08.4).

Measures throughput and latency percentiles (p50/p95/p99) for a single SportIQ
HTTP worker across four workloads:
  1. ``GET /healthz`` liveness baseline
  2. Cheap cached/seed MCP tools (``sportiq_health``, ``football_get_groups``)
  3. Heavy Monte Carlo tools queued behind the 2-slot expensive-tool semaphore
  4. HTTP admission rate limits (60 req/client/min and 300 req/global/min)

Defaults to in-process ASGI against an isolated temporary ``diskcache`` with
pre-warmed seed/fixture/F1 entries so zero external HTTP calls are ever made.
Pass ``--url http://127.0.0.1:8080`` to measure a locally running server.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

MCP_HEADERS = {
    "accept": "application/json, text/event-stream",
    "content-type": "application/json",
}


@dataclass
class BenchResult:
    name: str
    requests: int
    concurrency: int
    ok_200: int
    rate_limited_429: int
    other_status: int
    tool_errors: int
    wall_s: float
    latencies_ms: list[float]

    def summary_row(self) -> str:
        rps = self.requests / self.wall_s if self.wall_s > 0 else 0.0
        sorted_ms = sorted(self.latencies_ms)
        p50 = _percentile(sorted_ms, 50)
        p95 = _percentile(sorted_ms, 95)
        p99 = _percentile(sorted_ms, 99)
        return (
            f"{self.name:<22} {self.requests:>5} {self.concurrency:>5} "
            f"{self.ok_200:>5} {self.rate_limited_429:>5} {self.tool_errors:>5} "
            f"{self.wall_s:>7.2f}s {rps:>7.1f}/s {p50:>7.1f} {p95:>7.1f} {p99:>7.1f}"
        )


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, round((pct / 100.0) * (len(sorted_vals) - 1))))
    return sorted_vals[idx]


def _parse_mcp_payload(resp: httpx.Response) -> dict | None:
    if resp.status_code != 200:
        return None
    text = resp.text
    for line in text.splitlines():
        if line.startswith("data:"):
            try:
                return json.loads(line[len("data:") :].strip())
            except json.JSONDecodeError:
                return None
    try:
        return resp.json()
    except ValueError:
        return None


def _is_tool_error(payload: dict | None) -> bool:
    if payload is None or payload.get("error") is not None:
        return True
    result = payload.get("result") or {}
    if result.get("isError") is True:
        return True
    structured = result.get("structuredContent")
    return isinstance(structured, dict) and structured.get("error") is not None


async def _prewarm_isolated_cache() -> None:
    from sportiq.core.cache import get_cache
    from sportiq.f1.chains import f1_schedule_chain, f1_standings_chain
    from sportiq.football.adapters.static_seed import StaticSeedFixturesAdapter
    from sportiq.football.chains import football_fixtures_chain, football_groups_chain

    cache = get_cache()
    fixtures = await StaticSeedFixturesAdapter().fetch()
    await cache.set(football_fixtures_chain.cache_key_fn(), fixtures, ttl_seconds=3600)
    await football_groups_chain.fetch()

    drivers = [
        {
            "position": idx + 1,
            "driver_number": idx + 1,
            "code": f"D{idx + 1:02d}",
            "name": f"Driver {idx + 1}",
            "team": f"Team {(idx % 10) + 1}",
            "points": float(max(0, 320 - idx * 14)),
            "wins": max(0, 5 - idx),
        }
        for idx in range(20)
    ]
    standings_payload = {
        "season": 2026,
        "round": 18,
        "drivers": drivers,
        "constructors": [],
    }
    races = [
        {
            "round": rnd,
            "name": f"Grand Prix {rnd}",
            "date": f"2026-{(rnd % 12) + 1:02d}-01",
            "sprint": rnd in (19, 21),
        }
        for rnd in range(1, 25)
    ]
    await cache.set(f1_standings_chain.cache_key_fn(year=2026), standings_payload, ttl_seconds=3600)
    await cache.set(f1_schedule_chain.cache_key_fn(year=2026), {"races": races}, ttl_seconds=3600)


async def _run_batch(
    name: str,
    client: httpx.AsyncClient,
    specs: list[tuple[str, str, dict | None, dict[str, str]]],
    concurrency: int,
    *,
    check_mcp_payload: bool = True,
) -> BenchResult:
    sem = asyncio.Semaphore(concurrency)
    ok_200 = 0
    rate_limited_429 = 0
    other_status = 0
    tool_errors = 0
    latencies_ms: list[float] = []

    async def one(method: str, path: str, body: dict | None, headers: dict[str, str]) -> None:
        nonlocal ok_200, rate_limited_429, other_status, tool_errors
        async with sem:
            t0 = time.perf_counter()
            if method == "GET":
                resp = await client.get(path, headers=headers)
            else:
                resp = await client.post(path, headers=headers, json=body)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if resp.status_code == 200:
                ok_200 += 1
                if check_mcp_payload and _is_tool_error(_parse_mcp_payload(resp)):
                    tool_errors += 1
            elif resp.status_code == 429:
                rate_limited_429 += 1
            else:
                other_status += 1

    t_start = time.perf_counter()
    await asyncio.gather(*(one(*spec) for spec in specs))
    wall_s = time.perf_counter() - t_start
    return BenchResult(
        name=name,
        requests=len(specs),
        concurrency=concurrency,
        ok_200=ok_200,
        rate_limited_429=rate_limited_429,
        other_status=other_status,
        tool_errors=tool_errors,
        wall_s=wall_s,
        latencies_ms=latencies_ms,
    )


def _mcp_call(req_id: int, name: str, arguments: dict) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


async def _run_in_process_suite() -> tuple[list[BenchResult], list[str]]:
    import logging

    from sportiq import config as config_module
    from sportiq.core import cache as cache_module
    from sportiq.server import build_http_app, mcp

    logging.disable(logging.WARNING)
    failures: list[str] = []
    results: list[BenchResult] = []

    with tempfile.TemporaryDirectory(prefix="sportiq-load-") as tmp_dir:
        tmp = Path(tmp_dir)
        os.environ["SPORTIQ_TRANSPORT"] = "http"
        os.environ["SPORTIQ_TRUST_CLOUDFLARE"] = "1"
        config_module.settings.redis_url = None
        config_module.settings.diskcache_dir = tmp / "cache1"
        cache_module._cache_singleton = None
        mcp._session_manager = None

        app = build_http_app()
        async with app.router.lifespan_context(app):
            await _prewarm_isolated_cache()
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://local") as client:
                # 1. /healthz liveness baseline
                health_specs = [("GET", "/healthz", None, {}) for _ in range(100)]
                r_health = await _run_batch(
                    "healthz", client, health_specs, concurrency=20, check_mcp_payload=False
                )
                results.append(r_health)
                if r_health.ok_200 != 100:
                    failures.append(f"healthz expected 100x200, got {r_health.ok_200}")

                # 2. Cheap MCP tools across rotating IPs (stay below 60/client and 300/global)
                cheap_specs = []
                for idx in range(80):
                    tool = "sportiq_health" if idx % 2 == 0 else "football_get_groups"
                    ip = f"198.51.100.{(idx % 10) + 1}"
                    cheap_specs.append(
                        (
                            "POST",
                            "/mcp",
                            _mcp_call(idx + 1, tool, {}),
                            {**MCP_HEADERS, "cf-connecting-ip": ip},
                        )
                    )
                r_cheap = await _run_batch("cheap_tools", client, cheap_specs, concurrency=10)
                results.append(r_cheap)
                if r_cheap.ok_200 != 80 or r_cheap.tool_errors != 0:
                    failures.append(
                        f"cheap_tools expected 80x200 & 0 errors, got {r_cheap.ok_200} / {r_cheap.tool_errors}"
                    )

                # 3. Heavy Monte Carlo tools queued on the 2-slot semaphore
                heavy_specs = []
                for idx in range(8):
                    if idx % 2 == 0:
                        body = _mcp_call(
                            1000 + idx,
                            "football_simulate_group",
                            {"group": "A", "iterations": 2000},
                        )
                    else:
                        body = _mcp_call(
                            1000 + idx,
                            "f1_simulate_championship",
                            {"year": 2026, "iterations": 5000, "seed": 42},
                        )
                    ip = f"198.51.100.{20 + idx}"
                    heavy_specs.append(
                        ("POST", "/mcp", body, {**MCP_HEADERS, "cf-connecting-ip": ip})
                    )
                r_heavy = await _run_batch("heavy_tools", client, heavy_specs, concurrency=8)
                results.append(r_heavy)
                if r_heavy.ok_200 != 8 or r_heavy.tool_errors != 0:
                    failures.append(
                        f"heavy_tools expected 8x200 & 0 errors, got {r_heavy.ok_200} / {r_heavy.tool_errors}"
                    )

                # 4a. Per-client 60/min ceiling check
                per_client_specs = [
                    (
                        "POST",
                        "/mcp",
                        _mcp_call(2000 + idx, "sportiq_health", {}),
                        {**MCP_HEADERS, "cf-connecting-ip": "203.0.113.77"},
                    )
                    for idx in range(65)
                ]
                r_client_cap = await _run_batch(
                    "client_cap_60rpm", client, per_client_specs, concurrency=1
                )
                results.append(r_client_cap)
                if r_client_cap.ok_200 != 60 or r_client_cap.rate_limited_429 != 5:
                    failures.append(
                        f"client_cap_60rpm expected 60x200 + 5x429, got {r_client_cap.ok_200} / {r_client_cap.rate_limited_429}"
                    )

        # 4b. Fresh isolated cache for global 300/min ceiling check
        config_module.settings.diskcache_dir = tmp / "cache2"
        cache_module._cache_singleton = None
        mcp._session_manager = None
        app2 = build_http_app()
        async with app2.router.lifespan_context(app2):
            await _prewarm_isolated_cache()
            transport2 = httpx.ASGITransport(app=app2)
            async with httpx.AsyncClient(transport=transport2, base_url="http://local") as client2:
                global_specs = [
                    (
                        "POST",
                        "/mcp",
                        _mcp_call(3000 + idx, "football_get_groups", {}),
                        {**MCP_HEADERS, "cf-connecting-ip": f"198.51.100.{(idx % 10) + 50}"},
                    )
                    for idx in range(305)
                ]
                r_global_cap = await _run_batch(
                    "global_cap_300rpm", client2, global_specs, concurrency=10
                )
                results.append(r_global_cap)
                if r_global_cap.ok_200 != 300 or r_global_cap.rate_limited_429 != 5:
                    failures.append(
                        f"global_cap_300rpm expected 300x200 + 5x429, got {r_global_cap.ok_200} / {r_global_cap.rate_limited_429}"
                    )

    return results, failures


async def _run_live_url_suite(base_url: str) -> tuple[list[BenchResult], list[str]]:
    failures: list[str] = []
    results: list[BenchResult] = []
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=30.0) as client:
        r_health = await _run_batch(
            "healthz",
            client,
            [("GET", "/healthz", None, {}) for _ in range(50)],
            concurrency=10,
            check_mcp_payload=False,
        )
        results.append(r_health)
        if r_health.ok_200 != 50:
            failures.append(f"healthz expected 50x200, got {r_health.ok_200}")
    return results, failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Local single-worker SportIQ load test.")
    parser.add_argument(
        "--url",
        default=None,
        help="Optional running local server URL (defaults to in-process ASGI mode).",
    )
    args = parser.parse_args()

    results, failures = asyncio.run(
        _run_live_url_suite(args.url) if args.url else _run_in_process_suite()
    )

    header = (
        f"{'workload':<22} {'reqs':>5} {'conc':>5} {'200':>5} {'429':>5} {'errs':>5} "
        f"{'wall':>8} {'rps':>9} {'p50ms':>7} {'p95ms':>7} {'p99ms':>7}"
    )
    print(header)
    print("-" * len(header))
    for row in results:
        print(row.summary_row())

    if failures:
        print("\nFAILURES:")
        for item in failures:
            print(f"- {item}")
        return 1
    print("\nOK — all single-worker load and admission-limit checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
