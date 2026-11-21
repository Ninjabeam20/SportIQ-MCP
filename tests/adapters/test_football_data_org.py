"""football-data.org adapter tests — all HTTP mocked with respx."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx
from httpx import Response

_FIXTURES = Path(__file__).parent.parent / "fixtures" / "football_data_org"
_BASE = "https://api.football-data.org/v4"


def _load(name: str) -> dict:
    return json.loads((_FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def _with_key(monkeypatch):
    # no_live_credentials blanks every key first; these adapters need one to call out.
    from sportiq.config import settings

    monkeypatch.setattr(settings, "footballdata_key", "test-key")


@respx.mock
async def test_fixtures_adapter_normalises_shape():
    from sportiq.football.adapters.football_data_org import FootballDataOrgFixturesAdapter

    payload = _load("matches.json")
    match = payload["matches"][0]
    match["id"] = 67890
    match["stage"] = "LAST_16"
    match["score"]["winner"] = "AWAY_TEAM"
    respx.get(f"{_BASE}/competitions/WC/matches").mock(return_value=Response(200, json=payload))
    result = await FootballDataOrgFixturesAdapter().fetch()
    assert result["fixtures"][0]["home"] == "Argentina"
    assert result["fixtures"][0]["away"] == "Mexico"
    assert result["fixtures"][0]["status"] == "SCHEDULED"
    assert result["fixtures"][0]["match_id"] == 67890
    assert result["fixtures"][0]["stage"] == "LAST_16"
    assert result["fixtures"][0]["winner"] == "Mexico"


@respx.mock
async def test_standings_adapter_flattens_groups():
    from sportiq.football.adapters.football_data_org import FootballDataOrgStandingsAdapter

    respx.get(f"{_BASE}/competitions/WC/standings").mock(
        return_value=Response(200, json=_load("standings.json"))
    )
    result = await FootballDataOrgStandingsAdapter().fetch()
    assert result["standings"][0]["team"] == "Argentina"
    assert result["standings"][0]["group"] == "GROUP_A"
    assert result["standings"][0]["points"] == 9


@respx.mock
async def test_scorers_adapter_shape():
    from sportiq.football.adapters.football_data_org import FootballDataOrgScorersAdapter

    respx.get(f"{_BASE}/competitions/WC/scorers").mock(
        return_value=Response(200, json=_load("scorers.json"))
    )
    result = await FootballDataOrgScorersAdapter().fetch()
    assert result["scorers"][0]["name"] == "K. Mbappe"
    assert result["scorers"][0]["goals"] == 6


async def test_fixtures_shape_matches_api_football():
    # Discipline: fallback adapters in a chain return the SAME keys.
    from sportiq.football.adapters.football_data_org import FootballDataOrgFixturesAdapter

    with respx.mock:
        respx.get(f"{_BASE}/competitions/WC/matches").mock(
            return_value=Response(200, json=_load("matches.json"))
        )
        result = await FootballDataOrgFixturesAdapter().fetch()
    assert set(result["fixtures"][0]) >= {"home", "away", "status", "home_goals", "away_goals"}


@pytest.mark.parametrize(
    "adapter_name",
    [
        "FootballDataOrgFixturesAdapter",
        "FootballDataOrgStandingsAdapter",
        "FootballDataOrgScorersAdapter",
    ],
)
async def test_fetch_raises_missing_credentials_without_key(monkeypatch, adapter_name):
    # Without FOOTBALLDATA_KEY the WC endpoints 403: send no request at all.
    from sportiq.config import settings
    from sportiq.core.errors import MissingCredentialsError
    from sportiq.football.adapters import football_data_org

    monkeypatch.setattr(settings, "footballdata_key", "")
    with respx.mock(assert_all_called=False) as router:
        route = router.get(url__startswith=_BASE).mock(return_value=Response(200, json={}))
        with pytest.raises(MissingCredentialsError):
            await getattr(football_data_org, adapter_name)().fetch()
    assert not route.called


async def test_fetch_sends_the_token_when_set():
    from sportiq.football.adapters.football_data_org import FootballDataOrgScorersAdapter

    with respx.mock:
        route = respx.get(f"{_BASE}/competitions/WC/scorers").mock(
            return_value=Response(200, json=_load("scorers.json"))
        )
        result = await FootballDataOrgScorersAdapter().fetch()
    assert "scorers" in result
    assert route.calls.last.request.headers["X-Auth-Token"] == "test-key"


@respx.mock
async def test_fixtures_adapter_empty_matches_raises_not_found():

    from sportiq.core.errors import NotFoundError
    from sportiq.football.adapters.football_data_org import FootballDataOrgFixturesAdapter

    respx.get(f"{_BASE}/competitions/WC/matches").mock(
        return_value=Response(200, json={"matches": []})
    )
    with pytest.raises(NotFoundError):
        await FootballDataOrgFixturesAdapter().fetch()


@respx.mock
async def test_standings_adapter_empty_table_raises_not_found():

    from sportiq.core.errors import NotFoundError
    from sportiq.football.adapters.football_data_org import FootballDataOrgStandingsAdapter

    respx.get(f"{_BASE}/competitions/WC/standings").mock(
        return_value=Response(200, json={"standings": []})
    )
    with pytest.raises(NotFoundError):
        await FootballDataOrgStandingsAdapter().fetch()


@respx.mock
async def test_fd_org_scorers_empty_raises_not_found():
    from sportiq.core.errors import NotFoundError
    from sportiq.football.adapters.football_data_org import FootballDataOrgScorersAdapter

    respx.get(f"{_BASE}/competitions/WC/scorers").mock(
        return_value=Response(200, json={"scorers": []})
    )
    with pytest.raises(NotFoundError):
        await FootballDataOrgScorersAdapter().fetch()


@respx.mock
async def test_fd_org_standings_null_table_raises_not_found():
    from sportiq.core.errors import NotFoundError
    from sportiq.football.adapters.football_data_org import FootballDataOrgStandingsAdapter

    respx.get(f"{_BASE}/competitions/WC/standings").mock(
        return_value=Response(200, json={"standings": [{"group": "GROUP_A", "table": None}]})
    )
    with pytest.raises(NotFoundError):
        await FootballDataOrgStandingsAdapter().fetch()


async def test_fd_org_team_stats_always_raises_not_found():
    from sportiq.core.errors import NotFoundError
    from sportiq.football.adapters.football_data_org import FootballDataOrgTeamStatsAdapter

    with pytest.raises(NotFoundError):
        await FootballDataOrgTeamStatsAdapter().fetch(team=26)


async def test_fd_org_healthcheck_reflects_key(monkeypatch):
    from sportiq.config import settings
    from sportiq.football.adapters.football_data_org import (
        FootballDataOrgFixturesAdapter,
        FootballDataOrgScorersAdapter,
        FootballDataOrgStandingsAdapter,
        FootballDataOrgTeamStatsAdapter,
    )

    monkeypatch.setattr(settings, "footballdata_key", None)
    for cls in (
        FootballDataOrgFixturesAdapter,
        FootballDataOrgStandingsAdapter,
        FootballDataOrgTeamStatsAdapter,
        FootballDataOrgScorersAdapter,
    ):
        assert await cls().healthcheck() is False

    monkeypatch.setattr(settings, "footballdata_key", "test-token")
    for cls in (
        FootballDataOrgFixturesAdapter,
        FootballDataOrgStandingsAdapter,
        FootballDataOrgTeamStatsAdapter,
        FootballDataOrgScorersAdapter,
    ):
        assert await cls().healthcheck() is True
