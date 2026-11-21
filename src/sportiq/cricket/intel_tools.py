"""Cricket INTEL tools — Phase 2 flagship layer.

Five tools that compose the per-source chains into actionable answers:
build_dream11_team, captain_recommendation, differential_picks,
player_form_index, get_pitch_report.

Tools accept either a ``match_id`` (resolved to teams + venue via
``match_resolver.resolve_match``) or the raw ``team_a``/``team_b``/``venue``
triple directly. ``cricket_get_pitch_report`` and ``cricket_player_form_index``
are unaffected (venue-only and player-id-only respectively).
"""

from __future__ import annotations

import asyncio

from sportiq.core.errors import AllSourcesFailedError, InvalidInputError, NotFoundError
from sportiq.core.tool_response import Envelope, error_envelope, staleness_meta, tool_response
from sportiq.core.value_bet import has_commenced
from sportiq.cricket.adapters.static_seed import seed_team_codes
from sportiq.cricket.chains import (
    odds_chain,
    pitch_data_chain,
    player_stats_chain,
    squad_chain,
)
from sportiq.cricket.data.scoring import SCORING_PROFILE
from sportiq.cricket.match_resolver import resolve_match
from sportiq.cricket.models.captain_score import expected_points
from sportiq.cricket.models.dream11_solver import solve as _solve_dream11
from sportiq.cricket.models.form_index import NEUTRAL_FORM, compute_form_index
from sportiq.cricket.models.head_to_head import summarise_h2h
from sportiq.cricket.models.pitch_report import pitch_report as _pitch_report
from sportiq.cricket.models.player_matchup import (
    compute_matchup as _compute_matchup,
)
from sportiq.cricket.models.player_matchup import (
    extract_player_stats,
)
from sportiq.cricket.models.win_probability import win_prob
from sportiq.cricket.teams import resolve_team_code

# Cap concurrent per-player stats fetches during H2H analysis.
_PLAYER_STATS_SEMAPHORE = asyncio.Semaphore(5)

_DEFAULT_OPPOSITION_STRENGTH = 0.5
_DEFAULT_FORM_SCORE = 55.0  # neutral form when we have no per-player history

# Estimated-ownership proxy. squads.json credits span 7.0-11.0; we map that
# linearly onto a 5%->90% ownership curve (cheap fringe players are rarely owned;
# premiums are near-universal). The old `credits * 7` proxy put even the cheapest
# 7.0-credit player at 49% -- above the default 20% threshold -- so the tool always
# returned []. Still flagged estimated:true; real ownership lands with the odds feed.
_OWN_MIN_CREDITS, _OWN_MAX_CREDITS = 7.0, 11.0
_OWN_MIN_PCT, _OWN_MAX_PCT = 5.0, 90.0


def _estimated_ownership_pct(credits: float) -> float:
    """Map a player's credit cost onto an estimated ownership percentage (1-99)."""
    span = _OWN_MAX_CREDITS - _OWN_MIN_CREDITS
    frac = (credits - _OWN_MIN_CREDITS) / span if span else 0.0
    pct = _OWN_MIN_PCT + frac * (_OWN_MAX_PCT - _OWN_MIN_PCT)
    return max(1.0, min(99.0, pct))


def _team_args_error() -> Envelope:
    """INVALID_INPUT for the match-scoped tools when neither argument form is given."""
    return error_envelope(
        code="INVALID_INPUT",
        message="Provide match_id, or team_a + team_b + venue.",
        suggestion="e.g. team_a='MI', team_b='CSK', venue='wankhede', or a match_id.",
    )


def _resolve_teams(team_a: str, team_b: str) -> tuple[str, str] | Envelope:
    """Map codes or official names to seed codes; NOT_FOUND lists the known teams."""
    codes = seed_team_codes()
    resolved = []
    for team in (team_a, team_b):
        code = resolve_team_code(team, codes)
        if code is None:
            return error_envelope(
                code="NOT_FOUND",
                message=f"Unknown team {team!r}.",
                suggestion=f"Known teams: {', '.join(sorted(codes))}",
            )
        resolved.append(code)
    if resolved[0] == resolved[1]:
        return error_envelope(
            code="INVALID_INPUT",
            message="team_a and team_b must be different teams.",
            suggestion="e.g. team_a='MI', team_b='CSK'.",
        )
    return resolved[0], resolved[1]


