"""仪式：跳过、放下、继续（P-72）。

temporal-rituals §8：仪式是双方认可、可重复的共同活动；「**仪式必须可以跳过、暂停和修改**」；
「**错过一次不能触发关系惩罚**」。

P-71 补了「她**会问**」那一半 ✓，但它自己写下了两个缺口 ✓：**壳上还没有入口** ✗，以及
**答「不继续了」没有地方接** ✗——所以她可能连着问 ✓，而一个只能做、不能跳、不能放下的仪式
**迟早会被放弃** ✓。

这一片补上那两条：

- **壳**：一张「**你们定过的仪式**」的卡 ✓——能**定一个** ✓，能说「**做过了**」 ✓，能说「**这次
  跳过**」 ✓，能说「**先不做了**」 ✓；
- Core：三条命令 ✓（`temporal.ritual.skip` ✓ / `pause` ✓ / `resume` ✓）——**跳过不是失败** ✓：
  那一次**关掉** ✓、**链继续** ✓、**没有人再问** ✓（temporal-rituals §8 ✓）；
- **放下的仪式不再被问** ✓：它不再是 active 的 ✓，所以**它不在提示里** ✓、也**不在单子上** ✓。

本文件钉住：

- **跳过之后她不再问** ✓；
- **放下之后她不再问** ✓；
- **再拿起来它回来了** ✓；
- **三条命令都能到** ✓；
- 壳上**有那三个按钮** ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.ipc.server import CoreContext, handle_command
from sora.ports.clock import FakeClock
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.runtime import contributors as contrib
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "RitualsCard.vue"
COMPOSABLE = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-ritual-surface.db")
    await apply_migrations(eng)
    clock = FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    yield TemporalRitualStore(eng, clock=clock)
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


async def test_a_skipped_one_is_not_asked_about(temporal: TemporalRitualStore) -> None:
    """Skipping is not failing: she stops asking about it (§8)."""
    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    ritual = await temporal.create_ritual(title="每天早安", first_at=just_now)
    assert await contrib.shared_rituals(temporal, "今天怎么样") is not None

    skipped = await temporal.skip_current(ritual["ritual_id"])
    assert skipped["state"] == "skipped"
    assert await contrib.shared_rituals(temporal, "今天怎么样") is None, (
        "a skipped occurrence is not something to bring up again"
    )


async def test_a_set_down_ritual_is_not_asked_about(temporal: TemporalRitualStore) -> None:
    """Set it down and she stops asking (temporal-rituals §8: pausable)."""
    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    ritual = await temporal.create_ritual(title="每天早安", first_at=just_now)
    assert await temporal.set_ritual_paused(ritual["ritual_id"], True) is True
    assert await contrib.shared_rituals(temporal, "今天怎么样") is None
    assert await temporal.ritual_overview() == [], "a set-down ritual is not on the list"


async def test_picking_it_up_again_brings_it_back(temporal: TemporalRitualStore) -> None:
    """Set down is not a dead end."""
    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    ritual = await temporal.create_ritual(title="每天早安", first_at=just_now)
    await temporal.set_ritual_paused(ritual["ritual_id"], True)
    assert await temporal.set_ritual_paused(ritual["ritual_id"], False) is True
    overview = await temporal.ritual_overview()
    assert [item["title"] for item in overview] == ["每天早安"]
    assert await contrib.shared_rituals(temporal, "今天怎么样") is not None


async def test_the_commands_are_on_the_protocol_and_served(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The person drives it over the real commands."""
    from sora.protocol.messages import CommandType

    assert CommandType.TEMPORAL_RITUAL_SKIP.value == "temporal.ritual.skip"
    assert CommandType.TEMPORAL_RITUAL_PAUSE.value == "temporal.ritual.pause"
    assert CommandType.TEMPORAL_RITUAL_RESUME.value == "temporal.ritual.resume"
    ctx = _ctx(temporal, tmp_path)
    created = await handle_command(
        ctx, Envelope(type="temporal.ritual.create", payload={"title": "每天早安"})
    )
    ritual_id = created.payload["ritual"]["ritual_id"]

    skipped = await handle_command(
        ctx, Envelope(type="temporal.ritual.skip", payload={"ritual_id": ritual_id})
    )
    assert skipped.type == "temporal.state"
    assert skipped.payload["skipped"]["state"] == "skipped"

    paused = await handle_command(
        ctx, Envelope(type="temporal.ritual.pause", payload={"ritual_id": ritual_id})
    )
    assert paused.type == "temporal.state"
    assert paused.payload["paused"] is True
    assert paused.payload["rituals"] == []

    # 搁置的那一件要能被看见：它不在「还在进行」的那份里（她不再追问它），
    # 但读命令另给一份，否则「先不做了」就没有回程。
    listed = await handle_command(ctx, Envelope(type="temporal.ritual.list", payload={}))
    assert listed.payload["rituals"] == []
    assert [row["title"] for row in listed.payload["paused"]] == ["每天早安"]

    resumed = await handle_command(
        ctx, Envelope(type="temporal.ritual.resume", payload={"ritual_id": ritual_id})
    )
    assert resumed.type == "temporal.state"
    assert resumed.payload["resumed"] is True
    assert [item["title"] for item in resumed.payload["rituals"]] == ["每天早安"]
    back = await handle_command(ctx, Envelope(type="temporal.ritual.list", payload={}))
    assert back.payload["paused"] == []


