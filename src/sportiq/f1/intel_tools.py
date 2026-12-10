"""F1 INTEL tools — Phase 3 flagship layer.

Five tools composing chains + models into actionable strategy answers.
Flagship: f1_predict_pit_strategy.
"""

from __future__ import annotations

import asyncio
import math
import statistics
from datetime import UTC, datetime

import numpy as np

from sportiq.core.errors import AllSourcesFailedError, NotFoundError
from sportiq.core.tool_response import Envelope, error_envelope, staleness_meta
from sportiq.f1.chains import (
    f1_drivers_chain,
    f1_laps_chain,
    f1_schedule_chain,
    f1_session_meta_chain,
    f1_standings_chain,
    f1_stints_chain,
    f1_weather_chain,
)
from sportiq.f1.circuits import profile_for_circuit_key
from sportiq.f1.data.tyres import normalize_compound
from sportiq.f1.models.championship_sim import simulate_championship
from sportiq.f1.models.pit_strategy import _DEFAULT_PIT_LOSS_S, raining_now, recent_rain_share
from sportiq.f1.models.pit_strategy import predict as _predict_strategy
from sportiq.f1.models.quali_analysis import best_lap_per_driver, gap_to_pole, grid_projection
from sportiq.f1.models.race_pace import compare_race_pace
from sportiq.f1.models.tyre_deg import (
    annotate_laps_with_stints,
    fit_degradation,
    slow_outlier_mask,
)
from sportiq.f1.models.undercut import undercut_window

# Cap concurrent per-driver lap fetches. When asyncio.gather fan-out is added
# later (e.g. fetching laps for all 20 drivers in parallel), this semaphore
# ensures at most 5 in-flight requests hit OpenF1 at once.
_F1_LAP_SEMAPHORE = asyncio.Semaphore(5)

# Undercut gap used when race time to current_lap can't be measured (disclosed in meta).
_DEFAULT_UNDERCUT_GAP_S = 2.0
# Per-lap gain assumed for fresh tyres in the undercut maths (not measured).
_FRESH_TYRE_DELTA_S = 1.5


def _rainfall_mm(entry: dict) -> float:
    """Coerce OpenF1 rainfall to mm; None or non-numeric → dry (0.0)."""
    raw = entry.get("rainfall")
    if raw is None:
        return 0.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


# FIA minimum race distance (km); Monaco runs the shorter 260 km distance.
_RACE_DISTANCE_KM = 305.0
_MONACO_DISTANCE_KM = 260.0
# circuits.json names Monaco "Monte Carlo" (F1DB); accept both spellings.
_MONACO_NAMES = frozenset({"Monaco", "Monte Carlo"})


def _regulation_total_laps(circuit: dict | None) -> int | None:
    """Estimated race laps from the circuit profile's lap length, else None."""
    lap_km = (circuit or {}).get("lap_length_km")
    if not lap_km:
        return None
    distance = _MONACO_DISTANCE_KM if circuit.get("circuit") in _MONACO_NAMES else _RACE_DISTANCE_KM
    return math.ceil(distance / float(lap_km))


async def _fetch_driver_laps(session_key: int, driver_number: int):
    """Fetch laps for one driver, gated by the per-driver concurrency cap."""
    async with _F1_LAP_SEMAPHORE:
        return await f1_laps_chain.fetch(session_key=session_key, driver_number=driver_number)


async def _resolve_circuit_profile(session_key: int) -> dict | None:
    """Best-effort: resolve a session's circuit and return its measured profile.

    Looks up the session's ``circuit_key`` (cached 6h) and maps it to the F1DB
    pit-loss profile. Returns None on any failure or unknown circuit — the caller
    falls back to the generic pit-loss default, never erroring on enrichment.
    """
    try:
        meta = await f1_session_meta_chain.fetch(session_key=session_key)
    except (AllSourcesFailedError, NotFoundError):
        # NotFoundError fires when the session_key resolves to nothing; both are
        # enrichment failures the caller treats as "no profile", never a 500.
        return None
    sessions = meta.value.get("sessions", [])
    if not sessions:
        return None
    return profile_for_circuit_key(sessions[0].get("circuit_key"))


