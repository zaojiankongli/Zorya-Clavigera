"""The vault panel must not claim it holds a database it does not hold.

P-16 (2026-07-20): the page key has two sources (the vault and SORA_DB_KEY) and
which one OPENED the file is a fact about the file. When the environment key won --
e.g. the database was converted with SORA_DB_KEY and a convenience vault was created
afterwards -- the database is encrypted, but the vault does not hold it. The panel said
「已加密」 (true) and let the user believe the vault was what made it so (false).

Core now reports which source opened the file (db_key_source), and the panel says so
in words. These checks pin the three links statically:

  1. Core reports the field (always present -- a field that disappears cannot be told
     apart from a field Core forgot);
  2. the panel reads it;
  3. the note appears ONLY when a vault exists AND the database is encrypted AND the
     environment key opened it -- with no vault there is nothing to misclaim.

KNOWN GAP: no browser journey renders this note. The scenario needs a database
encrypted with the ENVIRONMENT key plus a second (different) vault key -- a
conversion with a restart in the middle -- which no journey builds today. The Core
side is measured by tests (db_key_source in all three states); the render is pinned
statically only, and the doc says so.
"""

from __future__ import annotations

import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]
PANEL = REPO / "shell" / "src" / "components" / "VaultPanel.vue"
CONTINUITY = REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "continuity.py"
DB = REPO / "core" / "src" / "sora" / "store" / "db.py"


def test_core_reports_which_key_opened_the_file() -> None:
    db = DB.read_text(encoding="utf-8")
    assert "def db_key_source()" in db, "the store must be able to say which key won"
    continuity = CONTINUITY.read_text(encoding="utf-8")
    assert 'payload["db_key_source"]' in continuity, (
        "the vault status must carry it -- always present, null when unknown"
    )


def test_the_panel_says_the_vault_does_not_hold_the_database() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="vault-db-key-source-note"' in panel, (
        "the note must exist -- a true 「已加密」 next to a false 「保险库握着它」 "
        "is the defect"
    )
    assert "db_key_source" in panel, "the panel must read the field"
    assert "保险库并没有握着它" in panel, "the sentence must say what is true"


def test_the_note_needs_a_vault_an_encrypted_database_and_the_environment_key() -> None:
    """With no vault there is nothing to misclaim; the note must stay quiet."""
    panel = PANEL.read_text(encoding="utf-8")
    condition = panel.split('data-testid="vault-db-key-source-note"', 1)[0].rsplit("v-if=", 1)[1]
    assert "status.exists" in condition, "no vault -> no claim to correct"
    assert "db_encrypted === true" in condition, "a plaintext database is not this case"
    assert "db_key_source === 'env'" in condition, (
        "the vault key opening the file IS the vault holding it -- no note then"
    )
