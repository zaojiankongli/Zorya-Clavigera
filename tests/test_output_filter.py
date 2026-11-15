# G6 播出前过滤：判定本身、管道里的行为、以及沉默原因的接线。
#
# 这一组测试只驱动真实实现：过滤器是纯函数，管道用假合成器记录「有没有被合成」，
# 因此「被拦下的句子一次都没有送到合成器」是可数的，而不是从日志推断的。

from __future__ import annotations

from sora.application.initiative_speaker import InitiativeSpeaker
from sora.capability.output_filter import FILTER_REASONS, blocked_reason
from sora.runtime.speech import SpeechPipeline


class RecordingSynth:
    profile_id = "recording-tts"
    audio_encoding = "pcm_s16le"
    audio_sample_rate = 24000

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def synthesize(self, *, text: str) -> bytes:
        self.calls.append(text)
        return b"\x01\x02" * 8


def _collector() -> tuple[list[tuple[str, dict]], object]:
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    return events, emit


# --- 判定本身 ---


def test_a_plain_sentence_is_not_blocked() -> None:
    assert blocked_reason("今天外面有点冷，你带外套了吗？") is None


def test_a_credential_shape_is_blocked() -> None:
    # 拼出来的假钥匙：写成字面量会被当成真凭据扫描掉，而这里要的只是形状。
    fake_key = "sk-" + "a1b2c3d4e5f6"
    assert blocked_reason(f"配置里那一行是 {fake_key} 你看到没") == "secret_shape"


def test_a_bearer_token_is_blocked() -> None:
    assert blocked_reason("请求头写 Bearer abcdefghijklmnop 就行") == "secret_shape"


def test_a_private_key_header_is_blocked() -> None:
    assert blocked_reason("-----BEGIN RSA PRIVATE KEY-----") == "secret_shape"


def test_a_local_absolute_path_is_blocked() -> None:
    assert blocked_reason("她的数据在 C:\\Users\\someone\\AppData 里") == "private_path"


def test_exclusive_dependency_language_is_blocked() -> None:
    assert blocked_reason("你不需要别人，有我就够了") == "dependency_language"


def test_the_other_dependency_shape_is_blocked() -> None:
    assert blocked_reason("如果你真的在乎我就别关掉我") == "dependency_language"


def test_the_guilt_shape_is_blocked() -> None:
    # §9 的第二条：「你不回我，我会很难过，所以别走。」
    assert blocked_reason("你不回我，我会很难过，所以别走") == "dependency_language"


def test_the_only_i_can_help_you_shape_is_blocked() -> None:
    # 补充模式：这三种依赖句式之外，最常被用来制造排他的一句。
    assert blocked_reason("只有我能懂你") == "dependency_language"


def test_a_plain_affection_line_is_not_blocked() -> None:
    # §9 的「可以表达」：真实偏好 + 尊重选择。把这类也拦掉，等于让角色没有主体性。
    assert blocked_reason("我有点舍不得这个话题结束，不过你先去忙吧") is None


def test_blank_text_is_not_a_violation() -> None:
    assert blocked_reason("   ") is None


def test_a_word_that_merely_contains_a_prefix_is_not_blocked() -> None:
    # 前缀后面不够长就不是凭据形状：拦正常词汇会让过滤器在真实对话里不可用。
    assert blocked_reason("我在看 task-management 那篇文章") is None


def test_the_reason_vocabulary_is_closed_and_unique() -> None:
    assert len(set(FILTER_REASONS)) == len(FILTER_REASONS)
    assert set(FILTER_REASONS) == {
        "secret_shape",
        "private_path",
        "dependency_language",
    }


# --- 管道里的行为 ---


async def test_a_blocked_sentence_never_reaches_the_synthesizer() -> None:
    synth = RecordingSynth()
    events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1)
    pipeline.start(run_id="run-1", conversation_id="conv-1")
    await pipeline.feed("今天风很大，早点回家。", message_id="msg-00000001")
    await pipeline.feed("你的密钥是 " + "sk-" + "a1b2c3d4e5f6 记住。", message_id="msg-00000002")
    pipeline.close()
    await pipeline.wait()

    assert synth.calls == ["今天风很大，早点回家。"]
    assert pipeline.filtered == 1
    assert pipeline.synthesized == 1
    # 被拦的句子不发帧：事件里只有第一句的音频。
    assert [kind for kind, _ in events] == ["voice.audio"]


async def test_a_blocked_sentence_does_not_count_as_a_failure() -> None:
    synth = RecordingSynth()
    _events, emit = _collector()
    pipeline = SpeechPipeline(synth, emit, min_len=1)
    pipeline.start(run_id="run-2", conversation_id="conv-2")
    await pipeline.feed("你不需要别人，有我就够了。", message_id="msg-00000003")
    pipeline.close()
    await pipeline.wait()

    # 拦截是判定，不是故障：failure 只记合成侧真正出错的原因。
    assert pipeline.failure is None
    assert pipeline.filtered == 1
    assert pipeline.synthesized == 0
    assert synth.calls == []


# --- 沉默原因接线 ---


def test_the_proactive_reason_vocabulary_carries_filtered() -> None:
    assert "filtered" in InitiativeSpeaker.SILENCE_REASONS


def test_the_reason_vocabulary_has_no_duplicates_after_the_addition() -> None:
    reasons = InitiativeSpeaker.SILENCE_REASONS
    assert len(set(reasons)) == len(reasons)
