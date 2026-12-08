# API budgets

Free-tier limits per source. NEVER bypass cache to "make sure data is fresh." Burning quota = whole tool dies for everyone.

| Source | Free-tier limit | Notes |
| :--- | :--- | :--- |
| CricAPI | 100 req/day | Token via `CRICAPI_KEY`. Hard daily cap — exhaust it and live scores die until reset. |
| NDTV Sports scraper | None (informal) | Opt-in (`SPORTIQ_ENABLE_NDTV=1`). Rate-limit to ≤1 req/3s to avoid IP block. |
| Cricbuzz scraper | None (informal) | Opt-in (`SPORTIQ_ENABLE_CRICBUZZ=1`). Rate-limit to ≤1 req/3s. ToS-risky; operator opt-in required. |
| RapidAPI Cricbuzz | Varies by plan | Token via `RAPIDAPI_KEY`. Free tier limited; paid plans from $10/mo. Paid escape hatch. |
| OpenF1 | None published | Free + public. Still cache aggressively; latency dominates. |
| Jolpica (Ergast successor) | None published | Free + public. Snapshot per session. |
| API-Football | 100 req/day (free tier) | Token via `APIFOOTBALL_KEY`. Premium = $19/mo for 7.5k/day. |
| football-data.org | 10 req/min, 100/day (free tier) | Free token via `FOOTBALLDATA_KEY` **required for the World Cup** (token-less `/competitions/WC/*` returns 403). Watch the per-minute cap. |
| openfootball | None (public-domain GitHub JSON) | Keyless, no quota. WC 2026 fixtures + real results, hand-updated ~daily (scores lag). Keyless fallback above the static seed. |
| The Odds API | 500 req/month (free tier) | Token via `THEODDS_KEY`. Shared across cricket + football (one `theodds` source). Billed markets × regions: both adapters use a single region (`regions=uk`) = 1 credit/request, so `per_day=16` ≈ 480/month (under cap). No per-month unit in `Budget`, so gated at the ~16/day slice; on exhaustion the chain serves stale odds (24h ceiling). Paid plans from $30/mo. |

## Enforcement

- `core/ratelimit.py` keeps per-source token buckets in Redis/diskcache.
- On HTTP `/mcp`, `RequestLimitMiddleware` binds the hashed client rate key (`_rate_key`, collapsing IPv6 to `/64`) into a context variable so `reserve_window()` also caps each client to a daily share (`per_client_day` or `max(1, per_day // 4)`); stdio and unkeyed internal calls skip the per-client cap.
- Before each adapter call, the chain checks budget. If exhausted (globally or for the calling HTTP client), the chain skips that adapter and tries the next.
- `sportiq_health()` surfaces remaining quota per source.

## When you add a new source

Update this file. Update `.claude/rules/caching-policy.md` if it introduces a new data class.
