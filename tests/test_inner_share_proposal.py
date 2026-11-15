"""她有一句想跟你说（inner-life §6 的「自我分享」那一半，P-40）。

规格 §6：分享要过 relevance / timing / share_policy / privacy / user_burden /
truthfulness 六道检查。这一片把它们拆给各处已有的闸：

- **privacy**：只提**她自己的**私密空间（用户的东西不是她的心事）；
- **truthfulness**：提议里**不带正文**——只说「我有一句想跟你说」；
- **timing / user_burden**：现有的提议闸管（安静时段、冷却、每日额度）；
- **relevance**：她确实有还没说出口的话。

本文件钉住：

1. 有未说的心事 → 产生一条 inner_share 提议，**理由里没有正文**、**载荷里只有 id**；
2. 没有心事 → 不产生；
3. 已经提过的那条不再提（去重）；
4. 一次只提一件；
5. 壳侧：接受这条提议**先分享再落定**（分享才是让那句话离开抽屉的那一步）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest_asyncio
from sqlalchemy import text

from sora.application.life_loop import (
    INNER_SHARE_KIND,
    INNER_SHARE_MAX,
    INNER_SHARE_MIN_AGE_HOURS,
    run_inner_share_producer,
)
from sora.inner.inner_life import InnerLifeStore, add_unfinished_draft_on
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]
COMPOSABLE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"


class _Initiatives:
    """The store surface the producer uses."""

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
    engine = await create_engine(tmp_path / "share.db")
    await apply_migrations(engine)
    yield InnerLifeStore(engine)
    await dispose_engine(engine)


async def _age(inner: InnerLifeStore, thought_id: str, *, hours: float) -> None:
    """Move a thought back in time (the holder is the age gate, P-132)."""

    stamp = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    async with inner._engine.begin() as conn:
        await conn.execute(
            text("UPDATE inner_thoughts SET created_at = :ts WHERE thought_id = :id"),
            {"ts": stamp, "id": thought_id},
        )


async def _old_thought(inner: InnerLifeStore, content: str) -> dict[str, Any]:
    thought = await inner.add_thought(content=content)
    await _age(inner, thought["thought_id"], hours=INNER_SHARE_MIN_AGE_HOURS + 2)
    return thought


async def test_she_proposes_to_tell_you_something(inner: InnerLifeStore) -> None:
    thought = await _old_thought(inner, "我记着一件事")
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 1
    candidate = initiatives.proposed[0]
    assert candidate["kind"] == INNER_SHARE_KIND
    # The REASON says only what is true, and the PAYLOAD carries no text: the
    # line itself still has to leave through the gate.
    assert candidate["reason"] == "我有一句想跟你说"
    assert candidate["payload"] == {"thought_id": thought["thought_id"]}
    assert "我记着一件事" not in str(candidate)


async def test_nothing_to_say_means_nothing_proposed(inner: InnerLifeStore) -> None:
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 0
    assert initiatives.proposed == []


async def test_the_same_thought_is_not_proposed_twice(inner: InnerLifeStore) -> None:
    await _old_thought(inner, "我记着一件事")
    initiatives = _Initiatives()
    await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 0


async def test_a_half_written_draft_is_not_offered(inner: InnerLifeStore) -> None:
    """A draft may not be published as her utterance (inner-life §4.2).

    So offering it would be a proposal that can never be spoken -- a dud. It
    stays in her drawer until she finishes it.
    """
    async with inner._engine.begin() as conn:
        await add_unfinished_draft_on(
            conn,
            actor="companion",
            content="她写下了一半",
            kind="rejected_draft",
        )
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == 0
    assert initiatives.proposed == []


async def test_she_proposes_one_thing_at_a_time(inner: InnerLifeStore) -> None:
    for index in range(3):
        await _old_thought(inner, f"第 {index} 件事")
    initiatives = _Initiatives()
    report = await run_inner_share_producer(
        now=datetime.now(UTC), initiatives=initiatives, inner=inner
    )
    assert report.proposed == INNER_SHARE_MAX == 1


def test_the_shell_shares_before_it_closes_the_proposal() -> None:
    """Accepting her proposal IS what lets the line out of her drawer.

    So the order matters: share first (the line leaves through the gate and
    she says it), then the decision closes the proposal.
    """
    source = (
        ROOT / "shell" / "src" / "admin" / "useAdminInitiatives.ts"
    ).read_text(encoding="utf-8")
    assert 'request("inner.share"' in source
    assert '"initiative.decide"' in source
    assert source.index('request("inner.share"') < source.index('"initiative.decide"'), (
        "share must come first: accepting is what lets the line out"
    )