async def f1_tyre_degradation(session_key: int, driver_number: int, compound: str) -> Envelope:
    """Fit a tyre degradation model for a driver + compound in a session.

    Args:
        session_key: OpenF1 session identifier.
        driver_number: Driver's race number.
        compound: Tyre compound (SOFT, MEDIUM, HARD, INTER, WET; "INTERMEDIATE" = INTER).

    Returns:
        data: {intercept, slope, residual_std, sample_count}.
        meta.estimated: true — model output, not telemetry oracle.
    """
    if session_key <= 0 or not 1 <= driver_number <= 99:
        return error_envelope(
            code="INVALID_INPUT",
            message="session_key must be positive and driver_number must be 1-99.",
        )
    normalized = normalize_compound(compound)  # accepts OpenF1's "INTERMEDIATE"
    if normalized is None:
        return error_envelope(
            code="INVALID_INPUT",
            message="compound must be SOFT, MEDIUM, HARD, INTER (INTERMEDIATE), or WET.",
        )
    compound_upper = str(normalized)

    # OpenF1 /laps carries no compound/tyre_life — those live on /stints, which we
    # merge in to enrich the fit. Laps are required; stint enrichment is
    # *best-effort*: if the stints source is down we still fit on whatever the
    # laps already carry (e.g. fastf1 laps), so a stints outage degrades quality
    # rather than failing the call. The two chains are independent — gather them.
    laps_r, stints_r = await asyncio.gather(
        f1_laps_chain.fetch(session_key=session_key, driver_number=driver_number),
        f1_stints_chain.fetch(session_key=session_key, driver_number=driver_number),
        return_exceptions=True,
    )
    if isinstance(laps_r, (AllSourcesFailedError, NotFoundError)):
        return error_envelope(
            code=laps_r.code,
            message="Could not fetch lap data.",
            sources_tried=laps_r.attempts,
        )
    if isinstance(laps_r, BaseException):
        raise laps_r
    laps_result = laps_r

    stints: list[dict] = []
    stints_result = None
    if isinstance(stints_r, (AllSourcesFailedError, NotFoundError)):
        pass
    elif isinstance(stints_r, BaseException):
        raise stints_r
    else:
        stints_result = stints_r
        stints = stints_result.value.get("stints", [])

    annotated = annotate_laps_with_stints(laps_result.value.get("laps", []), stints)
    model = fit_degradation(annotated, compound_upper)
    sources = [laps_result] + ([stints_result] if stints_result is not None else [])
    return {
        "data": model,
        "meta": {
            "source": laps_result.source,
            "session_key": session_key,
            "driver_number": driver_number,
            "compound": compound_upper,
            "estimated": True,
            "stint_enrichment": stints_result is not None,
            **staleness_meta(*sources),
        },
    }


