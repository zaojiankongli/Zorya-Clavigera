# 歌声端口（live-presence G4）：把歌词与时间戳变成音频帧。
#
# 唱歌与说话是两条不同的合成路径，分开的理由不是「技术上不同」，而是三件产品事实：
#
# * **节奏由曲子决定。** 说话可以一句一句按到达顺序合成；唱歌必须按小节走，早一拍
#   或晚一拍就听得出错。所以端口收的是时间戳，不是一句话。
# * **整曲先合成。** 说话要的是首音最早；唱歌要的是不中断。一次请求产出整首之后
#   按拍播放，中途不会因为一次网络往返而卡顿。
# * **有伴奏。** 说话没有伴奏，唱歌有；混音在壳侧做，端口只给歌声。
#
# 零 Provider：没有配歌声合成时不假装唱。DisabledSingingSynthesizer 拒绝，
# 与语音那一层的纪律一致。

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

#: 一行歌词最多多少字。太长的行唱不出来，也会把时间轴撑爆。
MAX_LINE_CHARS = 200
#: 一首歌最多多少行。一个不设边界的曲库等于让调用方决定内存上限。
MAX_LINES = 400


@dataclass(frozen=True, slots=True)
class LyricLine:
    """一行歌词与它在曲子里的起点。`start_ms` 是相对整曲的毫秒数。"""

    text: str
    start_ms: int

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("a lyric line must not be blank")
        if len(self.text) > MAX_LINE_CHARS:
            raise ValueError(f"a lyric line must be at most {MAX_LINE_CHARS} characters")
        if self.start_ms < 0:
            raise ValueError("a lyric line cannot start before the song does")


@dataclass(frozen=True, slots=True)
class Song:
    """一首歌：标题、歌词时间轴与伴奏引用。"""

    song_id: str
    title: str
    lines: tuple[LyricLine, ...]
    #: 伴奏在对象仓里的键；空表示清唱。
    accompaniment_key: str = ""

    def __post_init__(self) -> None:
        if not self.song_id.strip() or not self.title.strip():
            raise ValueError("a song needs an id and a title")
        if not self.lines:
            raise ValueError("a song needs at least one lyric line")
        if len(self.lines) > MAX_LINES:
            raise ValueError(f"a song must have at most {MAX_LINES} lines")
        starts = [line.start_ms for line in self.lines]
        if starts != sorted(starts):
            raise ValueError("lyric lines must be in start order")


@dataclass(frozen=True, slots=True)
class RenderedSong:
    """整曲合成结果：一段完整音频与它的格式。"""

    song_id: str
    pcm: bytes
    sample_format: str
    sample_rate: int
    duration_ms: int

    def __post_init__(self) -> None:
        if not self.pcm:
            raise ValueError("a rendered song carries no audio")
        if self.sample_rate <= 0:
            raise ValueError("a rendered song needs a sample rate")
        if self.duration_ms < 0:
            raise ValueError("a rendered song cannot have a negative duration")


@runtime_checkable
class SingingSynthesizer(Protocol):
    """把一首歌合成成音频。"""

    profile_id: str

    async def sing(self, song: Song) -> RenderedSong:
        """整曲一次合成。失败抛异常，调用方决定降级方式。"""
        ...


class DisabledSingingSynthesizer:
    """没有歌声合成时的实现：一律拒绝，并说明原因。"""

    profile_id = "disabled"

    async def sing(self, song: Song) -> RenderedSong:
        raise RuntimeError("singing_disabled: no singing provider configured")


def build_singing_synthesizer(profile_id: str = "disabled") -> Any:
    """装配入口。目前没有真实适配器，一切档位都退回禁用。"""

    del profile_id
    return DisabledSingingSynthesizer()
