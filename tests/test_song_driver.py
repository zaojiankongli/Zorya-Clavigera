# G4：歌曲段的驱动。真曲库数据库、真情节写入、真对象仓归档；时钟与 sleep
# 注入，整曲在测试里确定性走完。合成器是实现歌声端口的测试用真实现
# （确定性 PCM 字节），拒绝路径用端口的禁用实现。

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from sora.app import _UtteranceAssetSink
from sora.application.live_story import LiveStory
from sora.application.programme import Programme, ProgrammeRunner, Segment
from sora.application.song_driver import SongDriver
from sora.application.songbook import Songbook
from sora.cognition.episode import EpisodeStore
from sora.cognition.store import CognitionStore
from sora.config import resolve_paths
from sora.continuity.vault import Vault
from sora.ports.clock import FakeClock
from sora.ports.singing import (
    DisabledSingingSynthesizer,
    LyricLine,
    RenderedSong,
    Song,
)
from sora.store import apply_migrations, create_engine, dispose_engine

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "core" / "src" / "sora" / "app.py"


def _song(song_id: str = "life", title: str = "LIFE") -> Song:
    return Song(
        song_id=song_id,
        title=title,
        lines=(
            LyricLine(text="第一句", start_ms=0),
            LyricLine(text="第二句", start_ms=1000),
            LyricLine(text="第三句", start_ms=2000),
        ),
    )


def _programme() -> Programme:
    return Programme(
        segments=(
            Segment(segment_id="sing", title="歌回", goal="唱一首", minutes=5, kind="song"),
            Segment(segment_id="after", title="闲谈", goal="聊天", minutes=5, kind="talk"),
        ),
        loop=True,
    )


class ToneSynthesizer:
    """实现歌声端口的测试用合成器：确定性的静音 PCM，整曲一次产出。"""

    profile_id = "test-tone"

    def __init__(self, *, sample_rate: int = 24000, duration_ms: int = 3000) -> None:
        self._sample_rate = sample_rate
        self._duration_ms = duration_ms

    async def sing(self, song: Song) -> RenderedSong:
        samples = self._sample_rate * self._duration_ms // 1000
        return RenderedSong(
            song_id=song.song_id,
            pcm=b"\x00\x00" * samples,
            sample_format="pcm_s16le",
            sample_rate=self._sample_rate,
            duration_ms=self._duration_ms,
        )


class EmitCollector:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def __call__(self, type_: str, payload: dict) -> None:
        self.events.append((type_, payload))

    def names(self) -> list[str]:
        return [name for name, _ in self.events]


def _fake_sleep(clock: FakeClock):
    async def sleep(seconds: float) -> None:
        clock.advance(milliseconds=int(seconds * 1000))
        await asyncio.sleep(0)

    return sleep


