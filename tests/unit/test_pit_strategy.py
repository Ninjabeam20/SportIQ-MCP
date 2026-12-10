"""Tests for the pit strategy predictor."""

from __future__ import annotations

from sportiq.f1.models.pit_strategy import predict


def _make_laps(
    n: int, base_time: float = 83.0, slope: float = 0.08, compound: str = "SOFT"
) -> list[dict]:
    return [
        {"lap_duration": base_time + slope * i, "compound": compound, "tyre_life": i}
        for i in range(n)
    ]


def _make_stints(compound: str = "SOFT", lap_start: int = 1) -> list[dict]:
    return [{"compound": compound, "lap_start": lap_start, "lap_end": lap_start + 20}]


def test_one_stop_on_degrading_soft():
    laps = _make_laps(20, compound="SOFT", slope=0.08)
    stints = _make_stints("SOFT")
    result = predict(laps=laps, stints=stints, weather=[], current_lap=15, total_laps=57)
    assert len(result["stop_laps"]) >= 1
    assert result["compound_sequence"][0] == "SOFT"
    assert len(result["compound_sequence"]) >= 2


def test_no_stop_when_few_laps_remain():
    laps = _make_laps(5, compound="HARD", slope=0.01)
    stints = _make_stints("HARD")
    result = predict(laps=laps, stints=stints, weather=[], current_lap=54, total_laps=57)
    # Very few laps remain, no stop needed
    assert isinstance(result["stop_laps"], list)
    assert isinstance(result["compound_sequence"], list)


def test_rain_triggers_inter_stop():
    laps = _make_laps(10, compound="MEDIUM")
    stints = _make_stints("MEDIUM")
    weather = [{"rainfall": 1.5, "track_temperature": 18.0}]
    result = predict(laps=laps, stints=stints, weather=weather, current_lap=20, total_laps=57)
    assert "INTER" in result["compound_sequence"]
    assert len(result["stop_laps"]) >= 1


def test_returns_expected_keys():
    result = predict(laps=[], stints=[], weather=[], current_lap=1, total_laps=57)
    assert "stop_laps" in result
    assert "compound_sequence" in result
    assert "expected_finish_position" in result
    assert "confidence" in result


def test_zero_remaining_laps():
    result = predict(laps=[], stints=[], weather=[], current_lap=57, total_laps=57)
    assert result["stop_laps"] == []
    assert result["confidence"] == 0.0


def test_predict_none_compound_does_not_raise():
    stints = [{"compound": None, "lap_start": 1, "lap_end": 20}]
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=stints,
        weather=[],
        current_lap=20,
        total_laps=57,
    )
    assert result["compound_sequence"][0] == "MEDIUM"


def test_predict_unknown_compound_does_not_raise():
    stints = [{"compound": "UNKNOWN", "lap_start": 1, "lap_end": 20}]
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=stints,
        weather=[],
        current_lap=20,
        total_laps=57,
    )
    assert result["compound_sequence"][0] == "MEDIUM"


def test_predict_none_rainfall_does_not_raise():
    stints = _make_stints("MEDIUM")
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=stints,
        weather=[{"rainfall": None}],
        current_lap=20,
        total_laps=57,
    )
    assert "INTER" not in result["compound_sequence"]


def test_predict_non_numeric_rainfall_does_not_raise():
    stints = _make_stints("MEDIUM")
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=stints,
        weather=[{"rainfall": "oops"}],
        current_lap=20,
        total_laps=57,
    )
    assert "INTER" not in result["compound_sequence"]


def test_pit_strategy_treats_intermediate_stint_as_inter():
    # OpenF1 labels inters "INTERMEDIATE"; that must not fall back to MEDIUM.
    stints = [{"compound": "INTERMEDIATE", "lap_start": 1, "lap_end": 20}]
    result = predict(
        laps=_make_laps(10, compound="INTERMEDIATE"),
        stints=stints,
        weather=[],
        current_lap=20,
        total_laps=57,
    )
    assert result["compound_sequence"][0] == "INTER"


