"""周期不许被悄悄改成「每天」（P-84）。

P-83 那一层把「多久来一次」写到了卡上 ✓，但当时**只有两个词** ✓（每天 ✓ / 每周 ✓）——**别的周期**
（比如「每月」✓）**会落回「每天」** ✗。

那不只是显示的事 ✓：存根里那个周期只有两个分支 ✓（每天 ✓ / 每周 ✓），**其余一律按每天算** ✓——
于是**一个「每月」的仪式会每天来一次** ✗，而卡上还**写着「每天」** ✗✗。

这一片：

- **Core 拒绝不认识的周期** ✓（`create_ritual` ✓ → 命令回一个清楚的错 ✓），**不再悄悄按每天算** ✓；
- **卡上照实写** ✓：不认识的那个周期**就写它自己** ✓，**不写成「每天」** ✓。

本文件钉住：

- **不认识的周期被拒绝** ✓（命令层回 `invalid_request` ✓）；
- **认识的周期都收** ✓（每天 ✓ / 每周 ✓ / week ✓ / 每周 ✓）；
- **卡上照实写** ✓（不认识的**不落回「每天」** ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.ipc.server import CoreContext, handle_command
from sora.presence.temporal import TemporalRitualStore
from sora.protocol.messages import Envelope
from sora.store import apply_migrations, create_engine, dispose_engine

REPO = Path(__file__).resolve().parents[1]
CARD = REPO / "shell" / "src" / "components" / "RitualsCard.vue"


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "cadence.db")
    await apply_migrations(eng)
    yield eng, tmp_path
    await dispose_engine(eng)


async def test_an_unknown_cadence_is_refused(engine) -> None:
    """Otherwise a monthly ritual would come round every single day."""
    eng, _ = engine
    store = TemporalRitualStore(eng)
    try:
        await store.create_ritual(title="每月复盘", schedule_hint="monthly")
    except ValueError as exc:
        assert "monthly" in str(exc)
    else:  # pragma: no cover - the refusal must fire
        raise AssertionError("an unknown cadence must not be accepted")


async def test_the_known_cadences_are_accepted(engine) -> None:
    """daily and weekly (and the two scripts of week) are what we mean."""
    eng, _ = engine
    store = TemporalRitualStore(eng)
    for hint in ("daily", "weekly", "week", "每周"):
        ritual = await store.create_ritual(title="一个仪式", schedule_hint=hint)
        assert ritual["schedule_hint"] == hint


async def test_the_command_answers_instead_of_crashing(engine) -> None:
    """A public command must refuse clearly, not blow up."""
    eng, tmp_path = engine

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token="t",
        data_dir=str(tmp_path),
        health_fn=health,
        temporal=TemporalRitualStore(eng),
    )
    reply = await handle_command(
        ctx,
        Envelope(
            type="temporal.ritual.create",
            payload={"title": "每月复盘", "schedule_hint": "monthly"},
        ),
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "invalid_request"


def test_the_card_does_not_call_an_unknown_cadence_daily() -> None:
    """Saying 每天 about something that is not every day is a lie."""
    card = CARD.read_text(encoding="utf-8")
    assert "return hint" in card, "an unknown cadence is shown as itself"