async def f1_undercut_window(
    session_key: int,
    attacker_number: int,
    target_number: int,
    current_lap: int,
) -> Envelope:
    """Estimate whether an undercut is viable for the attacker against the target.

    Args:
        session_key: OpenF1 session identifier.
        attacker_number: Attacking driver's race number.
        target_number: Target driver's race number.
        current_lap: Current lap number in the race.

    Returns:
        data: {laps_to_clear, viable, marginal, laps_to_clear_if_target_stays_out}.
        meta.model: "target_pits_later" (pit loss cancels when the target pits
            later; viable <= 3 laps, marginal == 3 laps — estimated threshold).
        meta.gap_to_target_s: attacker-minus-target race time at current_lap.
        meta.gap_source: "cumulative_lap_time", or "default" (assumed 2.0 s, also
            in meta.assumed_gap_s) when either driver lacks a full lap history.
        meta.attacker_pace_s, meta.target_pace_s: median of each driver's last
            five timed laps up to current_lap. NOT_FOUND when a driver has none.
        meta.fresh_tyre_delta_s: per-lap gain assumed for fresh tyres (1.5 s);
            meta.fresh_tyre_delta_source: "default" (not measured).
        meta.estimated: true.
    """
    if session_key <= 0:
        return error_envelope(code="INVALID_INPUT", message="session_key must be positive.")
    if not 1 <= attacker_number <= 99 or not 1 <= target_number <= 99:
        return error_envelope(
            code="INVALID_INPUT",
            message="attacker_number and target_number must be 1-99.",
        )
    if attacker_number == target_number:
        return error_envelope(
            code="INVALID_INPUT", message="attacker_number and target_number must differ."
        )
    if not 1 <= current_lap <= 200:
        return error_envelope(code="INVALID_INPUT", message="current_lap must be 1-200.")

    try:
        # _resolve_circuit_profile is best-effort (never raises) so it rides the
        # same gather as the lap fetches — one round-trip, not a serial follow-up.
        attacker_laps, target_laps, profile = await asyncio.gather(
            _fetch_driver_laps(session_key=session_key, driver_number=attacker_number),
            _fetch_driver_laps(session_key=session_key, driver_number=target_number),
            _resolve_circuit_profile(session_key),
        )
    except (AllSourcesFailedError, NotFoundError) as e:
        return error_envelope(
            code=e.code,
            message="Could not fetch lap data.",
            sources_tried=e.attempts,
        )

    def _laps_to_now(laps_payload: dict) -> list[dict]:
        # Decision time is current_lap: laps after it must not leak in. Laps
        # without a lap_number can't be placed and are kept (fastf1/older shapes).
        laps = laps_payload.get("laps", [])
        return [
            lap for lap in laps if lap.get("lap_number") is None or lap["lap_number"] <= current_lap
        ]

    def _recent_pace(laps: list[dict]) -> float | None:
        # Median of the last five timed laps: one in-lap, out-lap or safety-car
        # lap must not swing the pace. None when there is no timed lap at all.
        timed = [lap["lap_duration"] for lap in laps if lap.get("lap_duration")]
        return float(statistics.median(timed[-5:])) if timed else None

    def _elapsed_to_now(laps: list[dict]) -> float | None:
        # Cumulative race time to current_lap; None unless every lap 1..current_lap
        # has a duration (OpenF1 often omits lap 1, so this falls back often).
        by_lap = {lap.get("lap_number"): lap.get("lap_duration") for lap in laps}
        durations = [by_lap.get(n) for n in range(1, current_lap + 1)]
        if any(d is None for d in durations):
            return None
        return float(sum(durations))

    attacker_now = _laps_to_now(attacker_laps.value)
    target_now = _laps_to_now(target_laps.value)
    attacker_pace = _recent_pace(attacker_now)
    target_pace = _recent_pace(target_now)
    if attacker_pace is None or target_pace is None:
        missing = attacker_number if attacker_pace is None else target_number
        return error_envelope(
            code="NOT_FOUND",
            message=f"No timed laps for driver {missing} up to lap {current_lap}.",
        )

    attacker_elapsed = _elapsed_to_now(attacker_now)
    target_elapsed = _elapsed_to_now(target_now)
    if attacker_elapsed is not None and target_elapsed is not None:
        gap_s = round(attacker_elapsed - target_elapsed, 3)
        gap_source = "cumulative_lap_time"
    else:
        gap_s = _DEFAULT_UNDERCUT_GAP_S
        gap_source = "default"

    # Measured per-circuit pit loss (F1DB) when the circuit resolves; else the
    # generic 22.0s default. fresh_tyre_delta stays a generic estimate (F1DB
    # carries no tyre-delta data).
    pit_loss_s = profile["pit_loss_s"] if profile else _DEFAULT_PIT_LOSS_S

    result = undercut_window(
        driver_pace_s=attacker_pace,
        target_pace_s=target_pace,
        pit_loss_s=pit_loss_s,
        fresh_tyre_delta_s=_FRESH_TYRE_DELTA_S,
        gap_to_target_s=gap_s,
    )
    return {
        "data": result,
        "meta": {
            "source": attacker_laps.source,
            "estimated": True,
            "model": "target_pits_later",
            "attacker": attacker_number,
            "target": target_number,
            "current_lap": current_lap,
            "gap_to_target_s": gap_s,
            "gap_source": gap_source,
            "assumed_gap_s": gap_s if gap_source == "default" else None,
            "attacker_pace_s": round(attacker_pace, 3),
            "target_pace_s": round(target_pace, 3),
            "fresh_tyre_delta_s": _FRESH_TYRE_DELTA_S,
            "fresh_tyre_delta_source": "default",
            "pit_loss_s": pit_loss_s,
            "circuit_profile": profile is not None,
            "circuit": profile["circuit"] if profile else None,
            **staleness_meta(attacker_laps, target_laps),
        },
    }


