"""Undercut window calculator — pure arithmetic.

undercut_window() determines how many laps the target must stay out after the
attacker stops for the attacker to come out ahead once both cars have pitted.
"""

from __future__ import annotations

import math


def undercut_window(
    driver_pace_s: float,
    target_pace_s: float,
    pit_loss_s: float,
    fresh_tyre_delta_s: float,
    gap_to_target_s: float,
) -> dict:
    """Compute the undercut window assuming the target pits a few laps later.

    Because both cars serve a pit stop, the pit-lane loss cancels and the
    attacker only has to overturn ``gap_to_target_s`` on fresh tyres. The old
    stay-out calculation (adding ``pit_loss_s``) is preserved under
    ``laps_to_clear_if_target_stays_out``.

    Args:
        driver_pace_s: Attacker's current lap time in seconds.
        target_pace_s: Target driver's current lap time in seconds.
        pit_loss_s: Time lost in the pit lane (stationary + out-lap delta), seconds.
        fresh_tyre_delta_s: Lap-time advantage on fresh vs worn tyres, seconds.
                            Positive = fresher tyres are faster.
        gap_to_target_s: Current on-track gap from attacker to target, seconds.

    Returns:
        dict with keys:
            laps_to_clear (int | None): laps the target must stay out after the
                attacker pits for the attacker to come out ahead, None if never.
            viable (bool): True if laps_to_clear <= 3 (estimated threshold; a
                rival normally covers a stop within 1-3 laps).
            marginal (bool): True if laps_to_clear == 3.
            laps_to_clear_if_target_stays_out (int | None): laps to overcome
                gap_to_target_s + pit_loss_s if the target never pits, None if
                there is no net gain per lap.
    """
    if fresh_tyre_delta_s <= 0:
        return {
            "laps_to_clear": None,
            "viable": False,
            "marginal": False,
            "laps_to_clear_if_target_stays_out": None,
        }

    # Net advantage per lap after the stop (target keeps current pace, attacker gains delta)
    net_gain_per_lap = fresh_tyre_delta_s - (driver_pace_s - target_pace_s)

    if net_gain_per_lap <= 0:
        return {
            "laps_to_clear": None,
            "viable": False,
            "marginal": False,
            "laps_to_clear_if_target_stays_out": None,
        }

    stays_out_gap = gap_to_target_s + pit_loss_s
    stays_out_laps = 0 if stays_out_gap <= 0 else math.ceil(stays_out_gap / net_gain_per_lap)

    laps = 0 if gap_to_target_s <= 0 else math.ceil(gap_to_target_s / net_gain_per_lap)
    viable = laps <= 3
    marginal = laps == 3
    return {
        "laps_to_clear": laps,
        "viable": viable,
        "marginal": marginal,
        "laps_to_clear_if_target_stays_out": stays_out_laps,
    }
