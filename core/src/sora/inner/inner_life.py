from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

#: Cues that SHE is holding something back. They are first-person phrases, so
#: they belong to what SHE said -- never to what the user said (see
#: :meth:`InnerLifeStore.capture_private_thought`).
_PRIVATE_CUE = re.compile(r"(?:我先记一下|默默记下|先不说|心里想)")

#: A private thought is a LINE, not a whole reply: the sentence she said that
#: holds something back.
_SENTENCE_SPLIT = re.compile(r"[。！？!?\n]+")


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


#: 私密空间里放的是**一行**，不是一篇（与 life_day 的记录同一条纪律）。
UNFINISHED_DRAFT_MAX_CHARS = 200

#: The private space's on/off switch lives in app_meta. The 0001_initial
#: app_meta table is the single home for persisted settings (the lineage
#: registry's own precedent, with its keys prefixed): one boolean does not
#: deserve a table, a migration and an ADR row.
PRIVATE_SPACE_KEY = "inner.private_space_enabled"

#: 两种「没说完」的说法。都是事实，不是评价。
_UNFINISHED_FRAMES = {
    "partial_output": "我写到一半：",
    "rejected_draft": "这版没写成，先收着：",
}


async def add_unfinished_draft_on(
    conn: Any,
    *,
    actor: str,
    content: str,
    kind: str,
    source_step_id: str = "",
) -> str:
    """一次没成的尝试，也是她的东西：写进她的私密空间（只她自己知道）。

    规格 §3：她的私密空间放「她对自己活动的草稿」。被拒的稿子、超时截断的半截，
    都不是「没有」，而是「还没说完」——所以它们该在她的抽屉里，而不是只躺在排查用的
    checkpoint 列里。

    三条纪律：

    - **必须是她写的**：actor 必须是 companion。用户自己写的东西不是她的心事
      （规格 §3：不能保存无来源的用户事实；§9：私密空间不能成为隐藏用户事实的后门）。
    - **正文是她的原文**：只加一句事实说明（「我写到一半：」），不替她多说别的
      （person-voice 纪律：不替她多说话）。
    - **有界**：私密空间放一行，不是一篇；正文取前若干字并标注截断。

    返回新行 id；不该记时返回空串。
    """
    if actor != "companion":
        return ""
    text = str(content or "").strip()
    if not text:
        return ""
    frame = _UNFINISHED_FRAMES.get(kind)
    if frame is None:
        return ""
    line = f"{frame}{text}"
    if len(line) > UNFINISHED_DRAFT_MAX_CHARS:
        line = line[: UNFINISHED_DRAFT_MAX_CHARS - 1].rstrip() + "…"
    row = await add_thought_on(
        conn, content=line, kind="draft", source_step_id=source_step_id
    )
    return str(row["thought_id"])


async def add_thought_on(
    conn: Any,
    *,
    content: str,
    kind: str = "note",
    visibility: str = "private",
    source_step_id: str = "",
) -> dict[str, Any]:
    tid = str(uuid.uuid4())
    await conn.execute(
        text(
            """
            INSERT INTO inner_thoughts
                (thought_id, kind, content, visibility, status, created_at,
                 source_step_id)
            VALUES (:id, :k, :c, :v, 'open', :ts, :sid)
            """
        ),
        {
            "id": tid,
            "k": kind,
            "c": content.strip(),
            "v": visibility,
            "ts": _utc_now(),
            "sid": source_step_id,
        },
    )
    return {
        "thought_id": tid,
        "kind": kind,
        "content": content.strip(),
        "visibility": visibility,
        "status": "open",
    }


class InnerLifeStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    async def add_thought(
        self, *, content: str, kind: str = "note", visibility: str = "private"
    ) -> dict[str, Any]:
        async with self._engine.begin() as conn:
            return await add_thought_on(
                conn, content=content, kind=kind, visibility=visibility
            )

    async def private_space_enabled(self) -> bool:
        """Whether she keeps her private thoughts at all (inner-life §11).

        The spec's acceptance criterion: 「用户关闭私密内容后，后续主动和普通
        对话不再使用它」. The default is ON: the private space is HERS, and
        closing it is the person's choice, never the default.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT value FROM app_meta WHERE key = :k"),
                    {"k": PRIVATE_SPACE_KEY},
                )
            ).first()
        if row is None:
            return True
        return str(row[0]).strip().casefold() not in {"0", "false", "off", "no"}

    async def set_private_space_enabled(self, enabled: bool) -> None:
        """Turn the private space on or off. The rows she already kept stay.

        Closing it is not erasing: inner-life §4 says the right to look at her
        private self is not the right to rewrite its history, and nothing here
        deletes a row.
        """
        async with self._engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO app_meta (key, value) VALUES (:k, :v) "
                    "ON CONFLICT(key) DO UPDATE SET value = :v"
                ),
                {"k": PRIVATE_SPACE_KEY, "v": "1" if enabled else "0"},
            )

    async def list_private(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, content, visibility, status,
                               created_at, source_step_id
                        FROM inner_thoughts
                        WHERE visibility = 'private' AND status = 'open'
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": limit},
                )
            ).all()
        items = [
            {
                "thought_id": r[0],
                "kind": r[1],
                "content": r[2],
                "visibility": r[3],
                "status": r[4],
                "created_at": r[5],
                "source_step_id": r[6] or "",
            }
            for r in rows
        ]
        return await self._redact_dead_sources(items)

    #: The kind her unfinished work carries (P-38). The creative impulse is
    #: read back from THESE rows -- never composed here.
    DRAFT_KIND = "draft"

    async def creative_impulses(self, *, limit: int = 5) -> list[dict[str, Any]]:
        """她还没写完的东西：只从**她自己的半截稿**里读出来。

        规格（inner-life-private-self-v1 §2）的 creative_impulse。规格 §11 的验收是
        「早空可以有一个未完成的个人创作，不必立即通知用户」——所以这里是一份**清单**，
        不是一次打断。

        两条纪律（her-world §4 早就写下来了，不是这里发明的）：

        - **只从她的半成品里读**：来源是 P-38 写进她私密空间的那条半截稿
          （kind='draft'）。她没写过的东西**不写**——拼出来的创作冲动就是编的。
        - **指不回来源的不写**：每一条都必须带着它来自哪一步（source_step_id），
          没有来源链接的稿子**不列出来**（her-world §4：「指不回的**不写**」）——一条
          追不到出处的想法，写出来就是编的。
        - **来源被忘掉的稿子读不出来**：按 P-42 的规则 fail-closed，于是它在这里是
          「读不出来」而不是「没有」——界面要**说出**这一点（P-43 的纪律：读不出来
          的那句不能只是一行空白）。

        她心里话（kind='thought'）不是创作冲动：那是她压着没说的一句，不是她动笔
        写了一半的东西。两者都在她的私密空间里，但只有后者是「没写完的作品」。
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, content, visibility, status,
                               created_at, source_step_id
                        FROM inner_thoughts
                        WHERE visibility = 'private' AND status = 'open'
                          AND kind = :kind
                          AND COALESCE(source_step_id, '') != ''
                        ORDER BY created_at DESC, rowid DESC LIMIT :lim
                        """
                    ),
                    {"kind": self.DRAFT_KIND, "lim": max(1, min(int(limit), 50))},
                )
            ).all()
        items = [
            {
                "thought_id": r[0],
                "kind": r[1],
                "content": r[2],
                "visibility": r[3],
                "status": r[4],
                "created_at": r[5],
                "source_step_id": r[6] or "",
            }
            for r in rows
        ]
        redacted = await self._redact_dead_sources(items)
        for row in redacted:
            # A redacted draft is still a thing she started -- it just cannot be
            # read any more. Say which one it is, so the surface can show that
            # instead of an empty line (P-43).
            row["readable"] = bool(str(row.get("content") or ""))
        return redacted

    async def _redact_dead_sources(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """A draft of hers stops being readable when its sources are gone.

        The same rule the checkpoint's read face follows (F-4 extended to
        partial results): what she wrote may not stand on a source the person
        removed. The thought carries the step it came from, so the check can
        actually run -- without that link there is nothing to check, and a
        forgotten fact keeps living in her private space.

        Fail-closed: a step that cannot be read leaves the draft unreadable
        rather than readable-because-unknown.
        """
        from sora.cognition.sources import SourceValidationError, validate_refs

        for row in rows:
            step_id = str(row.get("source_step_id") or "")
            if not step_id:
                continue
            try:
                async with self._engine.connect() as conn:
                    step = (
                        await conn.execute(
                            text(
                                "SELECT input_refs_json FROM activity_steps "
                                "WHERE step_id = :sid"
                            ),
                            {"sid": step_id},
                        )
                    ).first()
                if step is None:
                    raise SourceValidationError("step is gone")
                refs = [
                    f"evidence:{str(ref.get('source_id', '')).strip()}"
                    for ref in json.loads(step[0] or "[]")
                    if isinstance(ref, dict)
                    and str(ref.get("source_id", "")).strip()
                ]
                if not refs:
                    continue
                async with self._engine.connect() as conn:
                    await validate_refs(conn, refs)
            except SourceValidationError:
                row["content"] = ""
                row["redacted"] = "source_invalidated"
            except Exception:  # noqa: BLE001 - a broken check must not blank her words
                continue
        return rows

    async def forget_private_item(self, thought_id: str) -> bool:
        """Forget one thing of hers (inner-life §10: 用户查看/删除入口).

        The spec's first version asks for a VIEW and a DELETE entrance; the
        view existed (the card), the delete did not -- so the drawer only grew.

        The rules:

        - **Only the private half can be deleted.** What she already let out
          was SAID: it is in the conversation, and deleting the copy in her
          drawer would not unsay it. That is what 收回 (hide) is for.
        - **The words go.** A delete that only hides the row leaves the
          sentence in the database, and "I asked you to forget it" would be a
          polite fiction. The row stays as a tombstone (so the trail of what
          was withdrawn is answerable), but its content does not.
        - **Only her own things.** A thought is hers by construction
          (§9: the private space must not become a back door for user facts),
          and this method refuses anything that is not private.
        """
        tid = thought_id.strip()
        if not tid:
            return False
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT visibility, status FROM inner_thoughts"
                        " WHERE thought_id = :id"
                    ),
                    {"id": tid},
                )
            ).first()
            if row is None:
                return False
            visibility, status = str(row[0]), str(row[1])
            if visibility != "private":
                return False
            if status == "forgotten":
                return True
            await conn.execute(
                text(
                    "UPDATE inner_thoughts SET content = '', status = 'forgotten'"
                    " WHERE thought_id = :id"
                ),
                {"id": tid},
            )
        return True

    async def decide_share(
        self, thought_id: str, *, share: bool, reason: str = ""
    ) -> dict[str, Any]:
        decided = "share" if share else "hide"
        async with self._engine.begin() as conn:
            await conn.execute(
                text("UPDATE inner_thoughts SET visibility = :v WHERE thought_id = :id"),
                {"v": "shared" if share else "private", "id": thought_id},
            )
            await conn.execute(
                text(
                    """
                    INSERT INTO share_decisions
                        (decision_id, thought_id, decided, reason, created_at)
                    VALUES (:d, :t, :dec, :r, :ts)
                    """
                ),
                {
                    "d": str(uuid.uuid4()),
                    "t": thought_id,
                    "dec": decided,
                    "r": reason,
                    "ts": _utc_now(),
                },
            )
        return {"thought_id": thought_id, "decided": decided}

    async def shared_thought(self, thought_id: str) -> dict[str, Any] | None:
        """The shared row (kind + content), through the gate.

        The KIND matters to the caller: an unfinished draft may be read but must
        not be published as her utterance (spec §4.2), so the reader needs to
        know which kind it is holding.
        """
        content = await self.public_export(thought_id)
        if content is None:
            return None
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text("SELECT kind FROM inner_thoughts WHERE thought_id = :id"),
                    {"id": thought_id},
                )
            ).first()
        if row is None:
            return None
        return {"kind": str(row[0]), "content": content}

    async def shared_line(self, thought_id: str) -> str | None:
        """The line she let out, through the gate.

        A thin reader over :meth:`public_export` for the callers OUTSIDE this
        module (the IPC layer), so the two-condition rule stays in ONE place
        and the static allowlist (only inner_life.py may reach the export gate)
        keeps holding.
        """
        return await self.public_export(thought_id)

    async def public_export(self, thought_id: str) -> str | None:
        """The ONLY path for inner content to leave the inner layer (11.9).

        Cross-layer export requires BOTH: the thought's visibility is
        ``shared`` AND the LATEST recorded decision in ``share_decisions``
        is ``share`` — the latest decision is what counts, so a later hide
        re-seals even if an earlier share row exists (share → hide → regret
        must not resurrect old consent). Anything else returns None;
        callers must treat None as "does not leave", never as empty content.
        """
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT content, visibility FROM inner_thoughts "
                        "WHERE thought_id = :id AND status = 'open'"
                    ),
                    {"id": thought_id},
                )
            ).first()
            if row is None or row[1] != "shared":
                return None
            decision = (
                await conn.execute(
                    text(
                        "SELECT decided FROM share_decisions "
                        "WHERE thought_id = :id "
                        # The tiebreaker must be insertion order, not identity. On a
                        # Windows clock two decisions can share a created_at tick, and
                        # ordering a tie by the random decision_id picked which one read
                        # as "latest" by chance -- a hide losing to the earlier share,
                        # which exported private content roughly one run in three.
                        "ORDER BY created_at DESC, rowid DESC LIMIT 1"
                    ),
                    {"id": thought_id},
                )
            ).first()
        if decision is None or decision[0] != "share":
            return None
        return str(row[0])

    def capture_private_thought(self, her_text: str) -> str | None:
        """The line of HER OWN words that holds something back.

        ONLY call this with what she said. The user's words are user facts:
        keeping them in her private space is the "hidden user facts" back door
        the inner-life spec names as a failure mode (§9). This helper used to
        be called with the USER's message, so 「我先记一下」 in a user turn
        became one of HER private thoughts -- the user's business filed in her
        drawer, and she never said it.

        Returns the sentence that holds the cue (a thought is a line, not a
        whole reply), or None when she said nothing of the kind.
        """
        if not her_text:
            return None
        for sentence in _SENTENCE_SPLIT.split(her_text):
            candidate = sentence.strip()
            if candidate and _PRIVATE_CUE.search(candidate):
                return candidate
        return None

    async def list_shared(self, limit: int = 20) -> list[dict[str, Any]]:
        """What she chose to let out.

        This reader goes THROUGH :meth:`public_export` -- the one gate the
        inner-life spec names -- so there is still exactly ONE way out of the
        inner layer. A candidate whose latest decision is not 'share' (or
        whose visibility was flipped by hand) is skipped here exactly as it
        would be there; share -> hide -> regret must not resurrect consent.

        The candidate query does NOT read the content column: the text comes
        from the gate, so "one place reads inner content" stays true.
        """
        async with self._engine.connect() as conn:
            rows = (
                await conn.execute(
                    text(
                        """
                        SELECT thought_id, kind, visibility, status, created_at,
                               source_step_id
                        FROM inner_thoughts
                        WHERE visibility = 'shared' AND status = 'open'
                        ORDER BY created_at DESC LIMIT :lim
                        """
                    ),
                    {"lim": max(1, min(int(limit), 100))},
                )
            ).all()
        out: list[dict[str, Any]] = []
        for row in rows:
            exported = await self.public_export(str(row[0]))
            if exported is None:
                continue
            out.append(
                {
                    "thought_id": row[0],
                    "kind": row[1],
                    "content": exported,
                    "visibility": row[2],
                    "status": row[3],
                    "created_at": row[4],
                    "source_step_id": row[5] or "",
                }
            )
        # The same rule as the private half: a draft of hers may not stand on
        # a source the person removed (P-42).
        return await self._redact_dead_sources(out)
