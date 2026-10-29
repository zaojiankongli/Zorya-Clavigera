"""Native self-check for the desktop float window (P-37; made real in P-54).

WHAT IT MEASURES
----------------
It launches the PACKAGED app and reads its real native window state: the float
window's outer size, whether it is topmost, whether it owns a taskbar button,
whether click-through actually lets the click fall through to the window behind
it, and whether a synthetic drag reaches the float page.

One line per check, on the console and in the log:

    CHECK <name> PASS|FAIL|SKIP <detail>

EXIT CODES -- a caller must be able to tell them apart, otherwise "the gate did
not run" and "the gate ran and failed" look the same:

    0  every check ran and passed
    1  at least one check FAILED (a real defect)
    2  the reading was never taken (not Windows, no package, the app could not be
       launched): nothing was measured, so nothing failed
    3  the probe ran, but some checks were SKIPPED (a dependency was missing);
       the checks that did run are still real readings

WHY THIS IS PYTHON AND NOT POWERSHELL
-------------------------------------
The first version of this probe was a PowerShell script that compiled its Win32
helpers with Add-Type. That step needs the CodeDom compiler, and CodeDom creates
the compiler's temp directory *with an explicit ACL*: on this machine that call
is denied with ERROR_ACCESS_DENIED ("A required privilege is not held by the
client") whenever the interpreter above it is the project's venv python, which is
exactly how the packaging flow calls it. Measured, not assumed:

    venv python -> powershell -> Add-Type      FAILS (Win32Exception)
    system python -> powershell -> Add-Type    works
    venv python -> powershell -> csc.exe       works (the compiler itself is fine)

So the probe would have reported "could not run" from the one caller that
matters. ctypes needs no compiler and no temp directory, so the same measurements
now work from any caller -- including scripts/package_portable.py.

USAGE (from the repo root, or from anywhere -- paths resolve against the repo):

    uv run --project core python scripts/native_selfcheck.py
    uv run --project core python scripts/native_selfcheck.py --package dist/sora-portable-29

The one check that CANNOT be automated here: whether the window actually follows
the cursor. Tauri drags through the Win32 modal drag loop, and that loop only
follows the PHYSICAL mouse -- programmatic cursor moves are ignored while it
runs. A human has to drag it once; the script says so in the log.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import re
import struct
import subprocess
import sys
import time
import zlib
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DRIVE_SCRIPT = REPO / "scripts" / "native_float_drive.mjs"
#: The float window is titled with the product name; the main window adds " Sora".
FLOAT_TITLE = "\u65e9\u7a7a"
MAIN_TITLE = FLOAT_TITLE + " Sora"

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_SKIPPED = 2
EXIT_PARTIAL = 3

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
GA_ROOT = 2
SRCCOPY = 0x00CC0020
INPUT_MOUSE = 0
LEFTDOWN = 0x0002
LEFTUP = 0x0004
#: MOUSEEVENTF_* -- the input-queue way to move the mouse. SetCursorPos
#: teleports the cursor; it does NOT put a MOVE through the queue the way a
#: physical mouse does, and a caption drag follows the queue.
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
#: GetSystemMetrics for the virtual screen (the ABSOLUTE coordinates are
#: normalized over it, not over the primary monitor).
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79


def _require_windows() -> None:
    if sys.platform != "win32":
        print(
            "the native layer can only be measured on Windows "
            f"(this is {sys.platform!r})",
            file=sys.stderr,
        )
        raise SystemExit(EXIT_SKIPPED)


# -- Win32 structures (module level: a nested class cannot reference a
# -- sibling through the still half-built outer class) ------------------------
class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_ulong), ("u", _U)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_ulong),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_ushort),
        ("biBitCount", ctypes.c_ushort),
        ("biCompression", ctypes.c_ulong),
        ("biSizeImage", ctypes.c_ulong),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_ulong),
        ("biClrImportant", ctypes.c_ulong),
    ]


@dataclass(frozen=True)
class WindowInfo:
    """One native window, read with Win32 calls (no guessing, no screenshots)."""

    hwnd: int
    title: str
    visible: bool
    left: int
    top: int
    width: int
    height: int
    style: int
    ex_style: int
    dpi: int


class Win32:
    """The Win32 calls the probe needs, bound through ctypes.

    ctypes and not Add-Type: the CodeDom compiler step is the fragile part (see
    the module docstring), and ctypes needs no compiler at all.
    """

    def __init__(self) -> None:
        self._ctypes = ctypes
        self._wintypes = wintypes
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        g32 = ctypes.WinDLL("gdi32", use_last_error=True)

        self.EnumWindows = u32.EnumWindows
        self.EnumWindows.argtypes = [
            ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM),
            wintypes.LPARAM,
        ]
        self.EnumWindows.restype = wintypes.BOOL

        self.GetWindowThreadProcessId = u32.GetWindowThreadProcessId
        self.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.GetWindowThreadProcessId.restype = wintypes.DWORD

        self.GetWindowLongPtrW = u32.GetWindowLongPtrW
        self.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.GetWindowLongPtrW.restype = ctypes.c_ssize_t

        self.IsWindowVisible = u32.IsWindowVisible
        self.IsWindowVisible.argtypes = [wintypes.HWND]
        self.IsWindowVisible.restype = wintypes.BOOL

        self.GetWindowRect = u32.GetWindowRect
        self.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
        self.GetWindowRect.restype = wintypes.BOOL

        self.WindowFromPoint = u32.WindowFromPoint
        self.WindowFromPoint.argtypes = [_POINT]
        self.WindowFromPoint.restype = wintypes.HWND

        self.GetAncestor = u32.GetAncestor
        self.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.GetAncestor.restype = wintypes.HWND

        self.SetCursorPos = u32.SetCursorPos
        self.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        self.SetCursorPos.restype = wintypes.BOOL

        self.GetCursorPos = u32.GetCursorPos
        self.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
        self.GetCursorPos.restype = wintypes.BOOL

        self.GetDpiForWindow = u32.GetDpiForWindow
        self.GetDpiForWindow.argtypes = [wintypes.HWND]
        self.GetDpiForWindow.restype = wintypes.UINT

        self.SetProcessDpiAwarenessContext = u32.SetProcessDpiAwarenessContext
        self.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        self.SetProcessDpiAwarenessContext.restype = wintypes.BOOL

        self.GetWindowTextW = u32.GetWindowTextW
        self.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.GetWindowTextW.restype = ctypes.c_int

        self.SendInput = u32.SendInput
        self.SendInput.argtypes = [
            wintypes.UINT,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        ]
        self.SendInput.restype = wintypes.UINT

        self.PostMessageW = u32.PostMessageW
        self.PostMessageW.argtypes = [
            wintypes.HWND,
            ctypes.c_uint,
            ctypes.c_ssize_t,
            ctypes.c_ssize_t,
        ]
        self.PostMessageW.restype = wintypes.BOOL

        self.ScreenToClient = u32.ScreenToClient
        self.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(_POINT)]
        self.ScreenToClient.restype = wintypes.BOOL

        self.GetSystemMetrics = u32.GetSystemMetrics
        self.GetSystemMetrics.argtypes = [ctypes.c_int]
        self.GetSystemMetrics.restype = ctypes.c_int

        self.GetForegroundWindow = u32.GetForegroundWindow
        self.GetForegroundWindow.argtypes = []
        self.GetForegroundWindow.restype = wintypes.HWND

        self.SetForegroundWindow = u32.SetForegroundWindow
        self.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.SetForegroundWindow.restype = wintypes.BOOL

        self.BringWindowToTop = u32.BringWindowToTop
        self.BringWindowToTop.argtypes = [wintypes.HWND]
        self.BringWindowToTop.restype = wintypes.BOOL

        self.SwitchToThisWindow = u32.SwitchToThisWindow
        self.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
        self.SwitchToThisWindow.restype = None

        self.AttachThreadInput = u32.AttachThreadInput
        self.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        self.AttachThreadInput.restype = wintypes.BOOL

        self.GetWindowThreadProcessId2 = u32.GetWindowThreadProcessId
        self.GetWindowThreadProcessId2.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.GetWindowThreadProcessId2.restype = wintypes.DWORD

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.GetCurrentThreadId = k32.GetCurrentThreadId
        self.GetCurrentThreadId.argtypes = []
        self.GetCurrentThreadId.restype = wintypes.DWORD

        self.GetForegroundWindow = u32.GetForegroundWindow
        self.GetForegroundWindow.argtypes = []
        self.GetForegroundWindow.restype = wintypes.HWND

        self.GetDC = u32.GetDC
        self.GetDC.argtypes = [wintypes.HWND]
        self.GetDC.restype = wintypes.HDC

        self.ReleaseDC = u32.ReleaseDC
        self.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.ReleaseDC.restype = ctypes.c_int

        self.CreateCompatibleDC = g32.CreateCompatibleDC
        self.CreateCompatibleDC.argtypes = [wintypes.HDC]
        self.CreateCompatibleDC.restype = wintypes.HDC

        self.CreateCompatibleBitmap = g32.CreateCompatibleBitmap
        self.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        self.CreateCompatibleBitmap.restype = wintypes.HBITMAP

        self.SelectObject = g32.SelectObject
        self.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        self.SelectObject.restype = wintypes.HGDIOBJ

        self.DeleteObject = g32.DeleteObject
        self.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        self.DeleteObject.restype = wintypes.BOOL

        self.DeleteDC = g32.DeleteDC
        self.DeleteDC.argtypes = [wintypes.HDC]
        self.DeleteDC.restype = wintypes.BOOL

        self.BitBlt = g32.BitBlt
        self.BitBlt.argtypes = [
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HDC,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.DWORD,
        ]
        self.BitBlt.restype = wintypes.BOOL

        self.GetDIBits = g32.GetDIBits
        self.GetDIBits.argtypes = [
            wintypes.HDC,
            wintypes.HBITMAP,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.UINT,
        ]
        self.GetDIBits.restype = ctypes.c_int

    # -- measurements -----------------------------------------------------
    def set_dpi_aware(self) -> bool:
        """PER_MONITOR_AWARE_V2 == -4. Must run before any window is measured."""
        return bool(self.SetProcessDpiAwarenessContext(self._ctypes.c_void_p(-4)))

    def windows_of_process(self, pid: int) -> list[WindowInfo]:
        ctypes = self._ctypes
        wintypes = self._wintypes
        found: list[WindowInfo] = []
        proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            owner = wintypes.DWORD()
            self.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid:
                found.append(self.describe(int(hwnd)))
            return True

        cb = proc_type(callback)
        self.EnumWindows(cb, 0)
        return found

    def describe(self, hwnd: int) -> WindowInfo:
        ctypes = self._ctypes
        buf = ctypes.create_unicode_buffer(256)
        self.GetWindowTextW(hwnd, buf, 256)
        rect = _RECT()
        self.GetWindowRect(hwnd, ctypes.byref(rect))
        dpi = int(self.GetDpiForWindow(hwnd))
        return WindowInfo(
            hwnd=hwnd,
            title=buf.value,
            visible=bool(self.IsWindowVisible(hwnd)),
            left=int(rect.left),
            top=int(rect.top),
            width=int(rect.right - rect.left),
            height=int(rect.bottom - rect.top),
            style=int(self.GetWindowLongPtrW(hwnd, -16)),
            ex_style=int(self.GetWindowLongPtrW(hwnd, -20)),
            dpi=dpi if dpi > 0 else 96,
        )

    def root_at(self, x: int, y: int) -> int:
        point = _POINT(x, y)
        under = self.WindowFromPoint(point)
        if not under:
            return 0
        return int(self.GetAncestor(under, GA_ROOT))

    def cursor_pos(self) -> tuple[int, int]:
        point = _POINT()
        self.GetCursorPos(self._ctypes.byref(point))
        return int(point.x), int(point.y)

    def set_cursor(self, x: int, y: int) -> None:
        self.SetCursorPos(int(x), int(y))

    def send_mouse(self, flags: int) -> int:
        """Inject one mouse event. Returns what SendInput says it inserted."""
        item = _INPUT()
        item.type = INPUT_MOUSE
        item.mi.dwFlags = flags
        return int(self.SendInput(1, self._ctypes.byref(item), self._ctypes.sizeof(_INPUT)))

    def foreground_hwnd(self) -> int:
        return int(self.GetForegroundWindow())

    def post_caption_drag(self, hwnd: int) -> bool:
        """Post the caption drag the way tao does (P-59 diagnostic).

        tao's Windows drag is: ReleaseCapture, then PostMessage(WM_NCLBUTTONDOWN,
        HTCAPTION). Windows answers that with its own caption-drag loop, and the
        loop moves the window on the mouse moves that reach it.

        Posting it here -- from the probe, with the button already down -- asks
        the platform directly whether the loop follows a mouse move at all,
        without the app's own path in between.
        """
        point = _POINT()
        self.GetCursorPos(self._ctypes.byref(point))
        client = _POINT(point.x, point.y)
        self.ScreenToClient(hwnd, self._ctypes.byref(client))
        lparam = ((client.y & 0xFFFF) << 16) | (client.x & 0xFFFF)
        return bool(self.PostMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, lparam))

    def move_mouse(self, x: int, y: int) -> bool:
        """Move the cursor with an injected mouse MOVE -- not SetCursorPos.

        SetCursorPos teleports the cursor; the move never goes through the
        input queue the way a physical mouse's move does. A caption drag
        (WM_NCLBUTTONDOWN's modal loop) follows the window with the moves
        that come through the queue -- so a probe that wants to measure
        "does the window follow" has to inject them that way.

        The ABSOLUTE coordinates are normalized over the VIRTUAL screen
        (MOUSEEVENTF_VIRTUALDESK), not over the primary monitor.
        """
        left = int(self.GetSystemMetrics(SM_XVIRTUALSCREEN))
        top = int(self.GetSystemMetrics(SM_YVIRTUALSCREEN))
        width = int(self.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        height = int(self.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        if width <= 0 or height <= 0:
            return False
        item = _INPUT()
        item.type = INPUT_MOUSE
        item.mi.dx = int((x - left) * 65535 / max(1, width - 1))
        item.mi.dy = int((y - top) * 65535 / max(1, height - 1))
        item.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        return self.SendInput(1, self._ctypes.byref(item), self._ctypes.sizeof(_INPUT)) == 1

    def activate(self, hwnd: int) -> bool:
        """Bring the float window to the foreground, and report whether it worked.

        A synthetic click only reaches a page that is in the foreground: the
        WebView2 of a background window never sees the pointer event, and the
        check then fails for a reason that has nothing to do with the product.

        Windows refuses SetForegroundWindow from a process that does not own
        the foreground (the foreground lock), so the probe tries, in order:
        the documented path (attach to the foreground thread, then set it),
        and SwitchToThisWindow, which the shell has no say over.

        The caller must check the result: a probe that reports "the click did
        not arrive" when the window was never in the foreground is measuring
        itself, not the product.
        """
        self.BringWindowToTop(hwnd)
        foreground = self.GetForegroundWindow()
        target_thread = self.GetWindowThreadProcessId2(hwnd, None)
        current_thread = int(self.GetCurrentThreadId())
        attached = False
        if foreground and target_thread:
            attached = bool(self.AttachThreadInput(current_thread, target_thread, True))
        try:
            self.SetForegroundWindow(hwnd)
        finally:
            if attached:
                self.AttachThreadInput(current_thread, target_thread, False)
        if self.GetForegroundWindow() != hwnd:
            self.SwitchToThisWindow(hwnd, True)
            time.sleep(0.2)
        return self.GetForegroundWindow() == hwnd

    def grab_rgb_rows(self, left: int, top: int, width: int, height: int) -> list[bytes]:
        """Copy a screen rectangle into RGB rows (top row first)."""
        ctypes = self._ctypes
        desktop = self.GetDC(None)
        mem = self.CreateCompatibleDC(desktop)
        bitmap = self.CreateCompatibleBitmap(desktop, width, height)
        old = self.SelectObject(mem, bitmap)
        try:
            self.BitBlt(mem, 0, 0, width, height, desktop, left, top, SRCCOPY)
            header = _BITMAPINFOHEADER()
            header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            header.biWidth = width
            header.biHeight = -height  # top-down
            header.biPlanes = 1
            header.biBitCount = 32
            header.biCompression = 0
            buf = ctypes.create_string_buffer(width * height * 4)
            self.GetDIBits(
                mem,
                bitmap,
                0,
                height,
                ctypes.byref(buf),
                ctypes.byref(header),
                0,
            )
            raw = buf.raw
            rows = []
            for row in range(height):
                start = row * width * 4
                line = raw[start : start + width * 4]
                rows.append(bytes(bytearray(line[i + 2] for i in range(0, len(line), 4))))
            return rows
        finally:
            self.SelectObject(mem, old)
            self.DeleteObject(bitmap)
            self.DeleteDC(mem)
            self.ReleaseDC(None, desktop)


def write_png(path: Path, rows: list[bytes]) -> None:
    """Write RGB rows as a PNG. zlib is in the standard library, so no extra dep."""
    height = len(rows)
    width = len(rows[0]) // 3 if height else 0
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return (
            struct.pack(">I", len(data))
            + body
            + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


class Report:
    """The log: the same lines on the console and in the file, in order."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("w", encoding="utf-8")
        self.failed = 0
        self.skipped = 0

    def say(self, text: str) -> None:
        self._handle.write(text + "\n")
        self._handle.flush()
        print(text, flush=True)

    def check(self, name: str, ok: bool, detail: str) -> None:
        if ok:
            self.say(f"CHECK {name} PASS {detail}")
        else:
            self.failed += 1
            self.say(f"CHECK {name} FAIL {detail}")

    def skip(self, name: str, detail: str) -> None:
        self.skipped += 1
        self.say(f"CHECK {name} SKIP {detail}")

    def close(self) -> None:
        self._handle.close()


def newest_package(repo: Path) -> Path | None:
    """The highest-numbered dist/sora-portable-N that really has a Sora.exe."""
    dist = repo / "dist"
    if not dist.is_dir():
        return None
    found = []
    for entry in dist.glob("sora-portable-*"):
        if not entry.is_dir() or not (entry / "Sora.exe").exists():
            continue
        suffix = entry.name.removeprefix("sora-portable-")
        if suffix.isdigit():
            found.append((int(suffix), entry))
    if not found:
        return None
    return max(found)[1]


def run_drive(action: str, env: dict[str, str], workdir: Path) -> str:
    """Drive the float from inside the app's own webview (WebView2 CDP).

    The output goes to files, not to a pipe: a pipe's read end is inherited by
    descendants, and the probe must not be held open by whatever the driver
    spawns.
    """
    out_path = workdir / f"drive-{action}.out.txt"
    err_path = workdir / f"drive-{action}.err.txt"
    with out_path.open("wb") as out_file, err_path.open("wb") as err_file:
        try:
            subprocess.run(
                ["node", str(DRIVE_SCRIPT), action],
                cwd=str(REPO),
                stdout=out_file,
                stderr=err_file,
                env=env,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return f"DRIVE_ERROR {exc}"
    return out_path.read_text(encoding="utf-8", errors="replace") + err_path.read_text(
        encoding="utf-8", errors="replace"
    )


def kill_tree(pid: int) -> None:
    """Stop the app this probe started, and everything it started.

    Only this tree: killing every "*sora*" process on the machine would close
    the app the user is actually using.
    """
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv: list[str] | None = None) -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    _require_windows()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--package",
        default="",
        help="the packaged app to measure (default: the newest dist/sora-portable-N)",
    )
    parser.add_argument(
        "--out",
        default=str(REPO / "dist" / "native-selfcheck.txt"),
        help="where the log goes (default: dist/native-selfcheck.txt)",
    )
    parser.add_argument(
        "--data-root",
        default="",
        help=(
            "the probe's data root; it must live OUTSIDE the package "
            "(default: dist/native-selfcheck-data)"
        ),
    )
    parser.add_argument("--cdp-port", type=int, default=9222, help="the WebView2 debug port")
    parser.add_argument(
        "--app-cwd",
        choices=("package", "data-root"),
        default="package",
        help=(
            "the app's working directory: 'package' (what a user gets when they "
            "double-click the launcher) or 'data-root' (keeps the package clean)"
        ),
    )
    parser.add_argument(
        "--warmup-seconds",
        type=int,
        default=16,
        help="how long to wait for the app to come up (default: 16)",
    )
    args = parser.parse_args(argv)

    report = Report(Path(args.out))
    try:
        return _run(args, report)
    finally:
        report.close()


