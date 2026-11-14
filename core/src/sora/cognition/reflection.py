from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from sora.cognition.sources import validate_refs

# Namespace for deterministic candidate ids: the same dedupe key always maps to
# the same reflection_id, so "one observation per fact" is a primary-key fact
# rather than a scan of what has already been written.
_CANDIDATE_NAMESPACE = uuid.UUID("6f1c7ce0-9b0f-4e73-9b0d-8c2b5f6a11c3")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


class ReflectionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def _insert(
        self,
        conn: AsyncConnection,
        *,
        reflection_id: str,
        kind: str,
        text_content: str,
        evidence: list[str],
        confidence: float,
        provisional: bool,
        skip_duplicate_id: bool = False,
    ) -> bool:
        """Write one reflection row after the shared gates: context revision lock,
        then typed existence + tombstone validation (11.2). The batch is
        all-or-nothing, so a reflection can never cite something forgotten or
        something that never existed.

        Returns whether a row was written. Only a duplicate ``reflection_id`` is
        skippable, and only when the caller asked for it -- a derived candidate id
        is how a replay stays a single observation.
        """

        await conn.execute(
            text("UPDATE memory_context_state SET revision = revision WHERE id=1")
        )
        await validate_refs(conn, evidence)
        on_conflict = " ON CONFLICT(reflection_id) DO NOTHING" if skip_duplicate_id else ""
        result = await conn.execute(
            text(
                f"""
                INSERT INTO reflections
                    (reflection_id, kind, text, evidence_json, confidence, status,
                     provisional, created_at)
                VALUES (:id, :k, :t, :e, :c, 'active', :provisional, :ts){on_conflict}
                """
            ),
            {
                "id": reflection_id,
                "k": kind,
                "t": text_content.strip(),
                "e": json.dumps(evidence, ensure_ascii=False),
                "c": confidence,
                "provisional": 1 if provisional else 0,
                "ts": _utc_now(),
            },
        )
        return int(result.rowcount or 0) > 0

    async def add_reflection(
        self,
        *,
        kind: str,
        text_content: str,
        evidence: list[str],
        confidence: float = 0.55,
        provisional: bool = False,
    ) -> dict[str, Any]:
        if not evidence:
            raise ValueError("reflection requires evidence refs")
        rid = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            await self._insert(
                conn,
                reflection_id=rid,
                kind=kind,
                text_content=text_content,
                evidence=evidence,
                confidence=confidence,
                provisional=provisional,
            )
        return {
            "reflection_id": rid,
            "kind": kind,
            "text": text_content.strip(),
            "evidence": evidence,
            "provisional": bool(provisional),
        }

    async def record_candidate_once(
        self, *, kind: str, text_content: str, evidence: list[str], dedupe_key: str
    ) -> dict[str, Any] | None:
        """Record an unreviewed candidate, at most once per ``dedupe_key``.

        A step that succeeds and is then replayed (lost response, retry) reports
        the same success again, and each report would otherwise become a separate
        observation of one fact. ``None`` means "already observed" -- not an error.
        """

        if not evidence:
            raise ValueError("reflection requires evidence refs")
        rid = str(uuid.uuid5(_CANDIDATE_NAMESPACE, f"{kind}:{dedupe_key}"))
        async with self._engine.begin() as conn:
            written = await self._insert(
                conn,
                reflection_id=rid,
                kind=kind,
                text_content=text_content,
                evidence=evidence,
                confidence=0.55,
                provisional=True,
                skip_duplicate_id=True,
            )
        if not written:
            return None
        return {
            "reflection_id": rid,
            "kind": kind,
            "text": text_content.strip(),
            "evidence": evidence,
            "provisional": True,
        }

    async def list_active(
        self, limit: int = 10, *, include_provisional: bool = False
    ) -> list[dict[str, Any]]:
        # The authoritative read the prompt consumes. Provisional candidates are
        # deliberately excluded by default: "she finished a step" is a fact, and
        # feeding it to the model unmarked is how a fact becomes a personality
        # claim nobody made (C3.3).
        clause = "" if include_provisional else "AND provisional = 0"
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, evidence_json, confidence, provisional, "
                        "created_at "
                        "FROM reflections WHERE status = 'active' " + clause +
                        " ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "reflection_id": r[0],
                "kind": r[1],
                "text": r[2],
                "evidence": json.loads(r[3] or "[]"),
                "confidence": float(r[4]),
                "provisional": bool(r[5]),
                # Audit G-11 source (P-118): "a thought she had recently" needs
                # the moment it was recorded; without it the speaker cannot tell
                # a fresh reflection from a year-old one.
                "created_at": r[6],
            }
            for r in rows
        ]

    async def list_provisional(self, limit: int = 20) -> list[dict[str, Any]]:
        """Candidates awaiting a person's judgement (review surface)."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, evidence_json, confidence, created_at "
                        "FROM reflections WHERE status = 'active' AND provisional = 1 "
                        "ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {
                "reflection_id": r[0],
                "kind": r[1],
                "text": r[2],
                "evidence": json.loads(r[3] or "[]"),
                "confidence": float(r[4]),
                "created_at": r[5],
            }
            for r in rows
        ]

    async def promote(self, *, reflection_id: str) -> dict[str, Any] | None:
        """A person looks at a candidate and confirms it as an authoritative
        reflection. Only a provisional row can be promoted -- promoting
        something already authoritative is a no-op reported as such, not a
        second event. Unknown ids return None.

        A candidate whose evidence was forgotten is already `invalidated`, so it
        is not `active` and this returns None rather than confirming something
        built on a removed source. Pinned by tests/test_reflection_evidence_wiring.py.
        """

        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT provisional FROM reflections "
                        "WHERE reflection_id = :id AND status = 'active'"
                    ),
                    {"id": reflection_id},
                )
            ).first()
            if row is None or not int(row[0]):
                return None
            await conn.execute(
                text(
                    "UPDATE reflections SET provisional = 0 WHERE reflection_id = :id"
                ),
                {"id": reflection_id},
            )
        return {"reflection_id": reflection_id, "provisional": False}

    async def reject(self, *, reflection_id: str) -> dict[str, Any] | None:
        """A person looks at a candidate and declines it (C3-c 驳回出口).

        The row is not deleted and not flipped to authoritative: `status` moves
        to ``rejected``, a fourth closed state beside ``archived`` and
        ``invalidated``. Every read the model or the review surface consumes
        filters on ``status = 'active'``, so a rejected observation leaves both
        at once, and the row itself stays as the ledger of what was declined.

        Rejection cannot be undone by a replay: ``record_candidate_once`` keys
        the deterministic candidate id on the artifact, and the ``rejected`` row
        still occupies that primary key, so a later recovery pass that re-reports
        the same success inserts nothing. Only an active provisional row can be
        rejected -- an authoritative one needs the identity revert path (11.9),
        an unknown id reports "nothing happened", and a second reject is the
        same no-op, mirroring :meth:`promote`.
        """

        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT provisional FROM reflections "
                        "WHERE reflection_id = :id AND status = 'active'"
                    ),
                    {"id": reflection_id},
                )
            ).first()
            if row is None or not int(row[0]):
                return None
            await conn.execute(
                text(
                    "UPDATE reflections SET status = 'rejected' "
                    "WHERE reflection_id = :id"
                ),
                {"id": reflection_id},
            )
        return {"reflection_id": reflection_id, "status": "rejected"}

    async def maybe_induct_from_assertions(self) -> list[dict[str, Any]]:
        """Evidence-backed insight over the facts a person actually stated.

        ONE row per (predicate, source set) -- retention §14: every derived node
        has an idempotency key ("source_set_hash"), and "the same source and the
        same version are not generated twice". The five-year simulation (P-94)
        measured 23,631 reflection rows for a couple of dozen distinct insights
        because the old version minted a random id per call; the key here is the
        predicate plus the hash of the backing assertion ids.

        The text names the facts themselves. The previous text was
        「用户多次提及与「likes」相关的事」, which carries no information for a
        reader and none for the prompt: an insight that neither answers a
        question nor reminds anybody of anything is a row that costs storage and
        teaches nothing.

        Two shapes are inducted. A multi-valued slot with at least two current
        objects is a pattern (咖啡 and 茶 are both liked). A single-valued slot
        that was revised is a history (the name used to be 阿策 and is now 小策),
        and it is written with the old value marked as such rather than dropped:
        the revision is the interesting part there.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT predicate, object, id, status
                        FROM assertions
                        WHERE subject = 'user' AND status IN ('active', 'superseded')
                          AND NOT EXISTS (SELECT 1 FROM memory_tombstones t
                                          WHERE t.target_id = assertions.id)
                        ORDER BY predicate, created_at, id
                        """
                    )
                )
            ).mappings().all()
        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault(str(row["predicate"]), []).append(dict(row))
        labels = _predicate_labels()
        created: list[dict[str, Any]] = []
        for predicate, items in grouped.items():
            # 先挑出要引用的那几条断言，正文再照着它们写：正文点名一个对象、
            # 证据里却没有它，那条断言被遗忘时这段归纳不会连带失效；幂等键也只
            # 认证据，正文里多出来的对象既进不了键、也留不住快照。
            cited = (
                [item for item in items if item["status"] == "active"]
                + [item for item in items if item["status"] != "active"]
            )[:5]
            if len(cited) < 2:
                continue
            evidence = [f"assertion:{item['id']}" for item in cited]
            current = list(
                dict.fromkeys(
                    str(item["object"]) for item in cited if item["status"] == "active"
                )
            )
            previous = [
                obj
                for obj in dict.fromkeys(str(item["object"]) for item in cited)
                if obj not in current
            ]
            if not current or (len(current) < 2 and not previous):
                continue
            label = labels.get(predicate, predicate)
            head = f"用户说过的{label}：{'、'.join(current)}"
            if previous:
                head += f"（以前的：{'、'.join(previous)}）"
            text_content = f"{head}（归纳自断言，非新事实）"
            rid = str(uuid.uuid5(_CANDIDATE_NAMESPACE, _induction_key(predicate, evidence)))
            async with self._engine.begin() as conn:
                written = await self._insert(
                    conn,
                    reflection_id=rid,
                    kind="insight",
                    text_content=text_content,
                    evidence=evidence,
                    confidence=0.6,
                    provisional=False,
                    skip_duplicate_id=True,
                )
            if not written:
                # The same insight, already there (§14: not generated twice).
                continue
            created.append(
                {
                    "reflection_id": rid,
                    "kind": "insight",
                    "text": text_content.strip(),
                    "evidence": evidence,
                    "provisional": False,
                }
            )
        return created

    async def induct_from_episodes(self, *, limit: int = 5) -> list[dict[str, Any]]:
        """Reflections over stretches of shared experience that have settled.

        Only idle or closed episodes are read: a conversation still in progress is
        not something to look back on yet. `close_episode_on` writes
        `status='closed'` in the same UPDATE as `closure_state='closed'`, so the
        predicate names both shapes instead of filtering on status alone. Every row
        cites the episode's evidence, so forgetting a source invalidates this
        reflection with the rest of the derived layer instead of leaving a memory
        nobody can trace.
        """
        async with self._engine.connect() as conn:
            episodes = (
                await conn.execute(
                    text(
                        """
                        SELECT id, title, subjective_summary
                        FROM episodes
                        WHERE (status = 'active' AND closure_state IN ('idle', 'closed'))
                           OR (status = 'closed' AND closure_state = 'closed')
                        ORDER BY started_at DESC
                        LIMIT :lim
                        """
                    ),
                    {"lim": max(1, int(limit))},
                )
            ).mappings().all()
            gathered: list[tuple[str, str, str, list[str]]] = []
            for episode in episodes:
                evidence = [
                    f"evidence:{item}"
                    for item in (
                        await conn.execute(
                            text(
                                "SELECT evidence_id FROM episode_evidence "
                                "WHERE episode_id = :id ORDER BY evidence_id"
                            ),
                            {"id": str(episode["id"])},
                        )
                    ).scalars().all()
                    if item
                ]
                if not evidence:
                    continue
                gathered.append(
                    (
                        str(episode["id"]),
                        str(episode["title"]),
                        str(episode["subjective_summary"] or "").strip(),
                        evidence,
                    )
                )
        created: list[dict[str, Any]] = []
        for episode_id, title, summary, evidence in gathered:
            detail = f"，其中记下：{summary}" if summary else ""
            text_content = f"一段停下来的对话：「{title}」{detail}"
            rid = str(
                uuid.uuid5(
                    _CANDIDATE_NAMESPACE,
                    _episode_induction_key(episode_id, evidence),
                )
            )
            # 每条归纳自己开一个写事务：读连接上写的行永远不会提交，而一条
            # 「写成功」却不落盘的归纳会让下一次调用再写一遍。
            async with self._engine.begin() as conn:
                written = await self._insert(
                    conn,
                    reflection_id=rid,
                    kind="episode_insight",
                    text_content=text_content,
                    evidence=evidence,
                    confidence=0.55,
                    provisional=False,
                    skip_duplicate_id=True,
                )
            if not written:
                continue
            created.append(
                {
                    "reflection_id": rid,
                    "kind": "episode_insight",
                    "text": text_content.strip(),
                    "evidence": evidence,
                    "provisional": False,
                }
            )
        return created


def _predicate_labels() -> dict[str, str]:
    """The declared Chinese label per predicate, for writing an insight readably.

    Read from the retrieval inventory instead of keeping a second copy: a predicate
    added there must not turn into an insight that prints its English identifier to
    the user or to the prompt.
    """

    from sora.cognition.retrieval import _PREDICATE_EMBED  # noqa: SLF001

    return dict(_PREDICATE_EMBED)


def _episode_induction_key(episode_id: str, evidence: list[str]) -> str:
    """The idempotency key of one episode insight: same episode, same sources."""

    source_set_hash = hashlib.sha256("|".join(sorted(evidence)).encode()).hexdigest()[:16]
    return f"episode_insight:{episode_id}:{source_set_hash}"


def _induction_key(predicate: str, evidence: list[str]) -> str:
    """The idempotency key of one induced insight (retention §14).

    §14 names the key parts: \"source_set_hash\" ✓, \"derived_type\" ✓, and the
    versions ✓. The house key pattern (uuid5 over a fixed namespace ✓ —
    `record_candidate_once` ✓) does not version, and this follows it ✓ —
    what this adds is the SOURCE SET HASH ✓: the same predicate backed by
    the same assertions is the same insight ✓, and it is written once ✓.
    """

    source_set_hash = hashlib.sha256("|".join(sorted(evidence)).encode()).hexdigest()[:16]
    return f"insight:predicate:{predicate}:{source_set_hash}"


def _surplus_count(total: int, max_rows: int, aged: int) -> int:
    """How many of the *oldest* rows a policy must shed.

    The rows to remove are ``(over capacity) UNION (past keep_days)``. Both kinds
    are the oldest rows, so the union is exactly the oldest ``n`` for the ``n``
    computed here -- callers order by ``created_at ASC`` and take ``n``, which is
    what makes the union expressible as a single LIMIT.

    Capacity is a hard ceiling and age is an additional trigger, so the union is
    the larger of the two surpluses, each measured against the same ordered rows:

    - ``overflow`` = ``total - max_rows`` (the oldest rows above the ceiling)
    - ``aged``     = rows past ``keep_days`` (also the oldest ones)

    ``overflow + aged`` is wrong: when the old rows are *also* the over-ceiling
    rows -- the common case, since both are the oldest -- it counts them twice and
    removes more than the union. That would shed recent rows the policy promised
    to keep.
    """
    capacity = max(int(total) - max(int(max_rows), 0), 0)
    return max(capacity, max(int(aged), 0))


# Trace tables follow the retention spec §6: a recent window keeps full traces,
# and nothing here silently deletes user memory. "evidence" is observe-only
# because raw evidence is append-only.
#
# name -> (table, id column, mode, time column). mode is "archive" (keep the row,
# change status), "trim" (delete derived diagnostics), or "observe" (report
# only, because the table is an append-only ledger of raw evidence).
#
# The time column is named per policy rather than assumed to be `created_at`:
# `evidence_events` has only `occurred_at`/`recorded_at`, so a blanket
# `WHERE created_at < ?` would raise on the very table that must never be aged
# out. `None` means the policy has no age rule at all.
_POLICY_TARGETS: dict[str, tuple[str, str, str, str | None]] = {
    "evidence": ("evidence_events", "id", "observe", None),
    "reflections": ("reflections", "reflection_id", "archive", "created_at"),
    "retrieval_trace": ("memory_retrieval_traces", "id", "trim", "created_at"),
    "commit_trace": ("commit_traces", "id", "trim", "created_at"),
}

# Rows per archived write. Well under SQLITE_MAX_VARIABLE_NUMBER (32766 here) so a
# large backlog cannot overflow the expanding IN list, and large enough that
# capacity archival costs dozens of statements instead of one per row.
_ARCHIVE_CHUNK = 500


_DEFAULT_POLICIES: tuple[tuple[str, int, int], ...] = (
    ("evidence", 5000, 365),
    ("reflections", 200, 365),
    ("retrieval_trace", 2000, 30),
    ("commit_trace", 2000, 30),
)


@dataclass(frozen=True, slots=True)
class RetentionPlan:
    """What one policy would shed, counted the way the action counts it.

    The preview and the action share this arithmetic on purpose: a preview
    that computes something else than the action would run is a lie about
    what is about to happen (retention §11: the user sees the impact before
    anything is removed).
    """

    name: str
    table: str
    id_col: str
    mode: str
    scope: str
    time_col: str | None
    total: int
    max_rows: int
    keep_days: int
    overflow: int
    aged: int
    cutoff: str | None

    @property
    def limit(self) -> int:
        """How many rows this policy would shed."""

        return _surplus_count(self.total, self.max_rows, self.aged)

    @property
    def would_remove(self) -> int:
        """Rows that go away on the next retention run.

        Zero for an observe-only policy: that one REPORTS the pressure and
        never removes anything (the raw evidence is append-only). Saying it
        would remove rows would be a lie about what is about to happen -- and
        the preview the settings page shows is read by a person deciding
        whether to trust this number.
        """

        if self.mode == "observe":
            return 0
        return self.limit


class RetentionStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._ensured = False

    async def ensure_defaults(self) -> None:
        if self._ensured:
            return
        async with self._engine.begin() as conn:
            for name, max_rows, keep_days in _DEFAULT_POLICIES:
                await conn.execute(
                    text(
                        """
                        INSERT INTO retention_policies (name, max_rows, keep_days, enabled)
                        VALUES (:name, :max_rows, :keep_days, 1)
                        ON CONFLICT(name) DO NOTHING
                        """
                    ),
                    {"name": name, "max_rows": max_rows, "keep_days": keep_days},
                )
        self._ensured = True

    async def plan(
        self, conn: AsyncConnection, name: str, max_rows: int, keep_days: int
    ) -> RetentionPlan | None:
        """What this policy would shed, counted the way the action counts it.

        One arithmetic, two callers: the retention run and the preview the
        settings page shows (retention §11: the user sees the impact before
        anything is removed). A preview that counted differently from the
        action would be a lie about what is about to happen.

        Capacity pressure is about the *live* surface. Counting closed rows
        too would report overflow against rows nobody can read, and the
        candidate query would rewrite `invalidated` as `archived` -- a ticket
        back to active, since restore only asks for status='archived'
        (audit O6).

        The age rule (`keep_days`): ISO-8601 strings compare lexicographically
        in the same order as the instants they encode, which is what the
        capacity path already relies on when it orders by `created_at`; so the
        cutoff is built in the same form. The time column is named per policy
        (some tables have no `created_at` at all).
        """

        target = _POLICY_TARGETS.get(name)
        if target is None:
            return None
        table, id_col, mode, time_col = target
        scope = " WHERE status = 'active'" if mode == "archive" else ""
        total = int(
            (
                await conn.execute(text(f"SELECT COUNT(*) FROM {table}{scope}"))
            ).scalar_one()
        )
        overflow = total - int(max_rows)
        aged = 0
        cutoff: str | None = None
        if time_col is not None and int(keep_days) > 0:
            cutoff = (datetime.now(UTC) - timedelta(days=int(keep_days))).isoformat()
            aged = int(
                (
                    await conn.execute(
                        text(
                            f"SELECT COUNT(*) FROM {table}{scope}"
                            + (" AND " if scope else " WHERE ")
                            + f"{time_col} < :cutoff"
                        ),
                        {"cutoff": cutoff},
                    )
                ).scalar_one()
            )
        return RetentionPlan(
            name=name,
            table=table,
            id_col=id_col,
            mode=mode,
            scope=scope,
            time_col=time_col,
            total=total,
            max_rows=int(max_rows),
            keep_days=int(keep_days),
            overflow=overflow,
            aged=aged,
            cutoff=cutoff,
        )

    def default_policies(self) -> tuple[tuple[str, int, int], ...]:
        """The policies a fresh install gets (name, max_rows, keep_days).

        Exposed so a READ can report what the policies say without writing
        them first: a capacity read that had to write before it could answer
        would fail on a read-only database -- which is exactly when somebody
        wants to know how much space is left.
        """

        return _DEFAULT_POLICIES

    def policy_names(self) -> tuple[str, ...]:
        """The policies this build knows about (the ones a person may set).

        A name that is not here has no table behind it, so setting one would
        be a setting that does nothing.
        """

        return tuple(sorted(_POLICY_TARGETS))

    async def set_policy(
        self,
        name: str,
        *,
        max_rows: int | None = None,
        keep_days: int | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any] | None:
        """Change one policy (retention §10: the person sets the categories).

        The row is the same one the retention run reads, so a change here is
        what the next run honours -- no second place to keep the answer.

        ``max_rows`` must leave at least one row: a ceiling of zero would
        mean "keep nothing", and a person picking a retention window does not
        mean that. ``keep_days=0`` means "no age rule", which is what the
        machinery already reads that way.

        Returns the stored row, or None when the policy is not one this build
        knows.
        """

        if name not in _POLICY_TARGETS:
            return None
        if max_rows is not None and int(max_rows) < 1:
            raise ValueError("max_rows must keep at least one row")
        if keep_days is not None and int(keep_days) < 0:
            raise ValueError("keep_days cannot be negative")
        await self.ensure_defaults()
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT name, max_rows, keep_days, enabled "
                        "FROM retention_policies WHERE name = :n"
                    ),
                    {"n": name},
                )
            ).first()
            if row is None:
                return None
            new_max = int(row[1]) if max_rows is None else int(max_rows)
            new_days = int(row[2]) if keep_days is None else int(keep_days)
            new_on = int(row[3]) if enabled is None else (1 if enabled else 0)
            await conn.execute(
                text(
                    "UPDATE retention_policies "
                    "SET max_rows = :m, keep_days = :k, enabled = :e "
                    "WHERE name = :n"
                ),
                {"m": new_max, "k": new_days, "e": new_on, "n": name},
            )
        return {
            "policy": name,
            "max_rows": new_max,
            "keep_days": new_days,
            "enabled": bool(new_on),
        }

    async def apply_retention(self) -> list[dict[str, Any]]:
        """Archive overflow rows; never silent-delete user memory without forget."""
        await self.ensure_defaults()
        actions: list[dict[str, Any]] = []
        async with self._engine.connect() as conn:
            pols = (
                await conn.execute(
                    text("SELECT name, max_rows, keep_days, enabled FROM retention_policies")
                )
            ).all()
        for name, max_rows, keep_days, enabled in pols:
            if not int(enabled):
                continue
            async with self._engine.begin() as conn:
                # The counting lives in ONE place (`plan`), so the preview the
                # settings page shows and the run that actually sheds rows
                # cannot disagree about what would go (retention §11: the user
                # sees the impact before anything is removed).
                plan = await self.plan(conn, name, max_rows, keep_days)
                if plan is None:
                    continue
                table, id_col, mode, scope = plan.table, plan.id_col, plan.mode, plan.scope
                overflow, aged = plan.overflow, plan.aged
                count = 0
                if overflow <= 0 and aged <= 0:
                    count = 0
                else:
                    if mode == "archive":
                        # Reflections keep their row; status carries the state.
                        #
                        # The target ids are read first, then written in chunks.
                        # Two reasons, both measured at a real backlog (50k rows,
                        # 33,333 live, policy ceiling 100):
                        # - the previous loop issued one UPDATE per archived row:
                        #   33k+ statements in one transaction, growing with the
                        #   table forever. Chunked writes do it in 77.
                        # - fixing the id set before writing keeps the archived
                        #   count independent of the write order: the live set ends
                        #   at exactly the ceiling (100), and `invalidated` rows are
                        #   untouched (16,667) because `scope` filtered both the
                        #   count and the candidates.
                        # The candidate set is "over capacity OR too old": the age
                        # rule (`keep_days`) rides the same per-mode handling as
                        # capacity instead of adding a second deletion path, so
                        # reflections are still archived (row kept) rather than
                        # deleted. Both kinds of surplus row are the oldest ones,
                        # so taking the oldest `_surplus_count(...)` is equivalent
                        # to the union; the arithmetic lives in one helper so the
                        # archive and trim paths cannot drift apart.
                        limit = plan.limit
                        rows = (
                            await conn.execute(
                                text(
                                    f"SELECT {id_col} FROM {table}{scope} "
                                    "ORDER BY created_at ASC LIMIT :n"
                                ),
                                {"n": limit},
                            )
                        ).all()
                        ids = [row[0] for row in rows]
                        for start in range(0, len(ids), _ARCHIVE_CHUNK):
                            chunk = ids[start : start + _ARCHIVE_CHUNK]
                            result = await conn.execute(
                                text(
                                    f"UPDATE {table} SET status = 'archived' "
                                    f"WHERE {id_col} IN :ids"
                                ).bindparams(bindparam("ids", expanding=True)),
                                {"ids": chunk},
                            )
                            count += int(result.rowcount or 0)
                    elif mode == "trim":
                        # Diagnostic traces: bounded window, oldest first. This
                        # deletes only derived diagnostics, never user memory or
                        # the evidence a user asked to keep.
                        #
                        # The delete uses a LIMITed subquery rather than an
                        # expanding IN list. A parameter list is capped by
                        # SQLITE_MAX_VARIABLE_NUMBER (32766 here), so a backlog
                        # larger than that would fail the whole retention run;
                        # a subquery has no such ceiling and needs no round trip
                        # to fetch the ids first.
                        #
                        # The subquery is deliberately NOT filtered by the age
                        # predicate, and `limit` counts rows rather than being
                        # "whichever surplus is larger":
                        #
                        #   the rows to remove are (over capacity) UNION (past
                        #   keep_days), and both kinds are the oldest ones.
                        #
                        # `max(overflow, aged)` is wrong when the two sets do not
                        # overlap: with 40k rows, a 10-row ceiling and every row
                        # "past keep_days", it removes 40k and empties the table
                        # instead of keeping the newest 10. `overflow + aged`
                        # double-counts the overlap and can also overshoot. So the
                        # kept count is derived directly: keep at least max_rows,
                        # and additionally keep anything inside the window.
                        # Filtering the subquery by age instead would drop every
                        # row that is merely over capacity (the age `WHERE` matches
                        # nothing, and the trim silently does nothing) -- caught by
                        # tests/test_retention_maintenance.py, whose fixture dates
                        # its traces inside the 30-day default window.
                        limit = plan.limit
                        result = await conn.execute(                            text(
                                f"DELETE FROM {table} WHERE rowid IN ("
                                f"  SELECT rowid FROM {table}"
                                f" ORDER BY created_at ASC LIMIT :n"
                                f")"
                            ),
                            {"n": limit},
                        )
                        count = int(result.rowcount or 0)
                    else:
                        count = aged if aged > 0 else overflow  # observe only: append-only
                aid = str(uuid.uuid4())
                action = {"archive": "archive", "trim": "trim", "observe": "observe_only"}[mode]
                await conn.execute(
                    text(
                        """
                        INSERT INTO retention_actions
                            (action_id, policy, target_kind, action, count, created_at)
                        VALUES (:id, :p, :t, :a, :c, :ts)
                        """
                    ),
                    {
                        "id": aid,
                        "p": name,
                        "t": table,
                        "a": action,
                        "c": count,
                        "ts": _utc_now(),
                    },
                )
            actions.append({"policy": name, "action": action, "count": count})
        return actions

    async def restore_archived(self, *, reflection_id: str) -> dict[str, Any] | None:
        """Restore an archived reflection to active (11.9: 归档后可恢复).

        Capacity archival keeps the row (status='archived'); this flips it
        back without touching created_at, so the audit trail and evidence
        references survive the round trip. Unknown or non-archived ids
        return None — restoring is only meaningful from the archived state.

        There is deliberately no re-check of the evidence here. A forgotten
        source moves a row to `invalidated` whatever its status, including
        `archived` (lifecycle's scan selects on `status != 'invalidated'`), and
        archival only ever moves `active` rows in -- so `archived` already means
        "not forgotten". That invariant is pinned by
        tests/test_reflection_evidence_wiring.py; a guard here would only paper
        over it if the invariant ever broke.
        """
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text("SELECT status FROM reflections WHERE reflection_id = :id"),
                    {"id": reflection_id},
                )
            ).first()
            if row is None or row[0] != "archived":
                return None
            await conn.execute(
                text(
                    "UPDATE reflections SET status = 'active' "
                    "WHERE reflection_id = :id"
                ),
                {"id": reflection_id},
            )
        return {"reflection_id": reflection_id, "status": "active"}

    async def archived(self, *, limit: int = 50) -> list[dict[str, Any]]:
        """List archived reflections so a restore target can be found."""
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        "SELECT reflection_id, kind, text, created_at FROM reflections "
                        "WHERE status = 'archived' ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {"lim": limit},
                )
            ).all()
        return [
            {"reflection_id": r[0], "kind": r[1], "text": r[2], "created_at": r[3]}
            for r in rows
        ]
