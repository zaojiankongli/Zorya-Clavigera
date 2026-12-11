"""收起来：你拿回来的那件事，她也不能再提（P-70）。

temporal-rituals §7：「两个人一起经历过的事」。

P-69 补了「**你记得下**」那一半 ✓（壳上那张卡能记一条 ✓）。但那张卡**只进不出** ✓——
记错了的一行、或者本来就不该在那儿的一行，**没有路可以拿回来** ✗。梗那张卡有「收起来」✓，
这一张没有 ✗。

这一片补上「**拿得回来**」那一半：

- Core：一条 `temporal.landmark.remove` ✓（存根里本来没有这条路 ✓——只有 add 与 list ✓）；
- **真删** ✓，不是软标记 ✓（表里没有 status 列 ✓）——「拿回来」要意味着「它没了」✓，
  而不是「它被藏起来了」✓；
- **她也不能再提** ✓：提示读的是同一批行 ✓，行没了 → 提示里就没有了 ✓（这一条是这一片
  真正的重点 ✓——一个她还能提起的「你拿回来的那件事」，等于没拿回来 ✓）。

本文件钉住：

- 拿回来 → 那一行**真的没了** ✓；
- 拿回来 → **她接不到了** ✓（提示里不再有它 ✓）；
- 拿一个**不存在的** → **不炸** ✓（回一个「没删掉」 ✓）；
- 命令在协议上、也有 handler ✓（不是只有壳在发 ✓）；
- 壳上**有那个按钮** ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.ipc.server import CoreContext, handle_command
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.runtime import contributors as contrib
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "LandmarksCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-remove.db")
    await apply_migrations(eng)
    yield TemporalRitualStore(eng)
    await dispose_engine(eng)


def _ctx(temporal: TemporalRitualStore, tmp_path: Path) -> CoreContext:
    async def health() -> bool:
        return True

    return CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        temporal=temporal,
    )


async def test_taking_one_back_removes_the_row(temporal: TemporalRitualStore) -> None:
    """Take it back means it is gone -- not hidden somewhere."""
    row = await temporal.record_landmark(label="第一次一起完成引导", kind="milestone")
    assert [item["landmark_id"] for item in await temporal.list_landmarks()] == [row["landmark_id"]]

    assert await temporal.remove_landmark(row["landmark_id"]) is True
    assert await temporal.list_landmarks() == []


async def test_she_cannot_reach_it_any_more(temporal: TemporalRitualStore) -> None:
    """The prompt reads the same rows -- so a taken-back one leaves it too."""
    row = await temporal.record_landmark(label="第一次一起完成引导", kind="milestone")
    before = await contrib.shared_landmarks(temporal, "还记得第一次一起完成引导那天吗？")
    assert before is not None and "第一次一起完成引导" in before

    await temporal.remove_landmark(row["landmark_id"])
    after = await contrib.shared_landmarks(temporal, "还记得第一次一起完成引导那天吗？")
    assert after is None, "a landmark the person took back must leave the prompt"


async def test_taking_back_something_that_is_not_there_does_not_crash(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The command must answer, not blow up."""
    ctx = _ctx(temporal, tmp_path)
    reply = await handle_command(
        ctx, Envelope(type="temporal.landmark.remove", payload={"landmark_id": "nope"})
    )
    assert reply.type == "temporal.state"
    assert reply.payload["removed"] is False
    assert reply.payload["landmarks"] == []


async def test_the_command_is_on_the_protocol_and_served(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The person removes it over the real command, not a private path."""
    from sora.protocol.messages import CommandType

    assert CommandType.TEMPORAL_LANDMARK_REMOVE.value == "temporal.landmark.remove"
    ctx = _ctx(temporal, tmp_path)
    await handle_command(
        ctx, Envelope(type="temporal.landmark.add", payload={"label": "第一次一起完成引导"})
    )
    listed = await handle_command(ctx, Envelope(type="temporal.landmark.list", payload={}))
    landmark = listed.payload["landmarks"][0]

    reply = await handle_command(
        ctx,
        Envelope(
            type="temporal.landmark.remove",
            payload={"landmark_id": landmark["landmark_id"]},
        ),
    )
    assert reply.type == "temporal.state"
    assert reply.payload["removed"] is True
    assert reply.payload["landmarks"] == []


def test_the_card_offers_it() -> None:
    """A card that can only add is a card you can never undo."""
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="temporal-landmark-remove"' in card
    assert "收起来" in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "temporal.landmark.remove" in composable