def _run(args: argparse.Namespace, report: Report) -> int:
    package = Path(args.package) if args.package else newest_package(REPO)
    if package is None:
        report.check("probe.package", False, "no package given and no dist/sora-portable-N found")
        report.say("SELFCHECK_FAILED")
        return EXIT_FAILED
    package = package.resolve()
    if not (package / "Sora.exe").exists():
        report.check("probe.package", False, f"package not found: {package}")
        report.say("SELFCHECK_FAILED")
        return EXIT_FAILED
    report.check("probe.package", True, f"Sora.exe in {package}")
    report.say(f"PACKAGE {package}")

    # The probe's data root lives OUTSIDE the package: a packaged folder is a
    # shipped artefact, and the self-check must not leave test-data/ and
    # debug.log inside it.
    data_root = Path(args.data_root) if args.data_root else REPO / "dist" / "native-selfcheck-data"
    data_root = data_root.resolve()
    if data_root == package or package in data_root.parents:
        report.say(
            "SELFCHECK_SKIPPED the probe data root must live outside the package: "
            f"{data_root}"
        )
        return EXIT_SKIPPED
    data_root.mkdir(parents=True, exist_ok=True)
    report.say(f"PROBE_DATA_ROOT {data_root}")

    win = Win32()
    dpi_ok = win.set_dpi_aware()
    report.check("probe.dpi_aware", dpi_ok, "SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)")

    env = dict(os.environ)
    env["SORA_DATA_ROOT"] = str(data_root)
    env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={args.cdp_port}"
    env["SORA_CDP_PORT"] = str(args.cdp_port)
    env["TEMP"] = str(data_root)
    env["TMP"] = str(data_root)

    stdout_path = data_root / "selfcheck-stdout.txt"
    stderr_path = data_root / "selfcheck-stderr.txt"
    with stdout_path.open("wb") as out_file, stderr_path.open("wb") as err_file:
        try:
            app_cwd = data_root if args.app_cwd == "data-root" else package
            app = subprocess.Popen(
                [str(package / "Sora.exe")],
                cwd=str(app_cwd),
                stdout=out_file,
                stderr=err_file,
                env=env,
            )
        except OSError as exc:
            report.say(f"ERROR: {exc}")
            report.say("SELFCHECK_SKIPPED the packaged app could not be launched here")
            return EXIT_SKIPPED
    report.say(f"LAUNCHED pid={app.pid} package={package}")
    try:
        time.sleep(args.warmup_seconds)
        return _measure(win, app, args, report, env, data_root)
    finally:
        kill_tree(app.pid)


