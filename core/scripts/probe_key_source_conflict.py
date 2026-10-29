"""Measure what happens when two database-key sources are present (U9 evidence).

Run: uv run python scripts/probe_key_source_conflict.py

WHY THIS EXISTS
---------------
11.6 has had, since the sealed-boot work, **two** ways to get a SQLCipher page key:

* the vault resolver (`sora.store.db.set_db_key_resolver`, registered by
  `VaultService` once the vault is unlocked), and
* the documented explicit override `SORA_DB_KEY`.

`_db_key()` returns the first resolver key and only then falls back to the
environment variable, so the precedence is "vault wins" -- but nothing says so to
the user, nothing logs it when both are present and they disagree, and a database
encrypted with one is then opened with the other. The consolidation document lists
this as U9 ("never productized"): until now it was a read-code claim. This probe
measures the real shape so a product/engineering decision is not made on memory.

What it records:
  1. precedence: with both sources present and different, which key `_db_key()`
     returns -- and whether anything surfaces that it happened;
  2. where a wrong key fails (at `create_engine` or at the first statement) and
     what it looks like (exception type, message, traceback length);
  3. the contrast cases that DO already refuse readably: plaintext db + key, and
     encrypted db + no key;
  4. what a real `python -m sora` boot prints to the operator when the single key
     is wrong (no vault involved, so no product decision can change this part).

Exit 0 regardless: this is a measurement, not a gate. The marker names the finding.
"""

from __future__ import annotations

import asyncio
import os
import pathlib
import shutil
import subprocess
import sys
import time
import traceback

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_key_source_conflict_probe"
GOOD_KEY = "key-source-conflict-probe-key-AAA-0123456789"
WRONG_KEY = "key-source-conflict-probe-key-BBB-0123456789"
READY_TIMEOUT_S = 120


def header(path: pathlib.Path) -> str:
    if not path.exists():
        return "MISSING"
    return "PLAINTEXT" if path.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


def prepared_paths(data_dir: pathlib.Path):  # noqa: ANN201 - probe-local return
    from sora.config import resolve_paths

    return resolve_paths(data_dir=data_dir, cache_dir=ROOT / "cache")


def build_encrypted(paths) -> None:  # noqa: ANN001 - AppPaths from sora.config
    """Create a real encrypted database with GOOD_KEY through the env path."""
    from sora.store import apply_migrations, create_engine, dispose_engine

    previous = os.environ.get("SORA_DB_KEY")
    os.environ["SORA_DB_KEY"] = GOOD_KEY
    try:

        async def build() -> None:
            engine = await create_engine(paths.db_path)
            try:
                await apply_migrations(engine)
            finally:
                await dispose_engine(engine)

        asyncio.run(build())
    finally:
        if previous is None:
            os.environ.pop("SORA_DB_KEY", None)
        else:
            os.environ["SORA_DB_KEY"] = previous


def probe_engine_open(db_path: pathlib.Path) -> dict[str, object]:
    """Open the encrypted db with whatever `_db_key()` currently resolves."""
    from sqlalchemy import text

    from sora.store import create_engine, dispose_engine
    from sora.store.db import _db_key

    key = _db_key()
    out: dict[str, object] = {
        "resolved_key": "GOOD" if key == GOOD_KEY else "WRONG" if key == WRONG_KEY else repr(key),
    }

    async def run() -> None:
        engine = await create_engine(db_path)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT count(*) FROM sqlite_master"))
            out["first_statement"] = "OK"
        finally:
            await dispose_engine(engine)

    try:
        asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - the failure shape IS the finding
        out["failure_type"] = type(exc).__name__
        out["failure_message"] = str(exc)[:200]
        out["traceback_lines"] = len(traceback.format_exception(exc))
    return out


def named_error_cases(db_path: pathlib.Path) -> dict[str, str]:
    """The two conditions that already have a readable refusal, for contrast."""
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.db import EncryptedDatabaseWithoutKeyError, PlaintextDatabaseWithKeyError

    out: dict[str, str] = {}
    plaintext = ROOT / "contrast-plaintext" / "state.db"
    plaintext.parent.mkdir(parents=True, exist_ok=True)

    os.environ.pop("SORA_DB_KEY", None)

    async def make_plaintext() -> None:
        engine = await create_engine(plaintext)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    asyncio.run(make_plaintext())

    os.environ["SORA_DB_KEY"] = GOOD_KEY
    try:
        asyncio.run(create_engine(plaintext))
        out["plaintext_db_with_key"] = "NOT REFUSED"
    except PlaintextDatabaseWithKeyError as exc:
        out["plaintext_db_with_key"] = f"{type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001
        out["plaintext_db_with_key"] = f"UNEXPECTED {type(exc).__name__}"
    finally:
        os.environ.pop("SORA_DB_KEY", None)

    try:
        asyncio.run(create_engine(db_path))
        out["encrypted_db_without_key"] = "NOT REFUSED"
    except EncryptedDatabaseWithoutKeyError as exc:
        out["encrypted_db_without_key"] = f"{type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001
        out["encrypted_db_without_key"] = f"UNEXPECTED {type(exc).__name__}"
    return out


