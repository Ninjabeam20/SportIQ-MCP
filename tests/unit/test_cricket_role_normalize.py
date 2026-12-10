"""canonical_role maps every upstream role spelling to one of the four solver roles."""

from __future__ import annotations

import pytest

from sportiq.cricket.adapters._normalize import canonical_role


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Live CricAPI spellings (squad_live.json records "WK-Batsman").
        ("WK-Batsman", "WK-BAT"),
        ("WK-Batter", "WK-BAT"),
        ("Wicketkeeper Batter", "WK-BAT"),
        ("Wicketkeeper Batsman", "WK-BAT"),
        ("Wicket-keeper Batter", "WK-BAT"),
        ("Batting Allrounder", "ALL"),
        ("Bowling Allrounder", "ALL"),
        ("All Rounder", "ALL"),
        ("Batting All-Rounder", "ALL"),
        ("Bowling All-Rounder", "ALL"),
        # Existing aliases keep working.
        ("Batsman", "BAT"),
        ("Bowler", "BOWL"),
        ("Allrounder", "ALL"),
        ("wk", "WK-BAT"),
        (None, "BAT"),
        ("", "BAT"),
    ],
)
def test_canonical_role_maps_upstream_spelling(raw, expected):
    assert canonical_role(raw) == expected


def test_canonical_role_unknown_string_defaults_to_bat():
    assert canonical_role("Coach") == "BAT"