def _measure(
    win: Win32,
    app: subprocess.Popen,
    args: argparse.Namespace,
    report: Report,
    env: dict[str, str],
    data_root: Path,
) -> int:
    def windows() -> list[WindowInfo]:
        return win.windows_of_process(app.pid)

    def find_float(rows: list[WindowInfo]) -> WindowInfo | None:
        for row in rows:
            if row.title == FLOAT_TITLE:
                return row
        return None

    def find_main(rows: list[WindowInfo]) -> WindowInfo | None:
        for row in rows:
            if row.title == MAIN_TITLE:
                return row
        return None

    rows = windows()
    float_win = find_float(rows)
    main_win = find_main(rows)
    report.check(
        "probe.float_found",
        float_win is not None,
        "float title=" + (float_win.title if float_win else "<none>"),
    )
    report.check(
        "probe.main_found",
        main_win is not None,
        "main title=" + (main_win.title if main_win else "<none>"),
    )
    if float_win is None or main_win is None:
        report.say("SELFCHECK_FAILED")
        return EXIT_FAILED

    # size: the float's OUTER size must equal the configured size (a decorated
    # window is bigger than its client area).
    scale = float_win.dpi / 96.0
    expect_w = int(380 * scale)
    expect_h = int(600 * scale)
    report.check(
        "float.size",
        float_win.width == expect_w and float_win.height == expect_h,
        f"outer={float_win.width}x{float_win.height}"
        f" expected={expect_w}x{expect_h} dpi={float_win.dpi}",
    )

    # the two native traits that must hold together, on the HIDDEN float too
    report.check(
        "float.topmost",
        bool(float_win.ex_style & WS_EX_TOPMOST),
        f"ex=0x{float_win.ex_style:08X}",
    )
    report.check(
        "float.no_taskbar",
        bool(float_win.ex_style & WS_EX_TOOLWINDOW) and not (float_win.ex_style & WS_EX_APPWINDOW),
        f"ex=0x{float_win.ex_style:08X}",
    )

    drive_ready = (REPO / "shell" / "node_modules" / "playwright").exists()
    node_found = any(
        (Path(part) / "node.exe").exists()
        for part in (env.get("PATH") or "").split(os.pathsep)
        if part
    )
    if not (drive_ready and node_found):
        for name in (
            "body.switch",
            "float.topmost_shown",
            "float.no_taskbar_shown",
            "float.hit_test",
            "drag.input_reaches",
            "drag.platform_ok",
            "clickthrough.bit",
            "float.no_taskbar_clickthrough",
            "clickthrough.effect",
        ):
            report.skip(name, "node or shell/node_modules/playwright is missing")
        return _finish(report, data_root, win, float_win)

    report.say(run_drive("show", env, data_root).strip())
    time.sleep(3)
    rows = windows()
    float_win = find_float(rows)
    main_win = find_main(rows)
    if float_win is None or main_win is None:
        report.say("SELFCHECK_FAILED")
        return EXIT_FAILED
    report.check(
        "body.switch",
        float_win.visible and not main_win.visible,
        f"float_visible={float_win.visible} main_visible={main_win.visible}",
    )
    report.check(
        "float.topmost_shown",
        bool(float_win.ex_style & WS_EX_TOPMOST),
        f"ex=0x{float_win.ex_style:08X}",
    )
    report.check(
        "float.no_taskbar_shown",
        bool(float_win.ex_style & WS_EX_TOOLWINDOW) and not (float_win.ex_style & WS_EX_APPWINDOW),
        f"ex=0x{float_win.ex_style:08X}",
    )

    # The handle's position: it is the one point on the float that is guaranteed
    # to have CONTENT. The middle of the float can be a transparent hole (the
    # bubble is small), and a click there legitimately reaches whatever is
    # behind -- so a hit test there would measure the art, not the window.
    report.say(run_drive("watch-drag", env, data_root).strip())
    handle_line = run_drive("handle", env, data_root)
    report.say(handle_line.strip())
    hx = 0
    hy = 0
    match = re.search(r'\{"x":([0-9.]+),"y":([0-9.]+).*?"dpr":([0-9.]+)', handle_line)
    if match:
        rx, ry, dpr = float(match.group(1)), float(match.group(2)), float(match.group(3))
        hx = int(float_win.left + rx * dpr)
        hy = int(float_win.top + ry * dpr)

    # hit test before click-through: on the handle, the float IS under the cursor
    under = win.root_at(hx, hy)
    report.check(
        "float.hit_test",
        under == float_win.hwnd,
        f"point={hx},{hy} under_root={under} float={float_win.hwnd}",
    )

    # drag: the input reaches the page and the platform accepts the request
    if hx:
        # The float has to be the foreground window, or the WebView2 never sees
        # the pointer event -- and the check would be measuring the probe
        # instead of the product.
        activated = win.activate(float_win.hwnd)
        time.sleep(0.4)
        cursor = win.cursor_pos()
        # The float's rectangle BEFORE the drag: "does the window follow the
        # cursor" is a question about the window, so it needs the window's own
        # before and after.
        before = win.describe(float_win.hwnd)
        # The move goes through the input queue (an injected mouse MOVE), not
        # through SetCursorPos: a caption drag follows the queue, and a
        # teleported cursor never enters it.
        win.move_mouse(hx, hy)
        time.sleep(0.3)
        landed = win.root_at(hx, hy)
        foreground = win.foreground_hwnd()
        down = win.send_mouse(LEFTDOWN)
        time.sleep(0.3)
        win.move_mouse(hx + 120, hy + 80)
        time.sleep(0.4)
        cursor_mid = win.cursor_pos()
        up = win.send_mouse(LEFTUP)
        time.sleep(0.5)
        after = win.describe(float_win.hwnd)
        followed = after.left != before.left or after.top != before.top
        report.say(
            "DRAG_DIAGNOSTIC window_follows="
            + f"({before.left},{before.top})->({after.left},{after.top})"
            + f" cursor=({cursor[0]},{cursor[1]})->({cursor_mid[0]},{cursor_mid[1]})"
            + f" followed={followed}"
        )
        # The same drag, but with the platform's own message posted by the
        # probe: does the caption loop follow a mouse move at all? (P-59)
        platform_before = win.describe(float_win.hwnd)
        win.post_caption_drag(float_win.hwnd)
        time.sleep(0.3)
        win.move_mouse(hx + 240, hy + 160)
        time.sleep(0.5)
        platform_after = win.describe(float_win.hwnd)
        report.say(
            "DRAG_DIAGNOSTIC platform_caption_drag="
            + f"({platform_before.left},{platform_before.top})"
            + f"->({platform_after.left},{platform_after.top})"
            + " (the platform's own message, posted the way tao posts it)"
        )
        win.move_mouse(hx, hy)
        time.sleep(0.3)

        events_line = run_drive("drag-events", env, data_root)
        if not activated:
            report.skip(
                "drag.input_reaches",
                "the float could not be brought to the foreground, so a synthetic"
                " click cannot reach its page: the reading was never taken",
            )
        else:
            report.check(
                "drag.input_reaches",
                '"trusted":true' in events_line,
                events_line.strip()
                + f" | cursor={cursor} landed={landed} foreground={foreground}"
                + f" float={float_win.hwnd} sendinput={down}/{up}",
            )
        win.set_cursor(cursor[0], cursor[1])
    else:
        report.check("drag.input_reaches", False, "no drag handle position: " + handle_line.strip())
    start_line = run_drive("start-drag", env, data_root)
    report.check("drag.platform_ok", '"ok":true' in start_line, start_line.strip())

    # click-through: the bit, and the user-visible effect
    report.say(run_drive("click-through", env, data_root).strip())
    time.sleep(3)
    rows = windows()
    float_win = find_float(rows)
    if float_win is None:
        report.say("SELFCHECK_FAILED")
        return EXIT_FAILED
    report.check(
        "clickthrough.bit",
        bool(float_win.ex_style & WS_EX_TRANSPARENT),
        f"ex=0x{float_win.ex_style:08X}",
    )
    report.check(
        "float.no_taskbar_clickthrough",
        bool(float_win.ex_style & WS_EX_TOOLWINDOW) and not (float_win.ex_style & WS_EX_APPWINDOW),
        f"ex=0x{float_win.ex_style:08X}",
    )
    under2 = win.root_at(hx, hy)
    report.check(
        "clickthrough.effect",
        under2 != float_win.hwnd,
        f"point={hx},{hy} under_root={under2} float={float_win.hwnd}",
    )
    report.say(run_drive("click-through-off", env, data_root).strip())
    return _finish(report, data_root, win, float_win)