async def f1_head_to_head_pace(session_key: int, driver_a: int, driver_b: int) -> Envelope:
    """Compare lap-time pace distribution between two drivers in a session.

    Args:
        session_key: OpenF1 session identifier.
        driver_a: First driver's race number.
        driver_b: Second driver's race number.

    Returns:
        data: {driver_a_avg_s, driver_b_avg_s, delta_s, faster_driver}. The
            "avg" values are median lap times after dropping pit-out laps and
            slow outliers (safety-car / in-laps).
        meta.estimated: true.
    """
    if session_key <= 0:
        return error_envelope(code="INVALID_INPUT", message="session_key must be positive.")
    if not 1 <= driver_a <= 99 or not 1 <= driver_b <= 99:
        return error_envelope(code="INVALID_INPUT", message="driver_a and driver_b must be 1-99.")
    if driver_a == driver_b:
        return error_envelope(code="INVALID_INPUT", message="driver_a and driver_b must differ.")

    try:
        laps_a, laps_b = await asyncio.gather(
            _fetch_driver_laps(session_key=session_key, driver_number=driver_a),
            _fetch_driver_laps(session_key=session_key, driver_number=driver_b),
        )
    except (AllSourcesFailedError, NotFoundError) as e:
        return error_envelope(
            code=e.code,
            message="Could not fetch lap data.",
            sources_tried=e.attempts,
        )

    def _avg(payload: dict) -> float | None:
        # Representative pace: drop pit-out laps and laps with no time, then the
        # tyre-deg slow-outlier filter (SC / in-laps), then take the median.
        durations = np.array(
            [
                float(lap["lap_duration"])
                for lap in payload.get("laps", [])
                if lap.get("lap_duration") and not lap.get("is_pit_out_lap")
            ]
        )
        if durations.size == 0:
            return None
        return round(float(np.median(durations[slow_outlier_mask(durations)])), 3)

    avg_a = _avg(laps_a.value)
    avg_b = _avg(laps_b.value)
    delta = round(avg_a - avg_b, 3) if avg_a is not None and avg_b is not None else None
    # None when there's no comparable data or the pace is an exact tie (delta == 0).
    faster = None if not delta else (driver_a if delta < 0 else driver_b)

    return {
        "data": {
            "driver_a_avg_s": avg_a,
            "driver_b_avg_s": avg_b,
            "delta_s": delta,
            "faster_driver": faster,
        },
        "meta": {
            "source": laps_a.source,
            "estimated": True,
            **staleness_meta(laps_a, laps_b),
        },
    }


async def f1_weather_strategy_impact(session_key: int) -> Envelope:
    """Analyse weather data and recommend compound or pit-window adjustments.

    Args:
        session_key: OpenF1 session identifier.

    Returns:
        data.has_rain: raining in the latest samples (at least half of the last
            10 weather samples are wet; the same rule as f1_predict_pit_strategy).
        data.rain_share_recent: share of the last 10 samples with rain (0-1).
        data.rain_seen_in_session: any wet sample anywhere in the session.
        data.avg_track_temp_c, data.compound_recommendation, data.recommendation.
        meta.estimated: true.
    """
    if session_key <= 0:
        return error_envelope(code="INVALID_INPUT", message="session_key must be positive.")

    try:
        weather_result = await f1_weather_chain.fetch(session_key=session_key)
    except (AllSourcesFailedError, NotFoundError) as e:
        return error_envelope(
            code=e.code,
            message="Could not fetch weather data.",
            sources_tried=e.attempts,
        )

    weather = weather_result.value.get("weather", [])
    rain_share = recent_rain_share(weather)
    has_rain = raining_now(weather)
    rain_seen = any(_rainfall_mm(w) > 0 for w in weather)
    temps = [
        float(w["track_temperature"]) for w in weather if w.get("track_temperature") is not None
    ]
    avg_temp = round(sum(temps) / len(temps), 1) if temps else None

    if has_rain:
        compound_rec = "INTER"
        recommendation = "Switch to intermediate tyres immediately — rainfall detected."
    elif avg_temp is not None and avg_temp > 45:
        compound_rec = "HARD"
        recommendation = (
            f"High track temperature ({avg_temp}°C) — prefer HARD to reduce thermal degradation."
        )
    elif avg_temp is not None and avg_temp < 25:
        compound_rec = "SOFT"
        recommendation = (
            f"Cool track ({avg_temp}°C) — SOFT tyres will reach operating temperature faster."
        )
    else:
        compound_rec = "MEDIUM"
        recommendation = "Nominal conditions — MEDIUM is the baseline choice."
    if rain_seen and not has_rain:
        recommendation = (
            "Rain earlier in the session; the latest samples are dry. " + recommendation
        )

    return {
        "data": {
            "has_rain": has_rain,
            "rain_share_recent": round(rain_share, 2),
            "rain_seen_in_session": rain_seen,
            "avg_track_temp_c": avg_temp,
            "compound_recommendation": compound_rec,
            "recommendation": recommendation,
        },
        "meta": {
            "source": weather_result.source,
            "estimated": True,
            **staleness_meta(weather_result),
        },
    }