# Every player gets the same neutral form/opposition (D17: real per-player form is
# deferred — about 22 CricAPI calls per uncached match). Say so in meta.
_DEFAULT_FORM_META = {
    "form_source": "default_neutral",
    "note": (
        "Default neutral form and opposition for every player: these are "
        "role-based projections, not player-specific forecasts."
    ),
    "scoring_profile": SCORING_PROFILE,
}


async def _candidate_pool(
    team_a: str, team_b: str, venue_record: dict, series_id: str | None = None
) -> tuple[list[dict], list, int]:
    """Compose the candidate list the solver/captain ranker consumes.

    Returns the candidate dicts, the two squad ``FallbackResult``s (so callers
    can aggregate freshness into ``meta``, per fallback-contract.md), and how
    many players were excluded for having no contest credits.
    """
    # Independent fetches — gather so a cold cache costs one round-trip, not two.
    a, b = await asyncio.gather(
        squad_chain.fetch(team=team_a, series_id=series_id),
        squad_chain.fetch(team=team_b, series_id=series_id),
    )
    candidates: list[dict] = []
    excluded_missing_credits = 0
    for squad_result in (a, b):
        squad = squad_result.value
        team_label = squad.get("team") or ""
        for player in squad.get("players", []):
            if player.get("credits") is None:
                # No contest credits → not a valid XI candidate (never a fake price).
                excluded_missing_credits += 1
                continue
            pp = expected_points(
                player,
                venue_record,
                opposition_strength=_DEFAULT_OPPOSITION_STRENGTH,
                form_score=_DEFAULT_FORM_SCORE,
            )
            candidates.append(
                {
                    "name": player.get("name", ""),
                    "role": player.get("role", "BAT"),
                    "credits": float(player["credits"]),
                    "team": player.get("team") or team_label,
                    "player_id": player.get("player_id"),
                    "projected_points": round(pp, 2),
                }
            )
    return candidates, [a, b], excluded_missing_credits


async def cricket_build_dream11_team(
    match_id: str | None = None,
    team_a: str | None = None,
    team_b: str | None = None,
    venue: str | None = None,
    strategy: str = "balanced",
) -> Envelope:
    """Recommend an optimal fantasy XI + captain + vice-captain for one fixture.

    Args:
        match_id: CricAPI match identifier; resolves team_a/team_b/venue automatically.
        team_a: First team code/name (e.g. ``MI``). Required if match_id is absent.
        team_b: Second team code/name (e.g. ``CSK``). Required if match_id is absent.
        venue: Venue key/name (e.g. ``wankhede``). Required if match_id is absent.
        strategy: ``"balanced"`` only in Phase 2; future variants reserved.

    Returns:
        data.players: 11 picked players with name/role/credits/team/projected_points.
        data.captain: name of the chosen captain.
        data.vice_captain: name of the chosen VC.
        data.total_credits: sum of credits used (<= 100).
        data.total_projected_points: fantasy points including C x2 and VC x1.5 boosts.
        meta.estimated: true — projections are model output, not a fantasy oracle.
        meta.form_source: "default_neutral" (role-based projections; see meta.note).
        meta.scoring_profile: the Dream11 T20 points profile id.
        meta.excluded_missing_credits: players dropped for having no contest credits.

    Example:
        cricket_build_dream11_team(team_a="MI", team_b="CSK", venue="wankhede")
        cricket_build_dream11_team(match_id="abc123")
    """
    series_id: str | None = None
    if match_id:
        try:
            resolved = await resolve_match(match_id)
        except NotFoundError as e:
            return error_envelope(code="NOT_FOUND", message=str(e))
        team_a = resolved["team_a"]
        team_b = resolved["team_b"]
        venue = venue or resolved["venue"]
        series_id = resolved.get("series_id")

    if (
        not team_a
        or not team_a.strip()
        or not team_b
        or not team_b.strip()
        or not venue
        or not venue.strip()
    ):
        return _team_args_error()
    if len(team_a) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_a must not exceed 100 characters."
        )
    if len(team_b) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_b must not exceed 100 characters."
        )
    if len(venue) > 200:
        return error_envelope(code="INVALID_INPUT", message="venue must not exceed 200 characters.")
    teams = _resolve_teams(team_a, team_b)
    if isinstance(teams, dict):
        return teams
    team_a, team_b = teams

    try:
        venue_result = await pitch_data_chain.fetch(venue=venue)
        candidates, squad_results, excluded = await _candidate_pool(
            team_a, team_b, venue_result.value, series_id=series_id
        )
        squad_result = await asyncio.to_thread(_solve_dream11, candidates, strategy=strategy)
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message="Could not assemble candidate pool from squad/venue chains.",
            sources_tried=e.attempts,
        )
    except InvalidInputError as e:
        return error_envelope(code="INVALID_INPUT", message=str(e))
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    return {
        "data": squad_result,
        "meta": {
            "source": "model:dream11_solver",
            "venue": venue_result.value.get("name"),
            "strategy": strategy,
            "estimated": True,
            **_DEFAULT_FORM_META,
            "excluded_missing_credits": excluded,
            **staleness_meta(venue_result, *squad_results),
        },
    }


