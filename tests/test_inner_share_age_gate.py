"""「她压了多久」——刚记下的心事不算压着（P-132 / 路线图 P-40 的未做项）。

P-40 让她的私密空间里那句「我先记一下」能被提出来 ✓，可它**没有时间闸** ✗：
一条十分钟前刚记下的心事，下一拍心跳就来提「我有一句想跟你说」✗——那不是压着，
是倒出来 ✗。

这一片只加一道闸 ✓：`INNER_SHARE_MIN_AGE_HOURS = 6` ✓。比它新的（或者读不出年龄的）
那条**继续躺在抽屉里** ✓，等它够岁数了，后面的心跳再考虑 ✓；旧的那条优先的纪律不变 ✓。

本文件钉住：

- 十分钟前记下的 → **不提** ✓（负对照：删掉闸就会提 ✓）；
- 放够 6 小时以上 → 提 ✓，理由与载荷形状不变（正文仍不出闸 ✓）；
- 旧 + 新混在一起 → 提**旧的那条** ✓（闸是逐条判的，不是"有旧的就全放行" ✓）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio
from sqlalchemy import text

from sora.application.life_loop import (
    INNER_SHARE_KIND,
    INNER_SHARE_MIN_AGE_HOURS,
    run_inner_share_producer,
)
from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine


class _Initiatives:
    def __init__(self) -> None:
        self.proposed: list[dict] = []
        self.payloads: list[dict] = []

    async def candidate_payloads(self, kind: str) -> list[dict]:
        return [p for p in self.payloads if p.get("kind") == kind]

    async def propose(self, *, kind, reason, payload, now, **kwargs) -> dict:
        candidate = {
            "candidate_id": f"c{len(self.proposed) + 1}",
            "kind": kind,
            "reason": reason,
            "payload": payload,
        }
        self.proposed.append(candidate)
        self.payloads.append({"kind": kind, **payload})
        return candidate


@pytest_asyncio.fixture
async def inner(tmp_path: Path):
    engine = await create_engine(tmp_path / "share-age.db")
    await apply_migrations(engine)
    yield InnerLifeStore(engine)
    await dispose_engine(engine)


async def _age(inner: InnerLifeStore, thought_id: str, *, hours: float) -> None:
    stamp = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    async with inner._engine.begin() as conn:
        await conn.execute(
            text("UPDATE inner_thoughts SET created_at = :ts WHERE thought_id = :id"),
            {"ts": stamp, "id": thought_id},
        )


async def test_a_thought_from_ten_minutes_ago_is_not_proposed(
    inner: InnerLifeStore,
) -> None:
    thought = await inner.add_thought(content="刚想到的一句话")
    await _age(inner, thought["thought_id"], hours=1 / 6)
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 0, (
        "a thought held for ten minutes was offered as something she has been"
        " keeping -- the age gate is the point"
    )
    assert initiatives.proposed == []


async def test_a_thought_held_long_enough_is_proposed(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="我记着一件事")
    await _age(inner, thought["thought_id"], hours=INNER_SHARE_MIN_AGE_HOURS + 1)
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 1
    candidate = initiatives.proposed[0]
    assert candidate["kind"] == INNER_SHARE_KIND
    assert candidate["payload"] == {"thought_id": thought["thought_id"]}
    assert "我记着一件事" not in str(candidate), "the text still leaves only via the gate"


async def test_the_gate_is_per_thought_not_per_batch(inner: InnerLifeStore) -> None:
    """One old thought does not make a fresh one proposable."""

    old = await inner.add_thought(content="压了很久的那句")
    await _age(inner, old["thought_id"], hours=INNER_SHARE_MIN_AGE_HOURS + 2)
    await inner.add_thought(content="刚刚才想到的")
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 1
    assert initiatives.proposed[0]["payload"] == {"thought_id": old["thought_id"]}


def test_the_gate_is_a_declared_constant() -> None:
    assert INNER_SHARE_MIN_AGE_HOURS == 6

async def test_the_threshold_knob_lets_a_journey_reach_the_accept_path(
    inner: InnerLifeStore,
) -> None:
    """P-143: the browser journey cannot wait six hours, so the gate is tunable.

    The DEFAULT stays the product rule (asserted just above); the knob exists for
    the same reason SORA_PACING=off does -- a journey that had to wait six hours
    would never run.
    """

    thought = await inner.add_thought(content="刚想到的一句话")
    await _age(inner, thought["thought_id"], hours=0)
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC),
        initiatives=initiatives,
        inner=inner,
        min_age_hours=0,
    )
    assert report.proposed == 1
    assert initiatives.proposed


def test_the_config_default_is_the_declared_six_hours(monkeypatch) -> None:
    from sora.config import inner_share_min_age_hours

    monkeypatch.delenv("SORA_INNER_SHARE_MIN_AGE_HOURS", raising=False)
    assert inner_share_min_age_hours() == float(INNER_SHARE_MIN_AGE_HOURS)
    monkeypatch.setenv("SORA_INNER_SHARE_MIN_AGE_HOURS", "0")
    assert inner_share_min_age_hours() == 0.0
    monkeypatch.setenv("SORA_INNER_SHARE_MIN_AGE_HOURS", "not-a-number")
    assert inner_share_min_age_hours() == float(INNER_SHARE_MIN_AGE_HOURS)