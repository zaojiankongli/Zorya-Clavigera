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
                        "WHERE (:for_model = 0 OR memory_revision = "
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
