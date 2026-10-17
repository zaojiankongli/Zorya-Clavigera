from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WS_RECV_TIMEOUT_S = 30.0


@dataclass
class SoakConfig:
    messages: int = 20
    interval_s: float = 0.2
    text: str = "soak 负载消息：今天继续写一点共同的故事。"
    restart_after: int | None = None  # None = no restart drill
    data_dir: Path | None = None
    python_executable: str | None = None
    # The drill measures load/latency/persistence, not her reply schedule. The
    # product default (SORA_PACING unset -> human) parks every message sent
    # outside her workday window, so a nightly run would wait forever on an ack
    # that has no reply to deliver and fail with a TimeoutError. Pinning the
    # instant mode here makes the drill read the same at any hour; the parking
    # path has its own clock-independent coverage (tests/test_reply_hold.py,
    # tests/test_deferred_reply.py, test_gateway.py's deferred regression).
    pacing: str = "off"


@dataclass
class SoakReport:
    duration_s: float = 0.0
    sent: int = 0
    acked: int = 0
    failed: int = 0
    restart_resumed: bool = False
    snapshot_messages_after_restart: int = 0
    db_bytes_start: int = 0
    db_bytes_end: int = 0
    rss_start: int | None = None
    rss_end: int | None = None
    rss_peak: int | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = {
            "duration_s": round(self.duration_s, 2),
            "sent": self.sent,
            "acked": self.acked,
            "failed": self.failed,
            "restart_resumed": self.restart_resumed,
            "snapshot_messages_after_restart": self.snapshot_messages_after_restart,
            "db_bytes_start": self.db_bytes_start,
            "db_bytes_end": self.db_bytes_end,
            "db_bytes_growth": self.db_bytes_end - self.db_bytes_start,
            "rss_start": self.rss_start,
            "rss_end": self.rss_end,
            "rss_peak": self.rss_peak,
            # cross-process working-set queries are virtualized under some
            # restricted/sandboxed environments (constant clamped values);
            # treat rss as best-effort, run the CLI unsandboxed for real numbers
            "rss_note": "best-effort; sandboxed environments may clamp cross-process values",
        }
        if self.errors:
            d["errors"] = self.errors
        return d


def _rss_bytes(pid: int) -> int | None:
    """Working set of a process via psapi; None when unavailable (non-Windows)."""
    if os.name != "nt":
        return None
    try:
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
        PROCESS_QUERY_INFORMATION = 0x0400
        handle = k32.OpenProcess(PROCESS_QUERY_INFORMATION, False, pid)
        if not handle:
            return None
        try:
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(pmc), pmc.cb):
                return None
            return int(pmc.WorkingSetSize)
        finally:
            k32.CloseHandle(handle)
    except Exception:
        return None


class _CoreProc:
    def __init__(
        self, data_dir: Path, python_executable: str, *, pacing: str | None = None
    ) -> None:
        self.data_dir = data_dir
        self.python_executable = python_executable
        self.pacing = pacing
        self.proc: subprocess.Popen[str] | None = None
        self.port = 0
        self.token = ""

    def start(self) -> None:
        cmd = [
            self.python_executable,
            "-m",
            "sora",
            "--data-dir",
            str(self.data_dir),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ]
        env = None
        if self.pacing is not None:
            # Explicit, not inherited: the drill must not pick up whatever
            # SORA_PACING the developer's shell happens to export.
            env = {**os.environ, "SORA_PACING": self.pacing}
        self.proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        for _ in range(20):
            if "SORA_CORE_READY" in line:
                break
            line = self.proc.stdout.readline()
        if "SORA_CORE_READY" not in line:
            raise RuntimeError(f"core did not announce READY: {line!r}")
        for part in line.split():
            if part.startswith("port="):
                self.port = int(part.removeprefix("port="))
            elif part.startswith("token="):
                self.token = part.removeprefix("token=")

    def stop(self) -> None:
        if self.proc is not None:
            with contextlib.suppress(Exception):
                self.proc.terminate()
                self.proc.wait(timeout=10)
            self.proc = None

    def db_bytes(self) -> tuple[int, int]:
        db = self.data_dir / "state.db"
        wal = Path(str(db) + "-wal")
        return (
            db.stat().st_size if db.exists() else 0,
            wal.stat().st_size if wal.exists() else 0,
        )


