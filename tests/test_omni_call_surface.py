"""语音通话的浏览器那一半（P-162）。

Core 侧：命令与会话 ✓（P-161 的生命周期测试 ✓）、下行字段 ✓（P-160 的契约门 ✓）。
壳侧一直是**空的** ✗：`voice.omni.*` 四条没有调用者 ✓，人点不到通话 ✗。

这一片补的是**浏览器那一半** ✓，并且**只承诺能证明的部分** ✓：

- 入口在对话页 ✓（她说话的地方 ✓）；
- **零 Provider 时置灰 + 说明缺什么** ✓，**不发命令** ✓——这是本环境唯一能端到端证明的路径 ✓；
- 已配置时：麦克风 → PCM16@24k → `voice.omni.send_audio` ✓；下行 `audio_base64` → 播放 ✓；
- `打断` / `结束` ✓；`session_ended` 广播 → 回到 idle ✓；
- 麦克风被拒 → **说人话** ✓（`getUserMedia` 的 DOMException 没有中文句子，走同一族映射 ✓）。

本文件钉住：

- composable 发的是**四条声明的命令** ✓（`test_shell_command_names` 再校验 ✓）；
- 采样率与帧长是**常数** ✓（24k / 2048，与 Core 的下行一致 ✓，不在两处各写一遍 ✓）；
- `ChatPane` 有那三个 testid ✓、按钮在**未配置时 disabled** ✓、说明文字在 ✓；
- `App.vue` 把 socket 与事件源都接进去了 ✓（否则按钮是死的 ✓）；
- 真浏览器旅程断言**负路径** ✓（未配置 → 置灰 + 说明 ✓）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell" / "src"
CALL = SHELL / "composables" / "useOmniCall.ts"
PANE = SHELL / "components" / "ChatPane.vue"
APP = SHELL / "App.vue"
JOURNEY = ROOT / "shell" / "e2e" / "ui.e2e.mjs"


def test_the_call_speaks_the_four_declared_commands() -> None:
    call = CALL.read_text(encoding="utf-8")
    for command in (
        '"voice.omni.start"'
        '"voice.omni.send_audio"'
        '"voice.omni.interrupt"'
        '"voice.omni.close"'
    ):
        assert command in call, command


def test_the_browser_matches_the_rate_core_pins() -> None:
    call = CALL.read_text(encoding="utf-8")
    assert "const SAMPLE_RATE = 24000;" in call, (
        "Core sends 24 kHz PCM16 (P-160); the browser must record and play at that rate"
    )
    assert "const FRAME_SAMPLES = 2048;" in call
    assert "pcm_s16le" in CALL.read_text(encoding="utf-8") or "Int16Array" in call


def test_the_entrance_is_honest_when_nothing_is_configured() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="omni-row"' in pane
    assert 'data-testid="omni-start"' in pane
    assert 'data-testid="omni-unconfigured"' in pane
    assert "还没有配置语音模型" in pane
    assert ':disabled="!omniConfigured' in pane, (
        "the button must not be clickable when Core has no voice model"
    )


def test_the_hint_shrinks_on_a_phone_instead_of_squeezing_the_composer() -> None:
    """390px 下长句折成三行，把输入框挤出对话区（实测：面板底 724、输入框底 767）。

    两句话都留在 DOM 里，窄屏用短的那句；按钮的禁用状态不变。
    """

    pane = PANE.read_text(encoding="utf-8")
    assert "omni-hint-long" in pane and "omni-hint-short" in pane
    assert "未配置语音模型（Omni）" in pane
    assert ".omni-hint-short { display: none; }" in pane
    assert "  .omni-hint-long { display: none; }" in pane, "窄屏要切到短句"
    assert "  .omni-hint-short { display: inline; }" in pane


def test_the_call_controls_exist_while_active() -> None:
    pane = PANE.read_text(encoding="utf-8")
    assert 'data-testid="omni-interrupt"' in pane
    assert 'data-testid="omni-end"' in pane
    assert 'data-testid="omni-state"' in pane


def test_the_app_wires_the_socket_and_the_event_source() -> None:
    app = APP.read_text(encoding="utf-8")
    # R2: the third argument is where the call finds the conversation it must
    # commit its confirmed exchanges into. Dropping it puts every turn in a new
    # conversation, silently.
    assert "useOmniCall(send, onOmniEvent, () => conversationId.value)" in app, (
        "without the socket, the broadcast registry and the conversation id the "
        "call can neither send, hear, nor stay in one thread"
    )
    assert ':start-omni-call="startOmniCall"' in app
    assert ':omni-configured="omniConfigured"' in app


def test_the_journey_proves_the_negative_path() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert 'data-testid="omni-unconfigured"' in journey
    assert "does not say what is missing" in journey