async def cricket_captain_recommendation(
    match_id: str | None = None,
    team_a: str | None = None,
    team_b: str | None = None,
    venue: str | None = None,
) -> Envelope:
    """Return the top-3 captain candidates ranked by projected points.

    IPL venues only (pitch seed is IPL grounds). Test/international matches
    and unknown venues fail rather than inventing a ranking. Same-role
    players often tie: projections use default form 55 and default
    opposition 0.5, not per-player history.

    Args:
        match_id: CricAPI match identifier; resolves team_a/team_b/venue automatically.
        team_a: First team code/name. Required if match_id is absent.
        team_b: Second team code/name. Required if match_id is absent.
        venue: Venue key/name (IPL ground, e.g. ``wankhede``). Required if match_id is absent.

    Returns:
        data.candidates: list of 3 dicts with name/role/team/projected_points.
        meta.source: model:captain_score.
        meta.estimated: true. meta.form_source: "default_neutral".
    """
    series_id: str | None = None
    if match_id:
        try:
            resolved = await resolve_match(match_id)
        except NotFoundError as e:
            return error_envelope(code="NOT_FOUND", message=str(e))
        team_a = resolved["team_a"]
        team_b = resolved["team_b"]
        venue = venue or resolved["venue"]
        series_id = resolved.get("series_id")

    if (
        not team_a
        or not team_a.strip()
        or not team_b
        or not team_b.strip()
        or not venue
        or not venue.strip()
    ):
        return _team_args_error()
    if len(team_a) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_a must not exceed 100 characters."
        )
    if len(team_b) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_b must not exceed 100 characters."
        )
    if len(venue) > 200:
        return error_envelope(code="INVALID_INPUT", message="venue must not exceed 200 characters.")
    teams = _resolve_teams(team_a, team_b)
    if isinstance(teams, dict):
        return teams
    team_a, team_b = teams

    try:
        venue_result = await pitch_data_chain.fetch(venue=venue)
        candidates, squad_results, excluded = await _candidate_pool(
            team_a, team_b, venue_result.value, series_id=series_id
        )
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message="Could not assemble candidate pool.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    top3 = sorted(candidates, key=lambda c: c["projected_points"], reverse=True)[:3]
    return {
        "data": {"candidates": top3},
        "meta": {
            "source": "model:captain_score",
            "estimated": True,
            **_DEFAULT_FORM_META,
            "excluded_missing_credits": excluded,
            **staleness_meta(venue_result, *squad_results),
        },
    }