async def test_pausing_a_ritual_that_is_gone_says_so(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """点一条已经不存在的仪式：要回一句「不在清单里」，不能静默当成按下了。"""

    ctx = _ctx(temporal, tmp_path)
    for command in ("temporal.ritual.pause", "temporal.ritual.resume"):
        reply = await handle_command(
            ctx, Envelope(type=command, payload={"ritual_id": "no-such-ritual"})
        )
        assert reply.type == "error", command
        assert reply.payload["code"] == "invalid_request"
        assert "不在清单里" in reply.payload["message"]

async def test_confirming_the_same_occurrence_twice_queues_one_next(
    temporal: TemporalRitualStore,
) -> None:
    """连点两下「做过了」：第二次是空操作，不能把下一次排成两份。"""

    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    await temporal.create_ritual(title="每天早安", first_at=just_now)
    pending = (await temporal.ritual_overview())[0]["occurrence_id"]
    assert isinstance(pending, str) and pending

    first = await temporal.confirm_occurrence(pending, note="")
    assert first["state"] == "completed"
    after_first = await temporal.ritual_overview()
    assert [row["state"] for row in after_first] == ["pending"]
    next_once = after_first[0]["occurrence_id"]

    again = await temporal.confirm_occurrence(pending, note="")
    assert again["state"] == "not_pending"
    after_second = await temporal.ritual_overview()
    assert after_second[0]["occurrence_id"] == next_once, "第二次点击又排了一条"

async def test_a_long_absence_marks_one_missed_and_queues_one_next(
    temporal: TemporalRitualStore,
) -> None:
    """离开几天回来：只记一次错过、只排下一次；再扫一遍什么都不变。"""

    long_ago = (temporal._clock.now() - timedelta(days=5)).isoformat()
    await temporal.create_ritual(title="每天早安", first_at=long_ago)

    first = await temporal.reconcile_missed()
    assert len(first) == 1
    overview = await temporal.ritual_overview()
    assert len(overview) == 1
    assert overview[0]["state"] == "pending"
    assert overview[0]["due"] is False, "排的下一次要在将来，否则下次开机又记一次"

    again = await temporal.reconcile_missed()
    assert again == [], "第二遍不该再记一次错过"
    assert len(await temporal.ritual_overview()) == 1, "第二遍不该再排一条"

def test_the_card_offers_them() -> None:
    """A card you can only do is a card you can only break."""
    card = CARD.read_text(encoding="utf-8")
    assert 'data-testid="temporal-ritual-add"' in card
    assert 'data-testid="temporal-ritual-confirm"' in card
    assert 'data-testid="temporal-ritual-skip"' in card
    assert 'data-testid="temporal-ritual-pause"' in card
    assert 'data-testid="temporal-ritual-resume"' in card
    assert 'data-testid="temporal-ritual-paused-list"' in card
    assert "这次跳过" in card
    assert "已搁置" in card and "继续" in card
    composable = COMPOSABLE.read_text(encoding="utf-8")
    assert "temporal.ritual.create" in composable
    assert "temporal.ritual.skip" in composable
    assert "temporal.ritual.pause" in composable
    assert "temporal.ritual.resume" in composable
    assert "pausedRituals" in composable, "搁置的那份没有读回来"
    app = (REPO / "shell" / "src" / "App.vue").read_text(encoding="utf-8")
    assert ':resume="resumeRitual"' in app, "卡片拿到了继续的按钮函数吗"
    assert ':paused="pausedRituals"' in app

def test_a_failed_ritual_read_keeps_the_lists_and_says_so() -> None:
    """读失败不能把两张清单清空，也不能沉默：清空看起来就是「一个仪式都没有」。"""

    source = COMPOSABLE.read_text(encoding="utf-8")
    start = source.index("async function refreshRituals")
    end = source.index("async function ", start + 1)
    block = source[start:end]
    assert "rituals.value = []" not in block, "读失败把仪式清单清空了"
    assert "pausedRituals.value = []" not in block, "读失败把放下的清单清空了"
    assert "仪式清单没能读出来" in block, "读失败没有任何提示"

def test_a_failed_landmark_read_keeps_the_list_and_says_so() -> None:
    """地标清单读失败要保留上一份，并把失败交给卡片上已有的错误位（`landmarkError`）。"""

    source = COMPOSABLE.read_text(encoding="utf-8")
    start = source.index("async function refreshLandmarks")
    end = source.index("async function ", start + 1)
    block = source[start:end]
    assert "landmarks.value = []" not in block, "读失败把地标清单清空了"
    assert "一起经过的那些没能读出来" in block, "读失败没有任何提示"
    app = (REPO / "shell" / "src" / "App.vue").read_text(encoding="utf-8")
    assert 'LandmarksCard' in app and ':error="landmarkError"' in app, (
        "这张卡没有接收错误的位置，提示没地方显示"
    )