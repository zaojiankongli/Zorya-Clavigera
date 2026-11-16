# R6b 的门禁：推流层是一扇单独的可抓取窗口。
#
# 结构断言避免的是「文件在、但没有任何入口指向它」这类半成品：叠图层必须被
# vite 打包、被按钮打开、并且只渲染形象。

from __future__ import annotations

from pathlib import Path

import pytest
from node_runtime import find_node, run_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "overlayWindow.test.mjs"


def test_the_overlay_page_and_entry_exist() -> None:
    html = (SHELL / "overlay.html").read_text(encoding="utf-8")
    assert 'src="/src/overlay.ts"' in html
    assert "background: transparent" in html, "叠图层必须是透明底，否则抓出来是黑块"
    entry = (SHELL / "src" / "overlay.ts").read_text(encoding="utf-8")
    assert "StreamOverlay" in entry


def test_vite_builds_the_overlay_entry() -> None:
    config = (SHELL / "vite.config.ts").read_text(encoding="utf-8")
    assert 'overlay: "overlay.html"' in config, "没有打包入口，叠图层永远不会被构建"


def test_the_overlay_window_neither_speaks_nor_counts_as_presence() -> None:
    """叠加层是抓取面：它不能成为第二个朗读所有者，也不参与屏幕在场测量。

    默认面是 main，而 main 认领朗读所有权：叠图层不声明自己的面时，它会自动
    合成并播放 voice.audio，与主窗叠成两份声音（speech-ownership-window-20261103.md
    要求同一时刻最多一个窗口朗读）。
    """

    component = (SHELL / "src" / "StreamOverlay.vue").read_text(encoding="utf-8")
    assert 'useCompanion("overlay")' in component, "叠加层没有声明自己的面，会认领朗读所有权"
    store = (SHELL / "src" / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    assert '"main" | "float" | "overlay"' in store, "面类型没有 overlay"
    block = store.split("async function reportPresence", 1)[1].split("\n  }", 1)[0]
    assert 'surface === "overlay"' in block, "叠加层会把自己的可见时间报成屏幕在场"


def test_the_component_renders_only_the_avatar() -> None:
    component = (SHELL / "src" / "StreamOverlay.vue").read_text(encoding="utf-8")
    assert 'data-testid="stream-overlay"' in component
    assert "<AvatarStage" in component
    for chat_surface in ("ChatPane", "composer", "send-button"):
        assert chat_surface not in component, f"叠图层不该包含 {chat_surface}"


def test_the_overlay_shows_her_current_sentence() -> None:
    """叠图层要有字幕：观众听得到声音却没有字。"""

    component = (SHELL / "src" / "StreamOverlay.vue").read_text(encoding="utf-8")
    assert 'data-testid="stream-overlay-subtitle"' in component
    assert "currentSubtitle" in component, "字幕内容必须来自那个可单独测的判定"
    # 字幕仍然不是对话界面：叠图层不许长出聊天。
    for chat_surface in ("ChatPane", "composer", "send-button"):
        assert chat_surface not in component


def test_the_subtitle_judgement_behaviour_check() -> None:
    """字幕判定用真实模块跑：只说最后一句、说完就撤、不猜。"""

    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the subtitle check needs it")
    result = run_node(node, SHELL / "e2e" / "subtitle.test.mjs", cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "字幕判定被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "SUBTITLE_OK" in result.stdout


def test_the_overlay_prefers_the_lyric_while_singing() -> None:
    """G4：唱歌时字幕是逐行歌词，判定来自可单独测的纯函数。"""

    component = (SHELL / "src" / "StreamOverlay.vue").read_text(encoding="utf-8")
    assert "currentLyric" in component, "歌词必须来自那个可单独测的判定"
    assert "songLyric" in component
    store = (SHELL / "src" / "composables" / "useCompanion.ts").read_text(encoding="utf-8")
    for event in ("song.start", "song.audio", "song.lyric", "song.end"):
        assert f'reply.type === "{event}"' in store, f"壳没有接 {event}"


def test_the_lyric_judgement_behaviour_check() -> None:
    """歌词判定用真实模块跑：唱时显示、唱完留白再撤、不猜。"""

    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the lyric check needs it")
    result = run_node(node, SHELL / "e2e" / "lyric.test.mjs", cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "歌词判定被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "LYRIC_OK" in result.stdout


def test_the_emotion_gesture_check() -> None:
    """情绪手势判定用真实模块跑：启动不动、没变不重播、没配对不播。"""

    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the emotion gesture check needs it")
    result = run_node(node, SHELL / "e2e" / "emotionMotion.test.mjs", cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "情绪手势判定被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "EMOTION_MOTION_OK" in result.stdout


def test_the_main_window_opens_it() -> None:
    app = (SHELL / "src" / "App.vue").read_text(encoding="utf-8")
    assert 'data-testid="open-stream-overlay"' in app
    assert "toggleOverlayWindow" in app


def test_the_opener_has_both_window_paths() -> None:
    source = (SHELL / "src" / "stream" / "overlayWindow.ts").read_text(encoding="utf-8")
    assert "__TAURI_INTERNALS__" in source, "浏览器开发路径"
    assert "WebviewWindow" in source, "Tauri 独立窗口路径"
    # 创建必须有等待上限：静默失败会让 Promise 永远挂着，错误横幅也就永远不出现。
    assert "CREATE_TIMEOUT_MS" in source and "setTimeout" in source
    # 弹窗被拦截时 window.open 返回 null，不能当作成功。
    assert "opened === null" in source
    # 连点两次复用同一次创建流程，而不是撞上重复标签。
    assert "creating" in source
    # 置顶无边框窗口必须能关掉。
    assert "closeOverlayWindow" in source and "toggleOverlayWindow" in source


def test_the_opener_behaviour_check() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the overlay opener check needs it")
    result = run_node(node, SCRIPT, cwd=SHELL, timeout_s=120)
    assert result.returncode == 0, (
        "推流层窗口判定被破坏:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "STREAM_OVERLAY_OK" in result.stdout
