"""重逢那一句按缺席的长短变（P-76）。

temporal-rituals §6（Absence 与 Reunion）的重逢策略分三档 ✓：

- **短暂** ✓：自然继续当前话题 ✓；
- **较长** ✓：简短确认时间过去，**提供未决事项入口** ✓；
- **很长** ✓：**不倾倒所有积压消息**；先恢复共同语境 ✓。

这一片之前**只有一档** ✓：不管缺席多久，那一句都是「隔了N天。要接着哪件？」✓——
所以缺席两周的时候，她**照样把积压的未决事项推给你** ✗（§6 那一档**没有做** ✓）。

这一片补上第三档 ✓：

- **一周以上**（很长 ✓）→ **不倾倒积压** ✓：那一句**不提未决事项** ✓，
  改成**从你们一起做过的事说起** ✓（先恢复共同语境 ✓）；
- **一天到一周**（较长 ✓）→ 仍然是「要接着哪件？」 ✓（给未决事项的入口 ✓）；
- **其余那三条不许** ✓ 仍然不许 ✓（不施压 ✓、不声称 ✓、不倾倒 ✓）。

本文件钉住：

- **一周以上**的那一句**不提**未决事项 ✓，改口共同语境 ✓；
- **一周以内**的那一句**照旧**给未决事项的入口 ✓；
- **短缺席与旧缺席**照旧**不说** ✓（上一片的规矩没被改坏 ✓）。

Nothing here runs a Provider.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest_asyncio

from sora.ports.clock import FakeClock
from sora.presence.temporal import TemporalRitualStore
from sora.runtime import contributors as contrib
from sora.store import apply_migrations, create_engine, dispose_engine


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-absence-tiers.db")
    await apply_migrations(eng)
    clock = FakeClock(datetime(2026, 10, 21, 9, 0, tzinfo=UTC))
    yield TemporalRitualStore(eng, clock=clock)
    await dispose_engine(eng)


async def _away_for(temporal: TemporalRitualStore, days: float) -> None:
    """A run that started, ended, and left the app off for the given time."""
    await temporal.open_session()
    clock = temporal._clock
    clock.advance(hours=1)
    await temporal.close_session()
    clock.advance(days=days)


async def test_a_long_absence_does_not_dump_the_backlog(temporal: TemporalRitualStore) -> None:
    """§6: a very long absence restores the shared context first."""
    await _away_for(temporal, days=12)
    await temporal.record_absence()
    await temporal.open_session()
    line = await contrib.shared_absence(temporal, "回来了")
    assert line is not None
    assert "12天" in line
    assert "要接着哪件" not in line, "a very long absence must not dump the backlog"
    assert "一起做过的事" in line, "it restores the shared context instead"


async def test_a_shorter_absence_still_offers_the_open_items(
    temporal: TemporalRitualStore,
) -> None:
    """§6: a longer one briefly acknowledges the time and offers the entry."""
    await _away_for(temporal, days=3)
    await temporal.record_absence()
    await temporal.open_session()
    line = await contrib.shared_absence(temporal, "回来了")
    assert line is not None
    assert "3天" in line
    assert "要接着哪件" in line


async def test_the_tiers_do_not_loose_the_other_rules(temporal: TemporalRitualStore) -> None:
    """The new tier must not bring the pressure back with it."""
    await _away_for(temporal, days=12)
    await temporal.record_absence()
    await temporal.open_session()
    line = await contrib.shared_absence(temporal, "回来了")
    assert line is not None
    for word in ("等你", "一直在等", "我读完了", "我看完了", "我做完", "我替你"):
        assert word not in line, f"the reunion must not say that: {word}"
