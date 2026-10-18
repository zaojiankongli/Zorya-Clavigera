"""A staged restore must survive a boot that cannot apply it.

Why this file exists
--------------------
`apply_pending_restore` has two ways for a boot to not apply a staged restore:

  1. the apply fails and the live db needs a key we do not have (vault sealed)
     -> the marker is KEPT, because "restart required" promised it would land
  2. the apply fails for any other reason (broken backup)
     -> the marker is CONSUMED, so it cannot brick every future start

Both are only reachable when the apply actually fails. Measured 2026-10-17: in
privacy mode the live db is plaintext (a separate, known defect), so the restore
SUCCEEDS at that boot and neither branch is exercised. The point of these tests
is to pin the distinction itself -- the one that decides whether a user's staged
restore is honoured or silently thrown away.

They also pin the coupling that made this hard to see: the deferral is decided
from the live db's HEADER, so a change that leaves the db plaintext silently
turns "deferred" into "applied", and with a failing apply into "discarded".
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from sora.config import resolve_paths
from sora.store import backup as backup_mod
from sora.store.backup import (
    PENDING_RESTORE_FILE,
    apply_pending_restore,
    create_backup,
    stage_restore,
)
from sora.store.db import set_db_key_resolver


def _paths(tmp_path: Path):
    data = tmp_path / "data"
    cache = tmp_path / "cache"
    data.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    paths = resolve_paths(data_dir=data, cache_dir=cache)
    paths.backups.mkdir(parents=True, exist_ok=True)
    return paths


def _seed(db: Path, rows: list[str]) -> None:
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, body TEXT)")
    for r in rows:
        con.execute("INSERT INTO messages (body) VALUES (?)", (r,))
    con.commit()
    con.close()


def _stage(paths) -> None:
    _seed(paths.db_path, ["from the backup"])
    created = create_backup(paths)
    backup_id = str(created["backup_id"])
    _seed(paths.db_path, ["from the backup", "written after the backup"])
    staged = stage_restore(paths, backup_id, confirm_overwrite=True)
    assert staged.get("staged") is True, staged


def test_a_failed_apply_with_a_sealed_vault_keeps_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The deferred case: keep the marker so the restore lands after unlock.

    Forced by making the apply fail while the live db reads as encrypted-but-
    unopenable, which is exactly the sealed-vault shape the helper detects.
    """
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    paths = _paths(tmp_path)
    _stage(paths)

    # Make the live db look encrypted (non-plaintext header) AND make the
    # restore itself fail, so the deferral branch is what decides the marker.
    monkeypatch.setattr(
        backup_mod, "restore_backup", lambda *a, **k: {"restored": False, "error": "boom"}
    )
    paths.db_path.write_bytes(b"\x00" * 4096)

    outcome = apply_pending_restore(paths)
    assert outcome is not None
    assert outcome["deferred"] is True, "a sealed vault must defer, not discard"
    assert (paths.backups / PENDING_RESTORE_FILE).exists(), (
        "the marker must survive so 'restart required' still means something"
    )
    assert outcome["result"]["deferred"] is True


def test_a_failed_apply_without_a_sealed_vault_consumes_the_marker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The broken-backup case: consume it, or every start retries forever."""
    monkeypatch.delenv("SORA_DB_KEY", raising=False)
    set_db_key_resolver(None)
    paths = _paths(tmp_path)
    _stage(paths)

    monkeypatch.setattr(
        backup_mod, "restore_backup", lambda *a, **k: {"restored": False, "error": "boom"}
    )
    # Left as real SQLite: a plaintext header, so the sealed branch must NOT fire.
    outcome = apply_pending_restore(paths)
    assert outcome is not None
    assert outcome["deferred"] is False, "a plaintext db is not a sealed vault"
    assert not (paths.backups / PENDING_RESTORE_FILE).exists(), (
        "a genuinely broken backup must not retry on every future start"
    )


def test_a_successful_apply_consumes_the_marker(tmp_path: Path) -> None:
    """The ordinary case, so the two tests above are anchored to real behaviour."""
    set_db_key_resolver(None)
    paths = _paths(tmp_path)
    _stage(paths)

    outcome = apply_pending_restore(paths)
    assert outcome is not None
    assert outcome["result"]["restored"] is True
    assert outcome["deferred"] is False
    assert not (paths.backups / PENDING_RESTORE_FILE).exists()


def test_the_deferral_flag_is_reported_at_the_top_level(tmp_path: Path) -> None:
    """`app.py` reads `pending["deferred"]`, so it must live at the top level.

    It is easy to move that flag down into `result` while editing the return
    shape; `app.py` would then log "applied pending restore" for a restore that
    was only deferred. Pin the shape the caller depends on.
    """
    set_db_key_resolver(None)
    paths = _paths(tmp_path)
    _stage(paths)
    outcome = apply_pending_restore(paths)
    assert outcome is not None
    assert "deferred" in outcome, "app.py reads this at the top level"
    # And it must be a real bool, not None: `if pending.get("deferred")` treats
    # None and False the same, which would hide a missing key.
    assert isinstance(outcome["deferred"], bool)


def test_the_marker_payload_records_what_was_asked_for(tmp_path: Path) -> None:
    """The staged request must carry the backup id and the overwrite decision."""
    set_db_key_resolver(None)
    paths = _paths(tmp_path)
    _stage(paths)
    payload = json.loads(
        (paths.backups / PENDING_RESTORE_FILE).read_text(encoding="utf-8")
    )
    assert payload["backup_id"], "a restore with no id cannot be applied"
    assert payload["confirm_overwrite"] is True


def test_a_failed_apply_with_a_key_available_is_not_deferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a key in hand, "the vault is sealed" cannot be the excuse.

    The deferral means "try again once the vault is unlocked". If a key already
    exists there is nothing to wait for, so a failing restore is a real failure
    and the marker must be consumed -- otherwise the pending restore would be
    kept forever by a user whose vault is already open.

    This is the first branch of the helper, which the other tests never reach
    (they all run with no key configured), so a mutation there would otherwise
    go unnoticed.
    """
    paths = _paths(tmp_path)
    _stage(paths)

    # A key IS available.
    monkeypatch.setenv("SORA_DB_KEY", "k" * 32)
    from sora.store.db import _db_key  # noqa: PLC0415

    assert _db_key() is not None, "this test needs a resolvable key to mean anything"

    monkeypatch.setattr(
        backup_mod, "restore_backup", lambda *a, **k: {"restored": False, "error": "boom"}
    )
    # Non-plaintext header, so only the key's presence can decide the outcome.
    paths.db_path.write_bytes(b"\x00" * 4096)

    outcome = apply_pending_restore(paths)
    assert outcome is not None
    assert outcome["deferred"] is False, (
        "with a key available there is nothing to defer to"
    )
    assert not (paths.backups / PENDING_RESTORE_FILE).exists()
