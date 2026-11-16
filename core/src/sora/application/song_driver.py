# 歌曲段的驱动（live-presence G4）：到这一段就去唱这一首。
#
# 节目单声明 song 段（说话静音），这一层让那一段时间真的有事发生：
# 选曲 → 整曲一次合成 → 归档 → 按时间轴逐行推进。合成拒绝时安静经过——
# 零 Provider 纪律：不假装唱。说话已被 max_sentences=0 挡在主动开口门外，
# 驱动不需要与说话路径新增互斥。
#
# 两条时间轴：节目单按墙钟判定分段；演出按毫秒时间轴推进，时钟由装配层
# 传入（测试用 FakeClock 与注入的 sleep 确定性走完整曲）。
#
# 整曲音频分块经 song.audio 送出，壳按 sequence 拼成单个 WAV 段播放——
# 逐帧独立播放会在曲内留下段间空隙。歌词每换一行发一条 song.lyric，
# 叠图层字幕由此跟上。唱完写一条 song_finished 情节（带证据，轮次键幂等）。

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from sora.application.songbook import SongPerformance
from sora.ports.clock import Clock, SystemClock
from sora.ports.singing import Song

logger = logging.getLogger(__name__)

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]

#: 一帧音频的 base64 文本字符数。整曲**一次编码**再按文本切帧：壳按
#: sequence 拼回整段后一次解码。先切字节再逐帧编码会在帧边界插入补位，
#: 拼起来的文本不再是合法 base64。
AUDIO_CHUNK_CHARS = 350_000


