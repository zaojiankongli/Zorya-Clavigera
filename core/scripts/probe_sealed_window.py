"""What does the shell render while a key-less boot is WAITING? (design U1)

WHY THIS EXISTS
---------------
S2b made a privacy-vault conversion land (verify_sealed_boot.py proves it), and it
is OFF by default for exactly one reason: the design's own falsification condition
(§3.D, unknown U1) -- "if the shell cannot give a usable unlock screen in the
'Core is READY but has no store' window, this plan's UX cost assessment fails and
the fallback is §3.A".

Nobody had measured that window. This probe does: it prepares a real privacy-vault
install with a staged conversion, boots Core with SORA_SEALED_BOOT=1, drives the
real shell in a real browser, and RECORDS what the user would see -- then computes a
verdict from those observations plus the state of the files on disk (a UI-driven
unlock must also land the conversion).

It is a MEASUREMENT, not a gate: it does not fail when the verdict is bad, because
"the shell is not ready" is a finding, not a regression. What it must never do is
report a verdict it did not observe.

Run with: uv run python scripts/probe_sealed_window.py
"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_sealed_window"
PROBE = REPO / "shell" / "e2e" / "sealed-window.probe.mjs"
PASSWORD = "correct horse battery staple"
TIMEOUT_S = 600


def prepare(data_dir: pathlib.Path):
    """A real privacy-vault install whose conversion is staged and cannot run yet."""
    import asyncio

    from sora.config import resolve_paths
    from sora.continuity.vault import Vault
    from sora.store import apply_migrations, create_engine, dispose_engine
    from sora.store.backup import stage_conversion

    paths = resolve_paths(data_dir=data_dir).ensure()
    Vault(paths.vault_path).create_privacy(password=PASSWORD)

    async def _migrate() -> None:
        engine = await create_engine(paths.db_path)
        try:
            await apply_migrations(engine)
        finally:
            await dispose_engine(engine)

    asyncio.run(_migrate())
    staged = stage_conversion(paths, confirm_plaintext_expiry=True)
    if staged.get("staged") is not True:
        raise SystemExit(f"could not stage the conversion: {staged}")
    return paths


def header(p: pathlib.Path) -> str:
    if not p.exists():
        return "MISSING"
    return "PLAINTEXT" if p.read_bytes()[:16].startswith(b"SQLite format 3") else "ENCRYPTED"


#: The observation keys S4 added. Their ABSENCE must not read as "fine": this
#: probe's first job is to refuse to report a verdict it did not measure, and an
#: older probe (or a run that died before step 3) simply has no such keys.
S4_KEYS = (
    "unlock_screen_present",
    "unlock_screen_blocks_banner",
    "unlock_screen_dismissed",
    "banner_after_screen_unlock",
    "vault_db_row_after_unlock_core",
)


def verdict(obs: dict, *, db_encrypted: bool) -> tuple[str, list[str]]:
    """Decide what the measurements mean. UNCHANGED RULES, new expectations (S4).

    The rules were written against the S2b world, where the ONLY way a user could
    reach the vault panel was to know to open 设置 -> 隐私与保险库 while the app
    showed a red "conversation not initialized" banner. The rules encoded that:

    * "no app-level banner during the sealed window" was a NOTE (a mild oddity --
      the banner was the only signpost, so its absence looked suspicious);
    * "the vault panel still reports PLAINTEXT right after the unlock" was a NOTE;
    * and nothing looked for an unlock screen, because there was none.

    S4 turned every one of those into the opposite: the banner is the DEFECT, an
    unlock screen is the expected presentation, and the panel's stale row is fixed at
    the source. So the rules change with the facts -- while the S2b-era readings stay
    recorded in `sealed-window-u1-measured-20261019.md`, because "it used to say X"
    is how the next person tells a fix from an unchanged probe.

    A NOTE now means "usable, but something in the presentation is still off".
    A BLOCKER means the window is not usable. Nothing here can fail a gate: this is
    a measurement (see the module docstring).
    """
    blockers: list[str] = []
    if not obs.get("shell_renders"):
        blockers.append("the shell did not render at all")
    if not obs.get("unlock_screen_present"):
        blockers.append(
            "no unlock screen was rendered on the landing page (S4's whole point): the "
            "user is expected to be told to unlock, not to find the panel themselves"
        )
    if not obs.get("unlocked_from_the_ui"):
        blockers.append("unlocking from the UI never reached the unlocked state")
    if not db_encrypted:
        blockers.append("the staged conversion did NOT land (the whole point of S2b)")

    # Notes are ASCII-escaped on purpose: this machine's console decodes the pipe as
    # cp936, so raw CJK printed here arrives as mojibake (the lesson run_bounded's
    # docstring records). The JSON form keeps the bytes exact and readable.
    notes: list[str] = []
    if not any(key in obs for key in S4_KEYS):
        notes.append(
            "the probe reported none of the S4 observation keys, so the presentation "
            "half was NOT measured by this run: " + json.dumps(list(S4_KEYS))
        )
    if obs.get("app_banner_present"):
        notes.append(
            "W1 still present: the sealed window is rendered as an app-level error: "
            + json.dumps(obs.get("app_banner_text", ""))
        )
    if obs.get("unlock_screen_present") and obs.get("unlock_screen_blocks_banner") is False:
        notes.append(
            "W1: the unlock screen exists but the app-level error banner is still "
            "rendered beside it"
        )
    after = obs.get("banner_after_screen_unlock")
    if after is None:
        after = obs.get("banner_after_unlock")
    if after:
        notes.append("W2 still present: a banner is STILL shown after the unlock: "
                     + json.dumps(after))
    if obs.get("unlock_screen_present") and obs.get("unlock_screen_dismissed") is False:
        notes.append(
            "W2: the unlock screen did not go away after a successful unlock, so the "
            "user is left looking at a door that is already open"
        )
    if obs.get("vault_panel_reachable") and not obs.get("chat_composer_after_unlock"):
        notes.append("the chat composer did not come back after the unlock")
    if obs.get("chat_composer_after_unlock") and not obs.get("chat_round_trip_after_unlock"):
        notes.append("the composer came back but a message got no reply")
    if obs.get("banner_after_chat"):
        notes.append(
            "the banner is STILL shown after a successful chat: "
            + json.dumps(obs.get("banner_after_chat"))
        )
    # W3: read the row the panel showed right after the unlock. The S2b-era probe read
    # `vault_db_row_after_unlock`; S4's reports the same fact under a name that says
    # WHICH answer it checks (the Core reply, not a later refresh).
    row = str(
        obs.get("vault_db_row_after_unlock_core")
        or obs.get("vault_db_row_after_unlock")
        or ""
    )
    if row and ("\u672a\u52a0\u5bc6" in row or "plaintext" in row.lower()):
        notes.append(
            "W3 still present: the vault panel reports the database as PLAINTEXT right "
            "after the unlock (the file is already encrypted by then)"
        )
    if obs.get("staged_conversion_needs_unlock") is False:
        notes.append(
            "the panel did not say the next start will ask for the password, so a "
            "privacy-vault conversion is offered without warning about the prompt"
        )

    if blockers:
        return "NOT-USABLE", blockers + notes
    if notes:
        return "USABLE-BUT-CONFUSING", notes
    return "USABLE", notes


def main() -> int:
    if not PROBE.exists():
        print(f"{PROBE} not found; nothing to run")
        print("SEALED_WINDOW_PROBE_SKIPPED")
        return 0
    if not (REPO / "shell" / "node_modules").exists():
        print("shell/node_modules is absent; run pnpm install in shell/ first")
        print("SEALED_WINDOW_PROBE_SKIPPED")
        return 0

    sys.path.insert(0, str(REPO / "core" / "src"))
    shutil.rmtree(ROOT, ignore_errors=True)
    data_dir = ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    try:
        from sora.store.backup import PENDING_CONVERSION_FILE
        from sora.subproc import run_bounded
        from sora.toolchain import find_node

        node = find_node()
        if node is None:
            print("node is not available; the sealed-window probe needs it")
            print("SEALED_WINDOW_PROBE_NOT_MEASURED")
            return 2

        paths = prepare(data_dir)
        db, marker = paths.db_path, paths.backups / PENDING_CONVERSION_FILE  # type: ignore[attr-defined]
        before = header(db)

        # The probe's node child needs the password, and run_bounded derives the
        # child environment from this process (it takes no env= argument).
        os.environ["PROBE_PASSWORD"] = PASSWORD
        result = run_bounded(
            [node, "e2e/sealed-window.probe.mjs", str(data_dir)],
            cwd=REPO / "shell",
            timeout_s=TIMEOUT_S,
        )
        output = (result.stdout + result.stderr).strip()
        for line in output.splitlines():
            print("   " + line.encode("ascii", "backslashreplace").decode("ascii")[:220])

        observations: dict = {}
        for line in output.splitlines():
            if line.startswith("SEALED_WINDOW_PROBE_JSON "):
                observations = json.loads(line.split(" ", 1)[1])
        if not observations:
            print("the probe produced no observations; refusing to invent a verdict")
            print("SEALED_WINDOW_PROBE_FAILED")
            return 1

        after = header(db)
        landed = after == "ENCRYPTED" and not marker.exists()
        print()
        print(f"files: db {before} -> {after}, marker_left={marker.exists()}")
        kind, notes = verdict(observations, db_encrypted=landed)
        print(f"VERDICT: {kind}")
        for note in notes:
            print(f"  - {note}")
        print("SEALED_WINDOW_PROBE_OK")
        return 0
    finally:
        shutil.rmtree(ROOT, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