async def cricket_differential_picks(
    match_id: str | None = None,
    team_a: str | None = None,
    team_b: str | None = None,
    venue: str | None = None,
    ownership_threshold: int = 20,
) -> Envelope:
    """Suggest low-ownership picks with positive projected upside.

    Ownership is *estimated* — proxied by credit weight (lower-credit players
    tend to have lower ownership), not real ownership data. Flagged
    ``estimated: true`` in the response.

    Args:
        match_id: CricAPI match identifier; resolves team_a/team_b/venue automatically.
        team_a: First team code/name. Required if match_id is absent.
        team_b: Second team code/name. Required if match_id is absent.
        venue: Venue key/name. Required if match_id is absent.
        ownership_threshold: percent ownership cap; affects estimated label.

    Returns:
        data.picks: list of {name, role, team, credits, projected_points,
            estimated_ownership_pct, ownership_pct_estimated}.
        meta.source: model:captain_score (filtered).
        meta.estimated: true. meta.ownership_source: "heuristic_from_credits".
        meta.form_source: "default_neutral".
    """
    series_id: str | None = None
    if match_id:
        try:
            resolved = await resolve_match(match_id)
        except NotFoundError as e:
            return error_envelope(code="NOT_FOUND", message=str(e))
        team_a = resolved["team_a"]
        team_b = resolved["team_b"]
        venue = venue or resolved["venue"]
        series_id = resolved.get("series_id")

    if (
        not team_a
        or not team_a.strip()
        or not team_b
        or not team_b.strip()
        or not venue
        or not venue.strip()
    ):
        return _team_args_error()
    if len(team_a) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_a must not exceed 100 characters."
        )
    if len(team_b) > 100:
        return error_envelope(
            code="INVALID_INPUT", message="team_b must not exceed 100 characters."
        )
    if len(venue) > 200:
        return error_envelope(code="INVALID_INPUT", message="venue must not exceed 200 characters.")
    teams = _resolve_teams(team_a, team_b)
    if isinstance(teams, dict):
        return teams
    team_a, team_b = teams
    if not 0 <= ownership_threshold <= 100:
        return error_envelope(
            code="INVALID_INPUT", message="ownership_threshold must be in [0, 100]."
        )

    try:
        venue_result = await pitch_data_chain.fetch(venue=venue)
        candidates, squad_results, excluded = await _candidate_pool(
            team_a, team_b, venue_result.value, series_id=series_id
        )
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message="Could not assemble candidate pool.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    picks: list[dict] = []
    for c in candidates:
        est_own = _estimated_ownership_pct(c["credits"])
        if est_own <= ownership_threshold and c["projected_points"] >= 40:
            picks.append(
                {
                    **c,
                    "estimated_ownership_pct": round(est_own, 1),
                    "ownership_pct_estimated": True,
                }
            )
    picks.sort(key=lambda c: c["projected_points"], reverse=True)
    return {
        "data": {"picks": picks[:5], "ownership_threshold": ownership_threshold},
        "meta": {
            "source": "model:captain_score",
            "estimated": True,
            # Ownership is a credits-only heuristic, never measured contest data.
            "ownership_source": "heuristic_from_credits",
            **_DEFAULT_FORM_META,
            "excluded_missing_credits": excluded,
            **staleness_meta(venue_result, *squad_results),
        },
    }


def _t20_career_numbers(
    stats_payload: dict,
) -> tuple[float, float, float | None, float | None, bool]:
    """Pull T20I career batting and bowling numbers out of a player_stats payload.

    Handles CricAPI wrapped/unwrapped ``stats`` and RapidAPI Cricbuzz ``values``.
    Returns ``(batting_avg, strike_rate, bowling_avg, economy, any_numbers)``:
    batting fields fall back to ``0.0``, bowling fields stay ``None`` when absent,
    and ``any_numbers`` is False when none of the four is recognisable.
    """
    extracted = extract_player_stats(stats_payload)
    any_numbers = any(
        extracted.get(k) is not None
        for k in ("batting_avg", "strike_rate", "bowling_avg", "economy_rate")
    )
    return (
        float(extracted.get("batting_avg") or 0.0),
        float(extracted.get("strike_rate") or 0.0),
        extracted.get("bowling_avg"),
        extracted.get("economy_rate"),
        any_numbers,
    )


async def cricket_player_form_index(player_id: str) -> Envelope:
    """Report a 0-100 form score for a player using the player_stats chain.

    Args:
        player_id: Upstream player identifier (CricAPI/Cricbuzz id).

    Returns:
        data.form_score: 0..100 indicator (higher of the batting and bowling
            career baselines); a neutral 50 when the stats carry no
            recognisable career numbers.
        data.trend: "rising" / "stable" / "falling".
        data.samples: how many recent innings were available.
        data.career_avg, data.career_sr: T20 batting average and strike rate.
        data.career_bowling_avg, data.career_economy: T20 bowling average and
            economy rate, or null when the source has none.
        meta.source: which adapter served the underlying stats.
        meta.estimated: true.
    """
    if not player_id.strip():
        return error_envelope(code="INVALID_INPUT", message="player_id must not be empty.")

    try:
        stats_result = await player_stats_chain.fetch(player_id=player_id.strip())
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message=f"Could not fetch stats for player {player_id!r}.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    avg, sr, bowl_avg, econ, any_numbers = _t20_career_numbers(stats_result.value)
    # Phase 2 has no per-innings recent stream from the upstreams — we only
    # have career numbers. Pass an empty recent list so the model falls back
    # to the career baseline. (Recent-innings ingestion is a follow-up.)
    if any_numbers:
        form = compute_form_index(
            [],
            career_avg=avg,
            career_sr=sr,
            career_bowling_avg=bowl_avg,
            career_economy=econ,
        )
    else:
        form = dict(NEUTRAL_FORM)
    return {
        "data": {
            **form,
            "player_id": player_id,
            "career_avg": avg,
            "career_sr": sr,
            "career_bowling_avg": bowl_avg,
            "career_economy": econ,
        },
        "meta": {
            "source": stats_result.source,
            "estimated": True,
            **staleness_meta(stats_result),
        },
    }


