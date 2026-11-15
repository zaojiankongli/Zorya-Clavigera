from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.application.shared_project import (
    DEFAULT_PROJECT_ARTIFACT_REGISTRY,
    Contribution,
    Decision,
    Disagreement,
    NextStep,
    OpenQuestion,
    ProjectArtifactRegistry,
    ProjectVersion,
    SharedProject,
    normalize_actor,
    normalize_owner,
    validate_contribution,
    validate_decision_status,
    validate_next_step_status,
    validate_project_status,
    validate_question_status,
)

logger = logging.getLogger(__name__)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


# The one `waiting_on` value that means "the user has to choose", and the only
# party §10 names when it says 不替用户决定. Waiting on anyone else (another
# person, an external condition) is not covered here: only the user is a party
# she is forbidden to decide for.
WAITING_ON_USER = "user"

# Shared by both branches of ``stalled_next_steps`` on purpose. The two queries
# used to differ only by the owner filter, so a rule added to one and not the
# other would make "is this stalled?" depend on which caller asked -- and the
# caller is exactly what must not decide that.
_NOT_WAITING_ON_USER = """
                              AND NOT (
                                  ns.status = 'waiting'
                                  AND ns.waiting_on = 'user'
                              )
"""


def _bounded_limit(value: int, *, default: int = 20, maximum: int = 50) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(1, min(value, maximum))


