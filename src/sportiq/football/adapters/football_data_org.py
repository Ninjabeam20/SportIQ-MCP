"""football-data.org adapters (v4).

Free tier: 10 req/min, 100/day. A token (FOOTBALLDATA_KEY) is required for the
World Cup competition — token-less ``/competitions/WC/matches`` returns HTTP 403
(the free tier includes the WC, but only once you register a free token). The
constructor still never raises on a missing key; without one ``fetch()`` raises
``MissingCredentialsError`` and sends no request, and the chain walks past it to
the keyless openfootball / static-seed fallbacks. Outputs are normalised to the common per-chain shapes (see base.py).
"""

from __future__ import annotations

from sportiq.config import settings
from sportiq.core.errors import MissingCredentialsError, NotFoundError
from sportiq.core.http import get_json
from sportiq.core.ratelimit import Budget
from sportiq.football.adapters.base import _FD_COMPETITION, _FOOTBALLDATA_BASE

_FOOTBALLDATA_BUDGET = Budget(source="football_data_org", per_minute=10, per_day=100)


def _headers() -> dict:
    # The WC competition 403s without a token, so a missing key raises before any
    # request; the chain treats that as a normal failure and walks on.
    if not settings.footballdata_key:
        raise MissingCredentialsError("FOOTBALLDATA_KEY is not set")
    return {"X-Auth-Token": settings.footballdata_key}


class FootballDataOrgFixturesAdapter:
    name = "football_data_org"
    budget = _FOOTBALLDATA_BUDGET

    async def fetch(self, competition: str = _FD_COMPETITION, **kwargs) -> dict:
        data = await get_json(
            f"{_FOOTBALLDATA_BASE}/competitions/{competition}/matches",
            headers=_headers(),
        )
        fixtures = []
        for match in data.get("matches", []):
            home = match.get("homeTeam", {})
            away = match.get("awayTeam", {})
            score_block = match.get("score", {})
            score = score_block.get("fullTime", {})
            winner = {
                "HOME_TEAM": home.get("name"),
                "AWAY_TEAM": away.get("name"),
            }.get(score_block.get("winner"))
            fixtures.append(
                {
                    "match_id": match.get("id"),
                    "home": home.get("name"),
                    "away": away.get("name"),
                    "date": match.get("utcDate"),
                    "stage": match.get("stage"),
                    "status": match.get("status"),
                    "home_goals": score.get("home"),
                    "away_goals": score.get("away"),
                    "winner": winner,
                }
            )
        if not fixtures:
            raise NotFoundError(
                f"football_data_org returned no fixtures for competition={competition}"
            )
        return {"fixtures": fixtures}

    async def healthcheck(self) -> bool:
        return bool(settings.footballdata_key)


class FootballDataOrgStandingsAdapter:
    name = "football_data_org"
    budget = _FOOTBALLDATA_BUDGET

    async def fetch(self, competition: str = _FD_COMPETITION, **kwargs) -> dict:
        data = await get_json(
            f"{_FOOTBALLDATA_BASE}/competitions/{competition}/standings",
            headers=_headers(),
        )
        standings = []
        for block in data.get("standings", []):
            group = block.get("group")
            for row in block.get("table") or []:
                standings.append(
                    {
                        "rank": row.get("position"),
                        "team": row.get("team", {}).get("name"),
                        "group": group,
                        "points": row.get("points"),
                        "played": row.get("playedGames"),
                        "goals_diff": row.get("goalDifference"),
                    }
                )
        if not standings:
            raise NotFoundError(
                f"football_data_org returned no standings for competition={competition}"
            )
        return {"standings": standings}

    async def healthcheck(self) -> bool:
        return bool(settings.footballdata_key)


class FootballDataOrgTeamStatsAdapter:
    name = "football_data_org"
    budget = _FOOTBALLDATA_BUDGET

    async def fetch(self, team: int, **kwargs) -> dict:
        # Wrong endpoint/ID space: /teams/{id} is a profile, not stats, and the
        # numeric ID space differs from api-football's. Return a miss so the
        # chain walks off instead of caching all-None team_stats.
        raise NotFoundError(
            f"football_data_org team_stats unavailable for team={team} (no stats endpoint mapping)"
        )

    async def healthcheck(self) -> bool:
        return bool(settings.footballdata_key)


class FootballDataOrgScorersAdapter:
    name = "football_data_org"
    budget = _FOOTBALLDATA_BUDGET

    async def fetch(self, competition: str = _FD_COMPETITION, **kwargs) -> dict:
        data = await get_json(
            f"{_FOOTBALLDATA_BASE}/competitions/{competition}/scorers",
            headers=_headers(),
        )
        scorers = []
        for item in data.get("scorers", []):
            scorers.append(
                {
                    "name": item.get("player", {}).get("name"),
                    "team": item.get("team", {}).get("name"),
                    "goals": item.get("goals"),
                    "assists": item.get("assists"),
                }
            )
        if not scorers:
            raise NotFoundError(
                f"football_data_org returned no scorers for competition={competition}"
            )
        return {"scorers": scorers}

    async def healthcheck(self) -> bool:
        return bool(settings.footballdata_key)
