"""Her diary: one entry per day, written from what actually happened (audit G-09).

Design sources:

* docs/persona/diary-samples.md -- the quality ruler: 「有具体细节／有主观偏见／
  有没说完的话」, format day/stage/mood/activity/anchors;
* docs/persona/system-prompt.md -- 「日记 | 1 篇/天」;
* docs/spec/desktop-companion-revival.md -- the main window includes 日记.

The engine had NOTHING: no table, no writer, no command, no surface. This
module is the Core half: a store (one row per LOCAL day, enforced by
UNIQUE(day)), and a writer that composes the material from rows that already
exist (her day record, her mood reading, the relationship stage) and asks the
model for the prose. It never invents a day: with no recorded fact today, or
with no configured provider, there is no diary -- an empty day is honestly
empty, and a zero-provider install writes nothing (hard constraint).

The writer reuses the controlled-call discipline of activity_model_step: one
request, no tools, a wall-clock deadline and an output cap. It is gated on the
autonomy heartbeat (the diary runs from the life tick), so a user who has not
opted into background model spending never pays for this.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text

from sora.store.db import ensure_diary_tables

logger = logging.getLogger(__name__)

#: The ruler's three hard requirements, verbatim in spirit (diary-samples.md).
DIARY_RULES = (
    "写日记的三条硬要求：\n"
    "1. 有具体细节。\"今天很开心\"不行，\"他哼了一句歌，哼完自己都没发现\"可以。\n"
    "2. 有主观偏见。你可以记错、可以不满、可以不懂装懂。\n"
    "3. 有没说完的话。真实的日记不总结，写到一半就停了很正常。"
)

#: The two kinds a page can BE (P-211). written is her prose; record is the day as a
#: list. A CHECK constraint keeps the column honest, so this is a data fact rather
#: than a convention two files happen to share.
DIARY_KIND_WRITTEN = "written"
DIARY_KIND_RECORD = "record"
DIARY_KINDS: tuple[str, ...] = (DIARY_KIND_WRITTEN, DIARY_KIND_RECORD)

DIARY_SYSTEM_PROMPT = (
    "你是早空。你要用第一人称写今天的日记。\n"
    + DIARY_RULES
    + "\n只输出日记正文：2~3 个短自然段，不要标题，不要日期，不要「总结今天」的口气。"
    "不要编造下面没有给的事，也不要写出下面没有给的数字。"
    # Measured (2026-10-23, three real drafts): told only 「写到一半就停」, the
    # model ended EVERY draft mid-word (「可能是」「他到底要弹到」「我」), which
    # reads like a truncation bug rather than like a person stopping. The ruler
    # wants an unfinished THOUGHT, not a cut sentence, so the prompt now says
    # which half of that it means.
    "大多数句子要写完。可以停在一件没做完的事、一个没想清的念头上，"
    "但不要停在半个词上。"
)


#: Mood-band words for the entry header. The stored numbers stay the source;
#: this only names the band the entry was written under (the ruler's format
#: asks for a mood tag, and a number is not a tag).
_MOOD_LABELS = {
    "happy": "不错",
    "sad": "低落",
    "surprised": "惊讶",
    "neutral": "平常",
}


def mood_label(mood: dict[str, Any] | None) -> str:
    """The header word for one mood reading (or 「—」 without one)."""

    if not mood:
        return "—"
    from sora.cognition.emotion import presentation_from_mood

    presentation = presentation_from_mood(
        {"valence": float(mood.get("valence", 0.0)), "arousal": float(mood.get("arousal", 0.0))}
    )
    return _MOOD_LABELS.get(str(presentation or "neutral"), "平常")


def _anchor_text(summary: str) -> str:
    """A short, readable anchor: never cut a word in half without a marker.

    The first real drafts showed anchors like 「还剩两页没看完，眼睛有点」 -- a
    memory anchor cut mid-clause reads like a bug, not like a memory.
    """

    collapsed = " ".join(str(summary or "").split())
    if len(collapsed) <= 14:
        return collapsed
    return collapsed[:14].rstrip("，。、；：,.;: ") + "…"


def _local_day(moment: datetime) -> str:
    return moment.astimezone().date().isoformat()


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


#: The local-date key a diary row is stored under (``YYYY-MM-DD``).
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class DiaryStore:
    """Read/write surface for her diary, one row per local day."""

    def __init__(self, engine: Any, *, local_clock: Any | None = None) -> None:
        self._engine = engine
        # Injected only so a test that moves the zone can say so.
        self._local_clock = local_clock

    def _moment(self, now: datetime | None) -> datetime:
        return now or datetime.now(UTC)

    def day_of(self, now: datetime | None = None) -> str:
        return _local_day(self._moment(now))

    async def ensure_schema(self) -> None:
        async with self._engine.begin() as conn:
            await ensure_diary_tables(conn)

    async def today(self, now: datetime | None = None) -> dict[str, Any] | None:
        async with self._engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT id, day, stage, mood, activity, anchors_json,
                                   content, source, source_kind, created_at
                            FROM diary_entries WHERE day = :day
                            """
                        ),
                        {"day": self.day_of(now)},
                    )
                )
                .mappings()
                .first()
            )
        return _entry(row) if row is not None else None

    async def entry_for(self, day: str) -> dict[str, Any] | None:
        """Read ONE day, by its local-date key.

        P-191: the card could only ever show 今天 plus the recent list -- a person who
        wanted to re-read a particular day had no way to ask for it. The day key is the
        one the writer stores (YYYY-MM-DD in local time); an unknown day answers None,
        because "she did not write that day" is a fact rather than a blank page.
        """

        key = (day or "").strip()
        if not _DAY_RE.match(key):
            raise ValueError("day must be a YYYY-MM-DD date")
        async with self._engine.connect() as conn:
            row = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT id, day, stage, mood, activity, anchors_json,
                                   content, source, source_kind, created_at
                            FROM diary_entries WHERE day = :day
                            """
                        ),
                        {"day": key},
                    )
                )
                .mappings()
                .first()
            )
        return _entry(row) if row is not None else None


    async def recent(self, limit: int = 10) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 30))
        async with self._engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            """
                            SELECT id, day, stage, mood, activity, anchors_json,
                                   content, source, source_kind, created_at
                            FROM diary_entries ORDER BY day DESC LIMIT :lim
                            """
                        ),
                        {"lim": bounded},
                    )
                )
                .mappings()
                .all()
            )
        return [_entry(row) for row in rows]

    async def write_once(
        self,
        *,
        content: str,
        stage: str,
        mood: str,
        activity: str,
        anchors: list[str],
        source: str,
        source_kind: str = DIARY_KIND_WRITTEN,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """Insert today's entry, or None when the day already has one.

        The UNIQUE(day) is the daily budget: a second attempt for the same local
        day is a no-op at the schema level, not a caller's promise.
        """

        moment = self._moment(now)
        day = self.day_of(moment)
        entry_id = str(uuid.uuid4())
        async with self._engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    INSERT INTO diary_entries
                        (id, day, stage, mood, activity, anchors_json, content,
                         source, source_kind, created_at)
                    VALUES (:id, :day, :stage, :mood, :activity, :anchors,
                            :content, :source, :kind, :ts)
                    ON CONFLICT(day) DO NOTHING
                    """
                ),
                {
                    "id": entry_id,
                    "day": day,
                    "stage": stage,
                    "mood": mood,
                    "activity": activity,
                    "anchors": json.dumps(anchors, ensure_ascii=False),
                    "content": content,
                    "source": source,
                    "kind": source_kind,
                    "ts": _utc_iso(moment),
                },
            )
        if int(result.rowcount or 0) == 0:
            return None
        return await self.today(moment)


