"""「她今天」的「还有 N 条」要按**总数**算，不是按卡片拿到的那一段（P-187）。

P-157/P-158 给「她今天」加了「还有 N 条」与展开。可这两条都建立在一个**错的输入**上：

- Core 的 `life_status` 只把 `today` 截到 **4 条**发给壳；
- 壳的 `moreToday = len(today) - 3`，于是**一天有十条时，「还有」只有 1**。

**这不是显示问题，是读数问题**：界面在用一个**被截断的列表**去回答「还有多少」。

这一片的三件事：

- **Core**：`LifeDayStore.count_today()`（真的 `COUNT(*)`），并在 `life_status` 里发 `today_total`；
- `today` 的读取上限从 4 提到 **20**（卡片最多展示这么多；更早的仍在总数里）；
- **壳**：`moreToday` 改成 `today_total - 3`，「收起」的判据改成**实际加载条数**（`todayLoaded`）。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest_asyncio

from sora.presence.life_day import LifeDayStore
from sora.store import apply_migrations, create_engine, dispose_engine

NOW = datetime(2026, 10, 25, 12, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def engine(tmp_path):
    eng = await create_engine(tmp_path / "life-day.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_the_count_is_the_whole_day(tmp_path) -> None:
    engine = await create_engine(tmp_path / "day.db")
    await apply_migrations(engine)
    store = LifeDayStore(engine)
    for index in range(10):
        await store.append(
            kind="step_completed",
            summary=f"第 {index} 件事",
            origin="user",
        )
    rows = await store.today(limit=4)
    assert len(rows) == 4
    assert await store.count_today() == 10, (
        "the count must ignore the read limit -- it is what 「还有 N 条」 is built on"
    )
    await dispose_engine(engine)


async def test_the_status_payload_carries_the_true_total() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    handler = (root / "core" / "src" / "sora" / "ipc" / "handlers" / "life.py").read_text(
        encoding="utf-8"
    )
    assert 'status["today_total"] = await ctx.life_day.count_today(now)' in handler
    assert "limit=20" in handler, (
        "the card can show more than four; the total still carries the rest"
    )


def test_the_card_computes_the_remainder_from_the_total() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    card = (root / "shell" / "src" / "components" / "CompanionLifeCard.vue").read_text(
        encoding="utf-8"
    )
    assert "today_total" in card
    assert "(life.value?.today?.length ?? 0) - 3" not in card, (
        "the remainder must not be computed from the truncated slice"
    )
    assert "const todayLoaded = computed" in card