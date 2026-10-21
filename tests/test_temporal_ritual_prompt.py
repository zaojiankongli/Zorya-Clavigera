"""仪式：你们定过的那件事，她会问——问，不是怪（P-71）。

temporal-rituals §8：仪式是双方认可、可重复的共同活动；§15：「错过仪式后询问是否继续，
不责备」；§13：把「错过仪式导致关系扣分」列为**要避免的失败模式**。

C3（2026-09-17）把 ritual 的存根做出来了 ✓（`create_ritual` ✓ / `schedule_occurrence` ✓ /
`confirm_occurrence` ✓ / `reconcile_missed` ✓）——但**没有人排过班** ✓：除了测试以外，
没有任何东西给一个仪式安排过发生的那一刻 ✓，所以它**永远不会到点** ✓；也**没有人读过** ✓
（没有命令 ✓）；也**没有人问过她** ✓（提示里没有这一步 ✓）。

这一片把三条路接起来：

- **排班** ✓：定一个仪式 → 它**有第一个时刻** ✓（§8：可重复的共同活动 ✓）；做掉一次 →
  **下一个已经排上** ✓；错过一次 → **下一个也排上了** ✓（错过**不结束**这个仪式 ✓，§8/§13 ✓）。
- **读面** ✓：三条命令（`temporal.ritual.list` ✓ / `create` ✓ / `confirm` ✓）——**用命令能到** ✓，
  不是只有测试写得进去 ✓。
- **问面** ✓：提示里多一行 ✓——到点了**问要不要现在做** ✓，过了宽限**问还要不要继续** ✓。

**不责备**是这一片的重点 ✓：那一行**不说什么** ✓（从不说你错过了什么 ✓、不数 ✓、不讨道歉 ✓），
**只问一句** ✓，答案留给你 ✓。§15 要的正是这个 ✓。

**「迟多久算迟」只有一个答案** ✓：时钟端口的 `DUE_GRACE` ✓（一天 ✓）——boot 时的清扫与提示
用**同一个**宽限 ✓，否则同一次 occurrence 会被说成两回事 ✓。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest_asyncio

from sora.ipc.server import CoreContext, handle_command
from sora.ports.clock import DUE_GRACE, FakeClock
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.runtime import contributors as contrib
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "core" / "src" / "sora" / "runtime" / "prompt.py"
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"

# Words that would turn a question into an accusation (temporal-rituals §13).
BLAME = ("错过", "对不起", "抱歉", "失约", "你没", "欠", "失败", "怪", "问题不大")


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-ritual.db")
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


async def test_a_ritual_gets_a_first_moment(temporal: TemporalRitualStore) -> None:
    """A ritual with no moment is not a ritual yet (temporal-rituals §8)."""
    ritual = await temporal.create_ritual(title="每天早安")
    assert ritual["occurrence_id"]
    overview = await temporal.ritual_overview()
    assert len(overview) == 1
    assert overview[0]["scheduled_for"] > temporal._clock.now().isoformat()


async def test_the_chain_continues_after_a_confirmation(temporal: TemporalRitualStore) -> None:
    """Doing one does not end the ritual (§8)."""
    ritual = await temporal.create_ritual(title="每天早安")
    done = await temporal.confirm_occurrence(ritual["occurrence_id"])
    assert done["state"] == "completed"
    overview = await temporal.ritual_overview()
    assert overview[0]["occurrence_id"] != ritual["occurrence_id"], "the next one is queued"


async def test_the_chain_continues_after_a_miss(temporal: TemporalRitualStore) -> None:
    """Missing one does not end the ritual either (§8/§13)."""
    ritual = await temporal.create_ritual(title="每天早安")
    long_gone = (temporal._clock.now() - DUE_GRACE - timedelta(days=1)).isoformat()
    await temporal.schedule_occurrence(ritual["ritual_id"], scheduled_for=long_gone)
    missed = await temporal.reconcile_missed()
    assert missed, "a moment past the grace is missed"
    overview = await temporal.ritual_overview()
    assert overview[0]["occurrence_id"] is not None, "the next one is still queued"


async def test_a_due_ritual_is_asked_about(temporal: TemporalRitualStore) -> None:
    """The moment came: she asks whether to do it now."""
    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    await temporal.create_ritual(title="每天早安", first_at=just_now)
    line = await contrib.shared_rituals(temporal, "今天怎么样")
    assert line is not None
    assert "每天早安" in line
    assert "要现在做吗" in line


async def test_a_missed_ritual_is_asked_whether_to_continue(temporal: TemporalRitualStore) -> None:
    """§15: after missing one, ask whether to continue -- and do not blame."""
    long_gone = (temporal._clock.now() - DUE_GRACE - timedelta(days=1)).isoformat()
    await temporal.create_ritual(title="每天早安", first_at=long_gone)
    line = await contrib.shared_rituals(temporal, "今天怎么样")
    assert line is not None
    assert "每天早安" in line
    assert "还要继续吗" in line


async def test_the_ask_never_blames(temporal: TemporalRitualStore) -> None:
    """§13: missing a ritual must not become a debt."""
    just_now = (temporal._clock.now() - timedelta(hours=1)).isoformat()
    long_gone = (temporal._clock.now() - DUE_GRACE - timedelta(days=1)).isoformat()
    await temporal.create_ritual(title="每天早安", first_at=just_now)
    await temporal.create_ritual(title="每周复盘", first_at=long_gone, schedule_hint="weekly")
    line = await contrib.shared_rituals(temporal, "今天怎么样")
    assert line is not None
    for word in BLAME:
        assert word not in line, f"the ask must not blame: {word}"
    assert "要现在做吗" in line and "还要继续吗" in line


async def test_a_quiet_day_adds_no_line(temporal: TemporalRitualStore) -> None:
    """Nothing due, nothing missed: no line (the quiet discipline)."""
    assert await contrib.shared_rituals(None, "今天怎么样") is None
    assert await contrib.shared_rituals(temporal, "今天怎么样") is None
    await temporal.create_ritual(title="每天早安")
    assert await contrib.shared_rituals(temporal, "今天怎么样") is None, (
        "a ritual whose moment has not come is not a reason to speak"
    )


async def test_the_commands_are_on_the_protocol_and_served(
    temporal: TemporalRitualStore, tmp_path: Path
) -> None:
    """The person agrees on one, reads it, and says it happened."""
    from sora.protocol.messages import CommandType

    assert CommandType.TEMPORAL_RITUAL_LIST.value == "temporal.ritual.list"
    ctx = _ctx(temporal, tmp_path)
    created = await handle_command(
        ctx, Envelope(type="temporal.ritual.create", payload={"title": "每天早安"})
    )
    assert created.type == "temporal.state"
    assert created.payload["ritual"]["title"] == "每天早安"

    listed = await handle_command(ctx, Envelope(type="temporal.ritual.list", payload={}))
    assert listed.type == "temporal.state"
    assert [item["title"] for item in listed.payload["rituals"]] == ["每天早安"]

    ritual_id = created.payload["ritual"]["ritual_id"]
    confirmed = await handle_command(
        ctx,
        Envelope(type="temporal.ritual.confirm", payload={"ritual_id": ritual_id}),
    )
    assert confirmed.type == "temporal.state"
    assert confirmed.payload["confirmed"]["state"] == "completed"


def test_the_prompt_assembly_knows_the_step() -> None:
    """A registered step with no handler fails the assembly -- so it must be there."""
    source = PROMPT.read_text(encoding="utf-8")
    assert '"temporal.rituals"' in source
    runs = RUNS.read_text(encoding="utf-8")
    assert '"temporal.rituals": lambda text: _c.shared_rituals' in runs