def _weather_up_to_lap(
    weather: list[dict], laps: list[dict], current_lap: int
) -> tuple[list[dict], str]:
    """Weather samples known when ``current_lap`` ends, plus a label for meta.

    The cutoff is the ``date_start`` of the first lap after ``current_lap``;
    samples whose ``date`` is at or before it are kept (``"decision_lap"``).
    With no later lap, or a missing or unparseable timestamp, the list is
    returned unchanged (``"session_end"``). Never raises.
    """
    later = [
        lap
        for lap in laps
        if isinstance(lap.get("lap_number"), int) and lap["lap_number"] > current_lap
    ]
    if not later:
        return weather, "session_end"
    nxt = min(later, key=lambda lap: lap["lap_number"])
    try:
        cutoff = datetime.fromisoformat(str(nxt["date_start"]))
        dated = [(datetime.fromisoformat(str(w["date"])), w) for w in weather]
        kept = [w for when, w in dated if when <= cutoff]
    except (KeyError, TypeError, ValueError):
        return weather, "session_end"
    return kept, "decision_lap"


async def f1_predict_pit_strategy(
    session_key: int,
    driver_number: int,
    current_lap: int = 1,
    total_laps: int | None = None,
) -> Envelope:
    """Predict the optimal pit-stop strategy for a driver in an F1 race session.

    Args:
        session_key: OpenF1 session identifier for a recorded race.
        driver_number: Driver's race number (driver numbers change by season; use f1_get_drivers).
        current_lap: Current lap to project from (default 1 = full race ahead).
        total_laps: Total race laps. If omitted, estimated from the regulation
            minimum race distance (305 km; Monaco 260 km) over the circuit's lap
            length; INVALID_INPUT when the circuit is unknown. An explicit value
            always wins.

    Returns:
        data.stop_laps: recommended pit laps.
        data.compound_sequence: tyre compounds for each stint.
        data.expected_finish_position: currently always None (not modelled).
        data.confidence: 0.0-1.0 model confidence.
        data.net_saving_s: stay-out time minus the best one-stop time (seconds).
        data.current_tyre_age: laps on the current tyre set at current_lap.
        data.stop_reason: "rain", "tyre_life", "compound_rule", "time_gain",
            or null when no stop is recommended.
        data.further_stop_likely: true when one stop cannot keep both stints
            inside their tyre windows (a second stop is likely).
        meta.total_laps: race length used.
        meta.total_laps_source: "explicit" or "regulation_estimate".
        meta.weather_window: "decision_lap" (only weather known by current_lap
            was used) or "session_end" (timestamps missing; the session's last
            samples were used).
        meta.fit_scope: "full_session" (the tyre fit uses every lap of the
            session, including laps after current_lap).
        meta.estimated: true.

    Example:
        f1_predict_pit_strategy(session_key=11353, driver_number=1, total_laps=72)
        f1_predict_pit_strategy(session_key=11353, driver_number=1, current_lap=20)
    """
    if session_key <= 0 or not 1 <= driver_number <= 99:
        return error_envelope(
            code="INVALID_INPUT",
            message="session_key must be positive and driver_number must be 1-99.",
        )
    if not 1 <= current_lap <= 200:
        return error_envelope(code="INVALID_INPUT", message="current_lap must be in [1, 200].")
    if total_laps is not None and not 1 <= total_laps <= 200:
        return error_envelope(code="INVALID_INPUT", message="total_laps must be in [1, 200].")
    if total_laps is not None and current_lap > total_laps:
        return error_envelope(
            code="INVALID_INPUT",
            message="current_lap must be <= total_laps.",
        )

    # Laps are required; stints + weather are best-effort enrichment. If either
    # enrichment source is down the model still runs (the pit_strategy model
    # falls back to TyreSpec constants and dry-weather assumptions), so we
    # degrade quality rather than 500-ing. All three chains are independent —
    # gather them instead of paying three serial round-trips.
    laps_r, stints_r, weather_r, profile = await asyncio.gather(
        f1_laps_chain.fetch(session_key=session_key, driver_number=driver_number),
        f1_stints_chain.fetch(session_key=session_key, driver_number=driver_number),
        f1_weather_chain.fetch(session_key=session_key),
        _resolve_circuit_profile(session_key),  # best-effort, never raises
        return_exceptions=True,
    )
    if isinstance(laps_r, (AllSourcesFailedError, NotFoundError)):
        return error_envelope(
            code=laps_r.code,
            message="Could not fetch lap data for pit strategy prediction.",
            sources_tried=laps_r.attempts,
        )
    if isinstance(laps_r, BaseException):
        raise laps_r
    laps_result = laps_r

    stints: list[dict] = []
    stints_result = None
    if isinstance(stints_r, (AllSourcesFailedError, NotFoundError)):
        pass
    elif isinstance(stints_r, BaseException):
        raise stints_r
    else:
        stints_result = stints_r
        stints = stints_result.value.get("stints", [])

    weather: list[dict] = []
    weather_result = None
    if isinstance(weather_r, (AllSourcesFailedError, NotFoundError)):
        pass
    elif isinstance(weather_r, BaseException):
        raise weather_r
    else:
        weather_result = weather_r
        weather = weather_result.value.get("weather", [])

    laps = laps_result.value.get("laps", [])

    # Measured per-circuit pit loss when resolvable; else the model default.
    # gather may hand back an exception here — treat anything non-dict as "unknown".
    circuit = profile if isinstance(profile, dict) else None
    pit_loss_s = circuit["pit_loss_s"] if circuit else _DEFAULT_PIT_LOSS_S

    # Race length: explicit arg, else the regulation minimum distance over the
    # circuit's lap length. Never max(observed lap): a live/partial session's
    # observed laps are not the planned race distance.
    total_laps_source = "explicit"
    if total_laps is None:
        total_laps = _regulation_total_laps(circuit)
        total_laps_source = "regulation_estimate"
        if total_laps is None:
            return error_envelope(
                code="INVALID_INPUT",
                message="total_laps is required for this circuit.",
            )
        if current_lap > total_laps:
            return error_envelope(
                code="INVALID_INPUT",
                message=f"current_lap must be <= total_laps ({total_laps}, regulation estimate).",
            )

    # Annotate laps with compound/tyre_life from /stints so the degradation fit
    # uses telemetry instead of silently falling back to TyreSpec constants.
    annotated = annotate_laps_with_stints(laps, stints)
    # Only the weather known at the decision lap (a recorded race's last samples
    # are the chequered flag's). The laps stay whole: fit_scope says so (D47).
    weather, weather_window = _weather_up_to_lap(weather, laps, current_lap)
    strategy = _predict_strategy(
        laps=annotated,
        stints=stints,
        weather=weather,
        current_lap=current_lap,
        total_laps=total_laps,
        pit_loss_s=pit_loss_s,
    )
    sources = [r for r in (laps_result, stints_result, weather_result) if r is not None]
    return {
        "data": strategy,
        "meta": {
            "source": laps_result.source,
            "session_key": session_key,
            "driver_number": driver_number,
            "total_laps": total_laps,
            "total_laps_source": total_laps_source,
            "estimated": True,
            "stint_enrichment": stints_result is not None,
            "weather_enrichment": weather_result is not None,
            "weather_window": weather_window,
            "fit_scope": "full_session",
            "pit_loss_s": pit_loss_s,
            "circuit_profile": circuit is not None,
            "circuit": circuit["circuit"] if circuit else None,
            **staleness_meta(*sources),
        },
    }


