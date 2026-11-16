# R7 的门禁：节目单按时间推进，规则是声明值。
#
# 三条不变量：时间段边界算得准；循环节目单跑完从头再来；每一类段落的输出规则
# 能直接从节目单读出来，不靠调用方记忆。

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from sora.application.programme import (
    SEGMENT_RULES,
    STAGE_PROGRAMME,
    Programme,
    ProgrammeRunner,
    Segment,
)


class FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now_value = start or datetime(2026, 11, 12, 20, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self.now_value

    def advance(self, minutes: float) -> None:
        self.now_value = self.now_value + timedelta(minutes=minutes)


def _runner(programme: Programme | None = None) -> tuple[ProgrammeRunner, FakeClock]:
    clock = FakeClock()
    return ProgrammeRunner(programme or STAGE_PROGRAMME, clock=clock), clock


def test_the_declared_stage_programme_is_one_full_round() -> None:
    assert STAGE_PROGRAMME.total_minutes == 145
    assert [segment.kind for segment in STAGE_PROGRAMME.segments] == [
        "open",
        "talk",
        "respond",
        "talk",
        "song",
        "break",
    ]


def test_the_break_segment_silences_every_entry_point() -> None:
    """休息段的 0 句是硬规则：启动问候与归来问候也要读节目单。

    只有 tick 路径读它时，直播里进入休息段之后，她一启动或一回来就开口，
    规则对这两条路失效。
    """

    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[1]
        / "core"
        / "src"
        / "sora"
        / "application"
        / "initiative_speaker.py"
    ).read_text(encoding="utf-8")
    for entry in ("maybe_speak", "maybe_speak_return", "maybe_speak_on_tick"):
        block = source.split(f"async def {entry}(", 1)[1].split("\n    async def ", 1)[0]
        # maybe_speak 的后半截会被下一个方法截断，_in_programme_break 必须在它自己的块里
        assert "_in_programme_break" in block, f"{entry} 不读节目单的休息段"
    assert 'reason="programme_break"' in source


def test_a_song_segment_allows_no_sentences() -> None:
    """唱歌段与休息段同样不说话：0 句是声明值，也是说话门读的那个键。

    G4 的 song 分段声明了 max_sentences: 0——说话与唱歌同时出声会互相盖住。
    这条断言钉住声明本身，以及 runner 把这份声明原样交给调用方。
    """

    assert SEGMENT_RULES["song"]["max_sentences"] == 0
    assert SEGMENT_RULES["song"]["may_raise_topic"] is False
    assert SEGMENT_RULES["song"]["takes_audience"] is False
    programme = Programme(
        segments=(Segment(segment_id="song-1", title="唱一首", goal="", minutes=10, kind="song"),)
    )
    runner, clock = _runner(programme)
    assert runner.current(clock.now()).segment.rules["max_sentences"] == 0


def test_segments_refuse_impossible_values() -> None:
    with pytest.raises(ValueError):
        Segment(segment_id="x", title="坏段", goal="", minutes=0, kind="talk")
    with pytest.raises(ValueError):
        Segment(segment_id="x", title="坏段", goal="", minutes=5, kind="sing")
    with pytest.raises(ValueError):
        Programme(segments=())
    with pytest.raises(ValueError):
        Programme(
            segments=(
                Segment(segment_id="a", title="甲", goal="", minutes=1, kind="talk"),
                Segment(segment_id="a", title="乙", goal="", minutes=1, kind="talk"),
            )
        )


def test_the_first_segment_is_open_and_five_minutes_long() -> None:
    runner, _clock = _runner()
    view = runner.current()
    assert view.segment.segment_id == "open"
    assert view.remaining_s == pytest.approx(300.0)
    assert view.cycles == 0


def test_the_boundary_moves_to_the_next_segment() -> None:
    runner, clock = _runner()
    clock.advance(6)
    view = runner.current()
    assert view.segment.segment_id == "main-1"
    assert view.elapsed_s == pytest.approx(60.0)
    assert view.remaining_s == pytest.approx(44 * 60.0)


def test_a_looping_programme_starts_over_after_one_round() -> None:
    runner, clock = _runner()
    clock.advance(145 + 1)
    view = runner.current()
    assert view.segment.segment_id == "open"
    assert view.cycles == 1
    assert view.elapsed_s == pytest.approx(60.0)


def test_a_one_shot_programme_stays_on_its_last_segment() -> None:
    programme = Programme(
        segments=(
            Segment(segment_id="only", title="唯一", goal="说完就停", minutes=1, kind="talk"),
        ),
        loop=False,
    )
    runner, clock = _runner(programme)
    clock.advance(10)
    view = runner.current()
    assert view.segment.segment_id == "only"
    assert view.remaining_s == 0.0


def test_the_prompt_block_describes_only_this_segment() -> None:
    runner, clock = _runner()
    text = runner.render()
    assert "开场" in text
    assert "这一段还剩大约 5 分钟" in text
    assert "一次最多 2 句" in text
    clock.advance(6)
    text = runner.render()
    assert "主段一" in text
    assert "一次最多 4 句" in text
    assert "不主动换话题" not in text


def test_a_break_segment_says_do_not_speak() -> None:
    runner, clock = _runner()
    # open 5 + main-1 45 + questions 20 + main-2 60 + song 5 = 135 分钟之后是休息
    clock.advance(136)
    text = runner.render()
    assert "休息" in text
    assert "不说话" in text


def test_the_song_segment_renders_as_silence_too() -> None:
    runner, clock = _runner()
    # 130 分钟进入歌回：说话静音，但这一段有事发生（歌曲驱动唱这一首）。
    clock.advance(131)
    text = runner.render()
    assert "歌回" in text
    assert "不说话" in text


def test_answer_segments_take_audience_questions_only() -> None:
    runner, clock = _runner()
    clock.advance(51)  # 开场 5 + 主段 45 = 50，进入答疑
    status = runner.status()
    assert status["segment"] == "questions-1"
    assert "观众的问题优先回答" in runner.render()


def test_the_prompt_block_says_the_segment_is_over() -> None:
    programme = Programme(
        segments=(
            Segment(segment_id="only", title="唯一", goal="说完就停", minutes=1, kind="talk"),
        ),
        loop=False,
    )
    runner, clock = _runner(programme)
    clock.advance(10)
    text = runner.render()
    assert "这一段已经结束" in text, "剩余为 0 时不能说「还剩 1 分钟」"
    assert "还剩大约" not in text


def test_the_rules_view_cannot_be_mutated() -> None:
    segment = STAGE_PROGRAMME.segments[0]
    with pytest.raises(TypeError):
        segment.rules["max_sentences"] = 99  # type: ignore[index]


def test_status_is_compact_and_named() -> None:
    runner, _clock = _runner()
    status = runner.status()
    assert status == {
        "segment": "open",
        "title": "开场",
        "kind": "open",
        "index": 0,
        "total": 6,
        "elapsed_s": 0.0,
        "remaining_s": 300.0,
        "cycles": 0,
    }