async def cricket_get_pitch_report(venue: str) -> Envelope:
    """Summarise pitch characteristics for a venue.

    Args:
        venue: Venue key (e.g. ``wankhede``), official name, or city.

    Returns:
        data: {batting_friendly 0..1, expected_first_inn, recommendation,
            venue, pitch_type}.
        meta.source: which adapter served the venue record.
    """
    if not venue.strip():
        return error_envelope(code="INVALID_INPUT", message="venue must not be empty.")
    if len(venue) > 200:
        return error_envelope(code="INVALID_INPUT", message="venue must not exceed 200 characters.")

    try:
        venue_result = await pitch_data_chain.fetch(venue=venue.strip())
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message=f"No venue data for {venue!r}.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    # Build the envelope from venue_result (carries source/staleness), then swap
    # the raw venue record for the computed pitch report — no result shim needed.
    resp = tool_response(venue_result)
    resp["data"] = _pitch_report(venue_result.value)
    return resp


async def _fetch_player_stats_safe(pid: str) -> tuple[str, dict]:
    """Fetch stats for one player, gated by the concurrency semaphore.

    Returns ``(pid, stats_dict)`` on success or ``(pid, {})`` on a provider failure
    so callers can always unpack a 2-tuple.
    """
    async with _PLAYER_STATS_SEMAPHORE:
        try:
            result = await player_stats_chain.fetch(player_id=pid)
            return pid, result.value
        except (AllSourcesFailedError, NotFoundError):  # best-effort provider data
            return pid, {}


async def cricket_head_to_head(team_a: str, team_b: str) -> Envelope:
    """Compare two cricket teams head-to-head using squad form and player stats.

    Args:
        team_a: First team code or name (e.g. "MI", "India").
        team_b: Second team code or name (e.g. "CSK", "Australia").

    Returns:
        data: {team_a, team_b, team_a_edge_count, team_b_edge_count,
               key_players_a, key_players_b, h2h_win_rate_a, h2h_win_rate_b,
               win_prob_a, win_prob_b}.
        meta.estimated: true.
        meta.estimate_quality: "uninformative" when no player stats were available
            (both sides at default form), else "player_stats".
    """
    team_a = team_a.strip()
    team_b = team_b.strip()
    if not team_a:
        return error_envelope(code="INVALID_INPUT", message="team_a must not be empty.")
    if not team_b:
        return error_envelope(code="INVALID_INPUT", message="team_b must not be empty.")
    if len(team_a) > 200 or len(team_b) > 200:
        return error_envelope(
            code="INVALID_INPUT", message="team identifiers must not exceed 200 characters."
        )
    codes = seed_team_codes()
    # IPL codes and names resolve ("MI" == "Mumbai Indians"); other teams keep the
    # plain-text comparison.
    if (resolve_team_code(team_a, codes) or team_a).casefold() == (
        resolve_team_code(team_b, codes) or team_b
    ).casefold():
        return error_envelope(code="INVALID_INPUT", message="team_a and team_b must be different.")

    # --- fetch squads (independent — gather) ---
    try:
        squad_result_a, squad_result_b = await asyncio.gather(
            squad_chain.fetch(team=team_a),
            squad_chain.fetch(team=team_b),
        )
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message="Could not fetch squad data.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    squad_a_players: list[dict] = squad_result_a.value.get("players", [])
    squad_b_players: list[dict] = squad_result_b.value.get("players", [])

    # --- fetch player stats concurrently (best-effort, up to 11 per side) ---
    def _pids(squad_value: dict) -> list[str]:
        # Seed squads carry Cricsheet registry IDs; the stats providers (CricAPI,
        # RapidAPI) use their own IDs, so forwarding them only burns quota.
        if squad_value.get("source") == "static_seed":
            return []
        pids = []
        for p in squad_value.get("players", [])[:11]:
            pid = p.get("player_id") or p.get("id")
            if pid:
                pids.append(str(pid))
        return pids

    all_pids = _pids(squad_result_a.value) + _pids(squad_result_b.value)
    if all_pids:
        fetch_results = await asyncio.gather(
            *[_fetch_player_stats_safe(pid) for pid in all_pids],
            return_exceptions=True,
        )
        stats_by_player: dict[str, dict] = {}
        for item in fetch_results:
            if isinstance(item, BaseException):
                raise item
            pid, stats = item
            if stats:
                stats_by_player[pid] = stats
    else:
        stats_by_player = {}

    # --- derive H2H summary ---
    h2h_result = summarise_h2h(
        team_a,
        team_b,
        squad_a_players,
        squad_b_players,
        stats_by_player,
    )

    # --- win probability from H2H edge ratio ---
    probs = win_prob(
        {"h2h_win_rate": h2h_result["h2h_win_rate_a"]},
        {"h2h_win_rate": h2h_result["h2h_win_rate_b"]},
    )

    return {
        "data": {
            **h2h_result,
            "win_prob_a": probs["team_a"],
            "win_prob_b": probs["team_b"],
        },
        "meta": {
            "source": squad_result_a.source,
            "estimated": True,
            # No per-player stats on either side → every player sits at the neutral
            # default form and the 50/50 is a non-answer, not an equal-strength finding.
            "estimate_quality": "player_stats" if stats_by_player else "uninformative",
            **staleness_meta(squad_result_a, squad_result_b),
        },
    }


