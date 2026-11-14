"""保留策略可以自己设，而且预览不许说谎（P-93）。

retention-capacity-v1 §10：「**用户按类别设置**」 ✓（forever ✓ / 30_days ✓ / 90_days ✓ /
365_days ✓ / custom ✓ / keep_until_project_end ✓ / manual_only ✓）；
§11：「**用户界面先预览影响**」 ✓。

这一片之前**策略是代码写死的** ✓（**只有代码能改** ✓），而 §11 那个「**先看影响**」 ✓
在 P-88 有了读数 ✓，**但看完了改不了** ✓。

本文件钉住：

- **读得到每条策略** ✓（**现在是什么** ✓ + **它现在会清掉几行** ✓）；
- **改了以后** ✓，**下一次保留清理就照那个做** ✓（**写的就是它读的那一行** ✓——**一个地方** ✓）；
- **只看不清的那一条**（**原始证据** ✓）**预览说 0** ✓（**它只报告** ✓——**说会清就是撒谎** ✓）；
- **上限不能设成 0** ✓（**那等于「什么都不留」** ✓——**没人是那个意思** ✓）；
- **不认识的策略名** ✓ **被拒绝** ✓（**没有表背后的名字** ✓ = **改了也没用** ✓）；
- **命令答得出来** ✓（**读** ✓ / **改** ✓ / **改错了** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.capacity import CapacityStore
from sora.cognition.reflection import RetentionStore
from sora.config import resolve_paths
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    eng = await create_engine(paths.db_path)
    await apply_migrations(eng)
    yield CapacityStore(eng, paths), eng, paths
    await dispose_engine(eng)


def _recent_stamp() -> str:
    # 证据时间取当前时刻前一天，造出来的行处于保留窗口内。
    return (datetime.now(UTC) - timedelta(days=1)).isoformat()


async def _seed_traces(engine, count: int) -> None:
    async with engine.begin() as conn:
        for index in range(count):
            await conn.execute(
                text(
                    "INSERT INTO memory_retrieval_traces "
                    "(id, query, purpose, candidates_json, selected_json, created_at) "
                    "VALUES (:id, :q, 'answer', '[]', '[]', :ts)"
                ),
                {"id": f"t{index}", "q": f"q{index}", "ts": _recent_stamp()},
            )


async def test_the_policies_are_readable_with_their_effect(store) -> None:
    """**读得到每条策略** ✓，而且**带着它现在会清掉几行** ✓。"""

    capacity, engine, _paths = store
    await _seed_traces(engine, 5)
    policies = await capacity.retention_policies()
    by_name = {row["policy"]: row for row in policies}
    assert "retrieval_trace" in by_name
    assert by_name["retrieval_trace"]["total_rows"] == 5
    assert by_name["retrieval_trace"]["max_rows"] == 2000
    # Five rows are nowhere near the ceiling, so nothing would be shed.
    assert by_name["retrieval_trace"]["would_remove"] == 0


async def test_setting_a_policy_is_what_the_next_run_honours(store) -> None:
    """**改了以后** ✓，**下一次保留清理就照那个做** ✓（**写的就是它读的那一行** ✓）。"""

    capacity, engine, _paths = store
    await _seed_traces(engine, 5)
    stored = await capacity.set_retention_policy("retrieval_trace", max_rows=2)
    assert stored is not None
    assert stored["max_rows"] == 2
    # The row the retention run reads now says two.

    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT max_rows FROM retention_policies WHERE name = 'retrieval_trace'")
            )
        ).first()
    assert int(row[0]) == 2
    # And the run agrees with the preview: the preview said three would go.
    preview = {row["policy"]: row for row in await capacity.retention_policies()}
    assert preview["retrieval_trace"]["would_remove"] == 3
    actions = await RetentionStore(engine).apply_retention()
    trimmed = next(a for a in actions if a["policy"] == "retrieval_trace")
    assert int(trimmed["count"]) == 3


async def test_an_observe_only_policy_says_it_removes_nothing(store) -> None:
    """**只看不清的那一条** ✓（**原始证据** ✓）**预览说 0** ✓——**说会清就是撒谎** ✓。"""

    capacity, engine, _paths = store
    async with engine.begin() as conn:
        for index in range(5):
            await conn.execute(
                text(
                    "INSERT INTO evidence_events (id, conversation_id, run_id, "
                    "kind, source, content, occurred_at, recorded_at) "
                    "VALUES (:id, NULL, NULL, 'turn', 'user', 'hi', :ts, :ts)"
                ),
                {"id": f"e{index}", "ts": _recent_stamp()},
            )
    await capacity.set_retention_policy("evidence", max_rows=1)
    policies = {row["policy"]: row for row in await capacity.retention_policies()}
    assert policies["evidence"]["mode"] == "observe"
    assert policies["evidence"]["over_capacity"] == 4, "the pressure is real"
    assert policies["evidence"]["would_remove"] == 0, "but nothing is removed"


async def test_a_ceiling_of_zero_is_refused(store) -> None:
    """**上限不能设成 0** ✓（**那等于「什么都不留」** ✓）。"""

    capacity, _engine, _paths = store
    with pytest.raises(ValueError):
        await capacity.set_retention_policy("retrieval_trace", max_rows=0)


async def test_an_unknown_policy_is_refused(store) -> None:
    """**不认识的策略名** ✓ **被拒绝** ✓（**没有表背后的名字** ✓）。"""

    capacity, _engine, _paths = store
    with pytest.raises(ValueError):
        await capacity.set_retention_policy("no_such_policy", keep_days=30)


async def test_the_commands_answer(store) -> None:
    """**命令答得出来** ✓（**读** ✓ / **改** ✓ / **改错了** ✓）。"""

    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    capacity, _engine, paths = store

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(paths.root), health_fn=health)
    ctx.capacity = capacity
    reply = await handle_command(
        ctx, Envelope(type=CommandType.RETENTION_GET.value, payload={})
    )
    assert reply.type == "retention.state"
    names = {row["policy"] for row in reply.payload["policies"]}
    assert "retrieval_trace" in names
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.RETENTION_SET.value,
            payload={"policy": "retrieval_trace", "keep_days": 30},
        ),
    )
    assert reply.type == "retention.state"
    row = next(
        r for r in reply.payload["policies"] if r["policy"] == "retrieval_trace"
    )
    assert row["keep_days"] == 30
    # A name with no table behind it is refused, not silently ignored.
    reply = await handle_command(
        ctx,
        Envelope(
            type=CommandType.RETENTION_SET.value,
            payload={"policy": "no_such_policy", "keep_days": 30},
        ),
    )
    assert reply.type == "error"
    assert reply.payload.get("code") == "invalid_request"
