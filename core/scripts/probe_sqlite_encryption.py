"""Page-level SQLite encryption candidate probe (11.6, offline).

The vault spec (docs/spec/privacy-vault-v1.md section 5) requires page-level
authenticated encryption and names SQLCipher as a candidate without locking
the distribution route. This probe measures the two routes that work with the
existing aiosqlite/SQLAlchemy stack on Windows x64:

* ``sqlcipher_py3_pysqlcipher3`` style wheels are NOT assumed; instead the
  probe detects whichever of the known crypto-enabled SQLite entry points is
  importable in this environment and reports facts, not pass/fail.
* ``application_aead_wrap`` is our always-available fallback: plaintext SQLite
  at rest inside an OS-protected directory plus an AES-GCM seal over the whole
  file when sealed/offline (reuses sora.continuity.vault primitives).

Facts recorded per candidate (no absolute-time gating per AGENTS.md):

* importability and runtime SQLite compile options (cipher presence);
* connection init: pragma order, key as first statement, verification read;
* WAL + FTS5 availability on a cipher connection when one exists;
* wrong-key behavior: does an open succeed and a read fail (fail-closed);
* application-level AEAD round trip and tamper detection via AESGCM.

The probe is deterministic, offline, and exits 0 with JSON facts either way;
a candidate that is absent is reported as ``unavailable`` rather than failed.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from sora.scratch import pin_scratch_root_or_force

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CIPHER_COMPILE_HINTS = ("CIPHER", "SEE", "SQLCIPHER", "CODEC")


def _facts_sqlite_runtime() -> dict[str, object]:
    conn = sqlite3.connect(":memory:")
    try:
        options = [row[0] for row in conn.execute("PRAGMA compile_options")]
        try:
            conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS _probe_fts USING fts5(x)")
            conn.execute("DROP TABLE IF EXISTS _probe_fts")
            fts5 = True
        except sqlite3.OperationalError:
            fts5 = False
        return {
            "sqlite_version": sqlite3.sqlite_version,
            "fts5_available": fts5,
            "cipher_compile_options": [
                o for o in options if any(h in o.upper() for h in CIPHER_COMPILE_HINTS)
            ],
        }
    finally:
        conn.close()


def _facts_pysqlcipher3() -> dict[str, object]:
    pin_scratch_root_or_force()
    try:
        import pysqlcipher3.dbapi2 as scp3  # type: ignore[import-not-found]
    except ImportError:
        return {"candidate": "pysqlcipher3", "available": False}
    with tempfile.TemporaryDirectory(prefix="sora-cipher-", ignore_cleanup_errors=True) as raw:
        db_path = Path(raw) / "cipher.db"
        conn = scp3.connect(str(db_path))
        try:
            conn.execute("PRAGMA key = 'probe-key'")
            conn.execute("CREATE TABLE t (x TEXT)")
            conn.execute("INSERT INTO t VALUES ('roundtrip')")
            conn.commit()
            read_back = conn.execute("SELECT x FROM t").fetchone()[0]
            wal = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        finally:
            conn.close()
        # Wrong key: open may succeed but any read must fail (fail-closed).
        wrong = scp3.connect(str(db_path))
        try:
            wrong.execute("PRAGMA key = 'wrong-key'")
            try:
                wrong.execute("SELECT count(*) FROM sqlite_master").fetchone()
                wrong_key_rejected = False
            except Exception:  # noqa: BLE001 - any cipher error is fail-closed
                wrong_key_rejected = True
        finally:
            wrong.close()
    return {
        "candidate": "pysqlcipher3",
        "available": True,
        "key_pragma_first_statement": True,
        "roundtrip_read": read_back == "roundtrip",
        "journal_mode": str(wal),
        "wrong_key_rejected": wrong_key_rejected,
    }


def _facts_sqlean_crypto() -> dict[str, object]:
    try:
        import sqlean  # type: ignore[import-not-found]
    except ImportError:
        return {"candidate": "sqlean_crypto", "available": False}
    with tempfile.TemporaryDirectory(prefix="sora-sqlean-", ignore_cleanup_errors=True) as raw:
        db_path = Path(raw) / "sqlean.db"
        conn = sqlite3.connect(str(db_path))
        conn.enable_load_extension(True)
        sqlean.load_extension(conn)
        try:
            has_crypto = conn.execute(
                "SELECT count(*) FROM pragma_extension_list"
            ).fetchone()
            conn.execute("SELECT crypto('data', 'key')")
            usable = True
        except Exception:  # noqa: BLE001 - extension may lack crypto module
            has_crypto = None
            usable = False
        finally:
            conn.close()
    return {
        "candidate": "sqlean_crypto",
        "available": True,
        "usable": usable,
        # sqlean crypto is per-value, not page-level; recorded as a fact so the
        # selection can rule it out for the whole-database requirement.
        "page_level": False,
        "pragma_extension_list_probe": bool(has_crypto) if has_crypto is not None else None,
    }


def _facts_application_aead() -> dict[str, object]:
    from sora.continuity.vault import decrypt_aead, derive_kek, encrypt_aead

    facts: dict[str, object] = {
        "candidate": "application_aead_seal",
        "available": True,
        "page_level": False,
        "note": "file-level AES-GCM seal reusing vault primitives; available on every OS",
    }
    with tempfile.TemporaryDirectory(prefix="sora-aead-", ignore_cleanup_errors=True) as raw:
        db_path = Path(raw) / "state.db"
        conn = sqlite3.connect(str(db_path))
        conn.execute("CREATE TABLE t (x TEXT)")
        conn.execute("INSERT INTO t VALUES ('roundtrip')")
        conn.commit()
        conn.close()
        plaintext = db_path.read_bytes()
        salt = os.urandom(16)
        key = derive_kek("probe-passphrase", salt=salt)
        sealed = encrypt_aead(key, plaintext, aad=b"sqlite-page-seal")
        db_path.write_bytes(sealed)
        reopened = decrypt_aead(key, db_path.read_bytes(), aad=b"sqlite-page-seal")
        facts["roundtrip_read"] = reopened == plaintext
        facts["tamper_rejected"] = False
        corrupted = bytearray(db_path.read_bytes())
        corrupted[-1] ^= 0xFF
        try:
            decrypt_aead(key, bytes(corrupted), aad=b"sqlite-page-seal")
        except Exception:  # noqa: BLE001 - AEAD failure is the required behavior
            facts["tamper_rejected"] = True
    return facts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-out", default=None, help="write facts JSON here")
    args = parser.parse_args()

    report = {
        "probe": "sqlite_page_encryption_candidates",
        "spec": "docs/spec/privacy-vault-v1.md#5-sqlite-加密",
        "runtime": _facts_sqlite_runtime(),
        "candidates": [
            _facts_pysqlcipher3(),
            _facts_sqlean_crypto(),
            _facts_application_aead(),
        ],
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    print(payload)
    if args.json_out:
        Path(args.json_out).write_text(payload + "\n", encoding="utf-8")
    print("SQLITE_ENCRYPTION_PROBE_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