async def cricket_find_value_bets(
    team: str | None = None,
    min_edge: float = 0.05,
) -> Envelope:
    """Compare model probabilities against market-implied IPL odds. Requires THEODDS_KEY.

    NOTE: cricket has no calibrated team-strength model wired yet (unlike the
    football Elo/Poisson path), so this tool currently returns an EMPTY
    ``value_bets`` list — scoring an edge against a neutral 50/50 prior would flag
    every market underdog, which would be misleading. It
    still reports how many events were screened so callers know odds were
    available. For raw de-vigged prices use ``cricket_get_live_odds``. Real edge
    detection lands when a cricket win model is wired (see cricket_head_to_head);
    it will flag outcomes where the model beats the de-vigged market by
    ``min_edge`` **and** the offered price has positive expected value.

    Args:
        team: Optional team name to filter events (case-insensitive substring).
            Omit to scan every IPL odds event.
        min_edge: Minimum edge (model_prob - devigged_market_prob), 0..1.
            Default 0.05. Currently informational only (no bets emitted).

    Returns:
        data.value_bets: always ``[]`` until a cricket model is wired.
        data.events_analysed: count of not-yet-started events screened (both teams present).
        data.model: ``"neutral_baseline"``. data.note: why no bets are emitted.
        meta.estimated: true.
    """
    import time as _time

    if not 0.0 <= min_edge <= 1.0:
        return error_envelope(code="INVALID_INPUT", message="min_edge must be in [0, 1].")

    t0 = _time.monotonic()

    try:
        odds_result = await odds_chain.fetch()
    except AllSourcesFailedError as e:
        return error_envelope(
            code="ALL_SOURCES_FAILED",
            message="No cricket odds source available. Set THEODDS_KEY to enable.",
            sources_tried=e.attempts,
        )
    except NotFoundError as e:
        return error_envelope(code="NOT_FOUND", message=str(e))

    events = odds_result.value.get("events", [])
    if team and team.strip():
        needle = team.strip().lower()
        events = [
            ev
            for ev in events
            if needle in (ev.get("home") or "").lower() or needle in (ev.get("away") or "").lower()
        ]

    # Cricket has no calibrated team-strength model wired yet (unlike football's
    # Elo/Poisson path). Scoring "value" against a neutral 50/50 prior would flag
    # every market underdog as +EV — false confidence in a betting tool. So we
    # screen the events for de-vig readiness but emit NO value bets until a real
    # model lands (the eventual signal source is cricket_head_to_head's win_prob).
    # Started / in-play events are not priced against a pre-match model.
    analysed = sum(
        1 for ev in events if ev.get("home") and ev.get("away") and not has_commenced(ev)
    )

    return {
        "data": {
            "value_bets": [],
            "events_analysed": analysed,
            "min_edge": min_edge,
            "model": "neutral_baseline",
            "note": (
                "No calibrated cricket win model yet; value detection is disabled "
                "to avoid false positives from a neutral 50/50 prior. Use "
                "cricket_get_live_odds for de-vigged market prices."
            ),
        },
        "meta": {
            "source": odds_result.source,
            "is_stale": odds_result.is_stale,
            "data_age_seconds": getattr(odds_result, "data_age_seconds", 0),
            "fallback_used": odds_result.fallback_used,
            "duration_ms": int((_time.monotonic() - t0) * 1000),
            "estimated": True,
        },
    }


