# 健康看板（DeepSeek Harness Super-agent 借题）：连续 3 次失败才上报，
# 健康部件不占空间。diag.get 只投影非健康部分。

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from sora.health import (
    FAILURES_BEFORE_FAILING,
    PARTS,
    STATE_DEGRADED,
    STATE_FAILING,
    STATE_OK,
    HealthBoard,
)
from sora.ipc.handlers.system import diag_get
from sora.ipc.server import CoreContext
from sora.protocol import Envelope


def _board() -> HealthBoard:
    return HealthBoard(now=lambda: datetime(2026, 11, 3, 9, 0, tzinfo=UTC))


def test_a_part_is_healthy_until_it_fails() -> None:
    board = _board()
    assert board.state_of("runtime") == STATE_OK
    board.report_failure("runtime", "boom")
    assert board.state_of("runtime") == STATE_DEGRADED
    board.report_failure("runtime", "boom again")
    assert board.state_of("runtime") == STATE_DEGRADED
    board.report_failure("runtime", "third")
    assert board.state_of("runtime") == STATE_FAILING


def test_one_success_clears_the_streak() -> None:
    board = _board()
    for _ in range(FAILURES_BEFORE_FAILING):
        board.report_failure("gateway", "down")
    assert board.state_of("gateway") == STATE_FAILING
    board.report_ok("gateway")
    assert board.state_of("gateway") == STATE_OK


def test_healthy_parts_take_no_space() -> None:
    board = _board()
    board.report_ok("runtime")
    board.report_failure("indexing", "slow")
    snapshot = board.snapshot()
    assert "runtime" in snapshot["healthy"]
    assert "indexing" not in snapshot["healthy"]
    assert "indexing" in snapshot["degraded"]
    assert snapshot["failing"] == {}


def test_an_unknown_part_is_refused() -> None:
    board = _board()
    with pytest.raises(ValueError):
        board.report_failure("telepathy", "x")
    assert set(PARTS) >= {"runtime", "gateway"}


def test_diag_reports_the_board() -> None:
    board = _board()
    for _ in range(FAILURES_BEFORE_FAILING):
        board.report_failure("runtime", "pump exploded")

    async def _healthy() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy, health=board)
    reply = asyncio.run(diag_get(ctx, Envelope(type="diag.get", payload={})))
    health = reply.payload["health"]
    assert "runtime" in health["failing"]
    assert health["failing"]["runtime"]["consecutive_failures"] == FAILURES_BEFORE_FAILING
    assert "pump exploded" in health["failing"]["runtime"]["last_error"]