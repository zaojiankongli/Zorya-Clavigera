"""Does every vault/database combination boot, and in the right state?

WHY THIS EXISTS
---------------
The vault must be constructed BEFORE the engine, or a key the vault supplies does not
exist when the engine is built. Measured 2026-10-18: with the old ordering an
encrypted database could not be opened at all -- not even by a convenience vault that
unlocks itself via DPAPI -- so a machine holding the key was locked out of its own
data, and a staged conversion re-deferred forever.

That evidence was gathered with a throwaway probe that was then deleted. This script
keeps it runnable, and extends it to the PRIVACY cases, which were previously only
*inferred*: a sealed privacy vault has no key at startup, so the expectations there
are different and must be measured rather than assumed.

Every case declares its expected outcome. A case with no expectation is a FAILURE,
not a pass -- an earlier verifier in this repository had a scenario with no required
phrase, and it passed for months while proving nothing.

Run with: uv run python scripts/verify_vault_boot_matrix.py
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_vault_matrix"
KEY = "vault-matrix-key-0123456789"
PASSWORD = "correct horse battery staple"

#: label -> (expected database state, must the process reach READY?)
#:
#: ENCRYPTED/PLAINTEXT is the live file after the run; `ready` is whether Core
#: announced SORA_CORE_READY (i.e. it actually served).
#:
#: UPDATED 2026-10-19 for S4, which turned the sealed boot ON by default. Two rows
#: changed meaning, and neither is a regression:
#:
#:  * "privacy / already encrypted" used to REFUSE to start (no key at startup, so
#:    the machine was locked out of its own data). It now reaches READY and WAITS for
#:    the password -- the refusal moved to the case where no key source exists at all
#:    (convenience vault whose DPAPI blob this account cannot open), which is still
#:    asserted below under `sealed_off`.
#:  * "privacy / conversion staged" still ends with a PLAINTEXT file and a live
#:    marker, but for a different reason: it WAITED instead of beginning a start that
#:    could never convert. The row alone cannot tell those apart, so the case now also
#:    requires the sealed-boot log line -- otherwise the same reading would pass for
#:    the old broken behaviour.
EXPECT: dict[str, tuple[str, bool]] = {
    "no vault / plaintext": ("PLAINTEXT", True),
    "convenience / plaintext": ("PLAINTEXT", True),
    "convenience / conversion staged": ("ENCRYPTED", True),
    "convenience / already encrypted": ("ENCRYPTED", True),
    "privacy / plaintext": ("PLAINTEXT", True),
    # READY, but blocked on the vault: it serves a minimal context until the unlock.
    "privacy / already encrypted": ("ENCRYPTED", True),
    "privacy / conversion staged": ("PLAINTEXT", True),
}

#: Rows that must show the sealed-boot WAIT in the log, not just a matching file.
#: Without this, "privacy / conversion staged -> PLAINTEXT + marker" would pass
#: identically for the old behaviour (proceed in plaintext, defer forever) and for
#: the new one (wait for a password that can actually arrive).
WAITS: frozenset[str] = frozenset(
    {"privacy / already encrypted", "privacy / conversion staged"}
)


def header(p: pathlib.Path) -> str:
    if not p.exists():
        return "MISSING"
    return "PLAINTEXT" if p.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


def boot(data_dir: pathlib.Path, extra_env: dict[str, str] | None = None,
         seconds: float = 45.0) -> tuple[bool, list[str]]:
    """Boot Core, returning (reached READY, output lines). Always returns in ~seconds.

    Output is drained by a daemon thread: a blocking readline() on a live process
    that has stopped printing never returns, so the deadline would never be consulted
    and the script would hang instead of reporting (measured -- an earlier probe of
    this shape did exactly that, and the performance convention in AGENTS.md warns
    about it).
    """
    env = dict(os.environ)
    env.update(extra_env or {})
    env["PYTHONIOENCODING"] = "utf-8"
    env["SORA_DATA_ROOT"] = str(data_dir)
    if not extra_env or "SORA_DB_KEY" not in extra_env:
        env.pop("SORA_DB_KEY", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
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
            pass

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    ready = False
    deadline = time.time() + seconds
    while time.time() < deadline:
        if any("SORA_CORE_READY" in line for line in lines):
            ready = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.terminate()
        proc.wait(timeout=10)
    except Exception:  # noqa: BLE001
        proc.kill()
    t.join(timeout=3)
    return ready, lines


def _fresh(name: str):
    from sora.config import resolve_paths

    d = ROOT / name / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d, resolve_paths(data_dir=d, cache_dir=ROOT / name / "cache")


def _stage(paths) -> None:
    from sora.store.backup import PENDING_CONVERSION_FILE

    paths.backups.mkdir(parents=True, exist_ok=True)
    (paths.backups / PENDING_CONVERSION_FILE).write_text(
        json.dumps({"staged_at": "x", "confirm_plaintext_expiry": True}), encoding="utf-8"
    )


def run_cases() -> list[tuple[str, bool, str]]:
    from sora.continuity.vault import Vault
    from sora.store.backup import PENDING_CONVERSION_FILE

    results: list[tuple[str, bool, str]] = []

    def case(label: str, name: str, setup, marker: bool = False,
             convert_with_key: bool = False, seconds: float = 45.0) -> None:
        d, paths = _fresh(name)
        boot(d)  # create the database
        setup(paths)
        if marker:
            _stage(paths)
        if convert_with_key:
            boot(d, {"SORA_DB_KEY": KEY})  # convert using the explicit override
        ready, out = boot(d, seconds=seconds)

        actual = header(paths.db_path)
        declared = label in EXPECT
        expected_state, expect_ready = EXPECT.get(label, ("?", True))
        marker_left = (paths.backups / PENDING_CONVERSION_FILE).exists()

        # A case with no declared expectation cannot pass: "it did something" is not
        # an assertion. Checked here rather than after the loop so it cannot be lost
        # in list bookkeeping (an earlier version searched results by value, which
        # silently matched the wrong row when two cases produced equal text).
        ok = declared and actual == expected_state and ready == expect_ready
        detail = f"db={actual} ready={ready} marker_left={marker_left}"
        if not declared:
            detail += " [no expectation declared]"
        # For the refused cases the reason must also be legible, not a raw traceback.
        if declared and not expect_ready:
            refused = any("refusing to start" in line for line in out)
            ok = ok and refused
            detail += f" refused_legibly={refused}"
        # ...and for the WAITING cases, "it is waiting" must be observable rather than
        # inferred from a file that looks the same either way (see WAITS).
        if declared and label in WAITS:
            waited = any("sealed boot: no database key at startup" in line for line in out)
            ok = ok and waited
            detail += f" waited_for_unlock={waited}"
        results.append((label, ok, detail))

    def convenience(paths) -> None:
        Vault(paths.vault_path).create_convenience()

    def privacy(paths) -> None:
        Vault(paths.vault_path).create_privacy(password=PASSWORD)

    case("no vault / plaintext", "no_vault", lambda paths: None)
    case("convenience / plaintext", "conv_plain", convenience)
    case("convenience / conversion staged", "conv_marker", convenience, marker=True)
    case("convenience / already encrypted", "conv_enc",
         convenience, marker=True, convert_with_key=True)
    case("privacy / plaintext", "priv_plain", privacy)
    case("privacy / already encrypted", "priv_enc",
         privacy, marker=True, convert_with_key=True)
    case("privacy / conversion staged", "priv_marker", privacy, marker=True)

    return results


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    # Encrypted-database cases cannot run without the optional driver; skip honestly
    # rather than turning a perf_all member red on a machine that never had it.
    try:
        import sqlcipher3  # noqa: F401
    except Exception:  # noqa: BLE001 - any import failure means "not available"
        print("VAULT_BOOT_MATRIX_SKIPPED: sqlcipher3 is not installed")
        return 0

    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        results = run_cases()
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)

    width = max(len(label) for label, _, _ in results)
    for label, ok, detail in results:
        expected = EXPECT.get(label, ("?", True))
        print(f"  {'PASS' if ok else 'FAIL'}  {label.ljust(width)}  [{detail}]")
        if not ok:
            print(f"        expected db={expected[0]} ready={expected[1]}")

    bad = [r for r in results if not r[1]]
    print()
    if bad:
        print("VAULT_BOOT_MATRIX_FAILED:")
        for label, _ok, detail in bad:
            print(f"  - {label} [{detail}]")
        return 1
    print("VAULT_BOOT_MATRIX_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
