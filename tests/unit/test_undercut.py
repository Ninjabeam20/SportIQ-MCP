"""Tests for undercut window model."""

from __future__ import annotations

import pytest

from sportiq.f1.models.undercut import undercut_window


def test_undercut_window_equal_pace_small_gap_is_viable():
    result = undercut_window(
        driver_pace_s=90.0,
        target_pace_s=90.0,
        pit_loss_s=22.0,
        fresh_tyre_delta_s=1.5,
        gap_to_target_s=2.0,
    )
    assert result["laps_to_clear"] == 2
    assert result["viable"] is True
    assert result["marginal"] is False
    assert result["laps_to_clear_if_target_stays_out"] == 16


@pytest.mark.parametrize(("driver_pace_s", "fresh_tyre_delta_s"), [(83.0, 0.0), (85.0, 1.5)])
def test_undercut_window_has_no_clear_when_there_is_no_gain(driver_pace_s, fresh_tyre_delta_s):
    result = undercut_window(
        driver_pace_s=driver_pace_s,
        target_pace_s=83.0,
        pit_loss_s=22.0,
        fresh_tyre_delta_s=fresh_tyre_delta_s,
        gap_to_target_s=5.0,
    )
    assert result["viable"] is False
    assert result["laps_to_clear"] is None
    assert result["laps_to_clear_if_target_stays_out"] is None
    assert result["marginal"] is False


def test_undercut_window_is_marginal_at_three_laps():
    result = undercut_window(
        driver_pace_s=83.0,
        target_pace_s=83.0,
        pit_loss_s=22.0,
        fresh_tyre_delta_s=1.0,
        gap_to_target_s=3.0,
    )
    assert result["laps_to_clear"] == 3
    assert result["viable"] is True
    assert result["marginal"] is True


@pytest.mark.parametrize(("gap_to_target_s", "stays_out_laps"), [(0.0, 11), (-5.0, 9), (-23.0, 0)])
def test_undercut_window_is_immediate_when_level_or_ahead(gap_to_target_s, stays_out_laps):
    result = undercut_window(
        driver_pace_s=83.0,
        target_pace_s=83.0,
        pit_loss_s=22.0,
        fresh_tyre_delta_s=2.0,
        gap_to_target_s=gap_to_target_s,
    )
    assert result["laps_to_clear"] == 0
    assert result["viable"] is True
    assert result["marginal"] is False
    assert result["laps_to_clear_if_target_stays_out"] == stays_out_laps


def test_undercut_window_is_not_viable_after_three_laps():
    result = undercut_window(
        driver_pace_s=83.0,
        target_pace_s=82.0,  # Target is faster
        pit_loss_s=22.0,
        fresh_tyre_delta_s=1.5,
        gap_to_target_s=2.0,
    )
    assert result["laps_to_clear"] == 4
    assert result["viable"] is False
    assert result["marginal"] is False
