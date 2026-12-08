import asyncio

import pytest

from sportiq.core.ratelimit import Budget, consume, refund, remaining, reserve


@pytest.mark.asyncio
async def test_consume_preserves_concurrent_increments():
    budget = Budget(source="atomic-test", per_day=100)

    await asyncio.gather(*(consume(budget) for _ in range(50)))

    assert (await remaining(budget))["per_day"] == 50


@pytest.mark.asyncio
async def test_reserve_rejects_when_day_budget_exhausted():
    budget = Budget(source="reserve-cap-test", per_day=2)

    assert await reserve(budget) is True
    assert await reserve(budget) is True
    assert await reserve(budget) is False
    assert (await remaining(budget))["per_day"] == 0


@pytest.mark.asyncio
async def test_refund_restores_token():
    budget = Budget(source="refund-test", per_day=1)

    assert await reserve(budget) is True
    assert await reserve(budget) is False
    await refund(budget)
    assert await reserve(budget) is True


@pytest.mark.asyncio
async def test_concurrent_reserve_does_not_exceed_limit():
    budget = Budget(source="race-reserve-test", per_day=10)

    results = await asyncio.gather(*(reserve(budget) for _ in range(40)))

    assert sum(results) == 10
    assert (await remaining(budget))["per_day"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("per", "t0", "t1"),
    [("per_minute", 59, 60), ("per_day", 86_399, 86_400)],
)
async def test_refund_after_window_rollover_returns_the_charged_window(monkeypatch, per, t0, t1):
    # Review R2: reserve in window N, fail in N+1 after another caller reserved
    # N+1 → the refund must go back to N, not free a slot in the full N+1.
    from sportiq.core import ratelimit
    from sportiq.core.ratelimit import reserve_window

    budget = Budget(source=f"rollover-{per}", **{per: 1})
    clock = {"now": t0}
    monkeypatch.setattr(ratelimit.time, "time", lambda: clock["now"])

    first = await reserve_window(budget)
    assert first is not None
    clock["now"] = t1
    assert await reserve(budget) is True  # the new window's only slot
    await refund(budget, first)  # first fetch failed after the rollover
    assert await reserve(budget) is False  # new window still full


@pytest.mark.asyncio
async def test_reserve_caps_single_client_to_quarter_of_daily_budget():
    from sportiq.core.ratelimit import reset_current_client_key, set_current_client_key

    budget = Budget(source="client-share-test", per_day=8)

    tok_a = set_current_client_key("client-a")
    try:
        assert await reserve(budget) is True
        assert await reserve(budget) is True
        assert await reserve(budget) is False  # capped at 8 // 4 == 2
    finally:
        reset_current_client_key(tok_a)

    tok_b = set_current_client_key("client-b")
    try:
        assert await reserve(budget) is True
    finally:
        reset_current_client_key(tok_b)

    assert (await remaining(budget))["per_day"] == 5


@pytest.mark.asyncio
async def test_refund_restores_per_client_daily_token():
    from sportiq.core.ratelimit import (
        refund,
        reserve_window,
        reset_current_client_key,
        set_current_client_key,
    )

    budget = Budget(source="client-refund-test", per_day=4)
    tok = set_current_client_key("client-a")
    try:
        res = await reserve_window(budget)
        assert res is not None
        assert await reserve(budget) is False
        await refund(budget, res)
        assert await reserve(budget) is True
    finally:
        reset_current_client_key(tok)


@pytest.mark.asyncio
async def test_reserve_skips_client_cap_when_no_client_context():
    budget = Budget(source="no-client-ctx-test", per_day=4)
    for _ in range(4):
        assert await reserve(budget) is True
    assert await reserve(budget) is False
