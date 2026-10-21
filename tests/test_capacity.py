"""机器到底存了多少，增长多快，哪些能安全清（P-88）。

retention-capacity-v1 §4：设置页**基于真实数据**展示**当前年化增长** ✓、**一年和五年预测区间** ✓、
**SQLite／对象／资源／缓存／日志分别占用** ✓、**哪些数据可以安全清理** ✓；
「**预测不是承诺**；数据模式变化后重新计算」 ✓。

这一片之前**这些一个都没有** ✓——所以「跑几年会不会撑爆」**没人能回答** ✓。

本文件钉住：

- **占用是真实的字节** ✓（目录里放几个文件 ✓，读数**就是那几个文件的字节** ✓）；
- **增长是量出来的** ✓（窗口内每天的行数 ✓，**预测是区间** ✓（低 ≤ 中 ≤ 高 ✓））；
- **app 还没存在的那几天不算「零事件的一天」** ✓（量的区间**从第一行数据那天开始** ✓——
  否则一个装了两天的机器会说自己**每天零事件** ✓）；
- **预览与动作算的是同一套** ✓（**预览说会清掉几行** ✓，**真跑一遍就会清掉几行** ✓，
  **同一个数字** ✓）；
- **预览不动任何东西** ✓（数完行数**表还在** ✓）；
- **量不到的要说量不到** ✓（**索引放大比** ✓——这个 SQLite 没有 dbstat ✓——**写明为什么** ✓，
  **不编一个数出来** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.capacity import CapacityStore
from sora.cognition.reflection import RetentionStore
from sora.config import resolve_paths
from sora.ports.clock import FakeClock
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    """A store over a real (empty) data root, so the bytes are real too."""

    paths = resolve_paths(data_dir=tmp_path / "data").ensure()
    eng = await create_engine(paths.db_path)
    await apply_migrations(eng)
    yield CapacityStore(eng, paths), eng, paths
    await dispose_engine(eng)


async def _seed(engine, table: str, column: str, rows: list[str]) -> None:
    """Rows with the timestamps the test says, in the table the test says."""

    async with engine.begin() as conn:
        for index, stamp in enumerate(rows):
            if table == "messages":
                await conn.execute(
                    text(
                        "INSERT INTO messages (id, role, content, created_at) "
                        "VALUES (:id, 'user', 'hi', :ts)"
                    ),
                    {"id": f"m{index}-{stamp}", "ts": stamp},
                )
            else:
                await conn.execute(
                    text(
                        "INSERT INTO events (id, kind, occurred_at, recorded_at, source, payload) "
                        "VALUES (:id, 'test', :ts, :ts, 'test', '{}')"
                    ),
                    {"id": f"e{index}", "ts": stamp},
                )


async def test_the_breakdown_is_the_real_bytes(store) -> None:
    """占用是**真实的字节** ✓——不是估的 ✓，也不是某张表说的 ✓。"""

    capacity, _engine, paths = store
    (paths.objects / "a.bin").write_bytes(b"x" * 1000)
    (paths.objects / "nested").mkdir(parents=True, exist_ok=True)
    (paths.objects / "nested" / "b.bin").write_bytes(b"x" * 24)
    (paths.cache / "c.bin").write_bytes(b"x" * 7)
    (paths.logs / "d.log").write_bytes(b"x" * 3)
    breakdown = await capacity.storage_breakdown()
    assert breakdown.objects_bytes == 1024, "the objects directory was not walked"
    assert breakdown.cache_bytes == 7
    assert breakdown.logs_bytes == 3
    assert breakdown.sqlite_bytes > 0, "the database file has a size"
    assert breakdown.total_bytes == (
        breakdown.sqlite_bytes
        + breakdown.wal_bytes
        + breakdown.objects_bytes
        + breakdown.resources_bytes
        + breakdown.cache_bytes
        + breakdown.logs_bytes
        + breakdown.backups_bytes
        + breakdown.staging_bytes
    )


async def test_the_growth_is_measured_not_invented(store) -> None:
    """增长是**量出来的** ✓：窗口内每天的行数 ✓，**预测是区间** ✓。"""

    capacity, engine, _paths = store
    clock = FakeClock(datetime(2026, 10, 10, 12, 0, tzinfo=UTC))
    capacity._clock = clock
    # Two days of talk: four rows on the 9th, two on the 10th.
    await _seed(
        engine,
        "messages",
        "created_at",
        [
            "2026-10-09T02:00:00+00:00",
            "2026-10-09T03:00:00+00:00",
            "2026-10-09T04:00:00+00:00",
            "2026-10-09T05:00:00+00:00",
            "2026-10-10T02:00:00+00:00",
            "2026-10-10T03:00:00+00:00",
        ],
    )
    growth = await capacity.growth(window_days=30)
    # The span runs from the first day that has rows -- the 28 days before
    # that are NOT zero-event days, they are days the app was not running.
    assert growth.days_measured == 2, growth.days_measured
    # The band is percentiles of one quantity, so it always orders.
    assert growth.daily_events_mid == 2, growth.daily_events_mid
    assert growth.daily_events_low <= growth.daily_events_mid
    assert growth.daily_events_mid <= growth.daily_events_high
    # The mean is the real rate: three events a day over those two days.
    assert growth.daily_events_mean == pytest.approx(3.0), growth.daily_events_mean
    assert growth.source_rows == 6
    assert growth.one_year_bytes_high >= growth.one_year_bytes_low
    assert growth.five_year_bytes_high >= growth.one_year_bytes_high


async def test_the_days_before_the_app_existed_are_not_zero_days(store) -> None:
    """装了两天的机器**不能说自己每天零事件** ✓。"""

    capacity, engine, _paths = store
    capacity._clock = FakeClock(datetime(2026, 10, 10, 12, 0, tzinfo=UTC))
    await _seed(
        engine,
        "messages",
        "created_at",
        ["2026-10-10T02:00:00+00:00", "2026-10-10T03:00:00+00:00"],
    )
    growth = await capacity.growth(window_days=30)
    assert growth.days_measured == 1
    assert growth.daily_events_mid == 2


async def test_the_preview_and_the_action_agree(store) -> None:
    """**预览与动作算的是同一套** ✓——预览说的数**就是**真跑会清的数 ✓。"""

    capacity, engine, _paths = store
    await _seed(
        engine,
        "messages",
        "created_at",
        [f"2026-10-09T0{index}:00:00+00:00" for index in range(1, 8)],
    )
    preview = await capacity.retention_preview()
    by_policy = {row["policy"]: row for row in preview}
    assert "commit_trace" in by_policy, "the default policies are visible"
    # Over the ceiling? The default trace policy keeps 2000 rows, so nothing
    # is over capacity -- and the preview must say so rather than invent a
    # number.
    assert by_policy["commit_trace"]["would_remove"] == 0
    # And the retention run agrees: it sheds the same count.
    actions = await RetentionStore(engine).apply_retention()
    for action in actions:
        previewed = by_policy.get(str(action["policy"]))
        if previewed is None:
            continue
        assert int(action["count"]) == previewed["would_remove"], action


async def test_the_preview_does_not_delete_anything(store) -> None:
    """预览**只是数** ✓——**表还在** ✓。"""

    capacity, engine, _paths = store
    await _seed(
        engine,
        "messages",
        "created_at",
        ["2026-10-09T01:00:00+00:00", "2026-10-09T02:00:00+00:00"],
    )
    async with engine.connect() as conn:
        before = int(
            (await conn.execute(text("SELECT COUNT(*) FROM messages"))).scalar_one()
        )
    await capacity.retention_preview()
    async with engine.connect() as conn:
        after = int(
            (await conn.execute(text("SELECT COUNT(*) FROM messages"))).scalar_one()
        )
    assert before == after, "the preview changed the tables"


async def _seed_assertions(engine, stamps: list[str]) -> None:
    """Derived rows (the nodes the spec worries about growing too fast)."""

    async with engine.begin() as conn:
        for index, stamp in enumerate(stamps):
            await conn.execute(
                text(
                    "INSERT INTO assertions "
                    "(id, subject, predicate, object, confidence, status, created_at, updated_at) "
                    "VALUES (:id, 'user', 'likes', :obj, 1.0, 'active', :ts, :ts)"
                ),
                {"id": f"a{index}-{stamp}", "obj": f"thing{index}", "ts": stamp},
            )


async def test_the_shape_says_whether_the_derived_nodes_run_away(store) -> None:
    """**派生节点的比例有没有漂** ✓（retention §15 那条验收的形状 ✓）。"""

    capacity, engine, _paths = store
    capacity._clock = FakeClock(datetime(2026, 10, 10, 12, 0, tzinfo=UTC))
    # Day 1: ten events, ten derived rows -- one per event.
    await _seed(
        engine,
        "messages",
        "created_at",
        [f"2026-10-09T0{hour}:00:00+00:00" for hour in range(1, 9)]
        + ["2026-10-09T10:00:00+00:00", "2026-10-09T11:00:00+00:00"],
    )
    await _seed_assertions(
        engine,
        [f"2026-10-09T0{hour}:30:00+00:00" for hour in range(1, 9)]
        + ["2026-10-09T10:30:00+00:00", "2026-10-09T11:30:00+00:00"],
    )
    # Day 2: ten events, THIRTY derived rows -- three per event. The ratio
    # rose, so the derived nodes are growing faster than the events.
    await _seed(
        engine,
        "messages",
        "created_at",
        [f"2026-10-10T0{hour}:00:00+00:00" for hour in range(1, 9)]
        + ["2026-10-10T10:00:00+00:00", "2026-10-10T11:00:00+00:00"],
    )
    await _seed_assertions(
        engine,
        [f"2026-10-10T09:{minute:02d}:30+00:00" for minute in range(30)],
    )
    growth = await capacity.growth(window_days=30)
    assert growth.derived_events_first == 10, growth.derived_events_first
    assert growth.derived_events_second == 10, growth.derived_events_second
    assert growth.derived_ratio_first == pytest.approx(1.0)
    assert growth.derived_ratio_second == pytest.approx(3.0)
    assert growth.derived_ratio_growth == pytest.approx(3.0)
    assert growth.derived_shape == "rising", growth.derived_shape


async def test_the_shape_is_flat_when_the_ratio_holds(store) -> None:
    """比例**没变** ✓ → **派生节点跟着事件一起长** ✓，**不是指数级** ✓。"""

    capacity, engine, _paths = store
    capacity._clock = FakeClock(datetime(2026, 10, 10, 12, 0, tzinfo=UTC))
    for day in ("09", "10"):
        await _seed(
            engine,
            "messages",
            "created_at",
            [f"2026-10-{day}T0{hour}:00:00+00:00" for hour in range(1, 9)]
            + [f"2026-10-{day}T10:00:00+00:00", f"2026-10-{day}T11:00:00+00:00"],
        )
        await _seed_assertions(
            engine,
            [f"2026-10-{day}T0{hour}:30:00+00:00" for hour in range(1, 9)]
            + [f"2026-10-{day}T10:30:00+00:00", f"2026-10-{day}T11:30:00+00:00"],
        )
    growth = await capacity.growth(window_days=30)
    assert growth.derived_shape == "flat", growth.derived_shape
    assert growth.derived_ratio_growth == pytest.approx(1.0)


async def test_what_cannot_be_measured_is_said(store) -> None:
    """**量不到的要说量不到** ✓——**写明为什么** ✓，**不编一个数出来** ✓。"""

    capacity, _engine, _paths = store
    growth = await capacity.growth(window_days=30)
    assert "index_amplification" in growth.not_measured
    assert "dbstat" in growth.not_measured["index_amplification"]


async def test_the_saved_audio_is_counted_in_minutes(store) -> None:
    """**语音占多少分钟** ✓（retention §4 的 saved_audio_minutes ✓）——**从 WAV 头里读出来** ✓。"""
    from sora.store.objects import PLAIN_PREFIX

    capacity, engine, paths = store
    # A WAV header says its own byte rate, so the duration is a measurement.
    byte_rate = 24000
    digest = "a" * 64
    target = paths.objects / "plain" / "sha256" / digest[:2] / digest
    target.parent.mkdir(parents=True, exist_ok=True)
    header = bytearray(44)
    header[0:4] = b"RIFF"
    header[8:12] = b"WAVE"
    header[12:16] = b"fmt "
    header[28:32] = byte_rate.to_bytes(4, "little")
    # Two seconds of audio.
    target.write_bytes(bytes(header) + b"\x00" * (byte_rate * 2))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assets (asset_id, object_key, storage_profile, media_type, "
                "byte_size, content_hash, created_at, sensitivity, encryption_state, status) "
                "VALUES (:id, :key, 'local', 'audio/wav', :size, :hash, :ts, "
                "'private', 'plain', 'active')"
            ),
            {
                "id": "a1",
                "key": PLAIN_PREFIX + digest,
                "size": byte_rate * 2,
                "hash": digest,
                "ts": "2026-10-09T02:00:00+00:00",
            },
        )
    growth = await capacity.growth(window_days=30)
    assert growth.audio_bytes == byte_rate * 2
    # Two seconds of audio is two seconds, not two minutes.
    assert growth.saved_audio_minutes == pytest.approx(2.0 / 60.0), growth.saved_audio_minutes
    assert "saved_audio_minutes" not in growth.not_measured


async def test_the_report_carries_all_three_parts(store) -> None:
    """一份读数里有**三块** ✓：占用 ✓、增长 ✓、**哪些能安全清** ✓。"""

    capacity, _engine, _paths = store
    report = await capacity.report(window_days=30)
    assert set(report) == {
        "storage",
        "growth",
        "table_rows",
        "retention_preview",
        "generated_at",
    }
    assert report["storage"]["total_bytes"] > 0
    assert report["growth"]["days_measured"] >= 1
    assert isinstance(report["retention_preview"], list)
    # Which tables hold the rows, biggest first.
    assert isinstance(report["table_rows"], list)
    assert report["table_rows"] == sorted(
        report["table_rows"], key=lambda row: (-int(row["rows"]), str(row["table"]))
    )


async def test_the_command_answers_with_the_measurement(store) -> None:
    """**新能力必须进 IPC** ✓——`capacity.get` **真的答得出来** ✓。"""

    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    capacity, _engine, paths = store

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(paths.root), health_fn=health)
    ctx.capacity = capacity
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CAPACITY_GET.value, payload={})
    )
    assert reply.type == "capacity.state"
    assert reply.payload["storage"]["total_bytes"] > 0
    assert "growth" in reply.payload
    assert "retention_preview" in reply.payload


async def test_the_command_says_unavailable_without_a_store() -> None:
    """没有那台机器**就说没有** ✓，**不是崩** ✓。"""

    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=".", health_fn=health)
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CAPACITY_GET.value, payload={})
    )
    assert reply.type == "error"
    assert reply.payload.get("code") == "unavailable"