async def cricket_player_matchup(player_a: str, player_b: str) -> Envelope:
    """Analyse the head-to-head matchup between two cricket players based on role and career stats.

    Args:
        player_a: CricAPI player ID for the first player (names are not resolved).
        player_b: CricAPI player ID for the second player (names are not resolved).

    Returns:
        data: {matchup_type, edge_holder, edge_reason, signals, role_a, role_b}.
        meta.estimated: true — heuristic model, not ball-by-ball H2H data.
    """
    player_a = player_a.strip()
    player_b = player_b.strip()
    if not player_a:
        return error_envelope(code="INVALID_INPUT", message="player_a must not be empty.")
    if not player_b:
        return error_envelope(code="INVALID_INPUT", message="player_b must not be empty.")
    if len(player_a) > 200 or len(player_b) > 200:
        return error_envelope(
            code="INVALID_INPUT", message="player identifiers must not exceed 200 characters."
        )
    if player_a.casefold() == player_b.casefold():
        return error_envelope(
            code="INVALID_INPUT", message="player_a and player_b must be different."
        )
    # Player-search is not wired (CricAPIPlayerSearchAdapter is reserved), so a
    # name like "Virat Kohli" can never resolve. IDs contain no whitespace.
    for label, value in (("player_a", player_a), ("player_b", player_b)):
        if any(ch.isspace() for ch in value):
            return error_envelope(
                code="INVALID_INPUT",
                message=f"{label} looks like a name; this tool takes CricAPI player IDs.",
                suggestion="Names are not resolved: pass the CricAPI player ID.",
            )

    stats_a_r, stats_b_r = await asyncio.gather(
        player_stats_chain.fetch(player_id=player_a),
        player_stats_chain.fetch(player_id=player_b),
        return_exceptions=True,
    )

    if isinstance(stats_a_r, (AllSourcesFailedError, NotFoundError)) or isinstance(
        stats_b_r, (AllSourcesFailedError, NotFoundError)
    ):
        attempts: list = []
        code = "ALL_SOURCES_FAILED"
        msg = "Could not fetch player stats."
        for exc in (stats_a_r, stats_b_r):
            if isinstance(exc, (AllSourcesFailedError, NotFoundError)):
                attempts.extend(exc.attempts)
            if isinstance(exc, NotFoundError):
                code = "NOT_FOUND"
                msg = str(exc)
        return error_envelope(code=code, message=msg, sources_tried=attempts)
    if isinstance(stats_a_r, BaseException):
        raise stats_a_r
    if isinstance(stats_b_r, BaseException):
        raise stats_b_r

    result = _compute_matchup(stats_a_r.value, stats_b_r.value)
    return {
        "data": result,
        "meta": {
            "source": stats_a_r.source,
            "estimated": True,
            **staleness_meta(stats_a_r, stats_b_r),
        },
    }


def register_cricket_intel_tools(mcp) -> None:
    """Register the eight INTEL tools on the supplied FastMCP instance."""
    from sportiq.core.tool_meta import READ_ONLY

    mcp.tool(annotations=READ_ONLY)(cricket_build_dream11_team)
    mcp.tool(annotations=READ_ONLY)(cricket_captain_recommendation)
    mcp.tool(annotations=READ_ONLY)(cricket_differential_picks)
    mcp.tool(annotations=READ_ONLY)(cricket_player_form_index)
    mcp.tool(annotations=READ_ONLY)(cricket_get_pitch_report)
    mcp.tool(annotations=READ_ONLY)(cricket_find_value_bets)
    mcp.tool(annotations=READ_ONLY)(cricket_head_to_head)
    mcp.tool(annotations=READ_ONLY)(cricket_player_matchup)
