from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from sora.scratch import pin_scratch_root
from sora.subproc import kill_tree

ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "core" / "dist" / "sora-core" / "sora-core.exe"


def main() -> int:
    pin_scratch_root()
    if not EXE.exists():
        print(f"FAIL missing {EXE}", file=sys.stderr)
        return 1
    tmp = Path(tempfile.mkdtemp(prefix="sora-freeze-smoke-"))
    data = tmp / "data"
    proc = subprocess.Popen(
        [str(EXE), "--data-dir", str(data), "--host", "127.0.0.1", "--port", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        assert proc.stdout is not None
        ready = proc.stdout.readline()
        print("READY", ready.strip())
        m = re.search(r"port=(\d+)", ready)
        if not m or "SORA_CORE_READY" not in ready:
            err = proc.stderr.read() if proc.stderr else ""
            print("FAIL parse", err, file=sys.stderr)
            return 1
        port = int(m.group(1))
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            body = resp.read().decode()
        print("HEALTH", body)
        health = json.loads(body)
        if not health.get("db_ok"):
            return 1
        print("FREEZE_SMOKE_OK")
        return 0
    finally:
        kill_tree(proc.pid)
        try:
            proc.wait(timeout=3)
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