def _finish(report: Report, data_root: Path, win: Win32, float_win: WindowInfo) -> int:
    """The screenshot of the float's own rectangle (never the whole desktop)."""
    try:
        rows = win.grab_rgb_rows(float_win.left, float_win.top, float_win.width, float_win.height)
        shot = data_root / "native-float-shot.png"
        write_png(shot, rows)
        report.say(f"SHOT_SAVED {shot} (float rect only)")
    except OSError as exc:
        report.say(f"SHOT_FAILED {exc}")
    report.say(
        "NOTE the window-follows-the-cursor step is NOT automatable here, and this"
        " is what was measured (2026-07-21): the injected mouse move DOES reach the"
        " cursor (the page sees the pointer event at the handle), the platform DOES"
        " accept the drag request, and the window still does NOT move -- and the"
        " platform's OWN caption message, posted the way tao posts it, does not"
        " move it either. So the limit is the synthetic input, not the app's"
        " path. A human has to drag it once with a real mouse."
    )
    stderr_path = data_root / "selfcheck-stderr.txt"
    if stderr_path.exists():
        tail = stderr_path.read_text(encoding="utf-8", errors="replace").splitlines()[-6:]
        report.say("\n".join(tail))
    if report.failed:
        report.say(f"SELFCHECK_FAILED {report.failed} check(s) failed")
        return EXIT_FAILED
    if report.skipped:
        report.say(f"SELFCHECK_PARTIAL {report.skipped} check(s) skipped")
        return EXIT_PARTIAL
    report.say("SELFCHECK_OK")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
