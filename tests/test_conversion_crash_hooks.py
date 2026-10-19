"""The conversion crash-window probe must stay test-only and stay wired.

WHY THIS EXISTS
---------------
`docs/compose/spec/privacy-vault-conversion-design-20261019.md` §4.4/U4 recorded the
three crash windows from reading code. They are now measured by
`scripts/verify_vault_conversion_crash_windows.py`, which relies on
`sora.store.crash_hook.maybe_crash` hard-exiting the process. Two things must remain
true or the probe silently stops meaning anything:

1. **The hook cannot be armed in production.** The environment variable is NOT in the
   Shell's `PROVIDER_ENV_ALLOWLIST`, so the user-facing provider config file cannot set
   it; only a test process that sets it itself can.
2. **The call sites stay in the right order.** `after-swap` must be after the atomic
   replace and BEFORE the stale-sidecar deletion; otherwise it measures a different
   window and would still print its marker.

This is a static test like the other gates: the behaviour half is the script itself.
"""

from __future__ import annotations

from pathlib import Path

from sora.store import crash_hook

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core"
STORE = CORE / "src" / "sora" / "store"
SCRIPT = CORE / "scripts" / "verify_vault_conversion_crash_windows.py"
SHELL_RUST = REPO / "shell" / "src-tauri" / "src" / "core_process.rs"


def test_the_hook_is_named_inert_and_rejects_unknown_points() -> None:
    assert crash_hook.CRASH_AT_ENV == "SORA_CONVERSION_CRASH_AT"
    assert crash_hook.CRASH_EXIT_CODE != 0
    assert crash_hook.POINTS == ("before-swap", "after-swap", "after-adopt")
    # Unset (the normal case) must be a no-op, not an accidental exit.
    assert crash_hook.maybe_crash("before-swap") is None
    try:
        crash_hook.maybe_crash("not-a-point")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown crash point must be rejected loudly")


def test_the_hook_cannot_be_armed_through_the_provider_config() -> None:
    allowlist = SHELL_RUST.read_text(encoding="utf-8")
    assert "PROVIDER_ENV_ALLOWLIST" in allowlist, "the allowlist moved; update this fence"
    assert crash_hook.CRASH_AT_ENV not in allowlist, (
        "a test-only crash switch must never be settable from the user's provider "
        "config file"
    )


def test_the_three_call_sites_are_wired_in_order() -> None:
    backup = (STORE / "backup.py").read_text(encoding="utf-8")
    assert 'maybe_crash("before-swap")' in backup, (
        "before-swap must fire after the candidate exists and before adoption"
    )
    assert 'maybe_crash("after-adopt")' in backup, (
        "the marker-unconsumed window must fire after adoption succeeds"
    )
    before = backup.index('convert_plaintext_to_encrypted(paths.db_path, candidate, key)')
    assert before < backup.index('maybe_crash("before-swap")')

    driver = (STORE / "sqlcipher_driver.py").read_text(encoding="utf-8")
    replace_at = driver.index("converted_path.replace(live_path)")
    crash_at = driver.index('maybe_crash("after-swap")')
    sidecars_at = driver.index('for suffix in ("-wal", "-shm")')
    assert replace_at < crash_at < sidecars_at, (
        "after-swap must sit between the atomic replace and the sidecar deletion"
    )


def test_the_probe_script_and_its_marker_exist() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "CONVERSION_CRASH_WINDOWS_OK" in source
    assert "CONVERSION_CRASH_WINDOWS_SKIPPED" in source, (
        "the probe must skip honestly where sqlcipher3 is absent (a perf_all member "
        "cannot go red after a uv sync)"
    )
    from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

    ids = [spec.id for spec in DEFAULT_PERFORMANCE_REGISTRY.specs]
    assert "conversion-crash-windows" in ids, (
        "the crash-window probe must be registered as a gate member, not remembered"
    )
