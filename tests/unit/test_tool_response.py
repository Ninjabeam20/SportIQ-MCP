"""Tests for error_envelope() automatic missing-credentials suggestion."""

from sportiq.core.tool_response import error_envelope


def test_error_envelope_autopopulates_suggestion_for_all_missing_credentials():
    sources = [
        {
            "name": "api_football",
            "status": "error",
            "error": "MissingCredentialsError: APIFOOTBALL_KEY is not set",
            "duration_ms": 0,
        },
        {
            "name": "football_data_org",
            "status": "error",
            "error": "MissingCredentialsError: FOOTBALLDATA_KEY is not set",
            "duration_ms": 0,
        },
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Could not fetch scorers.",
        sources_tried=sources,
    )

    suggestion = env["error"]["suggestion"]
    assert "APIFOOTBALL_KEY" in suggestion
    assert "FOOTBALLDATA_KEY" in suggestion
    assert "uvx sportiq-mcp" in suggestion
    assert "https://sport-iq-sports-analysis.vercel.app/setup" in suggestion


def test_error_envelope_extracts_scraper_flags_and_deduplicates_keys():
    sources = [
        {
            "name": "cricapi",
            "status": "error",
            "error": "MissingCredentialsError: CRICAPI_KEY is not set",
        },
        {
            "name": "ndtv_sports_scraper",
            "status": "error",
            "error": "MissingCredentialsError: NDTV scraper is disabled; set SPORTIQ_ENABLE_NDTV=1",
        },
        {
            "name": "cricapi_backup",
            "status": "error",
            "error": "MissingCredentialsError: CRICAPI_KEY is not set",
        },
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Live cricket scores unavailable.",
        sources_tried=sources,
    )

    suggestion = env["error"]["suggestion"]
    assert "CRICAPI_KEY" in suggestion
    assert "SPORTIQ_ENABLE_NDTV" in suggestion
    assert suggestion.count("CRICAPI_KEY") == 1
    assert "NDTV," not in suggestion


def test_error_envelope_falls_back_when_missing_credentials_message_has_no_key():
    sources = [
        {
            "name": "custom_source",
            "status": "error",
            "error": "MissingCredentialsError: credentials unavailable",
        }
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Unavailable.",
        sources_tried=sources,
    )

    suggestion = env["error"]["suggestion"]
    assert "credentials" in suggestion.lower()
    assert "uvx sportiq-mcp" in suggestion


def test_error_envelope_skips_auto_suggestion_on_mixed_errors():
    sources = [
        {
            "name": "cricapi",
            "status": "error",
            "error": "MissingCredentialsError: CRICAPI_KEY is not set",
        },
        {
            "name": "rapidapi_cricbuzz",
            "status": "error",
            "error": "TimeoutError: timed out after 12s",
        },
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Unavailable.",
        sources_tried=sources,
    )

    assert "suggestion" not in env["error"]


def test_error_envelope_skips_auto_suggestion_when_adapter_was_skipped():
    sources = [
        {
            "name": "cricapi",
            "status": "error",
            "error": "MissingCredentialsError: CRICAPI_KEY is not set",
        },
        {
            "name": "rapidapi_cricbuzz",
            "status": "skipped",
            "reason": "rate_limited",
            "duration_ms": 0,
        },
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Unavailable.",
        sources_tried=sources,
    )

    assert "suggestion" not in env["error"]


def test_error_envelope_preserves_explicit_suggestion():
    sources = [
        {
            "name": "theodds_football",
            "status": "error",
            "error": "MissingCredentialsError: THEODDS_KEY is not set",
        }
    ]

    env = error_envelope(
        code="ALL_SOURCES_FAILED",
        message="Odds unavailable.",
        sources_tried=sources,
        suggestion="Set THEODDS_KEY to enable live odds.",
    )

    assert env["error"]["suggestion"] == "Set THEODDS_KEY to enable live odds."


def test_error_envelope_ignores_non_all_sources_failed_codes():
    sources = [
        {
            "name": "cricapi",
            "status": "error",
            "error": "MissingCredentialsError: CRICAPI_KEY is not set",
        }
    ]

    env = error_envelope(
        code="NOT_FOUND",
        message="Not found.",
        sources_tried=sources,
    )

    assert "suggestion" not in env["error"]