class ActivityStore:
    """Shared projects and relationship agreements.

    The public methods keep the C0 dictionary shape for old Shell clients, but
    construct typed domain objects internally. History reads are deliberately
    bounded so a project can grow for months without making ``project.get``
    load every historical artifact into the UI process.
    """

    def __init__(
        self,
        engine: AsyncEngine,
        *,
        artifact_registry: ProjectArtifactRegistry = DEFAULT_PROJECT_ARTIFACT_REGISTRY,
    ) -> None:
        self._engine = engine
        self._artifact_registry = artifact_registry

    async def create_story(
        self,
        *,
        title: str = "未命名故事",
        shared_goal: str = "",
        source_evidence_id: str | None = None,
        actor: str = "user",
        kind: str = "story",
        participant_roles: dict[str, str] | None = None,
        owner: str = "shared",
    ) -> dict[str, Any]:
        pid = str(uuid.uuid4())
        now = _utc_now()
        normalize_actor(actor)
        project_owner = normalize_owner(owner)
        self._artifact_registry.get(kind)
        if participant_roles:
            roles = dict(participant_roles)
        elif project_owner == "companion":
            roles = {"companion": "所有者", "user": "见证人"}
        else:
            roles = {"user": "共同参与者", "companion": "共同参与者"}
        async with self._engine.begin() as conn:
            # The consent gate lives inside the same transaction as the INSERT, so a
            # project owned by her cannot come into existence on a stale outside read.
            if project_owner == "companion" and not await self._consented(conn):
                raise ValueError(
                    "companion-owned project requires explicit user consent "
                    "(project.companion.consent)"
                )
            await conn.execute(
                text(
                    """
                    INSERT INTO shared_projects
                        (project_id, title, kind, status, current_version,
                         shared_goal, participant_roles_json, waiting_on,
                         source_evidence_id, state_revision, owner, created_at, updated_at)
                    VALUES (:id, :title, :kind, 'active', 0, :goal, :roles,
                            NULL, :evidence, 1, :owner, :ts, :ts)
                    """
                ),
                {
                    "id": pid,
                    "title": title.strip() or "未命名故事",
                    "kind": kind,
                    "goal": shared_goal.strip(),
                    "roles": json.dumps(roles, ensure_ascii=False),
                    "evidence": source_evidence_id,
                    "owner": project_owner,
                    "ts": now,
                },
            )
        project = await self.get_project(pid)
        if project is None:
            raise RuntimeError("project disappeared after creation")
        return project

    @staticmethod
    async def _consented(conn) -> bool:  # type: ignore[no-untyped-def]
        """Latest consent decision wins, resolved by insertion order (rowid).

        A timestamp-plus-UUID tie-break let same-tick share/hide decisions race in
        another store (the 9-28 privacy flake); the ledger is append-only, so the
        highest rowid is simply the latest decision.
        """

        row = (
            await conn.execute(
                text(
                    "SELECT action FROM companion_project_consents "
                    "ORDER BY rowid DESC LIMIT 1"
                )
            )
        ).first()
        return row is not None and row[0] == "grant"

    async def record_companion_consent(
        self,
        action: str,
        *,
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        """Append a grant/revoke decision to the consent ledger.

        Revoking does not delete anything: existing companion-owned projects stay
        readable evidence of what actually happened, and she just can no longer
        advance them (see the write gates).  Evidence is optional but expected to
        come from the message that carried the user's decision.
        """

        normalized = str(action).strip().casefold()
        if normalized not in {"grant", "revoke"}:
            raise ValueError(f"invalid companion consent action: {action}")
        now = _utc_now()
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO companion_project_consents
                        (consent_id, action, source_evidence_id, created_at)
                    VALUES (:id, :action, :evidence, :ts)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "action": normalized,
                    "evidence": source_evidence_id,
                    "ts": now,
                },
            )
        return await self.companion_consent_state()

    async def companion_consent_state(self) -> dict[str, Any]:
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT action, created_at FROM companion_project_consents "
                        "ORDER BY rowid DESC LIMIT 1"
                    )
                )
            ).first()
        if row is None:
            return {"consented": False, "last_action": None, "updated_at": None}
        return {
            "consented": row[0] == "grant",
            "last_action": str(row[0]),
            "updated_at": str(row[1]),
        }

    async def _require_companion_consent(
        self,
        conn,  # type: ignore[no-untyped-def]
        owner: str,
        actor: str,
    ) -> None:
        """Every companion write on a companion-owned project crosses the gate.

        The owner column rides along on SELECTs the write paths already perform, so
        user-owned projects pay nothing; the ledger read happens only for her own
        writes on her own projects.  Revoked consent fails closed, and a user actor
        is never gated: the principal can always manage their own store.
        """

        if owner != "companion" or actor != "companion":
            return
        if not await self._consented(conn):
            raise ValueError("companion write requires active user consent")

    async def get_project(
        self,
        project_id: str,
        *,
        artifact_limit: int = 20,
        contribution_limit: int = 20,
        decision_limit: int = 20,
        question_limit: int = 20,
    ) -> dict[str, Any] | None:
        """Return a bounded, restart-safe project view."""

        limits = {
            "artifacts": _bounded_limit(artifact_limit),
            "contributions": _bounded_limit(contribution_limit),
            "decisions": _bounded_limit(decision_limit),
            "questions": _bounded_limit(question_limit),
        }
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT project_id, title, kind, status, current_version,
                               shared_goal, participant_roles_json, waiting_on,
                               source_evidence_id, state_revision, owner,
                               created_at, updated_at
                        FROM shared_projects
                        WHERE project_id = :id
                        """
                    ),
                    {"id": project_id},
                )
            ).mappings().first()
            if row is None:
                return None

            artifact_count = int(
                (
                    await conn.execute(
                        text(
                            "SELECT COUNT(*) FROM project_artifacts "
                            "WHERE project_id = :id AND status != 'invalidated'"
                        ),
                        {"id": project_id},
                    )
                ).scalar_one()
            )
            artifacts = (
                await conn.execute(
                    text(
                        """
                        SELECT artifact_id, project_id, version, content, author, kind,
                               status, source_evidence_id, state_revision, created_at
                        FROM project_artifacts
                        WHERE project_id = :id AND status != 'invalidated'
                        ORDER BY version DESC
                        LIMIT :lim
                        """
                    ),
                    {"id": project_id, "lim": limits["artifacts"]},
                )
            ).mappings().all()
            contributions = (
                await conn.execute(
                    text(
                        """
                        SELECT id, project_id, author, text, kind, status,
                               source_evidence_id, state_revision, created_at
                        FROM project_contributions
                        WHERE project_id = :id AND status != 'invalidated'
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"id": project_id, "lim": limits["contributions"]},
                )
            ).mappings().all()
            decisions = (
                await conn.execute(
                    text(
                        """
                        SELECT decision_id, project_id, actor, question, selected_option,
                               rationale, status, source_evidence_id, state_revision,
                               created_at
                        FROM project_decisions
                        WHERE project_id = :id AND status != 'invalidated'
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"id": project_id, "lim": limits["decisions"]},
                )
            ).mappings().all()
            questions = (
                await conn.execute(
                    text(
                        """
                        SELECT id, project_id, question, actor, status,
                               source_evidence_id, state_revision, created_at
                        FROM project_questions
                        WHERE project_id = :id AND status = 'open'
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"id": project_id, "lim": limits["questions"]},
                )
            ).mappings().all()
            disagreements = (
                await conn.execute(
                    text(
                        """
                        SELECT disagreement_id, project_id, topic, position, actor,
                               status, source_evidence_id, state_revision, created_at
                        FROM project_disagreements
                        WHERE project_id = :id AND status != 'invalidated'
                        ORDER BY created_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"id": project_id, "lim": limits["questions"]},
                )
            ).mappings().all()
            next_step_row = (
                await conn.execute(
                    text(
                        """
                        SELECT next_step_id, project_id, text, actor, status, waiting_on,
                               source_evidence_id, state_revision, created_at, updated_at
                        FROM project_next_steps
                        WHERE project_id = :id
                          AND status IN ('proposed', 'ready', 'waiting')
                        ORDER BY updated_at DESC
                        LIMIT 1
                        """
                    ),
                    {"id": project_id},
                )
            ).mappings().first()

        version_objects = tuple(
            ProjectVersion(
                artifact_id=str(item["artifact_id"]),
                project_id=str(item["project_id"]),
                version=int(item["version"]),
                content=str(item["content"]),
                actor=normalize_actor(str(item["author"])),
                kind=str(item["kind"]),
                status=str(item["status"]),  # type: ignore[arg-type]
                source_evidence_id=item["source_evidence_id"],
                revision=int(item["state_revision"]),
                created_at=str(item["created_at"]),
            )
            for item in reversed(artifacts)
        )
        contribution_objects = tuple(
            Contribution(
                contribution_id=str(item["id"]),
                project_id=str(item["project_id"]),
                actor=normalize_actor(str(item["author"])),
                text=str(item["text"]),
                kind=str(item["kind"]),
                status=str(item["status"]),  # type: ignore[arg-type]
                source_evidence_id=item["source_evidence_id"],
                revision=int(item["state_revision"]),
                created_at=str(item["created_at"]),
            )
            for item in contributions
        )
        decision_objects = tuple(
            Decision(
                decision_id=str(item["decision_id"]),
                project_id=str(item["project_id"]),
                actor=normalize_actor(str(item["actor"])),
                question=str(item["question"]),
                selected_option=str(item["selected_option"]),
                rationale=str(item["rationale"]),
                status=str(item["status"]),  # type: ignore[arg-type]
                source_evidence_id=item["source_evidence_id"],
                revision=int(item["state_revision"]),
                created_at=str(item["created_at"]),
            )
            for item in decisions
        )
        question_objects = tuple(
            OpenQuestion(
                question_id=str(item["id"]),
                project_id=str(item["project_id"]),
                question=str(item["question"]),
                actor=normalize_actor(str(item["actor"])),
                status=str(item["status"]),  # type: ignore[arg-type]
                source_evidence_id=item["source_evidence_id"],
                revision=int(item["state_revision"]),
                created_at=str(item["created_at"]),
            )
            for item in questions
        )
        disagreement_objects = tuple(
            Disagreement(
                disagreement_id=str(item["disagreement_id"]),
                project_id=str(item["project_id"]),
                topic=str(item["topic"]),
                position=str(item["position"]),
                actor=normalize_actor(str(item["actor"])),
                status=str(item["status"]),  # type: ignore[arg-type]
                source_evidence_id=item["source_evidence_id"],
                revision=int(item["state_revision"]),
                created_at=str(item["created_at"]),
            )
            for item in disagreements
        )
        next_step = (
            NextStep(
                next_step_id=str(next_step_row["next_step_id"]),
                project_id=str(next_step_row["project_id"]),
                text=str(next_step_row["text"]),
                actor=normalize_actor(str(next_step_row["actor"])),
                status=str(next_step_row["status"]),  # type: ignore[arg-type]
                waiting_on=next_step_row["waiting_on"],
                source_evidence_id=next_step_row["source_evidence_id"],
                revision=int(next_step_row["state_revision"]),
                created_at=str(next_step_row["created_at"]),
                updated_at=str(next_step_row["updated_at"]),
            )
            if next_step_row is not None
            else None
        )
        try:
            roles = json.loads(str(row["participant_roles_json"] or "{}"))
        except json.JSONDecodeError:
            roles = {}
        project = SharedProject(
            project_id=str(row["project_id"]),
            title=str(row["title"]),
            kind=str(row["kind"]),
            status=validate_project_status(str(row["status"])),
            current_version=int(row["current_version"]),
            shared_goal=str(row["shared_goal"] or ""),
            participant_roles=roles if isinstance(roles, dict) else {},
            owner=str(row["owner"] or "shared"),
            waiting_on=row["waiting_on"],
            source_evidence_id=row["source_evidence_id"],
            revision=int(row["state_revision"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            versions=version_objects,
            contributions=contribution_objects,
            decisions=decision_objects,
            open_questions=question_objects,
            disagreements=disagreement_objects,
            next_step=next_step,
            artifact_count=artifact_count,
            has_more_artifacts=artifact_count > len(version_objects),
        )
        return project.to_dict()

    async def stalled_next_steps(
        self,
        *,
        now: str,
        idle_for: timedelta,
        owner: str | None = None,
    ) -> list[dict[str, Any]]:
        """Active projects whose next step has been waiting longer than idle_for.

        The life-loop producer (B3) turns these into proactive candidates. Only
        steps with their own ``source_evidence_id`` are returned: a candidate
        must carry lineage so that forgetting the source also retires the
        candidate (A1), and a user-entered step without evidence has no lineage
        to carry -- the user manages those directly.

        ``owner`` filters by project owner (companion-life-slice §3): the
        autonomy executor consumes companion-owned stalls, the care-offer
        producer consumes user/shared ones; None returns both, unchanged
        for existing callers.

        **A step waiting on the USER is not stalled** (goals-life §10/§17).
        ``status = 'waiting'`` with ``waiting_on = 'user'`` means the ball is
        in the user's court; her pausing there is correct behaviour, not a
        stall. Listing it made the producer announce "her next step has been
        waiting 3 days" about a step that was waiting for the user -- and that
        kind is the only one the autonomy executor will act on
        (activity_autonomy.py), so a user decision became an autonomous
        action. Waiting on some *other* party still counts: only the user is
        excluded, because only the user is the one §10 says not to decide for.
        """
        cutoff = (datetime.fromisoformat(now) - idle_for).isoformat()
        if owner is None:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT ns.next_step_id, ns.project_id, p.title, ns.text,
                                   ns.source_evidence_id, ns.updated_at, p.owner,
                                   ns.waiting_on
                            FROM project_next_steps AS ns
                            JOIN shared_projects AS p ON p.project_id = ns.project_id
                            WHERE p.status = 'active'
                              AND ns.status IN ('proposed', 'ready', 'waiting')
                              AND ns.updated_at <= :cutoff
                              AND ns.source_evidence_id IS NOT NULL
                            """
                            + _NOT_WAITING_ON_USER
                            + """
                            ORDER BY ns.updated_at
                            LIMIT 50
                            """
                        ),
                        {"cutoff": cutoff},
                    )
                ).mappings().all()
        else:
            async with self._engine.connect() as conn:
                rows = (
                    await conn.execute(
                        text(
                            """
                            SELECT ns.next_step_id, ns.project_id, p.title, ns.text,
                                   ns.source_evidence_id, ns.updated_at, p.owner,
                                   ns.waiting_on
                            FROM project_next_steps AS ns
                            JOIN shared_projects AS p ON p.project_id = ns.project_id
                            WHERE p.status = 'active'
                              AND ns.status IN ('proposed', 'ready', 'waiting')
                              AND ns.updated_at <= :cutoff
                              AND ns.source_evidence_id IS NOT NULL
                              AND p.owner = :owner
                            """
                            + _NOT_WAITING_ON_USER
                            + """
                            ORDER BY ns.updated_at
                            LIMIT 50
                            """
                        ),
                        {"cutoff": cutoff, "owner": owner},
                    )
                ).mappings().all()
        return [dict(row) for row in rows]

    async def recent_completions(self, *, limit: int = 2) -> list[dict[str, Any]]:
        """Her newest finished artifacts, for the life.recent prompt (B6).

        Companion-authored artifact rows in *active* projects, newest first,
        with the project title and a short content snippet. This is the record
        the prompt contribution is built from: if the query returns nothing,
        she has nothing real to talk about and the contribution is empty --
        inventing an activity line here would be exactly the claim C3 exists
        to stop.
        """
        bounded = _bounded_limit(limit)
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT pa.version, substr(pa.content, 1, 80) AS snippet,
                               pa.created_at, sp.title
                        FROM project_artifacts AS pa
                        JOIN shared_projects AS sp ON sp.project_id = pa.project_id
                        WHERE pa.author = 'companion'
                          AND sp.status = 'active'
                        ORDER BY pa.created_at DESC, pa.rowid DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": bounded},
                )
            ).mappings().all()
        return [dict(row) for row in rows]

    #: The line her reading prompt asks her to write (P-50): the one question
    #: she did not settle. Her curiosity queue is READ BACK from what she wrote
    #: -- never composed by us.
    OPEN_QUESTION_PREFIX = "我还想知道："

    async def open_questions(
        self, *, owner: str = "companion", limit: int = 5
    ) -> list[dict[str, Any]]:
        """The questions she is still holding, read out of her OWN artifacts.

        The reading prompt (activity_model_step.py) asks her to write the one
        question she did not settle, on a line of its own. This reads those
        lines back: a question is only ever shown when SHE wrote it, attached
        to the project she read. Nothing is composed here -- a project she never
        asked anything about simply has no question.
        """
        found: list[dict[str, Any]] = []
        try:
            projects = await self.list_projects(owner=owner)
        except Exception:  # noqa: BLE001 - a broken read means no questions
            logger.warning("activity: project list read failed; no questions", exc_info=True)
            return []
        for project in projects:
            try:
                detail = await self.get_project(str(project["project_id"]))
            except Exception:  # noqa: BLE001 - one unreadable project is not a failure
                logger.warning(
                    "activity: project detail read failed; project skipped", exc_info=True
                )
                continue
            if not detail:
                continue
            for version in detail.get("versions", ()):  # newest first
                # The project view exposes the artifact's author as "actor"
                # (normalize_actor) -- reading "author" skipped every version.
                if str(version.get("actor") or "") != "companion":
                    continue
                for line in str(version.get("content") or "").splitlines():
                    text = line.strip()
                    if not text.startswith(self.OPEN_QUESTION_PREFIX):
                        continue
                    question = text[len(self.OPEN_QUESTION_PREFIX) :].strip()
                    if not question:
                        continue
                    found.append(
                        {
                            "project_id": str(project["project_id"]),
                            "project_title": str(project.get("title") or ""),
                            "version": int(version.get("version") or 0),
                            "question": question,
                        }
                    )
                    break
                if found and found[-1]["project_id"] == str(project["project_id"]):
                    break
        return found[:limit]

    async def list_projects(
        self,
        limit: int = 20,
        *,
        owner: str | None = None,
    ) -> list[dict[str, Any]]:
        bounded = _bounded_limit(limit)
        owner_filter = normalize_owner(owner) if owner else None
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT p.project_id, p.title, p.kind, p.status, p.current_version,
                               p.shared_goal, p.waiting_on, p.state_revision,
                               p.owner, p.updated_at,
                               (
                                   SELECT ns.text
                                   FROM project_next_steps AS ns
                                   WHERE ns.project_id = p.project_id
                                     AND ns.status IN ('proposed', 'ready', 'waiting')
                                   ORDER BY ns.updated_at DESC
                                   LIMIT 1
                               ) AS next_step
                        FROM shared_projects AS p
                        WHERE p.status != 'invalidated'
                          AND (:owner IS NULL OR p.owner = :owner)
                        ORDER BY p.updated_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": bounded, "owner": owner_filter},
                )
            ).mappings().all()
        return [
            {
                "project_id": str(row["project_id"]),
                "title": str(row["title"]),
                "kind": str(row["kind"]),
                "status": str(row["status"]),
                "current_version": int(row["current_version"]),
                "shared_goal": str(row["shared_goal"] or ""),
                "waiting_on": row["waiting_on"],
                "next_step": row["next_step"],
                "revision": int(row["state_revision"]),
                "owner": str(row["owner"] or "shared"),
                "updated_at": row["updated_at"],
            }
            for row in rows
        ]

    async def append_contribution(
        self,
        *,
        project_id: str,
        author: str,
        content: str,
        kind: str = "story",
        status: str = "recorded",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any] | None:
        content = content.strip()
        if not content:
            return None
        normalized_actor, normalized_status, artifact_kind = validate_contribution(
            actor=author,
            status=status,
            source_evidence_id=source_evidence_id,
            kind=kind,
            registry=self._artifact_registry,
        )
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        SELECT status, current_version, state_revision, owner
                        FROM shared_projects
                        WHERE project_id = :id
                        """
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                return None
            if row[0] != "active":
                raise ValueError(f"project not active: {row[0]}")
            await self._require_companion_consent(conn, str(row[3]), normalized_actor)
            version = int(row[1]) + 1
            revision = int(row[2]) + 1
            prior = (
                await conn.execute(
                    text(
                        "SELECT content FROM project_artifacts "
                        "WHERE project_id = :id ORDER BY version DESC LIMIT 1"
                    ),
                    {"id": project_id},
                )
            ).first()
            body = (str(prior[0]) + "\n\n" if prior else "") + content
            await conn.execute(
                text(
                    """
                    INSERT INTO project_artifacts
                        (artifact_id, project_id, version, content, author, kind, status,
                         source_evidence_id, state_revision, created_at)
                    VALUES (:aid, :pid, :ver, :body, :author, :kind, :status,
                            :evidence, :revision, :ts)
                    """
                ),
                {
                    "aid": str(uuid.uuid4()),
                    "pid": project_id,
                    "ver": version,
                    "body": body,
                    "author": normalized_actor,
                    "kind": artifact_kind.id,
                    "status": normalized_status,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO project_contributions
                        (id, project_id, author, text, kind, status,
                         source_evidence_id, state_revision, created_at)
                    VALUES (:id, :pid, :author, :text, :kind, :status,
                            :evidence, :revision, :ts)
                    """
                ),
                {
                    "id": str(uuid.uuid4()),
                    "pid": project_id,
                    "author": normalized_actor,
                    "text": content,
                    "kind": artifact_kind.id,
                    "status": normalized_status,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE shared_projects
                    SET current_version = :ver, state_revision = :revision, updated_at = :ts
                    WHERE project_id = :id
                    """
                ),
                {"ver": version, "revision": revision, "ts": now, "id": project_id},
            )
        return await self.get_project(project_id)

    async def set_status(
        self,
        project_id: str,
        status: str,
        *,
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any] | None:
        normalized_status = validate_project_status(status)
        if normalized_status == "invalidated":
            raise ValueError("invalid status")
        normalized_actor = normalize_actor(actor)
        async with self._engine.begin() as conn:
            owner_row = (
                await conn.execute(
                    text("SELECT owner FROM shared_projects WHERE project_id = :id"),
                    {"id": project_id},
                )
            ).first()
            if owner_row is None:
                return None
            await self._require_companion_consent(conn, str(owner_row[0]), normalized_actor)
            result = await conn.execute(
                text(
                    """
                    UPDATE shared_projects
                    SET status = :status,
                        source_evidence_id = COALESCE(:evidence, source_evidence_id),
                        state_revision = state_revision + 1, updated_at = :ts
                    WHERE project_id = :id
                    """
                ),
                {
                    "status": normalized_status,
                    "evidence": source_evidence_id,
                    "ts": _utc_now(),
                    "id": project_id,
                },
            )
            if result.rowcount == 0:
                return None
        return await self.get_project(project_id)

    async def add_question(
        self,
        project_id: str,
        question: str,
        *,
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> str:
        question = question.strip()
        if not question:
            raise ValueError("question required")
        normalized_actor = normalize_actor(actor)
        qid = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, status, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                raise ValueError("project not found")
            if row[1] != "active":
                raise ValueError(f"project not active: {row[1]}")
            await self._require_companion_consent(conn, str(row[2]), normalized_actor)
            revision = int(row[0]) + 1
            await conn.execute(
                text(
                    """
                    INSERT INTO project_questions
                        (id, project_id, question, status, actor, source_evidence_id,
                         state_revision, created_at)
                    VALUES (:id, :pid, :question, 'open', :actor, :evidence, :revision, :ts)
                    """
                ),
                {
                    "id": qid,
                    "pid": project_id,
                    "question": question,
                    "actor": normalized_actor,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    "UPDATE shared_projects SET state_revision = :revision, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"revision": revision, "ts": now, "id": project_id},
            )
        return qid

    async def add_decision(
        self,
        project_id: str,
        *,
        question: str,
        selected_option: str,
        rationale: str = "",
        actor: str = "user",
        status: str = "accepted",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        question = question.strip()
        selected_option = selected_option.strip()
        if not question or not selected_option:
            raise ValueError("decision question and selected option are required")
        normalized_actor = normalize_actor(actor)
        normalized_status = validate_decision_status(status)
        decision_id = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, status, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                raise ValueError("project not found")
            if row[1] != "active":
                raise ValueError(f"project not active: {row[1]}")
            await self._require_companion_consent(conn, str(row[2]), normalized_actor)
            revision = int(row[0]) + 1
            await conn.execute(
                text(
                    """
                    INSERT INTO project_decisions
                        (decision_id, project_id, question, selected_option, rationale,
                         actor, status, source_evidence_id, state_revision, created_at)
                    VALUES (:decision_id, :project_id, :question, :selected_option, :rationale,
                            :actor, :status, :evidence, :revision, :ts)
                    """
                ),
                {
                    "decision_id": decision_id,
                    "project_id": project_id,
                    "question": question,
                    "selected_option": selected_option,
                    "rationale": rationale.strip(),
                    "actor": normalized_actor,
                    "status": normalized_status,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    "UPDATE shared_projects SET state_revision = :revision, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"revision": revision, "ts": now, "id": project_id},
            )
        return {
            "decision_id": decision_id,
            "project_id": project_id,
            "question": question,
            "selected_option": selected_option,
            "rationale": rationale.strip(),
            "actor": normalized_actor,
            "status": normalized_status,
            "source_evidence_id": source_evidence_id,
            "revision": revision,
            "created_at": now,
        }

    async def set_next_step(
        self,
        project_id: str,
        *,
        text_content: str,
        actor: str = "user",
        status: str = "proposed",
        waiting_on: str | None = None,
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        text_content = text_content.strip()
        if not text_content:
            raise ValueError("next step required")
        normalized_actor = normalize_actor(actor)
        normalized_status = validate_next_step_status(status)
        next_step_id = str(uuid.uuid4())
        now = _utc_now()
        normalized_waiting_on = waiting_on.strip() if waiting_on else None
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                raise ValueError("project not found")
            await self._require_companion_consent(conn, str(row[1]), normalized_actor)
            revision = int(row[0]) + 1
            await conn.execute(
                text(
                    """
                    UPDATE project_next_steps
                    SET status = 'cancelled', updated_at = :ts
                    WHERE project_id = :project_id
                      AND status IN ('proposed', 'ready', 'waiting')
                    """
                ),
                {"project_id": project_id, "ts": now},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO project_next_steps
                        (next_step_id, project_id, text, actor, status, waiting_on,
                         source_evidence_id, state_revision, created_at, updated_at)
                    VALUES (:step_id, :project_id, :text, :actor, :status, :waiting_on,
                            :evidence, :revision, :ts, :ts)
                    """
                ),
                {
                    "step_id": next_step_id,
                    "project_id": project_id,
                    "text": text_content,
                    "actor": normalized_actor,
                    "status": normalized_status,
                    "waiting_on": normalized_waiting_on,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    """
                    UPDATE shared_projects
                    SET waiting_on = :waiting_on, state_revision = :revision, updated_at = :ts
                    WHERE project_id = :project_id
                    """
                ),
                {
                    "waiting_on": normalized_waiting_on,
                    "revision": revision,
                    "ts": now,
                    "project_id": project_id,
                },
            )
        return {
            "next_step_id": next_step_id,
            "project_id": project_id,
            "text": text_content,
            "actor": normalized_actor,
            "status": normalized_status,
            "waiting_on": normalized_waiting_on,
            "source_evidence_id": source_evidence_id,
            "revision": revision,
            "created_at": now,
            "updated_at": now,
        }

    async def update_question_status(
        self,
        project_id: str,
        question_id: str,
        status: str,
        *,
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> bool:
        normalized_status = validate_question_status(status)
        normalized_actor = normalize_actor(actor)
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, status, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                return False
            if row[1] != "active":
                return False
            await self._require_companion_consent(conn, str(row[2]), normalized_actor)
            revision = int(row[0]) + 1
            result = await conn.execute(
                text(
                    """
                    UPDATE project_questions
                    SET status = :status,
                        source_evidence_id = COALESCE(:evidence, source_evidence_id),
                        state_revision = :revision,
                        resolved_at = :resolved_at
                    WHERE id = :question_id AND project_id = :project_id
                    """
                ),
                {
                    "status": normalized_status,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "resolved_at": now if normalized_status != "open" else None,
                    "question_id": question_id,
                    "project_id": project_id,
                },
            )
            if result.rowcount == 0:
                return False
            await conn.execute(
                text(
                    "UPDATE shared_projects SET state_revision = :revision, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"revision": revision, "ts": now, "id": project_id},
            )
        return True

    async def add_disagreement(
        self,
        project_id: str,
        *,
        topic: str,
        position: str,
        actor: str = "companion",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        """Record one standing position in a divergence (goals-life §10).

        Born ``open`` only: a settled disagreement at insert time would be
        a decision wearing the wrong name, and §10 keeps those apart --
        a decision is the choice that was made, a disagreement is what
        still stands. Both ``topic`` and ``position`` are required;
        either empty collapses the row into a vague open_question.
        """

        topic = topic.strip()
        position = position.strip()
        if not topic or not position:
            raise ValueError("disagreement topic and position are required")
        normalized_actor = normalize_actor(actor)
        disagreement_id = str(uuid.uuid4())
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, status, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None:
                raise ValueError("project not found")
            if row[1] != "active":
                raise ValueError(f"project not active: {row[1]}")
            await self._require_companion_consent(conn, str(row[2]), normalized_actor)
            revision = int(row[0]) + 1
            await conn.execute(
                text(
                    """
                    INSERT INTO project_disagreements
                        (disagreement_id, project_id, topic, position, actor, status,
                         source_evidence_id, state_revision, created_at)
                    VALUES (:disagreement_id, :project_id, :topic, :position, :actor,
                            'open', :evidence, :revision, :ts)
                    """
                ),
                {
                    "disagreement_id": disagreement_id,
                    "project_id": project_id,
                    "topic": topic,
                    "position": position,
                    "actor": normalized_actor,
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "ts": now,
                },
            )
            await conn.execute(
                text(
                    "UPDATE shared_projects SET state_revision = :revision, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"revision": revision, "ts": now, "id": project_id},
            )
        return {
            "disagreement_id": disagreement_id,
            "project_id": project_id,
            "topic": topic,
            "position": position,
            "actor": normalized_actor,
            "status": "open",
            "source_evidence_id": source_evidence_id,
            "created_at": now,
        }

    async def settle_disagreement(
        self,
        project_id: str,
        disagreement_id: str,
        *,
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> bool:
        """Mark a standing divergence settled (§10: positions converged).

        Returns ``False`` -- never an exception -- when the project is
        missing/inactive or the disagreement is not ``open``. One
        guarded UPDATE (``AND status = 'open'``) is enough here unlike
        the goal write paths: the refusal *is* the ``False``, and the
        IPC layer turns any ``False`` into an error before showing a
        state event, so there is no entry-check exception to swallow
        (the owner-gate lesson from goals §13).
        """

        normalized_actor = normalize_actor(actor)
        now = _utc_now()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT state_revision, status, owner FROM shared_projects "
                        "WHERE project_id = :id"
                    ),
                    {"id": project_id},
                )
            ).first()
            if row is None or row[1] != "active":
                return False
            await self._require_companion_consent(conn, str(row[2]), normalized_actor)
            revision = int(row[0]) + 1
            result = await conn.execute(
                text(
                    """
                    UPDATE project_disagreements
                    SET status = 'settled',
                        source_evidence_id = COALESCE(:evidence, source_evidence_id),
                        state_revision = :revision
                    WHERE disagreement_id = :disagreement_id
                      AND project_id = :project_id
                      AND status = 'open'
                    """
                ),
                {
                    "evidence": source_evidence_id,
                    "revision": revision,
                    "disagreement_id": disagreement_id,
                    "project_id": project_id,
                },
            )
            if result.rowcount == 0:
                return False
            await conn.execute(
                text(
                    "UPDATE shared_projects SET state_revision = :revision, updated_at = :ts "
                    "WHERE project_id = :id"
                ),
                {"revision": revision, "ts": now, "id": project_id},
            )
        return True

    async def propose_agreement(
        self,
        *,
        text_content: str,
        source: str = "user",
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        text_content = text_content.strip()
        if not text_content:
            raise ValueError("agreement text required")
        agreement_id = str(uuid.uuid4())
        now = _utc_now()
        normalized_actor = normalize_actor(actor)
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    """
                    INSERT INTO relationship_agreements
                        (agreement_id, text, status, source, created_at, superseded_by,
                         actor, source_evidence_id)
                    VALUES (:id, :text, 'active', :source, :ts, NULL, :actor, :evidence)
                    """
                ),
                {
                    "id": agreement_id,
                    "text": text_content,
                    "source": source,
                    "ts": now,
                    "actor": normalized_actor,
                    "evidence": source_evidence_id,
                },
            )
        return {
            "agreement_id": agreement_id,
            "text": text_content,
            "status": "active",
            "source": source,
            "actor": normalized_actor,
            "source_evidence_id": source_evidence_id,
        }

    async def supersede_agreement(
        self,
        agreement_id: str,
        new_text: str | None = None,
        *,
        actor: str = "user",
        source_evidence_id: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        normalized_actor = normalize_actor(actor)
        new_id = None
        async with self._engine.begin() as conn:
            changed = await conn.execute(
                text(
                    """
                    UPDATE relationship_agreements
                    SET status = 'superseded', superseded_by = :new, superseded_at = :ts
                    WHERE agreement_id = :id AND status = 'active'
                    """
                ),
                {"id": agreement_id, "new": None, "ts": now},
            )
            if changed.rowcount == 0:
                raise ValueError("active agreement not found")
            if new_text and new_text.strip():
                new_id = str(uuid.uuid4())
                await conn.execute(
                    text(
                        """
                        INSERT INTO relationship_agreements
                            (agreement_id, text, status, source, created_at, superseded_by,
                             actor, source_evidence_id)
                        VALUES (:id, :text, 'active', 'user', :ts, NULL, :actor, :evidence)
                        """
                    ),
                    {
                        "id": new_id,
                        "text": new_text.strip(),
                        "ts": now,
                        "actor": normalized_actor,
                        "evidence": source_evidence_id,
                    },
                )
                await conn.execute(
                    text(
                        "UPDATE relationship_agreements SET superseded_by = :new "
                        "WHERE agreement_id = :id"
                    ),
                    {"new": new_id, "id": agreement_id},
                )
        return {
            "agreement_id": agreement_id,
            "status": "superseded",
            "new_id": new_id,
            "actor": normalized_actor,
            "source_evidence_id": source_evidence_id,
        }

    async def active_agreements(self, *, for_model: bool = False) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            if for_model:
                statement = text(
                    """
                    SELECT agreement_id, text, source, actor, source_evidence_id,
                           created_at, memory_revision
                    FROM relationship_agreements
                    WHERE status = 'active'
                      AND memory_revision =
                          (SELECT revision FROM memory_context_state WHERE id = 1)
                    ORDER BY created_at ASC
                    """
                )
            else:
                statement = text(
                    """
                    SELECT agreement_id, text, source, actor, source_evidence_id,
                           created_at, memory_revision
                    FROM relationship_agreements
                    WHERE status = 'active'
                    ORDER BY created_at ASC
                    """
                )
            rows = (await conn.execute(statement)).mappings().all()
        return [
            {
                "agreement_id": row["agreement_id"],
                "text": row["text"],
                "source": row["source"],
                "actor": row["actor"],
                "source_evidence_id": row["source_evidence_id"],
                "created_at": row["created_at"],
                "revision": int(row["memory_revision"]),
            }
            for row in rows
        ]
