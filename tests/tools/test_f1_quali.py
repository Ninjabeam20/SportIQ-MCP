"""Tool-layer tests for f1_qualifying_analysis."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from sportiq.core.errors import AllSourcesFailedError
from sportiq.f1.intel_tools import f1_qualifying_analysis


async def test_invalid_session_key():
    result = await f1_qualifying_analysis(0)
    assert result["error"]["code"] == "INVALID_INPUT"


async def test_all_sources_failed():
    from sportiq.core.errors import AllSourcesFailedError

    with patch("sportiq.f1.intel_tools.f1_drivers_chain") as mock_chain:
        mock_chain.fetch = AsyncMock(side_effect=AllSourcesFailedError("all failed", attempts=[]))
        result = await f1_qualifying_analysis(9222)
    assert result["error"]["code"] == "ALL_SOURCES_FAILED"


async def test_valid_returns_envelope():
    mock_drivers = MagicMock()
    mock_drivers.value = {
        "drivers": [{"driver_number": 1, "full_name": "Max V", "team_name": "RBR"}]
    }
    mock_drivers.source = "openf1"
    mock_drivers.is_stale = False
    mock_drivers.fallback_used = False
    mock_drivers.data_age_seconds = 5
    mock_drivers.duration_ms = 20

    mock_laps = MagicMock()
    mock_laps.value = {"laps": [{"driver_number": 1, "lap_duration": 89.3, "lap_number": 1}]}
    mock_laps.is_stale = False
    mock_laps.fallback_used = False
    mock_laps.data_age_seconds = 5
    mock_laps.duration_ms = 10

    with (
        patch("sportiq.f1.intel_tools.f1_drivers_chain") as md,
        patch("sportiq.f1.intel_tools._fetch_driver_laps", new_callable=AsyncMock) as ml,
    ):
        md.fetch = AsyncMock(return_value=mock_drivers)
        ml.return_value = mock_laps
        result = await f1_qualifying_analysis(9222)

    assert "data" in result
    assert result["meta"]["estimated"] is True
    assert "grid" in result["data"]
    assert "pole_time_s" in result["data"]
    assert result["data"]["pole_time_s"] == 89.3
    assert result["data"]["drivers_analysed"] == 1
    assert result["data"]["grid"][0]["position"] == 1


def _two_drivers() -> MagicMock:
    drivers = MagicMock()
    drivers.value = {
        "drivers": [
            {"driver_number": 1, "full_name": "Max V", "team_name": "RBR"},
            {"driver_number": 16, "full_name": "Charles L", "team_name": "Ferrari"},
        ]
    }
    drivers.source = "openf1"
    drivers.is_stale = False
    drivers.fallback_used = False
    drivers.data_age_seconds = 0
    drivers.duration_ms = 5
    return drivers


def _laps_result(driver_number: int, lap_duration: float) -> MagicMock:
    laps = MagicMock()
    laps.value = {
        "laps": [{"driver_number": driver_number, "lap_duration": lap_duration, "lap_number": 1}]
    }
    laps.is_stale = False
    laps.fallback_used = False
    laps.data_age_seconds = 0
    laps.duration_ms = 5
    return laps


async def test_every_lap_fetch_failed_returns_all_sources_failed():
    # C07.6: an empty grid read as "nobody set a time"; an outage must say so.
    attempts = [{"name": "openf1", "error": "timeout"}]
    with (
        patch("sportiq.f1.intel_tools.f1_drivers_chain") as md,
        patch("sportiq.f1.intel_tools._fetch_driver_laps", new_callable=AsyncMock) as ml,
    ):
        md.fetch = AsyncMock(return_value=_two_drivers())
        ml.side_effect = AllSourcesFailedError("no laps", attempts=attempts)
        result = await f1_qualifying_analysis(9222)

    assert result["error"]["code"] == "ALL_SOURCES_FAILED"
    assert "9222" in result["error"]["message"]
    assert result["error"]["sources_tried"] == attempts


async def test_no_timed_laps_without_outage_returns_not_found():
    from sportiq.core.errors import NotFoundError

    with (
        patch("sportiq.f1.intel_tools.f1_drivers_chain") as md,
        patch("sportiq.f1.intel_tools._fetch_driver_laps", new_callable=AsyncMock) as ml,
    ):
        md.fetch = AsyncMock(return_value=_two_drivers())
        ml.side_effect = NotFoundError("no laps")
        result = await f1_qualifying_analysis(9222)

    assert result["error"]["code"] == "NOT_FOUND"


async def test_partial_lap_failure_reports_drivers_missing_laps():
    async def _laps(session_key, driver_number):
        if driver_number == 16:
            raise AllSourcesFailedError("down", attempts=[])
        return _laps_result(driver_number, 89.3)

    with (
        patch("sportiq.f1.intel_tools.f1_drivers_chain") as md,
        patch("sportiq.f1.intel_tools._fetch_driver_laps", side_effect=_laps),
    ):
        md.fetch = AsyncMock(return_value=_two_drivers())
        result = await f1_qualifying_analysis(9222)

    assert result["data"]["drivers_analysed"] == 1
    assert result["meta"]["drivers_missing_laps"] == 1


async def test_unexpected_lap_failure_reraises():
    drivers = MagicMock()
    drivers.value = {"drivers": [{"driver_number": 1}]}
    with (
        patch("sportiq.f1.intel_tools.f1_drivers_chain") as md,
        patch("sportiq.f1.intel_tools._fetch_driver_laps", new_callable=AsyncMock) as ml,
    ):
        md.fetch = AsyncMock(return_value=drivers)
        ml.side_effect = RuntimeError("unexpected lap bug")
        with pytest.raises(RuntimeError, match="unexpected lap bug"):
            await f1_qualifying_analysis(9222)


async def test_not_found_propagates_attempts():
    from sportiq.core.errors import NotFoundError

    attempts = [{"name": "openf1", "error": "session 9222 not found"}]
    with patch("sportiq.f1.intel_tools.f1_drivers_chain") as mock_chain:
        mock_chain.fetch = AsyncMock(
            side_effect=NotFoundError("session not found", attempts=attempts)
        )
        result = await f1_qualifying_analysis(9222)

    assert result["error"]["code"] == "NOT_FOUND"
    assert result["error"]["sources_tried"] == attempts
