"""每个标尺触发器都要有一个归宿（P-135）。

人格审计发现过一类不会自己报错的问题：**标尺声明了 15 个触发器，引擎里 5 个根本没有路径**
——没有任何东西拿语料对照说话侧，所以缺的那几条只是**没人说**，不是**红了**。

这一片不加新话，只加一张**归宿表**（`sora/persona/dispositions.py`）：每个触发器要么在
`WIRED_TRIGGERS`、要么在 `NOTICE_ONLY_TRIGGERS`（语料被用、但不是被挑出来说的）、要么在
`INTENTIONALLY_UNWIRED`（**必须写理由**）。

本文件钉住：

- 语料里每个 trigger **恰好**有一个归宿（新增一条语料却没归类 → 红）；
- **归宿表里不许有语料里没有的 trigger**（改名后留下的孤儿 → 红）；
- **说「接线」的必须真在说话侧出现**（源码里搜得到那个字符串）——声明了却没有 producer、
  或者 producer 的 trigger 改了名 → 红；
- **说「不接线」的不许在说话侧出现**（真接了却不改声明 → 红）；
- **notice-only 的语料句真的读得到**（`slow_reply_notice()` 返回那句）。
"""

from __future__ import annotations

from pathlib import Path

from sora.persona.dispositions import (
    INTENTIONALLY_UNWIRED,
    NOTICE_ONLY_TRIGGERS,
    WIRED_TRIGGERS,
)
from sora.persona.initiatives import INITIATIVES, slow_reply_notice

ROOT = Path(__file__).resolve().parents[1]
SPEAKER = ROOT / "core" / "src" / "sora" / "application" / "initiative_speaker.py"
RUNS = ROOT / "core" / "src" / "sora" / "runtime" / "runs.py"


def _corpus_triggers() -> set[str]:
    return {item.trigger for item in INITIATIVES}


def _speaker_source() -> str:
    return SPEAKER.read_text(encoding="utf-8")


def test_every_corpus_trigger_has_exactly_one_disposition() -> None:
    triggers = _corpus_triggers()
    wired = set(WIRED_TRIGGERS)
    notice = set(NOTICE_ONLY_TRIGGERS)
    unwired = set(INTENTIONALLY_UNWIRED)

    missing = triggers - wired - notice - unwired
    assert not missing, f"triggers with no disposition: {sorted(missing)}"

    overlap = (wired & notice) | (wired & unwired) | (notice & unwired)
    assert not overlap, f"trigger declared twice: {sorted(overlap)}"

    orphans = (wired | notice | unwired) - triggers
    assert not orphans, f"dispositions for triggers the corpus no longer has: {sorted(orphans)}"


def test_every_wired_trigger_appears_in_the_speaker() -> None:
    source = _speaker_source()
    for trigger in sorted(WIRED_TRIGGERS):
        assert f'"{trigger}"' in source, (
            f"{trigger} is declared wired but its string is not in the speaker --"
            " either the producer is gone or the trigger was renamed"
        )


def test_every_intentionally_unwired_trigger_has_a_reason() -> None:
    source = _speaker_source()
    for trigger, reason in INTENTIONALLY_UNWIRED.items():
        assert reason.strip(), f"{trigger} is parked without a reason"
        assert f'"{trigger}"' not in source, (
            f"{trigger} is parked as unwired but the speaker mentions it -- the"
            " declaration is stale"
        )


def test_notice_only_entries_are_reachable_as_words() -> None:
    """Their corpus text is said, even though the picker never selects them."""

    assert NOTICE_ONLY_TRIGGERS, "the notice-only set is empty; fold it away"
    assert slow_reply_notice(), "the notice corpus line is unreachable"
    runs = RUNS.read_text(encoding="utf-8")
    assert "slow_reply_notice" in runs, (
        "the runtime no longer says the notice-only words"
    )


def test_the_180_band_is_not_claimed() -> None:
    """`work.no_break` promises a cadence the cost policy forbids (P-134)."""

    from sora.application.initiative_speaker import CONTINUOUS_WORK_MAX_MINUTES

    assert CONTINUOUS_WORK_MAX_MINUTES == 180
    source = _speaker_source()
    assert "work.no_break" not in source or "NOT wired" in source