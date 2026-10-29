"""Do Core's startup refusals reach the operator as a sentence?

WHY THIS EXISTS
---------------
The shell never reads Core's log. `shell/src-tauri/src/core_process.rs` reports only
the last `CORE_TAIL_LINES` lines of Core's output as `core_status.error`, and the
shell renders that string verbatim.

Measured 2026-10-18: with the handler re-raising, that window was dominated by stack
frames -- 10/12 for the plaintext refusal, 9/12 for the schema refusal, and for the
schema case the handler's own sentence (including "Nothing was written") fell
ENTIRELY outside the window. All three handlers now log their sentence and exit
without a traceback.

That evidence lived in deleted one-off probes twice. This script keeps it runnable,
so the claim can be re-checked instead of believed, and so the wording of each
refusal cannot silently regress.

Run with: uv run python scripts/verify_refusals_reach_the_operator.py
Exit code 0 = every refusal's explanation is inside the shell's window.
"""

from __future__ import annotations

import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_refusal_tails"
KEY = "refusal-tail-key-0123456789"

#: The Rust supervisor is the authority on how much output the shell sees; read it
#: rather than hardcoding, so a change there shows up here.
RUST = REPO / "shell" / "src-tauri" / "src" / "core_process.rs"


def tail_lines() -> int:
    match = re.search(r"CORE_TAIL_LINES:\s*usize\s*=\s*(\d+)", RUST.read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit("CORE_TAIL_LINES not found -- the tail assumption is stale")
    return int(match.group(1))


def boot(data_dir: pathlib.Path, extra_env: dict[str, str], port: int = 0,
         seconds: float = 45.0) -> tuple[int, list[str]]:
    """Boot Core and collect its output, ALWAYS returning within ~seconds.

    Output is read by a daemon thread rather than with a blocking `readline()`:
    `readline()` on a live process that has stopped printing blocks forever, so the
    deadline would never be consulted and the whole script would hang (measured --
    the first version of this script did exactly that). A probe that cannot finish
    is worse than one that reports a timeout.
    """
    env = dict(os.environ)
    env.update(extra_env)
    env["PYTHONIOENCODING"] = "utf-8"
    env["SORA_DATA_ROOT"] = str(data_dir)
    if "SORA_DB_KEY" not in extra_env:
        env.pop("SORA_DB_KEY", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", str(port)],
        cwd=str(REPO / "core"), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
    )
    lines: list[str] = []

    def _reader() -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw in stream:
                lines.append(raw.rstrip("\n"))
        except (ValueError, OSError):
            pass  # stream closed under us during shutdown

    reader = threading.Thread(target=_reader, daemon=True)
    reader.start()

    ready = False
    deadline = time.time() + seconds
    while time.time() < deadline:
        if any("SORA_CORE_READY" in line for line in lines):
            ready = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.05)

    # Bounded grace so a failing start can finish printing, then stop it.
    try:
        proc.wait(timeout=5 if not ready else 2)
    except subprocess.TimeoutExpired:
        pass
    reader.join(timeout=3)
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001
        proc.kill()
    reader.join(timeout=3)
    return proc.returncode, lines


def window(lines: list[str], tail: int) -> str:
    return "\n".join(lines[-tail:])


def stack_share(lines: list[str], tail: int) -> tuple[int, int]:
    kept = lines[-tail:]
    frames = sum(
        1
        for line in kept
        if line.strip().startswith(("File ", "return ", "raise ", "await ", "^", "paths,"))
    )
    return frames, len(kept)


def scenario_plaintext_with_key(tail: int) -> tuple[int, list[str]]:
    d = ROOT / "plaintext_with_key" / "data"
    d.mkdir(parents=True, exist_ok=True)
    boot(d, {})
    return boot(d, {"SORA_DB_KEY": KEY})


def scenario_encrypted_without_key(tail: int) -> tuple[int, list[str]]:
    import json

    d = ROOT / "encrypted_without_key" / "data"
    d.mkdir(parents=True, exist_ok=True)
    boot(d, {})
    sys.path.insert(0, str(REPO / "core" / "src"))
    from sora.config import resolve_paths
    from sora.store.backup import PENDING_CONVERSION_FILE

    paths = resolve_paths(data_dir=d, cache_dir=ROOT / "encrypted_without_key" / "cache")
    paths.backups.mkdir(parents=True, exist_ok=True)
    (paths.backups / PENDING_CONVERSION_FILE).write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}), encoding="utf-8"
    )
    boot(d, {"SORA_DB_KEY": KEY})  # converts it
    return boot(d, {})  # keyless restart