def boot_operator_view(data_dir: pathlib.Path) -> list[str]:
    """Real `python -m sora` with a single, WRONG SORA_DB_KEY."""
    env = {k: v for k, v in os.environ.items() if k != "SORA_DB_KEY"}
    env["SORA_DB_KEY"] = WRONG_KEY
    env["SORA_PACING"] = "off"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-m", "sora", "--data-dir", str(data_dir), "--port", "0"],
        cwd=str(REPO / "core"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    lines: list[str] = []
    deadline = time.monotonic() + READY_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            line = proc.stdout.readline() if proc.stdout is not None else ""
            if not line:
                if proc.poll() is not None:
                    break
                continue
            lines.append(line.rstrip())
            if "SORA_CORE_READY" in line:
                break
            if len(lines) > 200:
                break
    finally:
        proc.kill()
        try:
            proc.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    return lines


def main() -> int:
    # P-378: this script spawns children, and on this machine
    # `tempfile.gettempdir()` resolves to `core/` (measured) -- the child inherits
    # TEMP/TMP, so the redirect has to happen before anything is created or spawned.
    # P-379: `or_force` also covers the case the probing pin cannot -- it returns None
    # when every candidate base refuses the probe write, and that used to be read here
    # as "proceed".
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()
    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    paths = prepared_paths(data_dir)
    build_encrypted(paths)
    print(f"prepared: db={header(paths.db_path)} bytes={paths.db_path.stat().st_size}")

    from sora.store.db import _db_key, set_db_key_resolver

    print("1) precedence, both sources present and disagreeing (vault resolver=GOOD, env=WRONG):")
    os.environ["SORA_DB_KEY"] = WRONG_KEY
    set_db_key_resolver(lambda: GOOD_KEY)
    winner = "GOOD (vault wins, env silently unused)" if _db_key() == GOOD_KEY else "WRONG"
    print(f"   _db_key() -> {winner}")

    print("2) engine open under the winning key (should succeed):")
    print(f"   {probe_engine_open(paths.db_path)}")

    from sora.store.sqlcipher_driver import verify_page_key

    print("2b) cost of verifying a CORRECT key (one extra SQLCipher key derivation):")
    samples: list[float] = []
    for _ in range(10):
        started = time.perf_counter()
        ok = verify_page_key(paths.db_path, GOOD_KEY)
        samples.append((time.perf_counter() - started) * 1000.0)
    samples.sort()
    cost = {
        "ok": ok,
        "min_ms": round(samples[0], 2),
        "median_ms": round(samples[len(samples) // 2], 2),
        "max_ms": round(samples[-1], 2),
        "samples": len(samples),
    }
    print(f"   {cost}")

    print("3) env-only wrong key (no resolver) -- the reachable misconfiguration:")
    set_db_key_resolver(None)
    print(f"   {probe_engine_open(paths.db_path)}")

    print("4) contrast: conditions with a named refusal:")
    for name, shape in named_error_cases(paths.db_path).items():
        print(f"   {name}: {shape}")

    print("5) real Core boot with the single key wrong (operator-visible output):")
    os.environ["SORA_DB_KEY"] = WRONG_KEY
    lines = boot_operator_view(data_dir)
    readable = [ln for ln in lines if "not a database" in ln or "refusing" in ln]
    print(f"   lines={len(lines)} readable_marker_lines={len(readable)}")
    for line in lines[:5]:
        print(f"     | {line[:150]}")
    print("     ...")
    for line in lines[-8:]:
        print(f"     | {line[:150]}")

    findings = {
        "db_header": header(paths.db_path),
        "verify_correct_key_cost_ms": cost,
        "vault_wins_over_env": _db_key_preference_probe(),
        "boot_ready_with_wrong_key": any("SORA_CORE_READY" in ln for ln in lines),
        "operator_output_has_readable_sentence": bool(readable),
        "operator_output_lines": len(lines),
        "operator_output_has_traceback": any("Traceback" in ln for ln in lines),
        "operator_output_tail": lines[-3:],
    }
    print(f"KEY_SOURCE_CONFLICT_MEASURED {findings}")

    # P-297: this script was EVIDENCE ONLY -- it printed and always exited 0, so it
    # could never fail and therefore never gated anything. The rules it measured are
    # now asserted, because each one is a decision this repository made and could
    # regress silently:
    #
    #   1. the vault resolver wins over SORA_DB_KEY when both are present (U9,
    #      engineering half -- the priority itself is still a product question);
    #   2. a WRONG key must not open the database (no SORA_CORE_READY);
    #   3. the refusal must reach the operator as a sentence inside the shell tail
    #      window, not as a traceback.
    failures: list[str] = []
    if not findings["vault_wins_over_env"]:
        failures.append("the vault key no longer wins over SORA_DB_KEY")
    if findings["boot_ready_with_wrong_key"]:
        failures.append("Core reached READY with the wrong page key")
    if not findings["operator_output_has_readable_sentence"]:
        failures.append("the wrong-key refusal shows no readable sentence")
    if findings["operator_output_has_traceback"]:
        failures.append("the wrong-key refusal still prints a traceback")
    if findings["operator_output_lines"] == 0:
        failures.append("the wrong-key boot produced no operator output at all")
    if failures:
        for reason in failures:
            print(f"  FAIL {reason}")
        print("KEY_SOURCE_CONFLICT_REGRESSED")
        return 1
    print("KEY_SOURCE_CONFLICT_OK")
    return 0


def _db_key_preference_probe() -> bool:
    from sora.store.db import _db_key, set_db_key_resolver

    os.environ["SORA_DB_KEY"] = WRONG_KEY
    set_db_key_resolver(lambda: GOOD_KEY)
    try:
        return _db_key() == GOOD_KEY
    finally:
        set_db_key_resolver(None)


if __name__ == "__main__":
    raise SystemExit(main())