def _aged_laps(compound: str, slope: float, n: int = 20, base: float = 90.0) -> list[dict]:
    # One lap per tyre age 0..n-1: lap_time = base + slope * age.
    return [
        {"lap_duration": base + slope * age, "compound": compound, "tyre_life": age}
        for age in range(n)
    ]


def _audit_inputs(slope: float) -> dict:
    # 10-10 audit `pit_loss_dimension`: lap 30 of 50, MEDIUM aged 19, a prior HARD
    # stint already satisfies the dry rule, and every dry compound degrades alike
    # ("fresh replacement identical") so only tyre age separates the options.
    laps = _aged_laps("MEDIUM", slope) + _aged_laps("HARD", slope) + _aged_laps("SOFT", slope)
    stints = [
        {"compound": "HARD", "lap_start": 1, "lap_end": 10, "tyre_age_at_start": 0},
        {"compound": "MEDIUM", "lap_start": 11, "lap_end": 30, "tyre_age_at_start": 0},
    ]
    return {
        "laps": laps,
        "stints": stints,
        "weather": [],
        "current_lap": 30,
        "total_laps": 50,
        "pit_loss_s": 22.0,
    }


def test_pit_strategy_recommends_stop_when_cumulative_saving_exceeds_pit_loss():
    # Old ages 20..39 vs fresh 0..19 at 0.15 s/age-lap: 60 s gross - 22 s pit = 38 s.
    result = predict(**_audit_inputs(slope=0.15))
    assert result["current_tyre_age"] == 19
    assert result["stop_laps"] == [31]
    assert abs(result["net_saving_s"] - 38.0) <= 0.5


def test_pit_strategy_no_stop_when_saving_below_pit_loss():
    # 0.05 s/age-lap, 6 laps left: the MEDIUM ends at age 25, inside its 25-lap
    # window, and the 6 s gross saving < 22 s pit loss -> stay out. (C07.1: the
    # original 20-laps-left case ends at age 39, past the window; see below.)
    result = predict(**{**_audit_inputs(slope=0.05), "total_laps": 36})
    assert result["stop_laps"] == []
    assert result["compound_sequence"] == ["MEDIUM"]
    assert result["net_saving_s"] < 0


def test_pit_strategy_stops_when_staying_out_overruns_tyre_window():
    # Same 0.05 s/age-lap, 20 laps left: time alone says stay out, but the MEDIUM
    # would reach age 39 against a 25-lap window -> stop, labelled tyre_life.
    result = predict(**_audit_inputs(slope=0.05))
    assert len(result["stop_laps"]) == 1
    assert result["net_saving_s"] < 0
    assert result["stop_reason"] == "tyre_life"


def _weather(n: int, wet_indices: set[int]) -> list[dict]:
    return [{"rainfall": 1.0 if i in wet_indices else 0.0} for i in range(n)]


def test_pit_strategy_single_wet_sample_does_not_force_inters():
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=_make_stints("MEDIUM"),
        weather=_weather(30, {29}),
        current_lap=20,
        total_laps=57,
    )
    assert "INTER" not in result["compound_sequence"]


def test_pit_strategy_wet_when_majority_recent_samples_rain():
    result = predict(
        laps=_make_laps(10, compound="MEDIUM"),
        stints=_make_stints("MEDIUM"),
        weather=_weather(30, {20, 22, 24, 26, 28}),
        current_lap=20,
        total_laps=57,
    )
    assert result["compound_sequence"] == ["MEDIUM", "INTER"]
    assert result["stop_laps"] == [21]


def test_pit_strategy_dry_sequence_uses_two_dry_compounds():
    # Audit `dry_rule_violation`: only HARD used, barely degrading -> staying out
    # is cheaper, but a dry race must still use a second dry compound.
    result = predict(
        laps=_aged_laps("HARD", slope=0.01),
        stints=[{"compound": "HARD", "lap_start": 1, "lap_end": 40, "tyre_age_at_start": 0}],
        weather=[],
        current_lap=40,
        total_laps=53,
    )
    assert len(result["stop_laps"]) == 1
    assert result["compound_sequence"][0] == "HARD"
    assert result["compound_sequence"][1] in {"SOFT", "MEDIUM"}