_CHAMPIONSHIP_MIN_ITER = 1000
_CHAMPIONSHIP_MAX_ITER = 20000


def _remaining_rounds(races: list[dict], completed_round: int) -> list[dict]:
    """Rounds dated after the last completed round (all rounds when none is known)."""
    done = next((r for r in races if r.get("round") == completed_round), None)
    if done is None or not done.get("date"):
        return [
            {"round": r["round"], "sprint": bool(r.get("sprint"))}
            for r in races
            if r.get("round", 0) > completed_round
        ]
    return [
        {"round": r["round"], "sprint": bool(r.get("sprint"))}
        for r in races
        if (r.get("date") or "") > done["date"]
    ]


async def f1_simulate_championship(
    year: int | None = None, iterations: int = 10000, seed: int | None = None
) -> Envelope:
    """Estimate each driver's F1 drivers' title probability for the rest of a season.

    Monte Carlo over the remaining races and sprints (Plackett-Luce finishing
    orders weighted by each driver's season points rate), plus exact
    elimination maths: a driver who cannot catch the leader's current points
    even by winning every remaining race and sprint has title_prob 0.0.
    This is not a cricket or football tool.

    Args:
        year: Championship season (2018-2030, default: the current UTC calendar year).
        iterations: Monte Carlo iterations, clamped to 1000-20000 (default 10000).
        seed: Optional RNG seed for reproducible probabilities.

    Returns:
        data.drivers: [{code, points_now, title_prob, expected_points,
            eliminated, max_possible}] sorted by title_prob.
        data.max_remaining_points: most points one driver can still score.
        data.rounds_remaining: races left after the last completed round.
        meta.estimated: true. meta.model: "plackett-luce-points-rate".
        meta.is_stale: true if standings or schedule came from stale cache.
    """
    if year is None:
        year = datetime.now(UTC).year
    if year < 2018 or year > 2030:
        return error_envelope(code="INVALID_INPUT", message="year must be between 2018 and 2030.")
    if seed is not None and not (0 <= seed <= 2**64 - 1):
        return error_envelope(code="INVALID_INPUT", message="seed must be in [0, 2**64 - 1].")
    try:
        standings_r, schedule_r = await asyncio.gather(
            f1_standings_chain.fetch(year=year), f1_schedule_chain.fetch(year=year)
        )
    except (AllSourcesFailedError, NotFoundError) as e:
        return error_envelope(
            code=e.code,
            message=f"Could not load F1 standings or schedule for {year}.",
            sources_tried=e.attempts,
        )
    drivers = standings_r.value.get("drivers") or []
    if not drivers:
        return error_envelope(code="NOT_FOUND", message=f"No driver standings for {year} yet.")
    completed = int(standings_r.value.get("round") or 0)
    remaining = _remaining_rounds(schedule_r.value.get("races") or [], completed)
    n_iter = max(_CHAMPIONSHIP_MIN_ITER, min(_CHAMPIONSHIP_MAX_ITER, iterations))
    sim = await asyncio.to_thread(
        simulate_championship,
        drivers,
        remaining,
        year=year,
        n_iter=n_iter,
        seed=seed,
        rounds_completed=completed,
    )
    return {
        "data": sim,
        "meta": {
            "source": standings_r.source,
            "year": year,
            "rounds_completed": completed,
            "iterations": n_iter,
            "seed": seed,
            "estimated": True,
            "model": "plackett-luce-points-rate",
            **staleness_meta(standings_r, schedule_r),
        },
    }


