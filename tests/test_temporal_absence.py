"""缺席与重逢（第一段）：她知道你不在的那几天（P-74）。

temporal-rituals §5（离线与恢复）：「**计算 operational gap**」 ✓；「**生成 ReunionContext，而不是
自动生成情绪**」 ✓。§6（Absence 与 Reunion）：「缺席长度影响重逢内容的丰富度」 ✓，
「**不直接降低关系**」 ✓；
「**不能说「我一直在等你」来施压**」 ✓；「**也不能声称离线期间完成了未执行活动**」 ✓；
「很长：**不倾倒所有积压消息**；先恢复共同语境」 ✓。

这一片之前**什么都没有** ✓：`experienced_intervals` 这张表早就在 ✓（ADR §5：「真实运行经历」 ✓），
`record_offline_interval` 早就在 ✓，但**没有人调它** ✓——所以「你不在的那几天」**从来没被记下来** ✓。

这一片补上第一条路：

- **跑一段就是一段** ✓：开机开一段 ✓、关机关一段 ✓（`experienced_intervals` ✓）；
- **两段之间的空隙就是缺席** ✓：开机时量出来 ✓、记下来 ✓；
- **重逢只说一句** ✓：过了**一天**才说 ✓（短暂的那次「自然继续当前话题」 ✓，§6 ✓），而且
  **只在回来后的头一个钟头里说** ✓（重逢是一个**时刻** ✓，不是每一轮都重复一遍的事实 ✓）。

本文件钉住：

- **第一次运行没有缺席** ✓（没有上一段 ✓，就没有空隙 ✓）；
- **空隙量得准** ✓（关机的时刻到开机的时刻 ✓，**不是**上一段开始的时刻 ✓——那样会把
  「她在跑」的时间算成「你不在」 ✓）；
- **长缺席被说出来** ✓，短缺席**不说** ✓；
- **那一行不施压** ✓（不说「我一直在等你」 ✓），**不声称**你不在的时候她做过什么 ✓
  （不说「我读完了」 ✓），**不倾倒积压** ✓（就一句 ✓）；
- **说过的不会一直说** ✓；
- 装配**登记了这一步** ✓。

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

REPO = Path(__file__).resolve().parents[1]
PROMPT = REPO / "core" / "src" / "sora" / "runtime" / "prompt.py"
RUNS = REPO / "core" / "src" / "sora" / "runtime" / "runs.py"

DAY = 86400.0


@pytest_asyncio.fixture
async def temporal(tmp_path: Path):
    eng = await create_engine(tmp_path / "temporal-absence.db")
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


async def test_the_first_run_has_no_absence(temporal: TemporalRitualStore) -> None:
    """No previous run, no gap -- and so nothing to announce."""
    assert await temporal.record_absence() is None
    assert await temporal.latest_absence() is None


async def test_the_gap_is_measured_from_the_shutdown(temporal: TemporalRitualStore) -> None:
    """From when the app stopped, not from when it started.

    Measuring from the start would count the hour she was running as an hour
    you were away -- which is the opposite of the truth.
    """
    await _away_for(temporal, days=3)
    absence = await temporal.record_absence()
    assert absence is not None
    assert abs(absence["seconds"] - 3 * DAY) < 2, "the gap is the time the app was off"


async def test_a_long_absence_is_announced(temporal: TemporalRitualStore) -> None:
    """Three days off: she says the time passed, and offers the open items."""
    await _away_for(temporal, days=3)
    await temporal.record_absence()
    await temporal.open_session()
    line = await contrib.shared_absence(temporal, "回来了")
    assert line is not None
    assert "3天" in line, "the reunion says how long it was"
    assert "要接着哪件" in line, "the reunion offers the open items (§6)"


async def test_a_short_absence_is_not_announced(temporal: TemporalRitualStore) -> None:
    """A short one just continues the topic (§6)."""
    await _away_for(temporal, days=0.1)
    await temporal.record_absence()
    await temporal.open_session()
    assert await contrib.shared_absence(temporal, "回来了") is None


async def test_the_announcement_never_pressures_and_never_claims(
    temporal: TemporalRitualStore,
) -> None:
    """§6: no pressure, no claiming unexecuted work, no backlog dump."""
    await _away_for(temporal, days=30)
    await temporal.record_absence()
    await temporal.open_session()
    line = await contrib.shared_absence(temporal, "回来了")
    assert line is not None
    for word in ("等你", "一直在等", "我读完了", "我看完了", "我做完", "我替你"):
        assert word not in line, f"the reunion must not say that: {word}"
    assert "\n" not in line, "one line, not a dump of everything that piled up"


async def test_a_reunion_is_not_repeated_forever(temporal: TemporalRitualStore) -> None:
    """A reunion is a moment; a fact repeated every turn is nagging."""
    await _away_for(temporal, days=3)
    await temporal.record_absence()
    await temporal.open_session()
    assert await contrib.shared_absence(temporal, "回来了") is not None
    temporal._clock.advance(hours=2)
    assert await contrib.shared_absence(temporal, "还在吗") is None, (
        "the reunion was said; it is not repeated every turn"
    )


def test_the_prompt_assembly_knows_the_step() -> None:
    """A registered step with no handler fails the assembly -- so it must be there."""
    source = PROMPT.read_text(encoding="utf-8")
    assert '"temporal.absence"' in source
    runs = RUNS.read_text(encoding="utf-8")
    assert '"temporal.absence": lambda text: _c.shared_absence' in runs
