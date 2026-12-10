import re
from typing import Any, TypedDict

from sportiq.core.errors import ErrorCode


class Envelope(TypedDict, total=False):
    """MCP tool return type for every SportIQ tool.

    Declaring this as the tool return annotation makes FastMCP emit an
    ``outputSchema`` and populate ``structuredContent`` (clients otherwise get
    text only). All three keys are optional: success responses carry
    ``data`` + ``meta``; failures carry ``error``. ``meta`` and ``data`` are
    left as open ``dict`` so the many per-tool fields (estimated, venue,
    total_laps, truncated, …) pass through unconstrained.

    Note: FastMCP fills absent keys with ``null`` in ``structuredContent``
    (e.g. ``error: null`` on success), so clients see a uniform 3-key envelope.
    The three fields are therefore typed ``| None``: the generated
    ``outputSchema`` must permit ``null`` (``anyOf: [object, null]``) or the mcp
    server's own output validation rejects every response with
    "None is not of type 'object'".
    """

    data: dict[str, Any] | None
    meta: dict[str, Any] | None
    error: dict[str, Any] | None


def tool_response(result: Any) -> dict:
    """Wrap a FallbackResult-shaped value into the {data, meta} envelope.

    Accepts either a FallbackResult instance or a plain value (in which case
    `meta` is minimal).
    """
    if hasattr(result, "value") and hasattr(result, "source"):
        return {
            "data": result.value,
            "meta": {
                "source": result.source,
                "is_stale": getattr(result, "is_stale", False),
                "data_age_seconds": getattr(result, "data_age_seconds", 0),
                "fallback_used": getattr(result, "fallback_used", False),
                "duration_ms": getattr(result, "duration_ms", 0),
            },
        }
    return {"data": result, "meta": {"source": "inline", "is_stale": False}}


def staleness_meta(*results: Any) -> dict:
    """Aggregate freshness signals across the chains a tool read.

    INTEL tools compose several chains; any one of them can serve stale data.
    Per .claude/rules/fallback-contract.md the worst-case staleness MUST be
    surfaced in ``meta`` rather than swallowed. Returns the fields to splat into
    a hand-built ``meta`` dict::

        {"is_stale": any(...), "data_age_seconds": max(...), "fallback_used": any(...), "duration_ms": sum(...)}

    Args:
        *results: FallbackResult instances (any object exposing is_stale /
            data_age_seconds / fallback_used / duration_ms).
    """
    return {
        "is_stale": any(getattr(r, "is_stale", False) for r in results),
        "data_age_seconds": max(
            (getattr(r, "data_age_seconds", 0) for r in results), default=0
        ),
        "fallback_used": any(getattr(r, "fallback_used", False) for r in results),
        "duration_ms": sum(getattr(r, "duration_ms", 0) for r in results),
    }


_MAX_LIST_ITEMS = 200
_MAX_STRING_LEN = 500


def truncate_payload(data: dict, list_key: str, max_items: int = _MAX_LIST_ITEMS) -> tuple[dict, bool]:
    """Truncate an oversized list in `data[list_key]` in-place.

    Returns (data, was_truncated). Tools should set meta.truncated=True when was_truncated.
    """
    lst = data.get(list_key)
    if isinstance(lst, list) and len(lst) > max_items:
        data[list_key] = lst[:max_items]
        return data, True
    return data, False


def paginate(data: dict, list_key: str, limit: int, offset: int) -> dict:
    """Window ``data[list_key]`` to ``[offset : offset+limit]`` in place and add a
    ``data["pagination"]`` block (per mcp-builder rubric).

    Returns the same dict with the list replaced by the requested page and:
    ``{"total", "count", "offset", "limit", "has_more", "next_offset"}``.
    ``next_offset`` is ``None`` when there are no more items.
    """
    items = data.get(list_key) or []
    total = len(items)
    window = items[offset : offset + limit]
    data[list_key] = window
    end = offset + len(window)
    has_more = end < total
    data["pagination"] = {
        "total": total,
        "count": len(window),
        "offset": offset,
        "limit": limit,
        "has_more": has_more,
        "next_offset": end if has_more else None,
    }
    return data


_MISSING_CREDS_PREFIX = "MissingCredentialsError"
_ENV_VAR_RE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")


def _all_missing_credentials_suggestion(sources_tried: list[dict]) -> str | None:
    """Return an actionable key hint when every attempt failed for missing credentials."""
    keys: list[str] = []
    for attempt in sources_tried:
        if not isinstance(attempt, dict):
            return None
        if attempt.get("status") not in (None, "error"):
            return None
        err = attempt.get("error")
        if not isinstance(err, str) or (
            err != _MISSING_CREDS_PREFIX and not err.startswith(f"{_MISSING_CREDS_PREFIX}:")
        ):
            return None
        detail = err[len(_MISSING_CREDS_PREFIX) :].lstrip(": ")
        for key in _ENV_VAR_RE.findall(detail):
            if key not in keys:
                keys.append(key)
    if keys:
        return (
            f"Missing credentials: {', '.join(keys)}. "
            "Run SportIQ locally via `uvx sportiq-mcp` with your own key(s) "
            "(see https://sport-iq-sports-analysis.vercel.app/setup)."
        )
    return (
        "All configured sources require API credentials. "
        "Run SportIQ locally via `uvx sportiq-mcp` with your own key(s) "
        "(see https://sport-iq-sports-analysis.vercel.app/setup)."
    )


def error_envelope(
    code: ErrorCode,
    message: str,
    sources_tried: list[dict] | None = None,
    retry_after_seconds: int | None = None,
    suggestion: str | None = None,
) -> dict:
    """Build a uniform error envelope per .claude/rules/error-envelope.md."""
    envelope: dict = {"error": {"code": code, "message": message}}
    if sources_tried:
        envelope["error"]["sources_tried"] = sources_tried
    if retry_after_seconds is not None:
        envelope["error"]["retry_after_seconds"] = retry_after_seconds
    if not suggestion and code == "ALL_SOURCES_FAILED" and sources_tried:
        suggestion = _all_missing_credentials_suggestion(sources_tried)
    if suggestion:
        envelope["error"]["suggestion"] = suggestion
    return envelope
