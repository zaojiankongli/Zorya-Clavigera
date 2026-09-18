from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sora import __version__
from sora.config import AppPaths

ALL_MIGRATIONS = [
    "0001_initial",
    "0002_assets",
    "0004_conversation",
    "0005_cognition",
    "0006_entity_attention",
    "0007_activity_agreements",
    "0008_embedding_outbox",
    "0009_appraisal_emotion",
    "0010_self_relationship",
    "0011_goals_decision",
    "0012_temporal_ritual",
    "0013_simulation",
    "0014_inner_life",
    "0015_shared_culture",
    "0016_world_learning",
    "0017_skill_growth",
    "0018_reflection_retention",
    "0019_care_identity",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def create_backup(paths: AppPaths) -> dict[str, Any]:
    """Consistent SQLite backup via backup API (not a raw file copy)."""
    paths.backups.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    db_name = f"state-{ts}.db"
    dest = paths.backups / db_name
    src = sqlite3.connect(str(paths.db_path))
    try:
        out = sqlite3.connect(str(dest))
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    digest = _sha256(dest)
    manifest = {
        "backup_id": ts,
        "created_at": datetime.now(UTC).isoformat(),
        "core_version": __version__,
        "database_file": db_name,
        "database_hash": digest,
        "data_dir": str(paths.data),
        "note": "vault.json not included; DPAPI wraps stay machine-local",
        "migrations_expected": ALL_MIGRATIONS,
    }
    man_path = paths.backups / f"state-{ts}.manifest.json"
    man_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "backup_id": ts,
        "database_path": str(dest),
        "manifest_path": str(man_path),
        "database_hash": digest,
    }


def list_backups(paths: AppPaths) -> list[dict[str, Any]]:
    if not paths.backups.exists():
        return []
    out = []
    for man in sorted(paths.backups.glob("*.manifest.json")):
        try:
            data = json.loads(man.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        out.append(data)
    return out


def verify_backup(paths: AppPaths, backup_id: str) -> dict[str, Any]:
    man_path = paths.backups / f"state-{backup_id}.manifest.json"
    if not man_path.exists():
        return {"ok": False, "error": "manifest missing"}
    manifest = json.loads(man_path.read_text(encoding="utf-8"))
    db_path = paths.backups / manifest["database_file"]
    if not db_path.exists():
        return {"ok": False, "error": "database missing"}
    digest = _sha256(db_path)
    return {
        "ok": digest == manifest.get("database_hash"),
        "database_hash": digest,
        "expected": manifest.get("database_hash"),
        "core_version": manifest.get("core_version"),
    }
