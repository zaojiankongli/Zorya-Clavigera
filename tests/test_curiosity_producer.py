"""生产者真的会想（P-204）。

P-203 建了队列、三种状态、三条命令与一个读面，**但生产者是空的**：没有任何东西会往里放一条。
这一片把它补上——而且**不编造**：每条问题都是**对一行已经存在的数据**做模板。

两条规则让它是诚实的：

- **不重复**：文本已经在队列里的不再加，所以每隔几分钟跑一次的 sweep 不会堆出同一句话；
- **没有行就没有问题**：没有暂停很久的目标、没有错过的仪式，sweep 就什么都不加——
  **空队列的意思是「她没什么要问」，不是「生产者没跑」**。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sora.presence.curiosity import CuriosityStore
from sora.presence.curiosity_producer import PAUSE_DAYS, CuriosityProducer
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 26, 9, 0, tzinfo=UTC)


class _Clock:
    def now(self) -> datetime:
        return NOW


class _Goals:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    async def list_goals(self, *, status: str | None = "active"):
        return [row for row in self.rows if status is None or row.get("status") == status]


class _Rituals:
    def __init__(self, rows: list[dict]) -> None:
        self.rows = rows

    async def ritual_overview(self):
        return self.rows


async def _curiosity(tmp_path):
    engine = await create_engine(tmp_path / "curiosity.db")
    await apply_migrations(engine)
    store = CuriosityStore(engine)
    await store.ensure_schema()
    return store, engine


async def test_a_long_pause_becomes_a_question(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)
    old = (NOW - timedelta(days=PAUSE_DAYS + 1)).isoformat()
    goals = _Goals(
        [{"goal_id": "g1", "title": "给阳台做一份换盆计划", "status": "paused", "updated_at": old}]
    )
    producer = CuriosityProducer(store, goals=goals, clock=_Clock())

    added = await producer.sweep()
    assert len(added) == 1
    assert "换盆计划" in added[0]["text"]
    assert added[0]["source"] == "derived:goal_paused"
    await dispose_engine(engine)


async def test_a_recent_pause_is_left_alone(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)
    fresh = (NOW - timedelta(hours=3)).isoformat()
    goals = _Goals(
        [{"goal_id": "g1", "title": "还热乎的计划", "status": "paused", "updated_at": fresh}]
    )
    producer = CuriosityProducer(store, goals=goals, clock=_Clock())
    assert await producer.sweep() == [], (
        "a pause from this morning is still a conversation, not a loose end"
    )
    await dispose_engine(engine)


async def test_a_missed_ritual_becomes_an_offer_not_a_debt(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)
    rituals = _Rituals([{"title": "每天早安", "missed": True}])
    producer = CuriosityProducer(store, rituals=rituals, clock=_Clock())
    added = await producer.sweep()
    assert len(added) == 1
    assert added[0]["source"] == "derived:ritual_missed"
    assert "挪个时间" in added[0]["text"], "§13: a missed ritual is a fact, never a reproach"
    await dispose_engine(engine)


async def test_a_second_sweep_adds_nothing(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)
    goals = _Goals(
        [{"goal_id": "g1", "title": "同一件事", "status": "paused", "updated_at": NOW.isoformat()}]
    )
    producer = CuriosityProducer(store, goals=goals, clock=_Clock())
    assert await producer.sweep() == [], "a fresh pause is not old enough yet"
    old = (NOW - timedelta(days=PAUSE_DAYS + 5)).isoformat()
    goals.rows[0]["updated_at"] = old
    first = await producer.sweep()
    second = await producer.sweep()
    assert len(first) == 1
    assert second == [], "the same question must not pile up on every sweep"
    assert await store.count_open() == 1
    await dispose_engine(engine)


async def test_nothing_to_derive_adds_nothing(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)
    producer = CuriosityProducer(store, goals=_Goals([]), rituals=_Rituals([]), clock=_Clock())
    assert await producer.sweep() == []
    assert await store.count_open() == 0
    await dispose_engine(engine)


async def test_a_failing_read_is_not_a_question(tmp_path) -> None:
    store, engine = await _curiosity(tmp_path)

    class _Broken:
        async def list_goals(self, **_kwargs):
            raise RuntimeError("db hiccup")

    producer = CuriosityProducer(store, goals=_Broken(), clock=_Clock())
    assert await producer.sweep() == [], "a read failure must not become an invented question"
    await dispose_engine(engine)


async def test_the_command_is_dispatched() -> None:
    from sora.ipc.handlers.life import HANDLERS, curiosity_sweep
    from sora.protocol.messages import CommandType

    assert CommandType.CURIOSITY_SWEEP.value == "curiosity.sweep"
    assert HANDLERS[CommandType.CURIOSITY_SWEEP] is curiosity_sweep