"""问过的记得住，说过不的就不再问（P-205）。

P-204 的生产者只用 `open` 去重，于是**决定过的问题过一会儿就会被再问一次**
——那一轮的边界里写着这件事。这一片给它一段记忆，而且**两种决定不一样**：
这一片给它一段记忆，而且**两种决定不一样**：

- **`dropped`（先不问）是终局**：同一句话不再出现。
  人不该为了同一件事被反复打扰；
- **`asked`（问过了）只是「安静一阵」**：`REASK_DAYS = 7` 之后，
  如果那件事**还悬着**（目标还暂停着），
  它会重新被问——**一个月没动静的松线头，值得再提一次**。

读失败时保守：拿不到决定历史就**什么都不加**（宁可少问一次，也不要重复问）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sora.presence.curiosity import CuriosityStore
from sora.presence.curiosity_producer import PAUSE_DAYS, REASK_DAYS, CuriosityProducer
from sora.store import apply_migrations, create_engine, dispose_engine


class _Clock:
    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now


class _Goals:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    async def list_goals(self, *, status: str | None = "active"):
        return [row for row in self.rows if status is None or row.get("status") == status]


class _Broken:
    async def list_goals(self, **_kwargs):
        raise RuntimeError("db hiccup")


async def _setup(tmp_path, *, decided_ago_days: float | None, ask: bool, paused_days: float):
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    now = datetime(2026, 10, 26, 9, 0, tzinfo=UTC)
    paused = (now - timedelta(days=paused_days)).isoformat()
    goals = _Goals(
        [
            {
                "goal_id": "g1",
                "title": "给阳台做一份换盆计划",
                "status": "paused",
                "updated_at": paused,
            }
        ]
    )
    question = "「给阳台做一份换盆计划」要不要接着做？"
    if decided_ago_days is not None:
        row = await store.add(text_=question, source="derived:goal_paused", origin_kind="her")
        assert await store.decide(row["id"], ask=ask) is not None
        # Rewrite decided_at so the test controls the age of the decision.
        from sqlalchemy import text as sql_text

        async with engine.begin() as conn:
            await conn.execute(
                sql_text("UPDATE companion_curiosity SET decided_at = :when WHERE id = :id"),
                {
                    "when": (now - timedelta(days=decided_ago_days)).isoformat(),
                    "id": row["id"],
                },
            )
    producer = CuriosityProducer(store, goals=goals, clock=_Clock(now))
    return store, producer, question, engine


async def test_a_dropped_question_is_never_asked_again(tmp_path) -> None:
    store, producer, question, engine = await _setup(
        tmp_path, decided_ago_days=30, ask=False, paused_days=PAUSE_DAYS + 3
    )
    assert await producer.sweep() == [], "the person said not now -- that is final"
    assert await store.count_open() == 0
    await dispose_engine(engine)


async def test_a_recently_asked_question_stays_quiet(tmp_path) -> None:
    store, producer, question, engine = await _setup(
        tmp_path, decided_ago_days=1, ask=True, paused_days=PAUSE_DAYS + 3
    )
    assert await producer.sweep() == []
    assert await store.count_open() == 0
    await dispose_engine(engine)


async def test_an_old_question_is_raised_again(tmp_path) -> None:
    store, producer, question, engine = await _setup(
        tmp_path, decided_ago_days=REASK_DAYS + 1, ask=True, paused_days=PAUSE_DAYS + 3
    )
    added = await producer.sweep()
    assert len(added) == 1
    assert added[0]["text"] == question, "the same loose end, raised again after the quiet period"
    await dispose_engine(engine)


async def test_an_open_question_is_not_duplicated(tmp_path) -> None:
    store, producer, question, engine = await _setup(
        tmp_path, decided_ago_days=None, ask=True, paused_days=PAUSE_DAYS + 3
    )
    assert len(await producer.sweep()) == 1
    assert await producer.sweep() == []
    assert await store.count_open() == 1
    await dispose_engine(engine)


async def test_a_failed_history_read_keeps_the_sweep_conservative(tmp_path) -> None:
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()

    class _NoHistory(CuriosityStore):
        async def list_decided(self, limit: int = 200):
            raise RuntimeError("db hiccup")

    shadow = _NoHistory(engine)
    now = datetime(2026, 10, 26, 9, 0, tzinfo=UTC)
    goals = _Goals(
        [
            {
                "goal_id": "g1",
                "title": "会重复的计划",
                "status": "paused",
                "updated_at": (now - timedelta(days=PAUSE_DAYS + 2)).isoformat(),
            }
        ]
    )
    producer = CuriosityProducer(shadow, goals=goals, clock=_Clock(now))
    assert await producer.sweep() == [], (
        "without the decided history the producer stays conservative -- better to ask"
        " nothing than to ask twice"
    )
    await dispose_engine(engine)


async def test_a_failing_goals_read_still_asks_nothing(tmp_path) -> None:
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    producer = CuriosityProducer(
        store, goals=_Broken(), clock=_Clock(datetime(2026, 10, 26, 9, 0, tzinfo=UTC))
    )
    assert await producer.sweep() == []
    await dispose_engine(engine)