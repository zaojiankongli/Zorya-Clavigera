"""规格 §7：播放中被打断时旧语音要停下，过期音频不许继续冒出来。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


def _speak_queue_body(source: str) -> str:
    start = source.index("async function speakUtteranceQueue(")
    end = source.index("async function restart(", start)
    return source[start:end]


def test_a_new_turn_stops_the_voice_that_is_playing() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert "stopSpeaking(); // a new turn means she stops talking over you" in source


def test_a_late_speech_response_is_dropped_after_a_stop() -> None:
    body = _speak_queue_body(COMPANION.read_text(encoding="utf-8"))
    assert "const myToken = queueToken;" in body
    assert "const startGeneration = getPlaybackGeneration();" in body
    # 合成回来时先对一次时刻：旧队列被新队列或 stop/mute 顶掉时，整段丢掉。
    sent = body.index("await send(")
    guard = body.index("startGeneration !== getPlaybackGeneration()", sent)
    assert guard < body.index("clearUtterances()", sent), (
        "迟到的语音在清队列之前没有核对播放时刻"
    )


def test_each_segment_rechecks_before_it_starts_playing() -> None:
    body = _speak_queue_body(COMPANION.read_text(encoding="utf-8"))
    loop = body.index("for (const segment of segments)")
    guard = body.index("myGeneration !== getPlaybackGeneration()", loop)
    play = body.index("appendUtterance(", loop)
    assert guard < play, "分段播放之间没有再核对时刻，过期音频会继续播"
