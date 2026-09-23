from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class ActivityStore:
    """Shared projects (co-written story) and relationship agreements."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def create_story(self, *, title: str = "未命名故事") -> dict[str, Any]:
        pid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO shared_projects
                        (project_id, title, kind, status, current_version, created_at, updated_at)
                    VALUES (:id, :title, 'story', 'active', 0, :ts, :ts)
                    """
                ),
                {"id": pid, "title": title.strip() or "未命名故事", "ts": now},
            )
        return await self.get_project(pid)  # type: ignore[return-value]

    async def get_project(self, project_id: str) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT project_id, title, kind, status, current_version,
                               created_at, updated_at
                        FROM shared_projects WHERE project_id = :id
                        """
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                return None
            arts = (
                await conn.execute(
                    text(
                        """
                        SELECT artifact_id, version, content, author, created_at
                        FROM project_artifacts
                        WHERE project_id = :id
                        ORDER BY version ASC
                        """
                    ),
                    {"id": project_id},
                )
            ).all()
            qs = (
                await conn.execute(
                    text(
                        """
                        SELECT id, question, status FROM project_questions
                        WHERE project_id = :id AND status = 'open'
                        """
                    ),
                    {"id": project_id},
                )
            ).all()
        return {
            "project_id": row[0],
            "title": row[1],
            "kind": row[2],
            "status": row[3],
            "current_version": int(row[4]),
            "created_at": row[5],
            "updated_at": row[6],
            "artifacts": [
                {
                    "artifact_id": a[0],
                    "version": int(a[1]),
                    "content": a[2],
                    "author": a[3],
                    "created_at": a[4],
                }
                for a in arts
            ],
            "open_questions": [{"id": q[0], "question": q[1]} for q in qs],
        }

    async def list_projects(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT project_id, title, status, current_version, updated_at
                        FROM shared_projects
                        ORDER BY updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "project_id": r[0],
                "title": r[1],
                "status": r[2],
                "current_version": int(r[3]),
                "updated_at": r[4],
            }
            for r in rows
        ]

    async def append_contribution(
        self, *, project_id: str, author: str, content: str
    ) -> dict[str, Any] | None:
        content = content.strip()
        if not content:
            return None
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT status, current_version, title FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                return None
            if row[0] != "active":
                raise ValueError(f"project not active: {row[0]}")
            version = int(row[1]) + 1
            # concatenate prior artifact if any for readable story body
            prior = (
                await conn.execute(
                    text(
                        "SELECT content FROM project_artifacts "
                        "WHERE project_id = :id ORDER BY version DESC LIMIT 1"
                    ),
                    {"id": project_id},
                )
            ).first()
            body = (prior[0] + "\n\n" if prior else "") + content
            aid = str(uuid.uuid4())
            await conn.execute(
                text(
                    """
                    INSERT INTO project_artifacts
                        (artifact_id, project_id, version, content, author, created_at)
                    VALUES (:aid, :pid, :ver, :body, :author, :ts)
                    """
                ),
                {
                    "aid": aid,
                    "pid": project_id,
                    "ver": version,
                    "body": body,
                    "author": author,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    "INSERT INTO project_contributions (id, project_id, author, text, created_at) "
                    "VALUES (:id, :pid, :author, :text, :ts)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "pid": project_id,
                    "author": author,
                    "text": content,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE shared_projects
                    SET current_version = :ver, updated_at = :ts
                    WHERE project_id = :id
                    """
                ),
                {"ver": version, "ts": now, "id": project_id},
            )
        return await self.get_project(project_id)

    async def set_status(self, project_id: str, status: str) -> dict[str, Any] | None:
        if status not in {"active", "paused", "done"}:
            raise ValueError("invalid status")
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE shared_projects SET status = :s, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"s": status, "ts": _utc_now(), "id": project_id},
            )
        return await self.get_project(project_id)

    async def add_question(self, project_id: str, question: str) -> str:
        qid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO project_questions (id, project_id, question, status, created_at)
                    VALUES (:id, :pid, :q, 'open', :ts)
                    """
                ),
                {"id": qid, "pid": project_id, "q": question, "ts": _utc_now()},
            )
        return qid

    async def propose_agreement(self, *, text_content: str, source: str = "user") -> dict[str, Any]:
        aid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO relationship_agreements
                        (agreement_id, text, status, source, created_at, superseded_by)
                    VALUES (:id, :t, 'active', :src, :ts, NULL)
                    """
                ),
                {"id": aid, "t": text_content.strip(), "src": source, "ts": now},
            )
        return {"agreement_id": aid, "text": text_content.strip(), "status": "active"}

    async def supersede_agreement(
        self, agreement_id: str, new_text: str | None = None
    ) -> dict[str, Any]:
        now = _utc_now()
        new_id = None
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    UPDATE relationship_agreements
                    SET status = 'superseded', superseded_by = :new, created_at = created_at
                    WHERE agreement_id = :id AND status = 'active'
                    """
                ),
                {"id": agreement_id, "new": None},
            )
            if new_text:
                new_id = str(uuid.uuid4())
                await conn.execute(
                    text(
                        """
                        INSERT INTO relationship_agreements
                            (agreement_id, text, status, source, created_at, superseded_by)
                        VALUES (:id, :t, 'active', 'user', :ts, NULL)
                        """
                    ),
                    {"id": new_id, "t": new_text.strip(), "ts": now},
                )
                await conn.execute(
                    text(
                        "UPDATE relationship_agreements SET superseded_by = :new "
                        "WHERE agreement_id = :id"
                    ),
                    {"new": new_id, "id": agreement_id},
                )
        return {"agreement_id": agreement_id, "status": "superseded", "new_id": new_id}

    async def active_agreements(self, *, for_model: bool = False) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT agreement_id, text, source, created_at
                        FROM relationship_agreements
                        WHERE status = 'active'
                          AND (:for_model = 0 OR memory_revision =
                              (SELECT revision FROM memory_context_state WHERE id = 1))
                        ORDER BY created_at ASC
                        """
                    ),
                    {"for_model": int(for_model)},
                )
            ).all()
        return [
            {
                "agreement_id": r[0],
                "text": r[1],
                "source": r[2],
                "created_at": r[3],
            }
            for r in rows
        ]
