"""崩溃时还在跑的那一步，不该永远卡着（P-80）。

temporal-rituals §5（离线与恢复）第 4 步：「**对真实任务标记 paused，不补造进度**」；
§15 验收：「**关机三天后不会声称完成真实阅读**」。

这一片之前**没有这条路**：

- 一个进程**死在一步中间** → 它的 attempt 永远停在 `running`；
- **重试只接受 `failed` 或 `interrupted`** → 那一步**再也重试不了**（`stale_attempt`：
  「cannot retry from phase running」）；
- **每个 step 最多一个活着的 attempt** → 那一步**连新的 attempt 都开不出来**；
- 于是它**永远挂在她「她现在在忙这些」那张卡上**，而**没有任何东西产出过**。

这一片补上：**开机时把上一个进程留下的活 attempt 收成 `interrupted`**——**不是** `succeeded`
（被砍断的一步没有产出，说它做完了就是**补造进度**）。

本文件钉住：

- **上一个进程**留下的 `running` → 开机后变 `interrupted`（**不是 succeeded**）；
- **自己这个进程**的 attempt **不动**（正在跑的那一步不能被自己收走）；
- 它**占住的预算被放掉**（一笔没人能清的占用会一直压着预算）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.application.activity_execution import ActivityStepService
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "reclaim.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _attempt(engine, attempt_id: str, rid: str, phase: str) -> None:
    """One attempt row, as a previous (or this) process left it."""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO activity_attempts "
                "(attempt_id, step_id, attempt_no, phase, reason_code, authority_stamp, "
                "runtime_instance_id, expected_project_revision, state_seq, created_at) "
                "VALUES (:aid, :sid, 1, :ph, NULL, '{}', :rid, 0, 1, :ts)"
            ),
            {
                "aid": attempt_id,
                "sid": "step-" + attempt_id,
                "ph": phase,
                "rid": rid,
                "ts": datetime(2026, 10, 21, 9, 0, tzinfo=UTC).isoformat(),
            },
        )


async def _phase(engine, attempt_id: str) -> str | None:
    from sqlalchemy import text

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT phase FROM activity_attempts WHERE attempt_id = :aid"),
                {"aid": attempt_id},
            )
        ).first()
    return str(row[0]) if row else None


class _StubActivity:
    """The reclaim never touches the activity store; the service only wants one."""

    async def get(self, *args, **kwargs):  # pragma: no cover - never called here
        raise AssertionError("the reclaim must not need the activity store")


def _service(engine) -> ActivityStepService:
    return ActivityStepService(
        engine,
        activity=_StubActivity(),
        clock=FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC)),
    )


async def test_a_step_left_running_by_a_crash_is_reclaimed(engine) -> None:
    """Otherwise that step could never be retried, and it hung on her card for good."""
    await _attempt(engine, "a-old", "a-previous-process", "running")
    assert await _service(engine).reclaim_interrupted_attempts() == 1
    assert await _phase(engine, "a-old") == "interrupted"


async def test_it_is_interrupted_and_not_succeeded(engine) -> None:
    """A step that was cut short produced no result (temporal-rituals §5)."""
    await _attempt(engine, "a-old", "a-previous-process", "running")
    await _service(engine).reclaim_interrupted_attempts()
    assert await _phase(engine, "a-old") != "succeeded"


async def test_this_process_own_attempt_is_left_alone(engine) -> None:
    """The step that is running right now must not be taken away by us."""
    service = _service(engine)
    await _attempt(engine, "a-mine", service._runtime_instance_id, "running")
    assert await service.reclaim_interrupted_attempts() == 0
    assert await _phase(engine, "a-mine") == "running"

async def _budget_entry(engine, attempt_id: str) -> None:
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO activity_budget_entries "
                "(reservation_id, attempt_id, dimension, scope, period_id, "
                " reserved_units, charged_units, accounting_state, created_at) "
                "VALUES (:rid, :aid, 'steps', 'global', '2026-10-21', 3, 0, "
                "        'reserved', :ts)"
            ),
            {
                "rid": "res-" + attempt_id,
                "aid": attempt_id,
                "ts": datetime(2026, 10, 21, 9, 0, tzinfo=UTC).isoformat(),
            },
        )


async def _accounting(engine, attempt_id: str) -> str | None:
    from sqlalchemy import text

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT accounting_state FROM activity_budget_entries "
                    "WHERE attempt_id = :aid"
                ),
                {"aid": attempt_id},
            )
        ).first()
    return str(row[0]) if row else None


async def test_a_dispatched_attempts_hold_becomes_unknown_not_freed(engine) -> None:
    """可能已经花掉的占用不能算成空闲：标成 unknown，不要释放。"""

    await _attempt(engine, "a-billed", "a-previous-process", "dispatched")
    await _budget_entry(engine, "a-billed")
    assert await _service(engine).reclaim_interrupted_attempts() == 1
    assert await _accounting(engine, "a-billed") == "unknown"
