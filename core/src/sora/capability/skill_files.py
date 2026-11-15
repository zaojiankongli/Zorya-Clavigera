"""Skill files: her operational knowledge, one SKILL.md per skill (H5).

Skills are *data*, not code (ADR: content packs stay separate from code
plugins): ``<data root>/skills/<id>/SKILL.md`` is the single fact source.
Deleting the directory deactivates the skill -- no database row mirrors file
state. The prompt only ever carries the *index* (progressive disclosure);
bodies are read on demand through the ``skill_view`` tool (spec:
skill-system-20261012.md).
"""

from __future__ import annotations

import logging
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Directory-name safety: the skill id becomes a filesystem path component.
SKILL_ID_PATTERN = re.compile(r"^[a-z0-9_-]{1,64}$")
# Index stays one line per skill; longer descriptions are cut for the prompt.
_INDEX_DESCRIPTION_LIMIT = 80
_INDEX_MAX_ENTRIES = 8
# A body read through the tool is bounded: the point is on-demand context,
# not a second unbounded channel into the prompt.
_BODY_LIMIT_CHARS = 4_000
_BODY_MARK = "…[技能正文过长，已截断]"
# Front-matter: a two-line subset (name/description). A YAML dependency for
# two fields is not worth its weight.
_FM_NAME = "name:"
_FM_DESCRIPTION = "description:"


def valid_skill_id(skill_id: str) -> bool:
    return bool(SKILL_ID_PATTERN.match(skill_id))


@dataclass(frozen=True, slots=True)
class SkillIndexEntry:
    skill_id: str
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class SkillBody:
    skill_id: str
    name: str
    description: str
    content: str


class SkillFileStore:
    """File-backed skill registry under one root directory."""

    def __init__(self, skills_root: Path) -> None:
        self._root = skills_root

    def _path(self, skill_id: str) -> Path:
        if not valid_skill_id(skill_id):
            raise ValueError(f"invalid skill id: {skill_id!r}")
        return self._root / skill_id / "SKILL.md"

    async def index(self) -> list[SkillIndexEntry]:
        """All parseable skills, sorted by id for a stable prompt prefix."""
        entries: list[SkillIndexEntry] = []
        if not self._root.is_dir():
            return entries
        for child in sorted(self._root.iterdir()):
            if not child.is_dir() or not valid_skill_id(child.name):
                continue
            parsed = _parse_skill_file(child / "SKILL.md")
            if parsed is None:
                continue
            name, description = parsed
            entries.append(
                SkillIndexEntry(
                    skill_id=child.name,
                    name=name or child.name,
                    description=description,
                )
            )
        return entries

    async def read(self, skill_id: str) -> SkillBody | None:
        """One skill's body (bounded); None when absent or unparsable."""
        path = self._path(skill_id)
        parsed = _parse_skill_file(path)
        if parsed is None:
            return None
        name, description = parsed
        content = _extract_body(path)
        if len(content) > _BODY_LIMIT_CHARS:
            content = content[:_BODY_LIMIT_CHARS] + _BODY_MARK
        return SkillBody(
            skill_id=skill_id,
            name=name or skill_id,
            description=description,
            content=content,
        )

    async def delete(self, skill_id: str) -> bool:
        """Remove one skill's directory; True when something was removed.

        Spec acceptance (capability-skill-growth-v1 §15) promises the user can
        *delete* each skill, and §12 names `retire_skill`. Neither had any
        implementation: this store could write and read, and there was no IPC
        command to remove anything, so a skill she learned was permanent the
        moment it was saved.

        The whole ``<skill_id>/`` directory goes, not just ``SKILL.md``: a skill
        is a directory that happens to contain SKILL.md, and leaving sibling
        files behind would make the next `index()` skip the directory while its
        contents linger on disk -- neither present nor gone.

        ``valid_skill_id`` is re-checked here for the same reason the write path
        checks it: this is the one method that deletes a tree, so an id that can
        escape the root (``..``, separators) must be refused before it reaches
        the filesystem, not after.
        """
        if not valid_skill_id(skill_id):
            raise ValueError(f"invalid skill id: {skill_id!r}")
        directory = self._root / skill_id
        # Guard against a symlink or an unexpected file where a skill dir
        # should be: only ever remove a real directory that is not a link.
        if not directory.is_dir() or directory.is_symlink():
            return False
        shutil.rmtree(directory)
        return True

    async def write(
        self,
        *,
        skill_id: str,
        name: str,
        description: str,
        content: str,
    ) -> Path:
        """Persist one skill file; the single learning entry point's backend."""
        from sora.cognition.fence import sanitize_injected_fences

        path = self._path(skill_id)
        safe_name = sanitize_injected_fences(str(name).strip())
        safe_description = sanitize_injected_fences(str(description).strip())
        safe_content = sanitize_injected_fences(str(content).strip())
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            f"---\n{_FM_NAME} {safe_name}\n{_FM_DESCRIPTION} {safe_description}\n---\n\n"
            f"{safe_content}\n",
            encoding="utf-8",
        )
        return path


