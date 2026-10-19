"""P-02: the vault status must REPORT the plaintext rollback archive (notice only).

WHY THIS EXISTS
---------------
Measured 2026-10-19: after a successful plaintext -> encrypted conversion, disk still
holds `backups/conversion-rollback/<db name>` -- a **plaintext whole database**
(1,015,808 B, 237 tables readable WITHOUT the key in the sample), overwritten on every
attempt, and the shell mentioned it nowhere.

The decision has since been taken (2026-10-19, docs/compose/spec/
conversion-rollback-archive-decision-20261019.md §8): the archive lives only as long as
the swap needs it and is deleted right after a successful swap, so the status produced
by a normal conversion is now "no archive" (see
tests/test_conversion_rollback_archive_removal.py). What remains here is the REPORTING
half, and it still matters for the two states that outlive the rule: a process killed
between the swap and the delete (before the next start sweeps it) and a delete that
failed because the file was locked. Those leftovers are still plaintext and still
deserve a sentence.
"""

from __future__ import annotations

from pathlib import Path

from sora.config import resolve_paths
from sora.ipc.handlers.continuity import (
    ROLLBACK_ARCHIVE_DIR,
    conversion_rollback_status,
)

REPO = Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "VaultPanel.vue"
JOURNEY = REPO / "shell" / "e2e" / "vault-privacy.e2e.mjs"
HANDLER = REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "continuity.py"


def _paths(tmp_path: Path):
    return resolve_paths(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


def test_no_archive_is_reported_as_absent_not_omitted(tmp_path: Path) -> None:
    status = conversion_rollback_status(_paths(tmp_path))
    assert status == {"exists": False, "bytes": None, "relative_path": None}


def test_an_existing_archive_is_described_without_an_absolute_path(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    directory = paths.backups / ROLLBACK_ARCHIVE_DIR
    directory.mkdir(parents=True)
    payload = b"SQLite format 3\x00" + b"x" * 100
    (directory / paths.db_path.name).write_bytes(payload)

    status = conversion_rollback_status(paths)
    assert status["exists"] is True
    assert status["bytes"] == len(payload)
    assert status["relative_path"] == f"{ROLLBACK_ARCHIVE_DIR}/{paths.db_path.name}"
    # A rendered + screenshotted payload must not carry the user's absolute path.
    assert str(tmp_path) not in str(status["relative_path"])


def test_the_panel_renders_the_notice_and_does_not_delete_anything() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="vault-conversion-rollback-notice"' in panel
    assert "未加密回滚副本" in panel, "the notice must name what the copy is"
    assert "conversion-rollback/" in panel or "relative_path" in panel
    # The archive is now deleted by Core (P-02 decision), so the panel still must not
    # offer a delete action: the case this notice describes is a leftover the next start
    # sweeps, and a manual delete button would be a second, untracked way to destroy it.
    assert "vault-conversion-rollback-delete" not in panel

    handler = HANDLER.read_text(encoding="utf-8")
    assert 'payload["conversion_rollback"]' in handler, (
        "the status payload must always carry the archive field (absent => exists:false), "
        "so the shell can tell 'no archive' from 'field forgotten'"
    )


def test_the_journey_asserts_the_new_expectation_and_the_negative_control() -> None:
    """After the P-02 decision the journey's positive step INVERTED on purpose.

    It used to assert the notice is visible after a successful conversion. With the
    archive deleted right after the swap, "visible" would now mean the plaintext copy
    came back -- a regression passing as success. The journey therefore asserts
    absence, and the negative control from before any conversion is kept so a panel
    that renders the notice unconditionally still fails.
    """
    journey = JOURNEY.read_text(encoding="utf-8")
    assert "a successful conversion leaves no plaintext rollback notice" in journey
    assert "no rollback notice before any conversion has run" in journey, (
        "a negative control matters: without it the positive step would pass on a "
        "panel that renders the notice unconditionally"
    )
