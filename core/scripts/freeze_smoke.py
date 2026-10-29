from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force
from sora.subproc import kill_tree

# Superseded by `frozen_smoke.py` -- `living-companion-execution-plan-20260929.md`
# F2.3 calls this one the 旧 tool, and `frozen_smoke.py` is the perf_all member.
# Kept because the handoff and several slice docs record running it; not deleted
# here because that history is gated and rewriting it is a bigger change than
# this one. Its scratch directory IS cleaned up below -- it used to leak a
# `sora-freeze-smoke-*` directory per run, including into `core/` when
# `pin_scratch_root` could not find a writable base outside the worktree.
ROOT = Path(__file__).resolve().parents[2]
EXE = ROOT / "core" / "dist" / "sora-core" / "sora-core.exe"


def main() -> int:
    pin_scratch_root_or_force()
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
        # The READY line carries the loopback auth token, and ADR-06 says the
        # token does not go into URLs or logs. `living-companion-execution-plan-
        # 20260929.md` F2.3 records this as the old tool's known defect ("旧
        # freeze_smoke 会打印原始 READY") and asks for redaction; the 212-line
        # `frozen_smoke.py` already parses without echoing it. Redacted here too,
        # since stdout is as capturable as a log file.
        print("READY", re.sub(r"token=\S+", "token=[redacted]", ready.strip()))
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
        # Unconditional: a leaked directory must not turn a passing smoke into a
        # failure, and the worktree gate reports anything left behind. Whether the
        # pin redirected or gave up, this is the only thing that removes it.
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