async def f1_qualifying_analysis(session_key: int) -> Envelope:
    """Analyse a qualifying session: best lap per driver, gap to pole, projected grid.

    Args:
        session_key: OpenF1 session identifier for a Qualifying session.

    Returns:
        data.grid: [{position, driver_number, full_name, team_name, best_lap_gap_s}].
        data.pole_time_s: pole lap duration in seconds.
        data.drivers_analysed: count of drivers with valid laps.
        meta.drivers_missing_laps: drivers whose lap fetch failed (0 when complete).
        meta.estimated: true — grid derived from session laps, not official timing.
        ALL_SOURCES_FAILED when no driver's laps could be fetched; NOT_FOUND when
        the session has no timed laps.
    """
    if session_key <= 0:
        return error_envelope(code="INVALID_INPUT", message="session_key must be positive.")

    try:
        drivers_result = await f1_drivers_chain.fetch(session_key=session_key)
    except (AllSourcesFailedError, NotFoundError) as e:
        msg = (
            f"Could not fetch drivers for session {session_key}."
            if isinstance(e, AllSourcesFailedError)
            else f"No drivers found for session {session_key}."
        )
        return error_envelope(
            code=e.code,
            message=msg,
            sources_tried=e.attempts,
        )

    driver_list = drivers_result.value.get("drivers", [])
    driver_info = {
        str(d.get("driver_number", "")): d for d in driver_list if d.get("driver_number")
    }

    tasks = [_fetch_driver_laps(session_key, int(dn)) for dn in driver_info if dn.isdigit()]
    raw_results = await asyncio.gather(*tasks, return_exceptions=True)

    all_laps: list[dict] = []
    failures: list[AllSourcesFailedError | NotFoundError] = []
    for res in raw_results:
        if isinstance(res, (AllSourcesFailedError, NotFoundError)):
            failures.append(res)
            continue
        if isinstance(res, BaseException):
            raise res
        all_laps.extend(res.value.get("laps", []))

    bests = best_lap_per_driver(all_laps)
    if not bests:
        # An empty grid reads as "nobody set a time"; say why there is none.
        if (
            failures
            and len(failures) == len(raw_results)
            and all(isinstance(f, AllSourcesFailedError) for f in failures)
        ):
            return error_envelope(
                code="ALL_SOURCES_FAILED",
                message=f"Could not fetch laps for any driver in session {session_key}.",
                sources_tried=failures[0].attempts,
            )
        return error_envelope(code="NOT_FOUND", message=f"No timed laps in session {session_key}.")
    gaps = gap_to_pole(bests)
    grid = grid_projection(gaps, driver_info)
    pole_time = min(bests.values()) if bests else None

    successful_lap_results = [
        r for r in raw_results if not isinstance(r, (AllSourcesFailedError, NotFoundError))
    ]
    all_results = [drivers_result, *successful_lap_results]
    return {
        "data": {
            "session_key": session_key,
            "grid": grid,
            "pole_time_s": round(pole_time, 3) if pole_time is not None else None,
            "drivers_analysed": len(bests),
        },
        "meta": {
            "source": drivers_result.source,
            "estimated": True,
            "drivers_missing_laps": len(failures),
            **staleness_meta(*all_results),
        },
    }