def test_pit_strategy_no_forced_second_dry_after_inter_stint():
    # Using INTER/WET in the race lifts the two-dry-compound rule, so a barely
    # degrading HARD after an early INTER stint must not be forced into a stop.
    # 8 laps left keep the HARD (age 31 at lap 40) inside its 40-lap window (C07.1).
    result = predict(
        laps=_aged_laps("HARD", slope=0.01),
        stints=[
            {"compound": "INTERMEDIATE", "lap_start": 1, "lap_end": 8, "tyre_age_at_start": 0},
            {"compound": "HARD", "lap_start": 9, "lap_end": 40, "tyre_age_at_start": 0},
        ],
        weather=[],
        current_lap=40,
        total_laps=48,
    )
    assert result["stop_laps"] == []
    assert result["compound_sequence"] == ["HARD"]


# --- Tyre-life windows and stop reasons (C07.1, F-18) ---


def _flat_laps(n: int, compound: str) -> list[dict]:
    # Lap times that do not rise (fuel burn hides tyre wear): the old model put
    # the forced stop on the last lap.
    return [
        {
            "lap_number": k,
            "lap_duration": 90.0 - 0.01 * (k - 1),
            "compound": compound,
            "tyre_life": k - 1,
        }
        for k in range(1, n + 1)
    ]


def test_pit_strategy_forced_stop_falls_inside_tyre_windows():
    laps = _flat_laps(30, "MEDIUM")
    stints = [{"compound": "MEDIUM", "lap_start": 1, "lap_end": 30, "tyre_age_at_start": 0}]
    result = predict(laps, stints, [], 1, 71, 22.0)
    assert len(result["stop_laps"]) == 1
    assert 20 <= result["stop_laps"][0] <= 35
    assert result["stop_reason"] == "tyre_life"
    assert result["further_stop_likely"] is True


def test_pit_strategy_stays_out_only_inside_tyre_window():
    laps = _flat_laps(30, "HARD")
    stints = [
        {"compound": "SOFT", "lap_start": 1, "lap_end": 14, "tyre_age_at_start": 0},
        {"compound": "HARD", "lap_start": 15, "lap_end": 60, "tyre_age_at_start": 0},
    ]
    # HARD fitted at lap 15 → 5 laps old at lap 20; 20 laps left stays inside 40.
    result = predict(laps, stints, [], 20, 40, 22.0)
    assert result["current_tyre_age"] == 5
    assert result["stop_laps"] == []
    assert result["stop_reason"] is None
    assert result["further_stop_likely"] is False


def test_pit_strategy_compound_rule_stop_is_labelled():
    laps = _flat_laps(30, "MEDIUM")
    stints = [
        {"compound": "MEDIUM", "lap_start": 1, "lap_end": 59, "tyre_age_at_start": 0},
        {"compound": "MEDIUM", "lap_start": 60, "lap_end": 71, "tyre_age_at_start": 0},
    ]
    result = predict(laps, stints, [], 68, 71, 22.0)
    assert result["current_tyre_age"] == 8
    assert len(result["stop_laps"]) == 1
    assert result["stop_reason"] == "compound_rule"
    assert result["further_stop_likely"] is False


def test_pit_strategy_every_return_has_reason_keys():
    laps = _flat_laps(10, "MEDIUM")
    stints = [{"compound": "MEDIUM", "lap_start": 1, "lap_end": 10, "tyre_age_at_start": 0}]
    finished = predict(laps, stints, [], 71, 71, 22.0)
    rain = predict(laps, stints, [{"rainfall": 1}] * 10, 5, 71, 22.0)
    for r in (finished, rain):
        assert "stop_reason" in r and "further_stop_likely" in r
    assert finished["stop_reason"] is None
    assert rain["stop_reason"] == "rain"


def test_recent_rain_share_reads_only_the_latest_window():
    from sportiq.f1.models.pit_strategy import recent_rain_share

    assert recent_rain_share([]) == 0.0
    assert recent_rain_share([{"rainfall": 1}] + [{"rainfall": 0}] * 10) == 0.0
    assert recent_rain_share([{"rainfall": 0}] * 5 + [{"rainfall": 1}] * 5) == 0.5
