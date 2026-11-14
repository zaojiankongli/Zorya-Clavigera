# 语音所有权：自动朗读归当前可见窗口。主窗与浮窗各有一个 useCompanion 实例，
# 两者都会收到同一条完成广播；若都朗读，同一句话会被合成并播放两次。
# 桌面陪伴模式下主窗隐藏，浮窗成为唯一可见窗口并接替朗读。

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMPANION = REPO / "shell" / "src" / "composables" / "useCompanion.ts"


def test_the_auto_speak_watcher_consults_the_voice_owner() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    # 自动朗读的那一段：从 nextSpeakableId 的 watch 到 speakUtteranceQueue。
    start = source.index("const nextSpeakableId")
    end = source.index("speakUtteranceQueue(", start)
    watcher = source[start:end]
    assert "if (!isVoiceOwner()) return;" in watcher, (
        "自动朗读没有窗口所有权门：主窗与浮窗会重复朗读同一句话"
    )
    # 门在合成之前，且在任何朗读副作用之前。
    assert watcher.index("isVoiceOwner()") < watcher.index("spoken.add(")


def test_ownership_defaults_to_the_main_window() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    assert 'options.isVoiceOwner ?? (() => surface === "main")' in source


def test_each_window_reports_its_own_native_visibility() -> None:
    app = (REPO / "shell" / "src" / "App.vue").read_text(encoding="utf-8")
    assert 'useBodySurface("main")' in app
    assert 'useCompanion("main", { isVoiceOwner: () => active.value })' in app
    float_app = (REPO / "shell" / "src" / "FloatApp.vue").read_text(encoding="utf-8")
    assert 'useBodySurface("float")' in float_app
    assert 'useCompanion("float", { isVoiceOwner: () => active.value })' in float_app


def test_manual_voice_input_is_not_gated() -> None:
    """浮窗的语音输入是用户自己发起的，不属于自动朗读，不受此门。"""

    source = COMPANION.read_text(encoding="utf-8")
    start = source.index("async function startTalk")
    end = source.index("\n  }", start)
    assert "surface" not in source[start:end]
