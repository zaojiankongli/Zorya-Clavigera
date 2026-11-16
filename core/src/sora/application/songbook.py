# 曲库与歌曲段的驱动（live-presence G4）。
#
# 两件事：歌存在哪里，以及一段「唱歌」的时间里发生什么。
#
# 曲库只有元数据：歌词时间轴与伴奏的键。伴奏的字节在对象仓里——它可以到几十 MB，
# 塞进 SQLite 会让每一次读曲库都拖着一份音频。
#
# 歌曲段是本片真正的产品形状：整曲先合成（一次性，不在播放中途等网络），然后按
# 时间轴逐行推进，让形象与字幕跟上。它不自己播音频——播放归壳侧，与说话同一条
# 纪律：Core 产出音频与事件，壳负责对着设备出声。

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text

from sora.ports.singing import LyricLine, Song

logger = logging.getLogger(__name__)

#: 最后一行之后还留多久才算唱完。歌词时间轴给的是「开始唱这一行」的时刻，
#: 那一行多长并不知道；没有这个宽限时整曲会在最后一行刚开始时就判成结束。
LINE_GRACE_MS = 6000


def _song_from_row(row: Any) -> Song:
    raw = json.loads(str(row["lines_json"] or "[]"))
    lines = tuple(
        LyricLine(text=str(item["text"]), start_ms=int(item["start_ms"])) for item in raw
    )
    return Song(
        song_id=str(row["song_id"]),
        title=str(row["title"]),
        lines=lines,
        accompaniment_key=str(row["accompaniment_key"] or ""),
    )


class Songbook:
    """曲库：存曲、取曲、列曲。伴奏字节不经过这里。"""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    async def ensure_schema(self) -> None:
        from sora.store.db import ensure_song_tables

        async with self._engine.begin() as conn:
            await ensure_song_tables(conn)

    async def add(
        self,
        song: Song,
        *,
        license_note: str = "",
        now: str,
    ) -> None:
        """加入或替换一首歌。同 id 覆盖：曲库是内容，改词就是改这一首。"""

        lines = [{"text": line.text, "start_ms": line.start_ms} for line in song.lines]
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO songs
                        (song_id, title, lines_json, accompaniment_key, license_note, created_at)
                    VALUES (:id, :title, :lines, :acc, :lic, :now)
                    ON CONFLICT(song_id) DO UPDATE SET
                        title = excluded.title,
                        lines_json = excluded.lines_json,
                        accompaniment_key = excluded.accompaniment_key,
                        license_note = excluded.license_note
                    """,
                ),
                {
                    "id": song.song_id,
                    "title": song.title,
                    "lines": json.dumps(lines, ensure_ascii=False),
                    "acc": song.accompaniment_key,
                    "lic": license_note,
                    "now": now,
                },
            )

    async def get(self, song_id: str) -> Song | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT * FROM songs WHERE song_id = :id"),
                    {"id": song_id},
                )
            ).mappings().first()
        return None if row is None else _song_from_row(row)

    async def list_songs(self, *, limit: int = 50) -> list[Song]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text("SELECT * FROM songs ORDER BY created_at DESC LIMIT :limit"),
                    {"limit": limit},
                )
            ).mappings().all()
        return [_song_from_row(row) for row in rows]


@dataclass(slots=True)
class SongProgress:
    """一次歌曲段走到哪里。"""

    song_id: str
    line_index: int
    started_ms: int
    finished: bool = False


class SongPerformance:
    """一首歌在一次演出里的推进：按时间轴报「现在唱到哪一行」。

    它不合成也不播放：合成由调用方用歌声端口做（整曲一次），播放归壳侧。这一层
    只回答一个纯时间问题——现在是第几行。做成纯推进是为了脱离任何设备可测。
    """

    def __init__(self, song: Song, *, started_ms: int) -> None:
        self._song = song
        self._started_ms = started_ms
        self._reported = -1

    @property
    def song(self) -> Song:
        return self._song

    def line_at(self, now_ms: int) -> LyricLine | None:
        """现在应该显示的那一行；还没开始则 None。"""

        elapsed = now_ms - self._started_ms
        current: LyricLine | None = None
        for line in self._song.lines:
            if line.start_ms <= elapsed:
                current = line
            else:
                break
        return current

    def advance(self, now_ms: int) -> LyricLine | None:
        """推进一格；只有换到新的一行时才返回它，否则 None。"""

        line = self.line_at(now_ms)
        if line is None:
            return None
        index = self._song.lines.index(line)
        if index == self._reported:
            return None
        self._reported = index
        return line

    def finished_at(self) -> int:
        """整曲结束的时刻（相对开始）：最后一行起点加一个宽限。"""

        return self._song.lines[-1].start_ms + LINE_GRACE_MS

    def next_boundary_ms(self, elapsed_ms: int) -> int:
        """下一次该换显示的时刻：下一行的起点；没有下一行就是整曲结束。

        时间轴住在这里，驱动只问边界，不自己翻歌词表。
        """

        for line in self._song.lines:
            if line.start_ms > elapsed_ms:
                return line.start_ms
        return self.finished_at()