def scenario_schema_too_new(tail: int) -> tuple[int, list[str]]:
    d = ROOT / "schema_too_new" / "data"
    d.mkdir(parents=True, exist_ok=True)
    boot(d, {})
    sys.path.insert(0, str(REPO / "core" / "src"))
    from sora.config import resolve_paths

    paths = resolve_paths(data_dir=d, cache_dir=ROOT / "schema_too_new" / "cache")
    con = sqlite3.connect(str(paths.db_path))
    try:
        con.execute(
            "INSERT OR REPLACE INTO schema_migrations (id, applied_at) VALUES (?, ?)",
            ("9999_from_the_future", "2026-01-01T00:00:00+00:00"),
        )
        con.commit()
    finally:
        con.close()
    return boot(d, {})


def scenario_port_in_use(tail: int) -> tuple[int, list[str]]:
    """The path I had NOT measured: uvicorn cannot bind the requested port."""
    import socket

    d = ROOT / "port_in_use" / "data"
    d.mkdir(parents=True, exist_ok=True)
    boot(d, {})  # create a database first
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    port = holder.getsockname()[1]
    try:
        return boot(d, {}, port=port, seconds=30.0)
    finally:
        holder.close()


#: (label, scenario) pairs. The label is declared HERE rather than returned by the
#: scenario so the mapping below can be checked without booting anything -- the
#: first version derived labels from the runs, which is how the port scenario ended
#: up with no required phrase and passed while proving nothing.
SCENARIOS = (
    ("plaintext db + SORA_DB_KEY", scenario_plaintext_with_key),
    ("encrypted db + no key", scenario_encrypted_without_key),
    ("db from a later schema generation", scenario_schema_too_new),
    ("port-already-in-use", scenario_port_in_use),
)


#: phrase that must appear in the shell-visible window for each scenario.
#:
#: The port case relies on UVICORN's wording rather than ours (Core adds no sentence
#: there): measured, uvicorn prints
#: `ERROR: [Errno 10048] error while attempting to bind on address ...` and exits 3.
#: It was originally listed here with no required phrase at all, which meant the
#: scenario passed on "nonzero exit + not mostly stack" while proving nothing about
#: whether the output explains anything -- a vacuous check. If uvicorn's wording
#: changes, this entry fails and someone re-measures; that is the intended trade.
REQUIRED = {
    "plaintext db + SORA_DB_KEY": ("Nothing was modified",),
    "encrypted db + no key": ("no page key is available",),
    "db from a later schema generation": ("Nothing was written",),
    "port-already-in-use": ("error while attempting to bind",),
}


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    tail = tail_lines()
    print(f"CORE_TAIL_LINES = {tail} (read from core_process.rs)\n")
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)

    failures: list[str] = []
    for label, scenario in SCENARIOS:
        try:
            rc, lines = scenario(tail)
        except Exception as exc:  # noqa: BLE001 - a scenario that cannot run is not a pass
            print(f"[SKIP] {label}: {type(exc).__name__}: {exc}")
            failures.append(f"{label} could not be exercised")
            continue

        text = window(lines, tail)
        frames, kept = stack_share(lines, tail)
        required = REQUIRED.get(label, ())
        if not required:
            # A scenario with no required phrase passes on "nonzero exit + not mostly
            # stack" while proving nothing about whether the output EXPLAINS
            # anything. That was a real vacuous pass here once; refuse to repeat it.
            failures.append(
                f"{label}: no required phrase declared, so this check proves nothing"
            )
        missing = [phrase for phrase in required if phrase not in text]

        print(f"=== {label} ===")
        print(f"  exit={rc}  total lines={len(lines)}  stack-ish in window={frames}/{kept}")
        final = (lines[-1] if lines else "")[:150]
        print(f"  final line: {final}")
        for phrase in required:
            print(f"    {'OK  ' if phrase in text else 'MISS'} {phrase}")

        if rc == 0:
            failures.append(f"{label}: exited 0")
        if kept and frames > kept // 2:
            failures.append(f"{label}: window is mostly stack frames ({frames}/{kept})")
        if missing:
            failures.append(f"{label}: explanation missing from the window: {missing}")
        print()

    if failures:
        print("REFUSALS_NOT_READABLE:")
        for item in failures:
            print(f"  - {item}")
        shutil.rmtree(ROOT, ignore_errors=True)
        return 1
    print("REFUSALS_REACH_THE_OPERATOR_OK")
    shutil.rmtree(ROOT, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
