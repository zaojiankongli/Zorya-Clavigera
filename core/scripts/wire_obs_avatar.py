# 把她的叠图层挂进 OBS 的四个分段场景。
#
# 叠图层是一扇独立的透明窗口（overlay.html），用 Tauri IPC 拿 Core 的令牌，所以
# 浏览器源抓不了它——它没有 Tauri 的注入，连不上 Core。OBS 抓它的唯一方式是窗口
# 采集。而窗口句柄每次启动都变，手配一次下次就失效，所以这件事做成脚本。
#
# 用法：先把 Sora 与 OBS 都打开、在主窗点开推流层，然后
#
#     cd core; uv run python scripts/wire_obs_avatar.py
#
# 脚本是幂等的：源已存在就只更新它绑定的窗口，场景项已存在就跳过。

from __future__ import annotations

import asyncio
import ctypes
import sys
from ctypes import wintypes

from sora.capability.broadcast import DEFAULT_SCENES, ObsConfig, ObsController

#: 叠图层窗口的标题（overlayWindow.ts 里创建时写的）。
OVERLAY_TITLE = "早空推流层"
#: 写进 OBS 的源名。可见的中文，用户能在源列表里认出来。
AVATAR_SOURCE = "她的画面"


def pick_overlay_window(candidates: list[tuple[str, str, str]]) -> tuple[str, str, str] | None:
    """从 (标题, 类名, 进程名) 里挑出叠图层那一个；没有就 None。

    只认标题包含 OVERLAY_TITLE 的窗口：进程名会随打包方式变，标题是代码里写定的。
    多个同名窗口时取第一个——Tauri 用 label 去重，正常只会有一个。
    """

    for title, _class_name, _process in candidates:
        if OVERLAY_TITLE in title:
            return (title, _class_name, _process)
    return None


def obs_window_string(window: tuple[str, str, str]) -> str:
    """拼成 OBS 的 window 设置值：标题:类名:进程名。

    这个格式是 OBS 在 Windows 上自己写的形状（看它的 window_capture 设置就知道）。
    """

    title, class_name, process = window
    return f"{title}:{class_name}:{process}"


def _process_name(pid: int) -> str:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(1024)
        if not ctypes.windll.kernel32.QueryFullProcessImageNameW(
            handle, 0, buffer, ctypes.byref(size)
        ):
            return ""
        return buffer.value.rsplit("\\", 1)[-1]
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def enumerate_windows() -> list[tuple[str, str, str]]:
    """所有可见且有标题的顶层窗口。"""

    user32 = ctypes.windll.user32
    results: list[tuple[str, str, str]] = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, class_name, 256)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        results.append((title.value, class_name.value, _process_name(pid.value)))
        return True

    user32.EnumWindows(proc_type(callback), 0)
    return results


async def wire(controller: ObsController, window: tuple[str, str, str] | None) -> int:
    scenes = list(dict.fromkeys(DEFAULT_SCENES.values()))
    window_value = obs_window_string(window) if window else ""

    existing = await controller.request("GetInputList")
    names = {item["inputName"] for item in existing.get("data", {}).get("inputs", [])}

    if AVATAR_SOURCE not in names:
        created = await controller.request(
            "CreateInput",
            {
                "sceneName": scenes[0],
                "inputName": AVATAR_SOURCE,
                "inputKind": "window_capture",
                "inputSettings": {"window": window_value},
                "sceneItemEnabled": True,
            },
        )
        print("创建源", AVATAR_SOURCE, "->", created.get("ok"), created.get("error") or "")
    else:
        updated = await controller.request(
            "SetInputSettings",
            {"inputName": AVATAR_SOURCE, "inputSettings": {"window": window_value}},
        )
        print("更新源", AVATAR_SOURCE, "->", updated.get("ok"), updated.get("error") or "")

    for scene in scenes:
        listed = await controller.request("GetSceneItemList", {"sceneName": scene})
        items = listed.get("data", {}).get("sceneItems", [])
        if any(item.get("sourceName") == AVATAR_SOURCE for item in items):
            print("  场景", scene, "已有该源")
            continue
        added = await controller.request(
            "CreateSceneItem",
            {"sceneName": scene, "sourceName": AVATAR_SOURCE, "sceneItemEnabled": True},
        )
        print("  场景", scene, "加入 ->", added.get("ok"), added.get("error") or "")

    return 0


def main() -> int:
    config = ObsConfig.from_env()
    if not config.usable:
        print("OBS 没有配置：在设置页填 WebSocket 密码（或设 SORA_OBS_PASSWORD）")
        return 2

    window = pick_overlay_window(enumerate_windows())
    if window is None:
        print("没有找到标题为", OVERLAY_TITLE, "的窗口")
        print("先启动 Sora 并在主窗点开推流层，再重跑本脚本")
    else:
        print("找到叠图层窗口:", obs_window_string(window))

    async def run() -> int:
        controller = ObsController(config)
        if not await controller.connect():
            print("连不上 OBS：确认 WebSocket 服务器已启用")
            return 1
        try:
            return await wire(controller, window)
        finally:
            await controller.close()

    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