async def f1_race_pace_compare(session_key: int, driver_a: int, driver_b: int) -> Envelope:
    """Compare race-pace and tyre degradation between two F1 drivers in a session.

    Args:
        session_key: OpenF1 session identifier.
        driver_a: First driver's race number.
        driver_b: Second driver's race number.

    Returns:
        data: {by_compound, overall_faster, compounds_compared}.
        meta.estimated: true — degradation model fit, not official timing.
    """
    if session_key <= 0:
        return error_envelope(code="INVALID_INPUT", message="session_key must be positive.")
    if not 1 <= driver_a <= 99 or not 1 <= driver_b <= 99:
        return error_envelope(code="INVALID_INPUT", message="driver_a and driver_b must be 1-99.")
    if driver_a == driver_b:
        return error_envelope(code="INVALID_INPUT", message="driver_a and driver_b must differ.")

    laps_a_r, stints_a_r, laps_b_r, stints_b_r = await asyncio.gather(
        _fetch_driver_laps(session_key, driver_a),
        f1_stints_chain.fetch(session_key=session_key, driver_number=driver_a),
        _fetch_driver_laps(session_key, driver_b),
        f1_stints_chain.fetch(session_key=session_key, driver_number=driver_b),
        return_exceptions=True,
    )

    # Laps are required; stints are best-effort
    for laps_r in (laps_a_r, laps_b_r):
        if isinstance(laps_r, (AllSourcesFailedError, NotFoundError)):
            attempts: list = []
            code = "ALL_SOURCES_FAILED"
            for exc in (laps_a_r, laps_b_r):
                if isinstance(exc, (AllSourcesFailedError, NotFoundError)):
                    attempts.extend(exc.attempts)
                if isinstance(exc, NotFoundError):
                    code = "NOT_FOUND"
            return error_envelope(
                code=code,
                message="Could not fetch lap data for one or both drivers.",
                sources_tried=attempts,
            )
        if isinstance(laps_r, BaseException):
            raise laps_r

    laps_a = laps_a_r.value.get("laps", [])
    for stints_r in (stints_a_r, stints_b_r):
        if isinstance(stints_r, BaseException) and not isinstance(
            stints_r, (AllSourcesFailedError, NotFoundError)
        ):
            raise stints_r
    stints_a = (
        stints_a_r.value.get("stints", []) if not isinstance(stints_a_r, BaseException) else []
    )
    laps_b = laps_b_r.value.get("laps", [])
    stints_b = (
        stints_b_r.value.get("stints", []) if not isinstance(stints_b_r, BaseException) else []
    )

    result = compare_race_pace(laps_a, stints_a, laps_b, stints_b, driver_a, driver_b)
    stint_results = [r for r in (stints_a_r, stints_b_r) if not isinstance(r, BaseException)]
    return {
        "data": result,
        "meta": {
            "source": laps_a_r.source,
            "estimated": True,
            **staleness_meta(laps_a_r, laps_b_r, *stint_results),
        },
    }


def register_f1_intel_tools(mcp) -> None:
    """Register all F1 INTEL tools on the supplied FastMCP instance."""
    from sportiq.core.tool_meta import READ_ONLY

    mcp.tool(annotations=READ_ONLY)(f1_tyre_degradation)
    mcp.tool(annotations=READ_ONLY)(f1_undercut_window)
    mcp.tool(annotations=READ_ONLY)(f1_head_to_head_pace)
    mcp.tool(annotations=READ_ONLY)(f1_weather_strategy_impact)
    mcp.tool(annotations=READ_ONLY)(f1_predict_pit_strategy)
    mcp.tool(annotations=READ_ONLY)(f1_simulate_championship)
    mcp.tool(annotations=READ_ONLY)(f1_qualifying_analysis)
    mcp.tool(annotations=READ_ONLY)(f1_race_pace_compare)