def _entry(row: Any) -> dict[str, Any]:
    try:
        anchors = json.loads(str(row["anchors_json"] or "[]"))
    except ValueError:
        anchors = []
    return {
        "id": str(row["id"]),
        "day": str(row["day"]),
        "stage": str(row["stage"]),
        "mood": str(row["mood"]),
        "activity": str(row["activity"]),
        "anchors": anchors if isinstance(anchors, list) else [],
        "content": str(row["content"]),
        "source": str(row["source"]),
        # P-211: the data fact, not a convention -- a page is either written or a record.
        "source_kind": str(row["source_kind"] or DIARY_KIND_WRITTEN),
        "created_at": str(row["created_at"]),
    }


class DiaryWriter:
    """Compose today's diary from rows that already exist, once per day.

    Bounded, single-request, no tools -- the same controlled-call shape as
    activity_model_step, and quiet on every honest refusal:

    * no model, or the offline profile -> None (zero-provider installs never pay);
    * nothing recorded today -> None (an empty day is honestly empty);
    * an entry already exists for the day -> None (the schema owns the budget);
    * model failure / timeout / empty text -> None (no diary is not a broken app).
    """

    def __init__(
        self,
        store: DiaryStore,
        model: Any | None,
        *,
        life_day: Any | None = None,
        emotion: Any | None = None,
        relationship: Any | None = None,
        reflection: Any | None = None,
        # 2000, not 800: measured on the configured gateway (agnes-3.0-flash,
        # 2026-10-23) an 800-token ceiling was spent ENTIRELY on the hidden
        # reasoning chain (output_tokens 800, reasoning_tokens 800) and the page
        # came back empty -- two of three real drafts produced nothing. At 2000
        # the same material used 646 reasoning tokens and still produced the
        # prose. The ceiling is still a ceiling; a gateway that eats it all and
        # returns no text yields no page, honestly.
        max_output_tokens: int = 2000,
        deadline_s: float = 60.0,
    ) -> None:
        self._store = store
        self._model = model
        self._life_day = life_day
        self._emotion = emotion
        self._relationship = relationship
        self._reflection = reflection
        self._max_output_tokens = max_output_tokens
        self._deadline_s = deadline_s

    def available(self) -> bool:
        if self._model is None:
            return False
        return str(getattr(self._model, "profile_id", "") or "") != "offline-v1"

    async def _write_record(self, now: datetime) -> dict[str, Any] | None:
        """P-209: the day as a list, for when nothing can write prose.

        `source` is the literal `record`, so every surface can tell the person that this
        page is a summary of rows rather than something she wrote. No adjectives, no
        mood words: a record that editorialises is a fake diary.
        """

        material = await self._material(now)
        if material is None:
            return None
        _prompt, plan, reflections = material
        events: list[dict[str, Any]] = []
        if self._life_day is not None:
            try:
                events = await self._life_day.today(now, limit=8)
            except Exception:  # noqa: BLE001 - a broken read means no record today
                logger.warning("diary: life day read failed; no record today", exc_info=True)
                return None
        summary = [
            str(event.get("summary") or "").strip()
            for event in events
            if str(event.get("summary") or "").strip()
        ]
        # 今天形成的权威想法也是当天记下的事；事件优先，想法填满剩余的展示位。
        # 复用 _material 已取到的同一份读数：两次独立查询之间若恰好写入新想法，
        # 摘要与素材/锚点会引用不同的行。
        for row in reflections:
            if len(summary) >= 8:
                break
            text_content = str(row.get("text") or "").strip()
            if text_content:
                summary.append(text_content)
        if not summary:
            return None
        # P-210: the record shows at most eight rows; if the day had more, SAY so.
        # A record that silently stops is the same lie as a diary that pretends the day
        # was empty -- the count comes from the store (P-187/P-188), never from the slice.
        # 分母含想法行：`count_today` 只数 life_day_events，而 summary 里也放了
        # 当天形成的想法。只用事件数当总数时，一个「只有想法、没有事件」的日子
        # 会算出 total < len(summary)，那句「还有 N 件没写进来」就成了负数。
        total = len(summary)
        if self._life_day is not None:
            try:
                total = await self._life_day.count_today(now) + len(reflections)
            except Exception:  # noqa: BLE001 - an unknown total is reported as unknown
                logger.warning(
                    "diary: event count read failed; total shown as the slice",
                    exc_info=True,
                )
                total = len(summary)
        content = "今天记下的事：\n" + "\n".join(f"· {line[:120]}" for line in summary)
        if total > len(summary):
            content += f"\n（还有 {total - len(summary)} 件没写进来。）"
        return await self._store.write_once(
            content=content,
            stage=str(plan["stage"]),
            mood=str(plan["mood"]),
            activity=str(plan["activity"]),
            anchors=list(plan["anchors"]),
            # P-212: the KIND lives in source_kind. source is where a written page records
            # which profile wrote it, so a record page leaves it empty instead of
            # repeating the kind in a second place.
            source="",
            source_kind=DIARY_KIND_RECORD,
            now=now,
        )

    async def _reflections_today(self, now: datetime) -> list[dict[str, Any]]:
        """今天形成的权威想法（带 evidence、非 provisional）。

        provisional 候选由 list_active 默认排除：未经确认的观点不进日记。
        按本地日过滤 created_at，与日记的 day 键同一个时区口径。
        读取失败按无素材处理：想法是附加素材，事件才是日记的主体。
        """

        if self._reflection is None:
            return []
        try:
            rows = await self._reflection.list_active(limit=8)
        except Exception:  # noqa: BLE001 -附加素材读不到就不引用
            logger.warning(
                "diary: reflection read failed; no material from thoughts", exc_info=True
            )
            return []
        day = self._store.day_of(now)
        today_rows: list[dict[str, Any]] = []
        for row in rows:
            raw_created = row.get("created_at")
            try:
                created = datetime.fromisoformat(str(raw_created))
            except (TypeError, ValueError):
                # 一条脏行只损失一条素材，不掀翻当天整篇日记。
                continue
            if _local_day(created) == day:
                today_rows.append(row)
        return today_rows

    async def _material(
        self, now: datetime
    ) -> tuple[str, dict[str, Any], list[dict[str, Any]]] | None:
        """取今天的日记素材：散文与计划，连同已取到的想法行一起返回。

        想法行随素材一并交还（_write_record 复用同一份读数），同一次写日记
        只查一次 list_active。
        """
        events: list[dict[str, Any]] = []
        if self._life_day is not None:
            try:
                events = await self._life_day.today(now, limit=8)
            except Exception:  # noqa: BLE001 - a broken read means no diary today
                logger.warning("diary: life day read failed; no diary today", exc_info=True)
                return None
        reflections = await self._reflections_today(now)
        if not events and not reflections:
            return None
        stage = "—"
        if self._relationship is not None:
            try:
                view = await self._relationship.relationship()
                stage = str(view.get("stage") or "—")
            except Exception:  # noqa: BLE001 - stage is a tag, not the entry
                logger.warning(
                    "diary: relationship stage read failed; tag left empty", exc_info=True
                )
                stage = "—"
        mood: dict[str, Any] | None = None
        if self._emotion is not None:
            try:
                # P-340: the page is written for TODAY at the moment it is written,
                # and the mood word is STORED in the row (`mood_label`), then shown on
                # the diary card. A 12 h-old mood row is not "now" (mood_vocab owns that
                # rule), so a stale one must not become a permanent label on the day.
                # Measured 2026-10-29: with a row three days old the offline record path
                # stored 「不错」 -- the same word as with a fresh row.
                from sora.presence.mood_vocab import mood_if_current

                mood = mood_if_current(await self._emotion.current_mood())
            except Exception:  # noqa: BLE001 - mood is a tag, not the entry
                logger.warning("diary: mood read failed; tag left empty", exc_info=True)
                mood = None
        lines = []
        if events:
            lines.append(f"今天真实发生的事一共 {len(events)} 件，按顺序在下面。")
        else:
            lines.append("今天没有记下外部的事。")
        lines.append(f"关系阶段：{stage}。")
        if mood:
            lines.append(
                "情绪读数（只影响语气，不要写进正文）："
                f"愉悦 {float(mood.get('valence', 0.0)):+.2f}／"
                f"兴奋 {float(mood.get('arousal', 0.0)):+.2f}。"
            )
        if events:
            lines.append("今天真实发生的事（只能引用这些，不能补充）：")
            for index, event in enumerate(events, start=1):
                summary = str(event.get("summary") or "").strip()
                if summary:
                    lines.append(f"{index}. {summary[:120]}")
        if reflections:
            lines.append("今天她心里形成的想法（归纳自证据，只能引用这些，不能补充）：")
            for index, row in enumerate(reflections, start=1):
                lines.append(f"{index}. {str(row.get('text') or '').strip()[:120]}")
        anchors = [
            _anchor_text(str(event.get("summary") or ""))
            for event in events
            if str(event.get("summary") or "").strip()
        ][:3]
        if not anchors:
            anchors = [
                _anchor_text(str(row.get("text") or ""))
                for row in reflections
                if str(row.get("text") or "").strip()
            ][:3]
        scheduled = any(str(e.get("kind")) == "schedule" for e in events)
        plan = {
            "stage": stage,
            "mood": mood_label(mood),
            "activity": "按安排" if scheduled else ("做事" if events else "想了些事"),
            "anchors": anchors,
        }
        return "\n".join(lines), plan, reflections

    async def maybe_write(self, now: datetime | None = None) -> dict[str, Any] | None:
        moment = now or datetime.now(UTC)
        if await self._store.today(moment) is not None:
            return None
        if not self.available():
            # P-209: with no model there is no page in her voice -- but there IS a day.
            # Rather than leave the diary empty (which reads as "nothing happened"),
            # write a RECORD: the rows themselves, labelled `record` so nothing claims
            # she wrote a sentence she did not write.
            return await self._write_record(moment)
        material = await self._material(moment)
        if material is None:
            return None
        text_material, plan, _reflections = material
        from sora.ports.model import ModelRequestLimits

        limits = ModelRequestLimits(
            max_output_tokens=self._max_output_tokens,
            deadline_s=self._deadline_s,
            max_transport_attempts=1,
        )
        parts: list[str] = []
        try:
            async with asyncio.timeout(self._deadline_s):
                stream = self._model.stream(
                    system=DIARY_SYSTEM_PROMPT,
                    history=[],
                    user_text=text_material,
                    tools=None,
                    limits=limits,
                )
                async for chunk in stream:
                    if getattr(chunk, "text", None):
                        parts.append(str(chunk.text))
        except Exception:  # noqa: BLE001 - a failed generation is not a broken day
            logger.warning("diary: model generation failed; no page today", exc_info=True)
            return None
        content = "".join(parts).strip()
        if not content:
            return None
        if len(content) > 1200:
            content = content[:1200].rstrip() + "……"
        return await self._store.write_once(
            content=content,
            stage=str(plan["stage"]),
            mood=str(plan["mood"]),
            activity=str(plan["activity"]),
            anchors=list(plan["anchors"]),
            source=str(getattr(self._model, "profile_id", "") or ""),
            now=moment,
        )