def _parse_skill_file(path: Path) -> tuple[str, str] | None:
    """Read the front-matter pair; None when the file is absent or damaged.

    Fail-soft by design: a half-written or user-mangled file drops out of
    the index instead of poisoning the prompt with parse noise.
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        # 文件读不动时这一项从索引里消失（她自己写坏了也一样）：技能数不多，
        # 留一条警告才追得到「某个技能为什么不见了」。
        logger.warning("skill file could not be read: %s", path.name, exc_info=True)
        return None
    name = ""
    description = ""
    in_front_matter = False
    seen_end = False
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped == "---":
            if in_front_matter:
                seen_end = True
                break
            in_front_matter = True
            continue
        if not in_front_matter:
            continue
        if stripped.startswith(_FM_NAME):
            name = stripped[len(_FM_NAME) :].strip()
        elif stripped.startswith(_FM_DESCRIPTION):
            description = stripped[len(_FM_DESCRIPTION) :].strip()
    if not in_front_matter or not seen_end:
        return None
    return name, description


def _extract_body(path: Path) -> str:
    """Everything after the closing front-matter marker."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        logger.warning("skill body could not be read: %s", path.name, exc_info=True)
        return ""
    lines = raw.splitlines()
    markers = 0
    for index, line in enumerate(lines):
        if line.strip() == "---":
            markers += 1
            if markers == 2:
                return "\n".join(lines[index + 1 :]).strip()
    return ""


def render_index_lines(entries: list[SkillIndexEntry]) -> str | None:
    """The prompt-facing index: bounded lines, never the body.

    None when there is nothing to show -- an empty skill library must not
    produce a "you have no skills" line (noise) in the prompt.
    """
    if not entries:
        return None
    rows: list[str] = []
    for entry in entries[:_INDEX_MAX_ENTRIES]:
        description = entry.description[:_INDEX_DESCRIPTION_LIMIT]
        row = f"- {entry.skill_id}：{entry.name}"
        if description:
            row += f"——{description}"
        rows.append(row)
    more = len(entries) - _INDEX_MAX_ENTRIES
    tail = f"（另有 {more} 个未列出）" if more > 0 else ""
    return (
        "她已学会的技能（要看某个技能的具体做法，用 skill_view 工具读取，"
        "不要凭空猜测内容）：\n" + "\n".join(rows) + tail
    )


async def _skill_view_tool(args: dict[str, Any], **runtime: Any) -> Any:
    """Read one skill's body on demand (low risk: reading her own notes)."""
    store = runtime.get("skill_store")
    if store is None:
        return {"error": "skill store unavailable"}
    skill_id = str(args.get("skill_id", ""))
    if not valid_skill_id(skill_id):
        return {"error": "invalid skill id"}
    body = await store.read(skill_id)
    if body is None:
        return {"error": f"skill not found: {skill_id}"}
    return {
        "skill_id": body.skill_id,
        "name": body.name,
        "description": body.description,
        "content": body.content,
    }


async def _skill_write_tool(args: dict[str, Any], **runtime: Any) -> Any:
    """Learn/save a skill (medium risk: writes disk; approval-gated)."""
    store = runtime.get("skill_store")
    if store is None:
        return {"error": "skill store unavailable"}
    skill_id = str(args.get("skill_id", ""))
    if not valid_skill_id(skill_id):
        return {"error": "invalid skill id (lowercase letters/digits/-/_ only)"}
    name = str(args.get("name", "")).strip() or skill_id
    description = str(args.get("description", "")).strip()
    content = str(args.get("content", "")).strip()
    if not content:
        return {"error": "skill content must not be empty"}
    path = await store.write(
        skill_id=skill_id, name=name, description=description, content=content
    )
    out: dict[str, Any] = {"skill_id": skill_id, "saved": True, "path": str(path)}
    # Bridge into the competence ledger (capability-skill-growth-v1 §2: "知道步骤
    # 不代表有权限或实际能力"). The file is the fact source for *existence*; this
    # call makes the same skill addressable by claim_can_do/record_trial, which
    # before this were unreachable for anything she learned. The row lands
    # `disabled`, so learning is never the same act as claiming.
    ledger = runtime.get("skills")
    if ledger is not None:
        try:
            from sora.capability.skills import fingerprint_skill_body

            # Pass the *steps'* hash so re-learning the same id with different
            # steps withdraws the old evidence (§10 "不能静默用新步骤覆盖旧能力").
            # Without it the ledger kept the old confidence, and she could claim
            # the new steps on proof earned by the old ones.
            out["capability"] = await ledger.upsert_skill_capability(
                skill_id=skill_id,
                body_fingerprint=fingerprint_skill_body(
                    content=content, name=name, description=description
                ),
            )
            if out["capability"].get("evidence_withdrawn"):
                # Reported, not silent: a withdrawal the caller cannot see is
                # how a skill loses its competence with no explanation.
                out["evidence_withdrawn"] = True
        except Exception as exc:  # noqa: BLE001
            # The file is already on disk, so the skill *works*; only its
            # addressability is missing. Report that honestly instead of
            # returning a bare success that hides a half-done bridge -- the
            # failure this whole method exists to stop being invisible.
            logger.warning("skill %r saved but ledger bridge failed", skill_id, exc_info=True)
            out["capability_error"] = str(exc)
    return out
