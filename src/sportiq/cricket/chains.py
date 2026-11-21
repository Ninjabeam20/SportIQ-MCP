"""Module-level FallbackChain singletons for all cricket tools.

Resolution order per chain:
  live_score    : cricapi → ndtv → cricbuzz → rapidapi (30s / 300s)
  scorecard     : cricapi → rapidapi (30s / 300s)
  fixtures      : cricapi → ndtv → rapidapi (6h / 24h)
  standings     : cricapi → rapidapi (10min / 1h)
  squad         : cricapi → static_seed (12h / 3d)
  player_stats  : cricapi_player_info → rapidapi_player_stats (24h / 7d)
  pitch_data    : static_venue (terminator only; v1 is offline-only)
  odds          : theodds (only source; 5min / 24h)

Note: stale-cache is a built-in FallbackChain fallback mechanism across all
chains (served on adapter failure before AllSourcesFailedError), not an adapter.
"""

from __future__ import annotations

import hashlib
import re

from sportiq import __version__
from sportiq.core.fallback import FallbackChain
from sportiq.core.health import register_adapter_for_health
from sportiq.cricket.adapters.cricapi import (
    CricAPILiveMatchesAdapter,
    CricAPIPlayerInfoAdapter,
    CricAPIPointsTableAdapter,
    CricAPIScheduleAdapter,
    CricAPIScorecardAdapter,
    CricAPISquadAdapter,
)
from sportiq.cricket.adapters.cricbuzz_scraper import CricbuzzLiveMatchesAdapter
from sportiq.cricket.adapters.ndtv_sports_scraper import NDTVLiveMatchesAdapter, NDTVScheduleAdapter
from sportiq.cricket.adapters.rapidapi_cricbuzz import (
    RapidAPICricbuzzLiveAdapter,
    RapidAPICricbuzzPlayerStatsAdapter,
    RapidAPICricbuzzScheduleAdapter,
    RapidAPICricbuzzScorecardAdapter,
    RapidAPICricbuzzStandingsAdapter,
)
from sportiq.cricket.adapters.static_seed import (
    StaticSeedSquadAdapter,
    StaticSeedVenueAdapter,
)
from sportiq.cricket.adapters.theodds import TheOddsCricketAdapter

_SAFE_KEY_PART = re.compile(r"^[A-Za-z0-9_-]+$")


def _key_part(value: str) -> str:
    """Make a user-supplied string safe for a cache key (caching-policy.md).

    Upstream ids (alnum/-/_) pass through readable; anything that could carry
    `:` or `*` is hashed so it cannot collide with another key namespace.
    """
    if _SAFE_KEY_PART.match(value):
        return value
    return hashlib.blake2s(value.encode(), digest_size=8).hexdigest()


# -- Adapter singletons -------------------------------------------------------

_cricapi_live = CricAPILiveMatchesAdapter()
_cricapi_scorecard = CricAPIScorecardAdapter()
_cricapi_schedule = CricAPIScheduleAdapter()
_cricapi_standings = CricAPIPointsTableAdapter()
_cricapi_squad = CricAPISquadAdapter()
_cricapi_player_info = CricAPIPlayerInfoAdapter()
_ndtv_live = NDTVLiveMatchesAdapter()
_ndtv_schedule = NDTVScheduleAdapter()
_cricbuzz_live = CricbuzzLiveMatchesAdapter()
_rapidapi_live = RapidAPICricbuzzLiveAdapter()
_rapidapi_scorecard = RapidAPICricbuzzScorecardAdapter()
_rapidapi_schedule = RapidAPICricbuzzScheduleAdapter()
_rapidapi_standings = RapidAPICricbuzzStandingsAdapter()
_rapidapi_player_stats = RapidAPICricbuzzPlayerStatsAdapter()
_static_squad = StaticSeedSquadAdapter()
_static_venue = StaticSeedVenueAdapter()
_theodds_cricket = TheOddsCricketAdapter()

# Register all adapters so sportiq_health() can report on them.
# register_adapter_for_health() dedupes by name, so listing multiple instances
# with the same `name` (e.g. all the cricapi-flavored adapters) is harmless.
for _a in [
    _cricapi_live,
    _cricapi_scorecard,
    _cricapi_schedule,
    _cricapi_standings,
    _cricapi_squad,
    _cricapi_player_info,
    _ndtv_live,
    _ndtv_schedule,
    _cricbuzz_live,
    _rapidapi_live,
    _rapidapi_scorecard,
    _rapidapi_schedule,
    _rapidapi_standings,
    _rapidapi_player_stats,
    _static_squad,
    _static_venue,
    _theodds_cricket,
]:
    register_adapter_for_health(_a)

# -- Chain singletons ---------------------------------------------------------

live_score_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:live_score",
    adapters=[_cricapi_live, _ndtv_live, _cricbuzz_live, _rapidapi_live],
    cache_key_fn=lambda **_: "sportiq:cricket:live_score:all",
    fresh_ttl=30,
    stale_ttl=300,
)

scorecard_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:scorecard",
    adapters=[_cricapi_scorecard, _rapidapi_scorecard],
    cache_key_fn=lambda match_id, **_: f"sportiq:cricket:scorecard:{_key_part(match_id)}",
    fresh_ttl=30,
    stale_ttl=300,
)

fixtures_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:fixtures",
    adapters=[_cricapi_schedule, _ndtv_schedule, _rapidapi_schedule],
    cache_key_fn=lambda series_id=None, **_: (
        f"sportiq:cricket:fixtures:{_key_part(series_id) if series_id else 'all'}"
    ),
    fresh_ttl=21600,
    stale_ttl=86400,
)

standings_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:standings",
    adapters=[_cricapi_standings, _rapidapi_standings],
    cache_key_fn=lambda series_id="", **_: (
        f"sportiq:cricket:standings:{_key_part(series_id) if series_id else ''}"
    ),
    fresh_ttl=600,
    stale_ttl=3600,
)

squad_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:squad",
    adapters=[_cricapi_squad, _static_squad],
    cache_key_fn=lambda team=None, series_id=None, **_: (
        f"sportiq:cricket:squad:{__version__}:"
        + hashlib.blake2s((team or "all").lower().encode(), digest_size=8).hexdigest()
        + ":"
        + hashlib.blake2s((series_id or "none").lower().encode(), digest_size=8).hexdigest()
    ),
    fresh_ttl=43200,
    stale_ttl=259200,
)

player_stats_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:player_stats",
    adapters=[_cricapi_player_info, _rapidapi_player_stats],
    cache_key_fn=lambda player_id, **_: f"sportiq:cricket:player_stats:{_key_part(player_id)}",
    fresh_ttl=86400,
    stale_ttl=604800,
)

pitch_data_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:pitch_data",
    adapters=[_static_venue],
    # Versioned key: a regenerated venue seed must not be shadowed by a year-old cache entry.
    cache_key_fn=lambda venue, **_: (
        f"sportiq:cricket:pitch:{__version__}:"
        + hashlib.blake2s(venue.lower().encode(), digest_size=8).hexdigest()
    ),
    fresh_ttl=31_536_000,
    stale_ttl=0,
)

# Odds are fetched sport-wide (one IPL list); the tool applies any team filter,
# so the cache key carries no args. fresh=5min (live ceiling), stale=24h.
odds_chain: FallbackChain[dict] = FallbackChain(
    name="cricket:odds",
    adapters=[_theodds_cricket],
    cache_key_fn=lambda **_: "sportiq:cricket:odds:ipl",
    fresh_ttl=300,
    stale_ttl=86400,
)
