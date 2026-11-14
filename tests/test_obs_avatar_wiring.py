# 把她的叠图层挂进 OBS 的操作脚本：窗口识别与设置拼装。
#
# 叠图层用 Tauri IPC 拿 Core 令牌，浏览器源抓不了它；OBS 只能窗口采集。而窗口句柄
# 每次启动都变，所以这件事做成幂等脚本。这里只钉两件纯逻辑：挑哪个窗口、拼什么字符串。

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "wire_obs_avatar.py"


def _module():
    spec = importlib.util.spec_from_file_location("wire_obs_avatar", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_is_importable_without_obs() -> None:
    """导入不碰 ctypes.windll，也不连 OBS：纯逻辑要能单独取用。"""

    module = _module()
    assert module.OVERLAY_TITLE == "早空推流层"
    assert module.AVATAR_SOURCE == "她的画面"


def test_the_overlay_window_is_picked_by_title() -> None:
    module = _module()
    candidates = [
        ("EnderLilies  ", "UnrealWindow", "EnderLiliesSteam-Win64-Shipping.exe"),
        ("早空推流层", "Tauri Window", "Sora.exe"),
        ("早空推流层", "Tauri Window", "Sora.exe"),
    ]
    picked = module.pick_overlay_window(candidates)
    assert picked == ("早空推流层", "Tauri Window", "Sora.exe")


def test_no_overlay_window_means_none() -> None:
    module = _module()
    assert module.pick_overlay_window([("设置", "CabinetWClass", "explorer.exe")]) is None
    assert module.pick_overlay_window([]) is None


def test_other_windows_sharing_the_process_are_not_picked() -> None:
    """主窗与叠图层是同一个进程，只能靠标题区分。"""

    module = _module()
    candidates = [("早空", "Tauri Window", "Sora.exe")]
    assert module.pick_overlay_window(candidates) is None


def test_the_window_string_uses_the_obs_shape() -> None:
    """OBS 在 Windows 上把窗口存成 标题:类名:进程名。"""

    module = _module()
    text = module.obs_window_string(("早空推流层", "Tauri Window", "Sora.exe"))
    assert text == "早空推流层:Tauri Window:Sora.exe"
