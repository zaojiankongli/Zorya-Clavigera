"""Boot the real Core with a staged conversion and verify it end to end.

This is the check round 57 recorded as missing: "the app.py call site has only
passed lint and the layer check -- I have not actually restarted Core and watched
the log."

It boots `python -m sora` three times against a throwaway data dir:
  1. no key            -> a plaintext database is created
  2. marker + key      -> the conversion must run BEFORE the engine opens, so the
                          start succeeds, the file becomes ciphertext, the marker is
                          consumed, and the log says so
  3. marker gone + key -> starts normally and does not convert again

A failure of the wiring shows up as boot 2 refusing to start with
PlaintextDatabaseWithKeyError, which is exactly what the very first version of this
probe saw -- because it had staged the marker in `<data>/backups` instead of
paths.backups. Hence the marker path is resolved, not guessed.

Run with: uv run python scripts/verify_staged_conversion_boot.py
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

REPO = pathlib.Path(__file__).resolve().parents[1]
ROOT = REPO / "dist" / "_bootconv"
KEY = "boot-conversion-key-0123456789"


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "<missing>"
    return "PLAINTEXT" if path.read_bytes()[:15] == b"SQLite format 3" else "CIPHERTEXT"


def boot(data_dir: pathlib.Path, extra_env: dict[str, str], seconds: float = 30.0) -> str:
    env = dict(os.environ)
    env.update(extra_env)
    env["PYTHONIOENCODING"] = "utf-8"
    env["SORA_DATA_ROOT"] = str(data_dir)
    cmd = [
        str(REPO / ".venv" / "Scripts" / "python.exe"),
        "-m", "sora",
        "--data-dir", str(data_dir),
    ]
    proc = subprocess.Popen(
        cmd, cwd=str(REPO), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    chunks: list[str] = []
    deadline = time.time() + seconds
    try:
        while time.time() < deadline:
            line = proc.stdout.readline() if proc.stdout else ""
            if not line:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
                continue
            chunks.append(line)
            if "SORA_CORE_READY" in line:
                time.sleep(1.5)
                break
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            proc.kill()
    return "".join(chunks)


def main() -> int:
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(REPO / "src"))
    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")
    marker = paths.backups / "pending-conversion.json"

    print(f"data dir   : {data_dir}")
    print(f"backups dir: {paths.backups}")
    print(f"marker     : {marker}")

    print("\n[boot 1] create a plaintext database (no key)")
    out1 = boot(data_dir, {})
    ready1 = "SORA_CORE_READY" in out1
    print(f"  ready={ready1} db={header(paths.db_path)}")

    paths.backups.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {"staged_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
             "confirm_plaintext_expiry": True},
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    print(f"  staged marker: {marker.exists()}")

    print("\n[boot 2] staged conversion WITH a key")
    out2 = boot(data_dir, {"SORA_DB_KEY": KEY})
    ready2 = "SORA_CORE_READY" in out2
    db2 = header(paths.db_path)
    consumed = not marker.exists()
    applied = "applied pending conversion" in out2
    print(f"  ready={ready2} db={db2} marker_consumed={consumed} logged={applied}")
    for line in out2.splitlines():
        if "conversion" in line.lower():
            print(f"  | {line.strip()[:150]}")

    print("\n[boot 3] nothing pending, same key")
    out3 = boot(data_dir, {"SORA_DB_KEY": KEY})
    ready3 = "SORA_CORE_READY" in out3
    print(f"  ready={ready3} db={header(paths.db_path)}")

    ok = ready1 and ready2 and db2 == "CIPHERTEXT" and consumed and ready3
    print()
    print("BOOT_CONVERSION_OK" if ok else "BOOT_CONVERSION_FAILED")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