@pytest.fixture()
async def rig(tmp_path: Path):
    db = await create_engine(tmp_path / "songs.db")
    await apply_migrations(db)
    songbook = Songbook(db)
    await songbook.ensure_schema()
    clock = FakeClock(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    emit = EmitCollector()
    story = LiveStory(EpisodeStore(db), CognitionStore(db), enabled=True)
    paths = resolve_paths(tmp_path / "data").ensure()
    vault = Vault(paths.vault_path)
    vault.create_privacy("test-pass")
    sink = _UtteranceAssetSink(paths, db, vault)
    yield {
        "db": db,
        "songbook": songbook,
        "clock": clock,
        "emit": emit,
        "story": story,
        "sink": sink,
    }
    await dispose_engine(db)


def _driver(rig, *, programme=None, synthesizer=None, **kwargs) -> SongDriver:
    return SongDriver(
        programme or ProgrammeRunner(programme=_programme(), clock=rig["clock"]),
        rig["songbook"],
        synthesizer or ToneSynthesizer(),
        emit=rig["emit"],
        clock=rig["clock"],
        sleep=_fake_sleep(rig["clock"]),
        **kwargs,
    )


async def test_entering_the_song_segment_sings_the_whole_song(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig)
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "started"
    await driver._task
    names = rig["emit"].names()
    assert names[0] == "song.start"
    assert names[-1] == "song.end"
    assert names.count("song.lyric") == 3
    start = rig["emit"].events[0][1]
    assert start["song_id"] == "life"
    assert start["title"] == "LIFE"
    assert start["sample_format"] == "pcm_s16le"
    assert [line["text"] for line in start["lines"]] == ["第一句", "第二句", "第三句"]
    lyrics = [payload for name, payload in rig["emit"].events if name == "song.lyric"]
    assert [item["line_index"] for item in lyrics] == [0, 1, 2]
    end = rig["emit"].events[-1][1]
    assert end == {"song_id": "life", "reason": "finished"}
    assert driver.counters["started"] == 1
    assert driver.counters["finished"] == 1
    assert driver.status()["active_song_id"] is None


async def test_the_audio_arrives_in_order_and_reassembles(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig, chunk_chars=50000)
    await driver.step(now=rig["clock"].now())
    await driver._task
    frames = [payload for name, payload in rig["emit"].events if name == "song.audio"]
    assert [frame["sequence"] for frame in frames] == [0, 1, 2, 3]
    assert [frame["is_final"] for frame in frames] == [False, False, False, True]
    # 整曲一次编码再切帧：拼起来的文本必须能一次解码回整段 PCM。
    joined = "".join(frame["audio_base64"] for frame in frames)
    pcm = base64.b64decode(joined)
    assert len(pcm) == 24000 * 3000 // 1000 * 2
    assert all(frame["encoding"] == "pcm_s16le" for frame in frames)


async def test_the_same_segment_is_attempted_once(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig)
    await driver.step(now=rig["clock"].now())
    await driver._task
    rig["clock"].advance(minutes=1)
    again = await driver.step(now=rig["clock"].now())
    assert again["reason"] == "already_attempted"
    assert rig["emit"].names().count("song.start") == 1


async def test_the_next_cycle_sings_again(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig)
    await driver.step(now=rig["clock"].now())
    await driver._task
    rig["clock"].advance(minutes=10)
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "started"
    await driver._task
    assert rig["emit"].names().count("song.end") == 2
    assert driver.counters["finished"] == 2


async def test_the_rotation_follows_the_cycle(rig) -> None:
    await rig["songbook"].add(_song("older", "旧曲"), now="2026-01-01T00:00:00+00:00")
    await rig["songbook"].add(_song("newer", "新曲"), now="2026-01-02T00:00:00+00:00")
    driver = _driver(rig)
    first = await driver.step(now=rig["clock"].now())
    assert first["song_id"] == "newer"
    await driver._task
    rig["clock"].advance(minutes=10)
    second = await driver.step(now=rig["clock"].now())
    assert second["song_id"] == "older"
    await driver._task


async def test_an_empty_songbook_is_skipped(rig) -> None:
    driver = _driver(rig)
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "no_songs"
    assert rig["emit"].events == []
    assert driver.status()["last_reason"] == "no_songs"


async def test_a_refused_synthesizer_stays_silent(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig, synthesizer=DisabledSingingSynthesizer())
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "started"
    await driver._task
    assert rig["emit"].events == []
    assert driver.counters["refused"] == 1
    assert driver.counters["started"] == 0
    assert "singing_disabled" in driver.status()["last_reason"]


async def test_leaving_the_segment_stops_the_song(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig)
    await driver.step(now=rig["clock"].now())
    # 让演出跑到第一个 sleep 边界：第一行已报，整曲未唱完。
    await asyncio.sleep(0)
    assert rig["emit"].names().count("song.lyric") == 1
    rig["clock"].advance(minutes=6)
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "segment_left"
    end = rig["emit"].events[-1]
    assert end == ("song.end", {"song_id": "life", "reason": "segment_left"})
    assert driver.counters["stopped"] == 1
    assert driver.counters["finished"] == 0
    assert driver.status()["active_song_id"] is None


async def test_finishing_writes_the_song_finished_episode(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig, live_story=rig["story"])
    await driver.step(now=rig["clock"].now())
    await driver._task
    rows = await rig["story"]._episodes.list_open(limit=10)
    assert any("唱完了《LIFE》" in row["title"] for row in rows)
    async with rig["db"].connect() as conn:
        evidence = (
            await conn.execute(
                text("SELECT COUNT(*) FROM evidence_events WHERE source = 'live-story'")
            )
        ).scalar_one()
    assert evidence == 1


async def test_the_archive_registers_the_song_as_owner(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig, asset_sink=rig["sink"])
    await driver.step(now=rig["clock"].now())
    await driver._task
    start = rig["emit"].events[0][1]
    assert start["asset_id"]
    async with rig["db"].connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT owner_type, owner_id, purpose FROM asset_references "
                    "WHERE asset_id = :id"
                ),
                {"id": start["asset_id"]},
            )
        ).mappings().first()
    assert row is not None
    assert row["owner_type"] == "song"
    assert row["owner_id"] == "life"
    assert row["purpose"] == "song_render"


async def test_aclose_stops_the_performance(rig) -> None:
    await rig["songbook"].add(_song(), now="t0")
    driver = _driver(rig)
    await driver.step(now=rig["clock"].now())
    await asyncio.sleep(0)
    await driver.aclose()
    end = rig["emit"].events[-1]
    assert end == ("song.end", {"song_id": "life", "reason": "stopped"})
    assert driver.status()["active_song_id"] is None
    assert driver.counters["stopped"] == 1


async def test_a_non_song_segment_does_nothing(rig) -> None:
    programme = ProgrammeRunner(
        programme=Programme(
            segments=(
                Segment(
                    segment_id="talk", title="闲谈", goal="聊天", minutes=5, kind="talk"
                ),
            )
        ),
        clock=rig["clock"],
    )
    driver = _driver(rig, programme=programme)
    result = await driver.step(now=rig["clock"].now())
    assert result["reason"] == "not_song"
    assert rig["emit"].events == []


def test_the_chunk_size_must_be_positive(rig) -> None:
    with pytest.raises(ValueError, match="chunks must be positive"):
        _driver(rig, chunk_chars=0)


def test_the_producer_is_registered_with_its_dependency() -> None:
    source = APP.read_text(encoding="utf-8")
    assert 'producer_id="song_performance"' in source
    assert 'requires=("song_driver",)' in source
    assert "song_driver.step(now=now)" in source
    assert "ctx.song_driver = song_driver" in source