async def run_soak(config: SoakConfig) -> SoakReport:
    """WS-driven soak against a real spawned core (offline model, zero providers).

    Miniature of the M5 continuous-run gate: message load, db growth sampling,
    process memory sampling, and an optional kill/restart persistence drill.
    A short run is evidence of wiring, NOT a 30/90-day trial.
    """
    import websockets

    report = SoakReport()
    # Explicit `dir=`, like `subproc.run_bounded`.
    #
    # `tempfile.mkdtemp(prefix="sora-soak-")` used the ambient root, and on this
    # machine `gettempdir()` falls back to `core/` because %TEMP% refuses file
    # creation. Measured 2026-10-18: it returns
    # `...\ai计划_new\core\sora-soak-vs0986s3` -- a soak drill's data directory
    # inside the repository, which is exactly the litter the scratch fence
    # exists to prevent.
    #
    # `pin_scratch_root()` is idempotent and returns None when the ambient root
    # is already usable, so this is a no-op on a healthy machine.
    data_dir = config.data_dir
    if data_dir is None:
        from sora.scratch import pin_scratch_root

        pinned = pin_scratch_root()
        data_dir = Path(
            tempfile.mkdtemp(
                prefix="sora-soak-",
                dir=str(pinned) if pinned is not None else None,
            )
        )
    data_dir.mkdir(parents=True, exist_ok=True)
    py = config.python_executable or sys.executable
    core = _CoreProc(data_dir, py, pacing=config.pacing)
    started = time.monotonic()
    try:
        core.start()
        async with websockets.connect(f"ws://127.0.0.1:{core.port}/ws") as ws:
            await ws.send(
                json.dumps(
                    {"v": 1, "revision": 0, "type": "auth", "payload": {"token": core.token}}
                )
            )
            ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=WS_RECV_TIMEOUT_S))
            if ack.get("type") != "hello.ack":
                raise RuntimeError("auth failed")
            conversation_id: str | None = None
            for i in range(1, config.messages + 1):
                report.sent = i
                await ws.send(
                    json.dumps(
                        {
                            "v": 1,
                            "revision": 0,
                            "type": "conversation.send",
                            "payload": {"conversation_id": conversation_id, "text": config.text},
                        }
                    )
                )
                # events arrive in any order; success ends with delta(done=True)+
                # conversation.message, NOT a terminal run_state (cancel/error
                # only) — see RunController._consume
                saw_ack = False
                done = False
                status = "complete"
                while not (saw_ack and done):
                    raw = await asyncio.wait_for(ws.recv(), timeout=WS_RECV_TIMEOUT_S)
                    msg = json.loads(raw)
                    if msg.get("type") == "error":
                        raise RuntimeError(f"core error: {msg.get('payload', {}).get('message')}")
                    mtype = msg.get("type")
                    if mtype == "conversation.ack":
                        conversation_id = msg["payload"].get("conversation_id") or conversation_id
                        saw_ack = True
                    elif mtype == "conversation.delta" and msg.get("payload", {}).get("done"):
                        done = True
                    elif (
                        mtype == "conversation.run_state"
                        and msg.get("payload", {}).get("status")
                        in ("complete", "error", "cancelled")
                    ):
                        done = True
                        status = str(msg["payload"]["status"])
                if status == "complete":
                    report.acked += 1
                else:
                    report.failed += 1
                    report.errors.append(f"message {i} ended {status}")
                db, wal = core.db_bytes()
                rss = _rss_bytes(core.proc.pid) if core.proc else None
                if rss is not None:
                    report.rss_peak = rss if report.rss_peak is None else max(report.rss_peak, rss)
                    if report.rss_start is None:
                        report.rss_start = rss
                    report.rss_end = rss
                report.db_bytes_start = report.db_bytes_start or db
                report.db_bytes_end = db + wal
                report.snapshot_messages_after_restart = 0
                if config.interval_s:
                    await asyncio.sleep(config.interval_s)

        # restart drill: same data dir, fresh process; history must survive
        if config.restart_after is not None and config.messages >= config.restart_after:
            core.stop()
            core = _CoreProc(data_dir, py, pacing=config.pacing)
            core.start()
            async with websockets.connect(f"ws://127.0.0.1:{core.port}/ws") as ws:
                await ws.send(
                    json.dumps(
                        {"v": 1, "revision": 0, "type": "auth", "payload": {"token": core.token}}
                    )
                )
                ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=WS_RECV_TIMEOUT_S))
                if ack.get("type") != "hello.ack":
                    raise RuntimeError("auth failed after restart")
                await ws.send(
                    json.dumps({"v": 1, "revision": 0, "type": "core.snapshot", "payload": {}})
                )
                while True:
                    raw = await asyncio.wait_for(ws.recv(), timeout=WS_RECV_TIMEOUT_S)
                    msg = json.loads(raw)
                    if msg.get("type") == "error":
                        raise RuntimeError(
                            f"snapshot error: {msg.get('payload', {}).get('message')}"
                        )
                    if msg.get("type") == "core.snapshot_state":
                        break
                msgs = msg["payload"].get("messages") or []
                report.snapshot_messages_after_restart = len(msgs)
                report.restart_resumed = len(msgs) >= 1
    finally:
        core.stop()
        report.duration_s = time.monotonic() - started
    return report
