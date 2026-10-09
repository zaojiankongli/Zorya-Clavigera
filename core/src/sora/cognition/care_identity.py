from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

_SENSITIVE = re.compile(r"(?:我对\s*([^，。,。！？!?]{1,20})\s*(?:比较敏感|很介意))")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


async def add_preference_on(conn: Any, *, topic: str, preference: str) -> dict[str, Any]:
    pid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO care_preferences (pref_id, topic, preference, source, created_at)
            VALUES (:id, :t, :p, 'user', :ts)
            """
        ),
        {"id": pid, "t": topic, "p": preference, "ts": _utc_now()},
    )
    return {"pref_id": pid, "topic": topic, "preference": preference}


class CareStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_preference(self, *, topic: str, preference: str) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_preference_on(conn, topic=topic, preference=preference)

    async def list_preferences(self, *, for_model: bool = False) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT pref_id, topic, preference FROM care_preferences "
                        "WHERE status = 'active' "
                        "AND (:for_model = 0 OR memory_revision = "
                        "(SELECT revision FROM memory_context_state WHERE id = 1)) "
                        "ORDER BY created_at DESC LIMIT 50"
                    ),
                    {"for_model": int(for_model)},
                )
            ).all()
        return [{"pref_id": r[0], "topic": r[1], "preference": r[2]} for r in rows]

    async def add_resource(
        self, *, region: str, kind: str, name: str, contact: str = "", note: str = ""
    ) -> dict[str, Any]:
        rid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO care_resources
                        (resource_id, region, kind, name, contact, note)
                    VALUES (:id, :r, :k, :n, :c, :note)
                    """
                ),
                {
                    "id": rid,
                    "r": region,
                    "k": kind,
                    "n": name,
                    "c": contact,
                    "note": note,
                },
            )
        return {"resource_id": rid, "name": name, "region": region}

    async def list_resources(self, region: str | None = None) -> list[dict[str, Any]]:
        q = "SELECT resource_id, region, kind, name, contact, note FROM care_resources"
        params: dict[str, Any] = {}
        if region:
            q += " WHERE region = :r"
            params["r"] = region
        async with self._engine.connect() as conn:
            rows = (await conn.execute(text(q), params)).all()
        return [
            {
                "resource_id": r[0],
                "region": r[1],
                "kind": r[2],
                "name": r[3],
                "contact": r[4],
                "note": r[5],
            }
            for r in rows
        ]

    @staticmethod
    def non_dependency_prompt() -> str:
        return (
            "关怀边界：我可以倾听并整理信息，但不替代专业医疗/心理服务；"
            "危机时应建议用户联系当地急救或专业资源，不假装我能处理危机。"
        )

    @staticmethod
    def extract_sensitive(text_in: str) -> str | None:
        m = _SENSITIVE.search(text_in)
        return m.group(1).strip() if m else None


def _tokens(stance: str) -> set[str]:
    return {ch for ch in stance if "一" <= ch <= "鿿" or ch.isalpha()}


class IdentityEvolutionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def snapshot_identity(self, stance: str, note: str = "") -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(text("SELECT MAX(version) FROM identity_versions"))
            ).scalar_one()
        version = int(row or 0) + 1
        vid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO identity_versions
                        (version_id, stance, version, note, created_at)
                    VALUES (:id, :s, :v, :n, :ts)
                    """
                ),
                {"id": vid, "s": stance, "v": version, "n": note, "ts": _utc_now()},
            )
        return {"version_id": vid, "version": version, "stance": stance}

    async def latest(self) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT version_id, stance, version FROM identity_versions "
                        "ORDER BY version DESC LIMIT 1"
                    )
                )
            ).first()
        if row is None:
            return None
        return {"version_id": row[0], "stance": row[1], "version": int(row[2])}

    async def detect_drift(self, new_stance: str, *, threshold: float = 0.25) -> dict[str, Any]:
        prev = await self.latest()
        snap = await self.snapshot_identity(new_stance)
        if prev is None:
            return {"drift": False, "version": snap["version"]}
        a = _tokens(prev["stance"])
        b = _tokens(new_stance)
        if not a or not b:
            overlap = 0.0
        else:
            overlap = len(a & b) / max(1, len(a | b))
        severity = 1.0 - overlap
        if severity >= threshold:
            async with self._engine.begin() as conn:
                await conn.execute(
                    text(
                        """
                        INSERT INTO identity_drifts
                            (drift_id, from_version, to_version, signal, severity, created_at)
                        VALUES (:id, :fv, :tv, :sig, :sev, :ts)
                        """
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "fv": prev["version"],
                        "tv": snap["version"],
                        "sig": f"token_overlap={overlap:.3f}",
                        "sev": severity,
                        "ts": _utc_now(),
                    },
                )
            return {
                "drift": True,
                "severity": severity,
                "from_version": prev["version"],
                "to_version": snap["version"],
            }
        return {
            "drift": False,
            "severity": severity,
            "from_version": prev["version"],
            "to_version": snap["version"],
        }

    async def history(self, *, limit: int = 20) -> list[dict[str, Any]]:
        """Versioned identity timeline (11.9): newest first, drift-linked."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT v.version_id, v.stance, v.version, v.note, v.created_at,
                               d.drift_id, d.severity
                        FROM identity_versions v
                        LEFT JOIN identity_drifts d
                            ON d.to_version = v.version
                        ORDER BY v.version DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "version_id": r[0],
                "stance": r[1],
                "version": int(r[2]),
                "note": r[3],
                "created_at": r[4],
                "drift_id": r[5],
                "drift_severity": float(r[6]) if r[6] is not None else None,
            }
            for r in rows
        ]

    async def compare(self, from_version: int, to_version: int) -> dict[str, Any]:
        """Version comparison (11.9): stance token diff + drift linkage."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT version, stance, note, created_at FROM identity_versions "
                        "WHERE version IN (:a, :b) ORDER BY version"
                    ),
                    {"a": min(from_version, to_version), "b": max(from_version, to_version)},
                )
            ).all()
        if len(rows) != 2:
            raise ValueError("identity version not found")
        older, newer = rows
        a, b = _tokens(str(older[1])), _tokens(str(newer[1]))
        added = sorted(b - a)
        removed = sorted(a - b)
        overlap = len(a & b) / max(1, len(a | b)) if a and b else 0.0
        drift = None
        async with self._engine.connect() as conn:
            drift = (
                await conn.execute(
                    text(
                        "SELECT drift_id, severity FROM identity_drifts "
                        "WHERE from_version = :a AND to_version = :b"
                    ),
                    {"a": int(older[0]), "b": int(newer[0])},
                )
            ).first()
        return {
            "from_version": int(older[0]),
            "to_version": int(newer[0]),
            "added_tokens": added,
            "removed_tokens": removed,
            "token_overlap": round(overlap, 4),
            "drift_recorded": drift is not None,
            "drift_severity": float(drift[1]) if drift else None,
        }

    async def revert(self, target_version: int, *, note: str = "") -> dict[str, Any]:
        """Roll identity forward to a copy of an earlier version (11.9).

        Revert never deletes history: it appends a new version whose stance is
        the target's stance and whose note records the rollback, so the
        timeline stays append-only and auditable.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT stance FROM identity_versions WHERE version = :v"),
                    {"v": target_version},
                )
            ).first()
        if row is None:
            raise ValueError("identity version not found")
        snap = await self.snapshot_identity(
            str(row[0]), note=note or f"revert to v{target_version}"
        )
        return {
            "version_id": snap["version_id"],
            "version": snap["version"],
            "stance": snap["stance"],
            "reverted_from": snap["version"] - 1,
        }
