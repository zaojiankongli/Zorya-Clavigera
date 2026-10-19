"""P-02: the vault status must REPORT the plaintext rollback archive (notice only).

WHY THIS EXISTS
---------------
Measured 2026-10-19: after a successful plaintext -> encrypted conversion, disk still
holds `backups/conversion-rollback/<db name>` -- a **plaintext whole database**
(1,015,808 B, 237 tables readable WITHOUT the key in the sample), overwritten on every
attempt, and the shell mentioned it nowhere. The product decision (keep / delete /
encrypt) is still open (docs/compose/spec/conversion-rollback-archive-decision-20261019.md),
so this slice deliberately does **not** change the data. It stops the surface from being
silent: Core reports presence/size and the panel renders a notice.

These checks pin the reporting half. If the archive is later deleted or encrypted
(options B1/B2 in the decision draft), the producer here must change with it -- the
test is meant to make that coupling explicit, not to entrench plaintext forever.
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
    # Option B1 (delete) is a product decision; until it is taken, the panel must not
    # offer a delete action for the archive.
    assert "vault-conversion-rollback-delete" not in panel

    handler = HANDLER.read_text(encoding="utf-8")
    assert 'payload["conversion_rollback"]' in handler, (
        "the status payload must always carry the archive field (absent => exists:false), "
        "so the shell can tell 'no archive' from 'field forgotten'"
    )


def test_the_journey_asserts_the_rendered_notice_and_the_pre_conversion_absence() -> None:
    journey = JOURNEY.read_text(encoding="utf-8")
    assert "the panel tells the user a plaintext rollback copy exists" in journey
    assert "no rollback notice before any conversion has run" in journey, (
        "a negative control matters: without it the positive step would pass on a "
        "panel that renders the notice unconditionally"
    )
