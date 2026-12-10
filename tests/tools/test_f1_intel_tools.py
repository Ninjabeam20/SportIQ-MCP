"""F1 INTEL tool tests — chains stubbed, envelope shape asserted."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from sportiq.core.errors import AllSourcesFailedError, NotFoundError
from sportiq.core.fallback import FallbackResult


def _fr(value, source="openf1"):
    return FallbackResult(
        value=value,
        source=source,
        is_stale=False,
        data_age_seconds=0,
        fallback_used=False,
        duration_ms=1,
    )


def _laps_payload(n: int = 10, slope: float = 0.08) -> dict:
    return {
        "laps": [
            {"lap_duration": 83.0 + slope * i, "compound": "SOFT", "tyre_life": i} for i in range(n)
        ]
    }


# -- f1_tyre_degradation -------------------------------------------------------


async def test_f1_tyre_degradation_returns_model():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        result = await intel_tools.f1_tyre_degradation(
            session_key=9877, driver_number=1, compound="SOFT"
        )
    assert "data" in result
    assert result["meta"]["estimated"] is True
    assert result["meta"]["is_stale"] is False
    assert "slope" in result["data"]


async def test_f1_tyre_degradation_invalid_compound():
    from sportiq.f1 import intel_tools

    result = await intel_tools.f1_tyre_degradation(
        session_key=9877, driver_number=1, compound="SUPER"
    )
    assert result["error"]["code"] == "INVALID_INPUT"


async def test_tyre_degradation_accepts_intermediate_input():
    from sportiq.f1 import intel_tools

    # OpenF1 stints say "INTERMEDIATE"; both spellings of the input fit those laps.
    laps = {"laps": [{"lap_duration": 95.0 + 0.1 * i, "lap_number": i + 1} for i in range(8)]}
    stints = {"stints": [{"compound": "INTERMEDIATE", "lap_start": 1, "lap_end": 8}]}
    for compound in ("INTER", "INTERMEDIATE"):
        with (
            patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
            patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        ):
            mock_laps.fetch = AsyncMock(return_value=_fr(laps))
            mock_stints.fetch = AsyncMock(return_value=_fr(stints))
            result = await intel_tools.f1_tyre_degradation(
                session_key=9094, driver_number=1, compound=compound
            )
        assert result["data"]["sample_count"] == 8
        assert result["meta"]["compound"] == "INTER"


async def test_f1_tyre_degradation_all_sources_failed():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
    ):
        mock_laps.fetch = AsyncMock(side_effect=AllSourcesFailedError("failed", attempts=[]))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        result = await intel_tools.f1_tyre_degradation(
            session_key=9877, driver_number=1, compound="SOFT"
        )
    assert result["error"]["code"] == "ALL_SOURCES_FAILED"


async def test_f1_tyre_degradation_laps_unexpected_error_reraises():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
    ):
        mock_laps.fetch = AsyncMock(side_effect=RuntimeError("unexpected laps error"))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        with pytest.raises(RuntimeError, match="unexpected laps error"):
            await intel_tools.f1_tyre_degradation(
                session_key=9877, driver_number=1, compound="SOFT"
            )


async def test_f1_tyre_degradation_stints_unexpected_error_reraises():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        mock_stints.fetch = AsyncMock(side_effect=RuntimeError("unexpected stints error"))
        with pytest.raises(RuntimeError, match="unexpected stints error"):
            await intel_tools.f1_tyre_degradation(
                session_key=9877, driver_number=1, compound="SOFT"
            )


async def test_f1_tyre_degradation_degrades_gracefully_when_stints_down():
    # Stints source down but laps available (carrying compound, e.g. fastf1):
    # the tool fits on the laps rather than failing the whole request.
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        mock_stints.fetch = AsyncMock(side_effect=AllSourcesFailedError("failed", attempts=[]))
        result = await intel_tools.f1_tyre_degradation(
            session_key=9877, driver_number=1, compound="SOFT"
        )
    assert "data" in result
    assert result["meta"]["stint_enrichment"] is False
    assert result["data"]["slope"] > 0


# -- f1_undercut_window --------------------------------------------------------


async def test_f1_undercut_window_returns_viability():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        result = await intel_tools.f1_undercut_window(
            session_key=9877, attacker_number=1, target_number=16, current_lap=25
        )
    assert "data" in result
    assert result["data"]["viable"] is True
    assert result["data"]["laps_to_clear"] == 2
    assert result["data"]["laps_to_clear_if_target_stays_out"] == 16
    assert result["meta"]["estimated"] is True
    assert result["meta"]["model"] == "target_pits_later"
    # Circuit did not resolve -> generic default, flagged false.
    assert result["meta"]["circuit_profile"] is False


async def test_f1_undercut_window_uses_circuit_profile_when_resolved():
    """When the session's circuit resolves, the measured pit loss + circuit name
    surface in meta and feed the undercut math."""
    from sportiq.f1 import intel_tools
    from sportiq.f1.circuits import profile_for_circuit_key

    monaco = profile_for_circuit_key(22)  # real committed Monte Carlo profile
    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=monaco)),
    ):
        mock.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        result = await intel_tools.f1_undercut_window(
            session_key=9877, attacker_number=1, target_number=16, current_lap=25
        )
    assert result["meta"]["circuit_profile"] is True
    assert result["meta"]["pit_loss_s"] == monaco["pit_loss_s"]
    assert result["meta"]["circuit"] == "Monte Carlo"


def _numbered_laps(durations: list[float]) -> dict:
    return {"laps": [{"lap_number": i + 1, "lap_duration": d} for i, d in enumerate(durations)]}


async def _undercut(attacker: dict, target: dict, current_lap: int) -> dict:
    from sportiq.f1 import intel_tools

    async def _by_driver(session_key, driver_number):
        return _fr(attacker if driver_number == 1 else target)

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock.fetch = AsyncMock(side_effect=_by_driver)
        return await intel_tools.f1_undercut_window(
            session_key=9877, attacker_number=1, target_number=16, current_lap=current_lap
        )


async def test_undercut_window_uses_laps_up_to_current_lap():
    # After lap 20 the attacker suddenly laps 5 s faster; used, that would flip
    # the pace comparison. At current_lap=20 those future laps must be ignored.
    attacker_full = _numbered_laps([91.0] * 20 + [86.0] * 10)
    attacker_now = _numbered_laps([91.0] * 20)
    target = _numbered_laps([90.0] * 30)
    full = await _undercut(attacker_full, target, current_lap=20)
    truncated = await _undercut(attacker_now, target, current_lap=20)
    assert full["data"] == truncated["data"]
    assert full["meta"]["gap_to_target_s"] == truncated["meta"]["gap_to_target_s"] == 20.0
    assert full["meta"]["gap_source"] == "cumulative_lap_time"


async def test_undercut_window_pace_ignores_one_slow_lap():
    # One 120 s in-lap among the last five: the median stays 90 s (the mean was 96 s).
    attacker = _numbered_laps([90.0] * 5 + [120.0])
    target = _numbered_laps([90.0] * 6)
    result = await _undercut(attacker, target, current_lap=6)
    assert result["meta"]["attacker_pace_s"] == 90.0
    assert result["meta"]["target_pace_s"] == 90.0
    assert result["meta"]["fresh_tyre_delta_s"] == 1.5
    assert result["meta"]["fresh_tyre_delta_source"] == "default"


async def test_undercut_window_returns_not_found_without_timed_laps():
    attacker = _numbered_laps([90.0] * 6)
    target = {"laps": [{"lap_number": n} for n in range(1, 7)]}
    result = await _undercut(attacker, target, current_lap=6)
    assert result["error"]["code"] == "NOT_FOUND"
    assert "16" in result["error"]["message"]


async def test_undercut_window_reports_assumed_gap_when_unavailable():
    # No lap_number / lap-1 duration -> no cumulative race time -> disclosed default.
    result = await _undercut(_laps_payload(), _laps_payload(), current_lap=25)
    assert result["meta"]["assumed_gap_s"] == 2.0
    assert result["meta"]["gap_source"] == "default"


async def test_resolve_circuit_profile_happy_path_returns_real_profile():
    """The real payload-parsing path: an OpenF1-shaped sessions payload with a
    circuit_key must resolve to the committed circuits.json profile. Locks the
    `circuit_key` field name — if OpenF1 renames it, this fails loudly instead of
    prod silently defaulting every circuit to the generic pit loss."""
    from sportiq.f1 import intel_tools
    from sportiq.f1.circuits import profile_for_circuit_key

    payload = {"sessions": [{"session_key": 9877, "circuit_key": 22, "year": 2026}]}
    with patch("sportiq.f1.intel_tools.f1_session_meta_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(payload))
        profile = await intel_tools._resolve_circuit_profile(9877)

    assert profile is not None
    assert profile == profile_for_circuit_key(22)  # Monte Carlo, measured pit loss
    assert profile["circuit"] == "Monte Carlo"
    assert 15.0 <= profile["pit_loss_s"] <= 45.0


async def test_resolve_circuit_profile_swallows_chain_errors():
    """Enrichment is best-effort: a NotFoundError or AllSourcesFailedError from
    the session-meta chain must resolve to None, never propagate (would 500 the
    undercut tool, which awaits it directly without an except NotFoundError)."""
    from sportiq.f1 import intel_tools

    for exc in (NotFoundError("no session"), AllSourcesFailedError("down", attempts=[])):
        with patch("sportiq.f1.intel_tools.f1_session_meta_chain") as mock:
            mock.fetch = AsyncMock(side_effect=exc)
            assert await intel_tools._resolve_circuit_profile(9877) is None


async def test_f1_undercut_window_invalid_args():
    from sportiq.f1 import intel_tools

    result = await intel_tools.f1_undercut_window(
        session_key=0, attacker_number=1, target_number=16, current_lap=25
    )
    assert result["error"]["code"] == "INVALID_INPUT"


async def test_f1_driver_and_lap_bounds_stop_before_chains():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as weather,
    ):
        laps.fetch = AsyncMock()
        stints.fetch = AsyncMock()
        weather.fetch = AsyncMock()
        results = [
            await intel_tools.f1_tyre_degradation(9877, 100, "SOFT"),
            await intel_tools.f1_undercut_window(9877, 100, 16, 25),
            await intel_tools.f1_undercut_window(9877, 1, 16, 201),
            await intel_tools.f1_head_to_head_pace(9877, 1, 100),
            await intel_tools.f1_predict_pit_strategy(9877, 100),
            await intel_tools.f1_predict_pit_strategy(9877, 1, current_lap=201),
            await intel_tools.f1_predict_pit_strategy(9877, 1, total_laps=201),
            await intel_tools.f1_race_pace_compare(9877, 1, 100),
        ]
        assert all(result["error"]["code"] == "INVALID_INPUT" for result in results)
        laps.fetch.assert_not_awaited()
        stints.fetch.assert_not_awaited()
        weather.fetch.assert_not_awaited()


async def test_f1_matchup_and_lap_order_validation_stop_before_chains():
    from sportiq.f1 import intel_tools

    with patch("sportiq.f1.intel_tools.f1_laps_chain") as laps:
        laps.fetch = AsyncMock()
        results = [
            await intel_tools.f1_undercut_window(9877, 1, 1, 25),
            await intel_tools.f1_head_to_head_pace(9877, 1, 1),
            await intel_tools.f1_predict_pit_strategy(9877, 1, current_lap=50, total_laps=49),
        ]
        assert all(result["error"]["code"] == "INVALID_INPUT" for result in results)
        laps.fetch.assert_not_awaited()


# -- f1_head_to_head_pace ------------------------------------------------------


async def test_f1_head_to_head_pace_returns_delta():
    from sportiq.f1 import intel_tools

    with patch("sportiq.f1.intel_tools.f1_laps_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        result = await intel_tools.f1_head_to_head_pace(session_key=9877, driver_a=1, driver_b=16)
    assert "data" in result
    assert "delta_s" in result["data"]


async def test_f1_head_to_head_pace_all_sources_failed():
    from sportiq.f1 import intel_tools

    with patch("sportiq.f1.intel_tools.f1_laps_chain") as mock:
        mock.fetch = AsyncMock(side_effect=AllSourcesFailedError("failed", attempts=[]))
        result = await intel_tools.f1_head_to_head_pace(session_key=9877, driver_a=1, driver_b=16)
    assert result["error"]["code"] == "ALL_SOURCES_FAILED"


async def test_f1_head_to_head_pace_tie_has_no_faster_driver():
    """Identical pace (delta == 0) is a tie, not a default win for driver_b."""
    from sportiq.f1 import intel_tools

    with patch("sportiq.f1.intel_tools.f1_laps_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        result = await intel_tools.f1_head_to_head_pace(session_key=9877, driver_a=1, driver_b=16)
    assert result["data"]["delta_s"] == 0.0
    assert result["data"]["faster_driver"] is None


async def test_head_to_head_pace_excludes_pit_out_laps():
    # Audit `h2h_pit_lap_reversal`: 19 clean 90 s laps plus one slow pit-out lap
    # vs a rival's twenty 91 s laps. Raw averaging called driver A slower.
    from sportiq.f1 import intel_tools

    a = {
        "laps": [{"lap_number": i, "lap_duration": 90.0} for i in range(1, 20)]
        + [{"lap_number": 20, "lap_duration": 130.0, "is_pit_out_lap": True}]
    }
    b = {"laps": [{"lap_number": i, "lap_duration": 91.0} for i in range(1, 21)]}

    async def _by_driver(session_key, driver_number):
        return _fr(a if driver_number == 1 else b)

    with patch("sportiq.f1.intel_tools.f1_laps_chain") as mock:
        mock.fetch = AsyncMock(side_effect=_by_driver)
        result = await intel_tools.f1_head_to_head_pace(session_key=9877, driver_a=1, driver_b=16)
    assert result["data"]["driver_a_avg_s"] == 90.0
    assert result["data"]["delta_s"] == -1.0
    assert result["data"]["faster_driver"] == 1


# -- f1_weather_strategy_impact -----------------------------------------------


async def test_f1_weather_strategy_impact_returns_recommendation():
    from sportiq.f1 import intel_tools

    weather_payload = {"weather": [{"rainfall": 0, "track_temperature": 38.0}]}
    with patch("sportiq.f1.intel_tools.f1_weather_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(weather_payload))
        result = await intel_tools.f1_weather_strategy_impact(session_key=9877)
    assert "data" in result
    assert "recommendation" in result["data"]
    assert result["meta"]["estimated"] is True


async def test_f1_weather_strategy_impact_rain_recommends_inter():
    from sportiq.f1 import intel_tools

    weather_payload = {"weather": [{"rainfall": 2.0, "track_temperature": 18.0}]}
    with patch("sportiq.f1.intel_tools.f1_weather_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(weather_payload))
        result = await intel_tools.f1_weather_strategy_impact(session_key=9877)
    assert result["data"]["compound_recommendation"] == "INTER"


async def test_f1_weather_strategy_impact_single_wet_sample_is_not_rain():
    from sportiq.f1 import intel_tools

    samples = [{"rainfall": 0, "track_temperature": 38.0} for _ in range(30)]
    samples[2]["rainfall"] = 0.4  # a formation-lap shower, long dry since
    with patch("sportiq.f1.intel_tools.f1_weather_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr({"weather": samples}))
        result = await intel_tools.f1_weather_strategy_impact(session_key=9877)
    data = result["data"]
    assert data["has_rain"] is False
    assert data["rain_seen_in_session"] is True
    assert data["rain_share_recent"] == 0.0
    assert data["compound_recommendation"] != "INTER"
    assert data["recommendation"].startswith(
        "Rain earlier in the session; the latest samples are dry."
    )


async def test_weather_strategy_none_rainfall_does_not_raise():
    from sportiq.f1 import intel_tools

    weather_payload = {"weather": [{"rainfall": None, "track_temperature": 38.0}]}
    with patch("sportiq.f1.intel_tools.f1_weather_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(weather_payload))
        result = await intel_tools.f1_weather_strategy_impact(session_key=9877)
    assert "data" in result
    assert result["data"]["has_rain"] is False


async def test_weather_strategy_non_numeric_rainfall_does_not_raise():
    from sportiq.f1 import intel_tools

    weather_payload = {"weather": [{"rainfall": "oops", "track_temperature": 38.0}]}
    with patch("sportiq.f1.intel_tools.f1_weather_chain") as mock:
        mock.fetch = AsyncMock(return_value=_fr(weather_payload))
        result = await intel_tools.f1_weather_strategy_impact(session_key=9877)
    assert "data" in result
    assert result["data"]["has_rain"] is False


# -- f1_predict_pit_strategy (flagship) ----------------------------------------


async def test_f1_predict_pit_strategy_returns_stop_laps():
    from sportiq.f1 import intel_tools

    laps_p = {
        "laps": [
            {"lap_duration": 83.0 + 0.08 * i, "compound": "SOFT", "tyre_life": i} for i in range(25)
        ]
    }
    stints_p = {"stints": [{"compound": "SOFT", "lap_start": 1, "lap_end": 25}]}
    weather_p = {"weather": [{"rainfall": 0, "track_temperature": 35.0}]}
    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(laps_p))
        mock_stints.fetch = AsyncMock(return_value=_fr(stints_p))
        mock_weather.fetch = AsyncMock(return_value=_fr(weather_p))
        result = await intel_tools.f1_predict_pit_strategy(
            session_key=9877, driver_number=1, current_lap=15, total_laps=57
        )
    assert "data" in result
    assert "stop_laps" in result["data"]
    assert result["meta"]["estimated"] is True
    assert isinstance(result["data"]["stop_laps"], list)


def _twenty_observed_laps() -> dict:
    # A live/partial session: only 20 of the race's laps observed so far.
    return {
        "laps": [
            {"lap_number": i, "lap_duration": 90.0 + 0.05 * i, "compound": "MEDIUM", "tyre_life": i}
            for i in range(1, 21)
        ]
    }


async def test_pit_strategy_uses_regulation_estimate_not_observed_laps():
    from sportiq.f1 import intel_tools

    silverstone = {"circuit": "Silverstone", "pit_loss_s": 20.5, "lap_length_km": 5.891}
    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch(
            "sportiq.f1.intel_tools._resolve_circuit_profile",
            AsyncMock(return_value=silverstone),
        ),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_twenty_observed_laps()))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        result = await intel_tools.f1_predict_pit_strategy(
            session_key=9877, driver_number=1, current_lap=20
        )
    # ceil(305 / 5.891) = 52, not the 20 observed laps.
    assert result["meta"]["total_laps"] == 52
    assert result["meta"]["total_laps_source"] == "regulation_estimate"


async def test_pit_strategy_requires_total_laps_without_profile():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_twenty_observed_laps()))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        result = await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)
    assert result["error"]["code"] == "INVALID_INPUT"
    assert "total_laps is required" in result["error"]["message"]


def test_regulation_total_laps_uses_monaco_distance():
    from sportiq.f1 import intel_tools
    from sportiq.f1.circuits import profile_for_circuit_key

    monaco = profile_for_circuit_key(22)  # committed "Monte Carlo" profile
    # ceil(260 / 3.337) = 78 (the real Monaco race distance).
    assert intel_tools._regulation_total_laps(monaco) == 78


def _timed_pit_inputs(weather: list[dict]) -> tuple[dict, dict, dict]:
    # 30 laps, one every 90 s from 14:00:00 UTC (OpenF1 laps carry date_start).
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 11, 1, 14, 0, tzinfo=UTC)
    laps = {
        "laps": [
            {
                "lap_number": n,
                "lap_duration": 90.0,
                "compound": "MEDIUM",
                "tyre_life": n - 1,
                "date_start": (t0 + timedelta(seconds=90 * (n - 1))).isoformat(),
            }
            for n in range(1, 31)
        ]
    }
    stints = {
        "stints": [{"compound": "MEDIUM", "lap_start": 1, "lap_end": 30, "tyre_age_at_start": 0}]
    }
    return laps, stints, {"weather": weather}


async def _run_pit(laps_p: dict, stints_p: dict, weather_p: dict, current_lap: int) -> dict:
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(laps_p))
        mock_stints.fetch = AsyncMock(return_value=_fr(stints_p))
        mock_weather.fetch = AsyncMock(return_value=_fr(weather_p))
        return await intel_tools.f1_predict_pit_strategy(
            session_key=9877, driver_number=1, current_lap=current_lap, total_laps=30
        )


async def test_f1_predict_pit_strategy_ignores_rain_after_decision_lap():
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 11, 1, 14, 0, tzinfo=UTC)
    # One sample a minute: dry for the first 35 minutes (past lap 20), then wet.
    weather = [
        {"date": (t0 + timedelta(minutes=m)).isoformat(), "rainfall": 0 if m < 35 else 1}
        for m in range(46)
    ]
    laps_p, stints_p, weather_p = _timed_pit_inputs(weather)
    result = await _run_pit(laps_p, stints_p, weather_p, current_lap=5)
    assert "INTER" not in result["data"]["compound_sequence"]
    assert result["meta"]["weather_window"] == "decision_lap"
    assert result["meta"]["fit_scope"] == "full_session"


async def test_f1_predict_pit_strategy_weather_without_dates_uses_session_end():
    laps_p, stints_p, weather_p = _timed_pit_inputs([{"rainfall": 0}] * 5)
    result = await _run_pit(laps_p, stints_p, weather_p, current_lap=5)
    assert result["meta"]["weather_window"] == "session_end"
    assert result["meta"]["fit_scope"] == "full_session"


async def test_f1_predict_pit_strategy_all_sources_failed():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(side_effect=AllSourcesFailedError("failed", attempts=[]))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        result = await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)
    assert result["error"]["code"] == "ALL_SOURCES_FAILED"


async def test_f1_predict_pit_strategy_laps_not_found_returns_envelope():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(side_effect=NotFoundError("no laps"))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        result = await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)
    assert result["error"]["code"] == "NOT_FOUND"


async def test_f1_predict_pit_strategy_laps_unexpected_error_reraises():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(side_effect=RuntimeError("unexpected laps error"))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        with pytest.raises(RuntimeError, match="unexpected laps error"):
            await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)


async def test_f1_predict_pit_strategy_stints_unexpected_error_reraises():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        mock_stints.fetch = AsyncMock(side_effect=RuntimeError("unexpected stints error"))
        mock_weather.fetch = AsyncMock(return_value=_fr({"weather": []}))
        with pytest.raises(RuntimeError, match="unexpected stints error"):
            await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)


async def test_f1_predict_pit_strategy_weather_unexpected_error_reraises():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_laps_chain") as mock_laps,
        patch("sportiq.f1.intel_tools.f1_stints_chain") as mock_stints,
        patch("sportiq.f1.intel_tools.f1_weather_chain") as mock_weather,
        patch("sportiq.f1.intel_tools._resolve_circuit_profile", AsyncMock(return_value=None)),
    ):
        mock_laps.fetch = AsyncMock(return_value=_fr(_laps_payload()))
        mock_stints.fetch = AsyncMock(return_value=_fr({"stints": []}))
        mock_weather.fetch = AsyncMock(side_effect=RuntimeError("unexpected weather error"))
        with pytest.raises(RuntimeError, match="unexpected weather error"):
            await intel_tools.f1_predict_pit_strategy(session_key=9877, driver_number=1)


# -- f1_simulate_championship --------------------------------------------------


def _standings_payload() -> dict:
    return {
        "season": 2026,
        "round": 21,
        "drivers": [
            {"position": 1, "code": "NOR", "points": 400.0},
            {"position": 2, "code": "PIA", "points": 370.0},
            {"position": 3, "code": "VER", "points": 300.0},
        ],
        "constructors": [],
    }


def _schedule_payload() -> dict:
    return {
        "season": 2026,
        "races": [
            {"round": 20, "raceName": "R20", "date": "2026-11-08", "sprint": False},
            {"round": 21, "raceName": "R21", "date": "2026-11-22", "sprint": False},
            {"round": 22, "raceName": "R22", "date": "2026-11-29", "sprint": True},
            {"round": 23, "raceName": "R23", "date": "2026-12-06", "sprint": False},
        ],
    }


def _stale_fr(value):
    return FallbackResult(
        value=value,
        source="cache:stale",
        is_stale=True,
        data_age_seconds=900,
        fallback_used=True,
        duration_ms=1,
    )


async def test_f1_simulate_championship_returns_envelope_and_eliminates():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_standings_chain") as mock_st,
        patch("sportiq.f1.intel_tools.f1_schedule_chain") as mock_sc,
    ):
        mock_st.fetch = AsyncMock(return_value=_fr(_standings_payload(), source="jolpica"))
        mock_sc.fetch = AsyncMock(return_value=_fr(_schedule_payload(), source="jolpica"))
        result = await intel_tools.f1_simulate_championship(year=2026, iterations=1000, seed=5)
    data, meta = result["data"], result["meta"]
    # Rounds 22 (sprint) + 23 remain: 25 + 8 + 25 = 58.
    assert data["rounds_remaining"] == 2
    assert data["max_remaining_points"] == 58
    ver = next(d for d in data["drivers"] if d["code"] == "VER")
    assert ver["eliminated"] is True and ver["title_prob"] == 0.0
    assert sum(d["title_prob"] for d in data["drivers"]) == pytest.approx(1.0, abs=1e-3)
    assert meta["estimated"] is True
    assert meta["model"] == "plackett-luce-points-rate"
    assert meta["iterations"] == 1000
    assert meta["is_stale"] is False


async def test_f1_simulate_championship_propagates_staleness():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_standings_chain") as mock_st,
        patch("sportiq.f1.intel_tools.f1_schedule_chain") as mock_sc,
    ):
        mock_st.fetch = AsyncMock(return_value=_fr(_standings_payload(), source="jolpica"))
        mock_sc.fetch = AsyncMock(return_value=_stale_fr(_schedule_payload()))
        result = await intel_tools.f1_simulate_championship(year=2026, iterations=1000, seed=5)
    assert result["meta"]["is_stale"] is True
    assert result["meta"]["data_age_seconds"] == 900
    assert result["meta"]["fallback_used"] is True


async def test_f1_simulate_championship_clamps_iterations():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_standings_chain") as mock_st,
        patch("sportiq.f1.intel_tools.f1_schedule_chain") as mock_sc,
    ):
        mock_st.fetch = AsyncMock(return_value=_fr(_standings_payload(), source="jolpica"))
        mock_sc.fetch = AsyncMock(return_value=_fr(_schedule_payload(), source="jolpica"))
        result = await intel_tools.f1_simulate_championship(year=2026, iterations=5, seed=1)
    assert result["meta"]["iterations"] == 1000


async def test_f1_simulate_championship_all_sources_failed():
    from sportiq.f1 import intel_tools

    with (
        patch("sportiq.f1.intel_tools.f1_standings_chain") as mock_st,
        patch("sportiq.f1.intel_tools.f1_schedule_chain") as mock_sc,
    ):
        mock_st.fetch = AsyncMock(side_effect=AllSourcesFailedError("down", attempts=[]))
        mock_sc.fetch = AsyncMock(return_value=_fr(_schedule_payload(), source="jolpica"))
        result = await intel_tools.f1_simulate_championship(year=2026)
    assert result["error"]["code"] == "ALL_SOURCES_FAILED"


async def test_f1_simulate_championship_invalid_year():
    from sportiq.f1 import intel_tools

    result = await intel_tools.f1_simulate_championship(year=1999)
    assert result["error"]["code"] == "INVALID_INPUT"


async def test_f1_simulate_championship_defaults_to_current_utc_year(monkeypatch):
    """No year given → the current UTC calendar year at call time, not a frozen 2026."""
    from datetime import UTC, datetime

    from sportiq.f1 import intel_tools

    class _Frozen2027(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2027, 3, 1, tzinfo=tz or UTC)

    monkeypatch.setattr(intel_tools, "datetime", _Frozen2027, raising=False)
    with (
        patch("sportiq.f1.intel_tools.f1_standings_chain") as mock_st,
        patch("sportiq.f1.intel_tools.f1_schedule_chain") as mock_sc,
    ):
        mock_st.fetch = AsyncMock(return_value=_fr(_standings_payload(), source="jolpica"))
        mock_sc.fetch = AsyncMock(return_value=_fr(_schedule_payload(), source="jolpica"))
        result = await intel_tools.f1_simulate_championship(iterations=1000, seed=5)
    mock_st.fetch.assert_awaited_once_with(year=2027)
    mock_sc.fetch.assert_awaited_once_with(year=2027)
    assert result["meta"]["year"] == 2027
