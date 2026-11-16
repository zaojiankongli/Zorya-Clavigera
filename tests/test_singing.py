# G4：歌声端口、曲库与演出推进。
#
# 三件事各自钉住：端口的数据结构边界、曲库的存取（伴奏只有键）、演出推进的纯时间
# 判定。曲库用真实数据库驱动，端口行为用禁用实现验证「不假装」。

from __future__ import annotations

from pathlib import Path

import pytest

from sora.application.songbook import LINE_GRACE_MS, Songbook, SongPerformance
from sora.ports.singing import (
    MAX_LINES,
    DisabledSingingSynthesizer,
    LyricLine,
    Song,
    build_singing_synthesizer,
)
from sora.store import apply_migrations, create_engine, dispose_engine


def _song(**overrides) -> Song:
    defaults = {
        "song_id": "life",
        "title": "LIFE",
        "lines": (
            LyricLine(text="第一句", start_ms=0),
            LyricLine(text="第二句", start_ms=4000),
            LyricLine(text="第三句", start_ms=8000),
        ),
    }
    defaults.update(overrides)
    return Song(**defaults)


# --- 端口数据结构 ---


def test_a_lyric_line_needs_text_and_a_non_negative_start() -> None:
    with pytest.raises(ValueError, match="must not be blank"):
        LyricLine(text="   ", start_ms=0)
    with pytest.raises(ValueError, match="cannot start before"):
        LyricLine(text="x", start_ms=-1)


def test_a_song_needs_an_id_a_title_and_lines() -> None:
    with pytest.raises(ValueError, match="needs an id and a title"):
        Song(song_id=" ", title="t", lines=(LyricLine(text="a", start_ms=0),))
    with pytest.raises(ValueError, match="at least one lyric line"):
        Song(song_id="s", title="t", lines=())


def test_lyric_lines_must_be_in_start_order() -> None:
    with pytest.raises(ValueError, match="in start order"):
        Song(
            song_id="s",
            title="t",
            lines=(LyricLine(text="b", start_ms=200), LyricLine(text="a", start_ms=100)),
        )


def test_a_song_is_bounded() -> None:
    lines = tuple(LyricLine(text=f"行{i}", start_ms=i * 100) for i in range(MAX_LINES + 1))
    with pytest.raises(ValueError, match="at most"):
        Song(song_id="s", title="t", lines=lines)


def test_the_disabled_synthesizer_refuses_instead_of_pretending() -> None:
    synth = DisabledSingingSynthesizer()
    assert synth.profile_id == "disabled"
    assert build_singing_synthesizer("anything").profile_id == "disabled"


async def test_singing_without_a_provider_refuses() -> None:
    with pytest.raises(RuntimeError, match="singing_disabled"):
        await DisabledSingingSynthesizer().sing(_song())


# --- 曲库 ---


@pytest.fixture()
async def book(tmp_path: Path):
    db = await create_engine(tmp_path / "songs.db")
    await apply_migrations(db)
    songbook = Songbook(db)
    await songbook.ensure_schema()
    yield songbook
    await dispose_engine(db)


async def test_a_song_round_trips(book) -> None:
    await book.add(_song(), now="2026-11-12T12:00:00+00:00")
    loaded = await book.get("life")
    assert loaded is not None
    assert loaded.title == "LIFE"
    assert [line.text for line in loaded.lines] == ["第一句", "第二句", "第三句"]
    assert [line.start_ms for line in loaded.lines] == [0, 4000, 8000]


async def test_the_accompaniment_is_a_key_not_bytes(book) -> None:
    """伴奏字节在对象仓：曲库这一行只有一个键。"""

    song = _song(accompaniment_key="assets/life.wav")
    await book.add(song, now="t0")
    loaded = await book.get("life")
    assert loaded is not None
    assert loaded.accompaniment_key == "assets/life.wav"


async def test_adding_the_same_song_replaces_it(book) -> None:
    await book.add(_song(), now="t0")
    await book.add(_song(title="LIFE（改）"), now="t1")
    loaded = await book.get("life")
    assert loaded is not None
    assert loaded.title == "LIFE（改）"
    assert len(await book.list_songs()) == 1


async def test_a_missing_song_is_none(book) -> None:
    assert await book.get("nothing") is None


async def test_songs_are_listed_newest_first(book) -> None:
    await book.add(_song(song_id="old"), now="t0")
    await book.add(_song(song_id="new"), now="t1")
    listed = await book.list_songs()
    assert [song.song_id for song in listed] == ["new", "old"]


# --- 演出推进 ---


def test_before_the_song_starts_there_is_no_line() -> None:
    performance = SongPerformance(_song(), started_ms=1000)
    assert performance.line_at(500) is None


def test_the_current_line_follows_the_timeline() -> None:
    performance = SongPerformance(_song(), started_ms=1000)
    # 时间轴是相对整曲的：第二句在曲子开始后 4000 ms，也就是绝对时刻 5000。
    assert performance.line_at(1000).text == "第一句"
    assert performance.line_at(4999).text == "第一句"
    assert performance.line_at(5000).text == "第二句"
    assert performance.line_at(9000).text == "第三句"


def test_advance_reports_a_line_once() -> None:
    performance = SongPerformance(_song(), started_ms=0)
    assert performance.advance(0).text == "第一句"
    assert performance.advance(500) is None, "同一行只报一次"
    assert performance.advance(4000).text == "第二句"


def test_the_end_holds_a_grace_after_the_last_line() -> None:
    """歌词时间轴给的是「开始唱这一行」的时刻，那一行多长并不知道。"""

    performance = SongPerformance(_song(), started_ms=0)
    assert performance.finished_at() == 8000 + LINE_GRACE_MS


def test_the_next_boundary_is_the_next_line_or_the_end() -> None:
    """驱动问边界，不自己翻歌词表：下一行起点，没有下一行就是整曲结束。"""

    performance = SongPerformance(_song(), started_ms=0)
    assert performance.next_boundary_ms(0) == 4000
    assert performance.next_boundary_ms(3999) == 4000
    assert performance.next_boundary_ms(4000) == 8000
    assert performance.next_boundary_ms(8000) == 8000 + LINE_GRACE_MS
    assert performance.next_boundary_ms(99999) == 8000 + LINE_GRACE_MS