class SongDriver:
    """节目单与歌声端口之间的连接点；只在 stage 节奏存在。"""

    def __init__(
        self,
        programme: Any,
        songbook: Any,
        synthesizer: Any,
        *,
        emit: EmitFn,
        clock: Clock | None = None,
        live_story: Any | None = None,
        asset_sink: Any | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        chunk_chars: int = AUDIO_CHUNK_CHARS,
    ) -> None:
        if chunk_chars <= 0:
            raise ValueError("audio chunks must be positive")
        self._programme = programme
        self._songbook = songbook
        self._synthesizer = synthesizer
        self._emit = emit
        self._clock = clock or SystemClock()
        self._live_story = live_story
        self._asset_sink = asset_sink
        self._sleep = sleep or asyncio.sleep
        self._chunk_chars = chunk_chars
        self.counters = {
            "started": 0,
            "finished": 0,
            "refused": 0,
            "stopped": 0,
            "failed": 0,
        }
        #: 已经尝试过的（轮次, 分段）。拒绝是配置事实，同一分段内不逐拍重试；
        #: 下一轮的 song 段自然重试。
        self._attempted: set[tuple[int, str]] = set()
        self._active_song: Song | None = None
        self._task: asyncio.Task[None] | None = None
        self._last_reason: str | None = None

    async def step(self, *, now: datetime) -> dict[str, Any]:
        """一次推进：进入 song 段启动演出，离开即终止。"""

        view = self._programme.current(now)
        if view.segment.kind != "song":
            if self._task is not None and not self._task.done():
                await self._stop(reason="segment_left")
                return {"reason": "segment_left"}
            return {"reason": "not_song"}
        key = (view.cycles, view.segment.segment_id)
        if key in self._attempted:
            return {"reason": "already_attempted"}
        self._attempted.add(key)
        songs = await self._songbook.list_songs()
        if not songs:
            self._last_reason = "no_songs"
            return {"reason": "no_songs"}
        # 最新在前，按轮次轮换：同一份节目单循环下去不会永远唱同一首。
        song = songs[view.cycles % len(songs)]
        self._task = asyncio.create_task(
            self._perform(song, cycle=view.cycles), name="song-performance"
        )
        self._task.add_done_callback(self._task_done)
        return {"reason": "started", "song_id": song.song_id}

    def _task_done(self, task: asyncio.Task[None]) -> None:
        if self._task is task:
            self._task = None

    async def _perform(self, song: Song, *, cycle: int) -> None:
        try:
            rendered = await self._synthesizer.sing(song)
        except RuntimeError as exc:
            # 端口拒绝（未配置歌声合成）：安静经过，诊断面报原因。
            self.counters["refused"] += 1
            self._last_reason = str(exc)
            logger.info("song refused: %s", self._last_reason)
            return
        except Exception:  # noqa: BLE001 - 一次合成失败不掀翻心跳
            self.counters["failed"] += 1
            self._last_reason = "synthesis_failed"
            logger.warning("song synthesis failed", exc_info=True)
            return
        asset_id = None
        if self._asset_sink is not None:
            try:
                ref = await self._asset_sink.store_song(
                    rendered.pcm, media_type="audio/wav", song_id=song.song_id
                )
                asset_id = (ref or {}).get("asset_id")
            except Exception:  # noqa: BLE001 - 归档失败降级为无引用，歌声照常
                logger.warning("song archive failed", exc_info=True)
        started_ms = int(self._clock.now().timestamp() * 1000)
        performance = SongPerformance(song, started_ms=started_ms)
        self._active_song = song
        self.counters["started"] += 1
        self._last_reason = None
        await self._emit(
            "song.start",
            {
                "song_id": song.song_id,
                "title": song.title,
                "duration_ms": rendered.duration_ms,
                "sample_rate": rendered.sample_rate,
                "sample_format": rendered.sample_format,
                "accompaniment_key": song.accompaniment_key,
                "started_at": self._clock.now().isoformat(),
                "lines": [
                    {"text": line.text, "start_ms": line.start_ms}
                    for line in song.lines
                ],
                "asset_id": asset_id,
            },
        )
        encoded = base64.b64encode(rendered.pcm).decode("ascii")
        total = (len(encoded) + self._chunk_chars - 1) // self._chunk_chars
        for sequence in range(total):
            chunk = encoded[
                sequence * self._chunk_chars : (sequence + 1) * self._chunk_chars
            ]
            await self._emit(
                "song.audio",
                {
                    "song_id": song.song_id,
                    "sequence": sequence,
                    "audio_base64": chunk,
                    "encoding": rendered.sample_format,
                    "sample_rate": rendered.sample_rate,
                    "is_final": sequence == total - 1,
                },
            )
        await self._advance_lines(performance, song, started_ms, cycle=cycle)

    async def _advance_lines(
        self,
        performance: SongPerformance,
        song: Song,
        started_ms: int,
        *,
        cycle: int,
    ) -> None:
        finish_ms = performance.finished_at()
        while True:
            now_ms = int(self._clock.now().timestamp() * 1000)
            elapsed = now_ms - started_ms
            if elapsed >= finish_ms:
                break
            line = performance.advance(now_ms)
            if line is not None:
                await self._emit(
                    "song.lyric",
                    {
                        "song_id": song.song_id,
                        "line_index": song.lines.index(line),
                        "text": line.text,
                        "start_ms": line.start_ms,
                    },
                )
            next_ms = finish_ms
            for candidate in song.lines:
                if candidate.start_ms > elapsed:
                    next_ms = candidate.start_ms
                    break
            delay = (next_ms - elapsed) / 1000.0
            if delay > 0:
                await self._sleep(delay)
        await self._emit("song.end", {"song_id": song.song_id, "reason": "finished"})
        self.counters["finished"] += 1
        self._active_song = None
        if self._live_story is not None:
            await self._live_story.note_event(
                cycle=cycle,
                kind="song_finished",
                detail=f"唱完了《{song.title}》",
                now=self._clock.now().isoformat(),
            )

    async def _stop(self, *, reason: str) -> None:
        task, self._task = self._task, None
        song, self._active_song = self._active_song, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        if song is not None:
            self.counters["stopped"] += 1
            await self._emit("song.end", {"song_id": song.song_id, "reason": reason})

    async def aclose(self) -> None:
        """关机：取消在途演出并结算。"""

        await self._stop(reason="stopped")

    def status(self) -> dict[str, Any]:
        return {
            "available": True,
            "profile": self._synthesizer.profile_id,
            "active_song_id": (
                self._active_song.song_id if self._active_song is not None else None
            ),
            "counters": dict(self.counters),
            "last_reason": self._last_reason,
        }


__all__ = ["AUDIO_CHUNK_CHARS", "SongDriver"]
