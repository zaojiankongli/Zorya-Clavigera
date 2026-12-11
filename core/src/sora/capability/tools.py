"""Tool registry and approval/execution runtime.

Design adopted from Hermes-Agent ``tools/registry.py`` (analysis:
docs/compose/spec/hermes-inspired-tool-registry-20261010.md):

- Declaration-as-registration: every tool is a :class:`ToolSpec` registered
  through :meth:`ToolRegistry.register`; manifest, OpenAI defs and dispatch
  all derive from that single source of truth.
- Cross-toolset shadowing is rejected by default; replacing an existing tool
  requires an explicit ``override=True`` opt-in (two keys: caller declares,
  registry accepts).
- ``check_fn`` availability probes go through a TTL cache with a transient
  failure grace window, so a flapping probe cannot silently strip a tool
  mid-session, and a real outage is still honored after the grace expires.
- args/runtime boundary: handlers receive ``(args, **runtime)`` where
  ``args`` is model-provided JSON and ``runtime`` (``data_dir``, ``emit``,
  ...) is injected by :class:`ToolRuntime`. Runtime values never appear in
  the schema, so the model cannot forge them.

Deliberately NOT adopted: AST-based import discovery and a mutable
process-global singleton. Sora assembles explicitly (frozen onedir exe,
deterministic startup), so ``build_default_registry()`` is the bootstrap.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import threading
import time as time_mod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from sora.application.conversation import ConversationStore, ToolOpState

logger = logging.getLogger(__name__)

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]
ToolHandler = Callable[..., Awaitable[Any]]
CheckFn = Callable[[], bool]

# Availability probe caching (Hermes tools/registry.py:216-224). Two tables,
# because the lifetimes differ: the verdict cache pins a result for the TTL,
# while the last-good timestamp only decides whether a fresh failure inside
# the grace window is treated as a flake (and deliberately NOT cached, so the
# next call re-probes instead of pinning an optimistic verdict).
_CHECK_FN_TTL_S = 30.0
_CHECK_FN_FAILURE_GRACE_S = 60.0


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Full metadata for one registered tool (Hermes ``ToolEntry``)."""

    name: str
    toolset: str
    description: str
    parameters: dict[str, Any]
    handler: ToolHandler
    risk: str = "low"
    requires_approval: bool = False
    check_fn: CheckFn | None = None
    # Per-tool execution deadline. None means the runtime default; a tool that
    # shells out or does network work declares its own so a slow read does not
    # become the runtime's generic "unknown".
    timeout_s: float | None = None
    # Optional binding to a SkillGrowthStore capability *name*. When set, the
    # tool is only visible to the model while that capability is enabled
    # (spec capability-skill-growth-v1: Tool Runtime owns real availability;
    # fail-closed -- an unregistered capability hides the tool). Sync
    # ``check_fn`` stays the right place for process-level probes; async
    # capability state is consulted by ToolRuntime, which owns the store.
    capability: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("tool name must be non-empty")
        if not self.toolset.strip():
            raise ValueError("tool toolset must be non-empty")
        if self.risk not in {"low", "medium", "high"}:
            raise ValueError(f"invalid tool risk: {self.risk}")

    def manifest_entry(self) -> dict[str, Any]:
        entry = {
            "name": self.name,
            "toolset": self.toolset,
            "risk": self.risk,
            "requires_approval": self.requires_approval,
            "description": self.description,
            "parameters": self.parameters,
        }
        if self.capability is not None:
            entry["capability"] = self.capability
        return entry


class _AvailabilityCache:
    """TTL cache + transient-failure grace for ``check_fn`` probes.

    Exceptions are treated exactly like ``False`` (probe authors need no
    defensive try/except), and every honored failure logs a warning: a tool
    disappearing silently is the hardest failure to diagnose.
    """

    def __init__(self, clock: Callable[[], float] = time_mod.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: dict[CheckFn, tuple[float, bool]] = {}
        self._last_good: dict[CheckFn, float] = {}

    def available(self, fn: CheckFn) -> bool:
        now = self._clock()
        with self._lock:
            cached = self._cache.get(fn)
            if cached is not None and now - cached[0] < _CHECK_FN_TTL_S:
                return cached[1]
        try:
            value = bool(fn())
        except Exception:  # noqa: BLE001 - probe failures are unavailability
            logger.warning("tool availability probe raised; treating as unavailable")
            value = False
        with self._lock:
            if value:
                self._last_good[fn] = now
                self._cache[fn] = (now, True)
                return True
            last_good = self._last_good.get(fn)
            if last_good is not None and now - last_good < _CHECK_FN_FAILURE_GRACE_S:
                # Recent success -> flake. Serve last-good True and do NOT
                # cache it, so the next call re-probes.
                logger.warning(
                    "tool availability probe failed within %.0fs of last success; "
                    "treating as transient and keeping tool available",
                    _CHECK_FN_FAILURE_GRACE_S,
                )
                return True
            logger.warning("tool availability probe failed; tool hidden this turn")
            self._cache[fn] = (now, False)
            return False

    def invalidate(self) -> None:
        with self._lock:
            self._cache.clear()
            self._last_good.clear()


@dataclass(frozen=True, slots=True)
class ToolsetSpec:
    """Pure-data visibility grouping (Hermes ``toolsets.py``)."""

    name: str
    description: str
    tools: tuple[str, ...] = ()
    includes: tuple[str, ...] = ()


class ToolRegistry:
    """Name -> ToolSpec dictionary with conflict policy and visibility.

    Existence (register), visibility (toolsets + check_fn) and execution
    (dispatch) are three separate concerns; each is owned by exactly one
    method here.
    """

    def __init__(self, *, clock: Callable[[], float] = time_mod.monotonic) -> None:
        self._lock = threading.Lock()
        self._tools: dict[str, ToolSpec] = {}
        self._toolsets: dict[str, ToolsetSpec] = {}
        self._availability = _AvailabilityCache(clock=clock)
        self._generation = 0

    @property
    def generation(self) -> int:
        """Bumped on every mutation so callers can memoize derived views."""
        return self._generation

    def register_toolset(self, spec: ToolsetSpec) -> None:
        with self._lock:
            self._toolsets[spec.name] = spec
            self._generation += 1

    def register(self, spec: ToolSpec, *, override: bool = False) -> bool:
        """Register a tool. Returns False when a cross-toolset shadow was rejected.

        Same name + same toolset replaces silently (refresh path). Same name +
        different toolset is rejected unless ``override=True`` -- a startup-time
        naming mistake must not crash the process, but it must not win either.
        """
        with self._lock:
            existing = self._tools.get(spec.name)
            if existing is not None and existing.toolset != spec.toolset:
                if not override:
                    logger.error(
                        "tool registration REJECTED: %r (toolset %r) would shadow "
                        "existing tool from toolset %r",
                        spec.name,
                        spec.toolset,
                        existing.toolset,
                    )
                    return False
                logger.info(
                    "tool %r: toolset %r overriding %r (override=True opt-in)",
                    spec.name,
                    spec.toolset,
                    existing.toolset,
                )
            self._tools[spec.name] = spec
            self._generation += 1
            return True

    def deregister(self, name: str) -> bool:
        with self._lock:
            removed = self._tools.pop(name, None) is not None
            if removed:
                self._generation += 1
            return removed

    def get(self, name: str) -> ToolSpec | None:
        with self._lock:
            return self._tools.get(name)

    def names(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._tools))

    def resolve_toolset(self, name: str) -> tuple[str, ...]:
        """Expand ``includes`` recursively; cycles degrade to [] instead of raising.

        The visited set is shared across sibling includes so diamond
        dependencies resolve once (Hermes toolsets.py:752-798).
        """
        return tuple(sorted(self._resolve_toolset(name, set())))

    def _resolve_toolset(self, name: str, visited: set[str]) -> set[str]:
        if name in visited:
            return set()
        visited.add(name)
        with self._lock:
            spec = self._toolsets.get(name)
        if spec is None:
            logger.error("unknown toolset %r resolved to empty", name)
            return set()
        tools = set(spec.tools)
        for included in spec.includes:
            tools |= self._resolve_toolset(included, visited)
        return tools

    def visible_names(self, *, toolsets: tuple[str, ...] | None = None) -> tuple[str, ...]:
        """Registered names that pass toolset membership and availability probes."""
        with self._lock:
            entries = list(self._tools.values())
        allowed: set[str] | None = None
        if toolsets is not None:
            allowed = set()
            for ts in toolsets:
                allowed.update(self.resolve_toolset(ts))
        out: list[str] = []
        # One probe per distinct check_fn per call, mirroring Hermes
        # get_definitions()'s check_results memo.
        probe_results: dict[CheckFn, bool] = {}
        for entry in sorted(entries, key=lambda spec: spec.name):
            if allowed is not None and entry.name not in allowed:
                continue
            if entry.check_fn is not None:
                if entry.check_fn not in probe_results:
                    probe_results[entry.check_fn] = self._availability.available(
                        entry.check_fn
                    )
                if not probe_results[entry.check_fn]:
                    continue
            out.append(entry.name)
        return tuple(out)

    def manifest(self, *, toolsets: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        return [
            self._tools[name].manifest_entry() for name in self.visible_names(toolsets=toolsets)
        ]

    def openai_tool_defs(self, *, toolsets: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        """Manifest in OpenAI function-calling ``tools`` format."""
        return [
            {
                "type": "function",
                "function": {
                    # Registered name wins over any "name" inside parameters;
                    # schema and identity can never diverge (Hermes
                    # registry.py:687-722).
                    "name": t["name"],
                    "description": (
                        f"{t['description']}（风险等级 {t['risk']}；"
                        + ("需用户批准" if t["requires_approval"] else "自动执行")
                        + "）"
                    ),
                    "parameters": t["parameters"],
                },
            }
            for t in self.manifest(toolsets=toolsets)
        ]

    def invalidate_availability(self) -> None:
        self._availability.invalidate()

    async def dispatch(self, name: str, args: dict[str, Any], **runtime: Any) -> Any:
        """Execute a handler by name.

        ``args`` is model-provided; ``runtime`` is caller-injected and never
        part of the schema. Unknown tools raise ``ValueError`` so the existing
        failure recording path keeps its message shape.
        """
        spec = self.get(name)
        if spec is None:
            raise ValueError(f"unknown tool {name}")
        return await spec.handler(args, **runtime)


# ---------------------------------------------------------------------------
# Built-in tools: each handler is a module-level coroutine taking
# (args, **runtime). Runtime keys: data_dir (Path), emit (EmitFn).
# ---------------------------------------------------------------------------


async def _notify_tool(args: dict[str, Any], **runtime: Any) -> Any:
    title = str(args.get("title", "早空"))
    body = str(args.get("body", ""))
    # Shell may surface this; Core records a local notification log.
    data_dir: Path = runtime["data_dir"]
    path = data_dir / "notifications.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"title": title, "body": body}, ensure_ascii=False) + "\n")
    return {"logged": True}


async def _open_link_tool(args: dict[str, Any], **runtime: Any) -> Any:
    url = str(args.get("url", ""))
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("only http(s) links allowed")
    # Do not auto-navigate in headless CI; emit event for shell.
    emit: EmitFn = runtime["emit"]
    await emit("shell.open_url", {"url": url})
    return {"queued": True, "url": url}


async def _save_note_tool(args: dict[str, Any], **runtime: Any) -> Any:
    text = str(args.get("text", ""))
    key = str(args.get("idempotency_key", "")) or str(uuid4())
    data_dir: Path = runtime["data_dir"]
    notes = data_dir / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    p = notes / f"{key}.json"
    p.write_text(
        json.dumps({"text": text, "idempotency_key": key}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"path": str(p)}


def _skill_view_tool(args: dict[str, Any], **runtime: Any) -> Any:
    # H5 skills: bodies on demand. The store is injected by ToolRuntime
    # (skill-system §1.2); without one the tool fails softly.
    from sora.capability.skill_files import _skill_view_tool as _view

    return _view(args, **runtime)


def _skill_write_tool(args: dict[str, Any], **runtime: Any) -> Any:
    from sora.capability.skill_files import _skill_write_tool as _write

    return _write(args, **runtime)


# 链式召回（super-agent borrowings §Inline & Spill）：上下文只内联短引文与
# assertion:{id}，完整内容、出处与修正链留在库里，模型按 ID 逐跳展开。
# 单次只展开一个 ID，每一跳的体量有界；超预算的截断由 P0-2 的工具结果预算
# 在提示层兜底，这里不再重复一套尺寸计算。
_MEMORY_EXPAND_SOURCE_CONTENT_CHARS = 400
_MEMORY_EXPAND_MAX_SOURCES = 6
_MEMORY_EXPAND_MAX_PREVIOUS = 8
_MEMORY_EXPAND_QUERY_LIMIT = 3
_MEMORY_EXPAND_ASSERTION_FIELDS = (
    "id",
    "subject",
    "predicate",
    "object",
    "status",
    "confidence",
    "created_at",
    "updated_at",
    "superseded_by",
)


async def _memory_expand_tool(args: dict[str, Any], **runtime: Any) -> Any:
    memory = runtime.get("memory")
    if memory is None:
        raise RuntimeError("memory read is not wired into the tool runtime")
    # `or ""` 同时覆盖键缺失与显式 null：str(None) 会变成字面量 "None"，
    # 让一次合法的发现式调用被参数门误判。
    fact_id = str(args.get("fact_id") or "").strip().removeprefix("assertion:").strip()
    query = str(args.get("query") or "").strip()
    if bool(fact_id) == bool(query):
        raise ValueError("provide exactly one of fact_id or query")

    async def _expansion(target_id: str) -> dict[str, Any]:
        detail = await memory.explain(target_id)
        if detail is None:
            # 库里没有这个 ID（不存在、已被删除或已遗忘）是一次正常的空读，
            # 交给模型在对话里如实回应，不当作工具错误。
            return {"found": False, "fact_id": target_id}
        row = detail["assertion"]
        importance = detail["importance"]
        sources = detail["sources"][:_MEMORY_EXPAND_MAX_SOURCES]
        previous = detail["previous_versions"][:_MEMORY_EXPAND_MAX_PREVIOUS]
        rendered_sources = []
        for source in sources:
            content = str(source.get("content") or "")
            rendered_sources.append(
                {
                    # 不与 assertion 的 `id` 同名：这个值只能用来读证据，
                    # 传回 fact_id 只会得到 found=false。
                    "evidence_id": source.get("id"),
                    "kind": source.get("kind"),
                    "source": source.get("source"),
                    "occurred_at": source.get("occurred_at"),
                    "content": content[:_MEMORY_EXPAND_SOURCE_CONTENT_CHARS],
                    "content_truncated": len(content) > _MEMORY_EXPAND_SOURCE_CONTENT_CHARS,
                }
            )
        return {
            "found": True,
            "assertion": {field: row.get(field) for field in _MEMORY_EXPAND_ASSERTION_FIELDS},
            "importance": (
                {"level": importance["level"], "basis": importance["basis"]}
                if importance is not None
                else None
            ),
            "epistemic_kind": detail["epistemic_kind"],
            "sources": rendered_sources,
            "sources_hidden": max(0, len(detail["sources"]) - _MEMORY_EXPAND_MAX_SOURCES),
            # previous_versions 是本条取代掉的旧版本（superseded_by 指向本行），
            # 不含「取代本条的新版本」——后者在同一条 assertion 的 superseded_by
            # 字段里。描述照这个语义写，否则模型会把它当成时间上更晚的一代。
            "previous_versions": [
                {
                    "id": revision.get("id"),
                    "predicate": revision.get("predicate"),
                    "object": revision.get("object"),
                    "status": revision.get("status"),
                    "created_at": revision.get("created_at"),
                }
                for revision in previous
            ],
            "previous_versions_hidden": max(
                0, len(detail["previous_versions"]) - _MEMORY_EXPAND_MAX_PREVIOUS
            ),
        }

    if fact_id:
        return await _expansion(fact_id)
    # 发现入口：模型上下文里只有短引文，完整记录从这里按查询词取出。
    # 结果里的 assertion.id / superseded_by / previous_versions[].id 就是
    # 下一跳的输入，因此提示词不需要携带任何 id。
    # ephemeral：工具是只读消费者，不写 trace 行、不递增检索强度——
    # 否则「模型展开得越多，这条记忆排得越高」会成为一个自强化回路。
    matches = await memory.search_active(
        query, limit=_MEMORY_EXPAND_QUERY_LIMIT, trace_mode="ephemeral"
    )
    if not matches:
        return {"found": False, "query": query}
    # 每个 _expansion 内部是 1 次主表 + 3 次从表查询，串行展开 3 条就是约 12 次
    # 往返，全部挤在 ToolRuntime 的 timeout_s 里。用 gather 让这几条并发走完：
    # 它们是互不依赖的只读查询，串行只是白等。
    results = await asyncio.gather(*[_expansion(match.id) for match in matches])
    return {"found": True, "query": query, "results": list(results)}


_BUILTIN_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="notify",
        toolset="core",
        risk="low",
        requires_approval=False,
        description="写入本地通知日志，壳可展示",
        parameters={
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "通知标题"},
                "body": {"type": "string", "description": "通知正文"},
            },
            "required": ["title", "body"],
        },
        handler=_notify_tool,
    ),
    ToolSpec(
        name="open_link",
        toolset="core",
        risk="medium",
        requires_approval=True,
        description="请求壳打开 http(s) 链接（需批准）",
        parameters={
            "type": "object",
            "properties": {"url": {"type": "string", "description": "要打开的 http(s) 链接"}},
            "required": ["url"],
        },
        handler=_open_link_tool,
    ),
    ToolSpec(
        name="save_note",
        toolset="core",
        risk="low",
        requires_approval=True,
        description="在应用数据目录写入笔记（幂等键）",
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "笔记内容"},
                "idempotency_key": {"type": "string", "description": "可选幂等键"},
            },
            "required": ["text"],
        },
        handler=_save_note_tool,
    ),
    ToolSpec(
        name="memory_expand",
        toolset="core",
        risk="low",
        requires_approval=False,
        description=(
            "深挖一条记忆的完整记录：出处证据、被本条取代的旧版本（previous_versions），"
            "以及本条被哪一条取代（assertion.superseded_by）。给 query 时按查询词找最"
            "相关的事实；给 fact_id（形如 assertion:xxx，也可只写 xxx）时展开指定的一代；"
            "结果里的 assertion.id / superseded_by / previous_versions[].id 可以继续按"
            "fact_id 逐跳追查。找不到时 found=false。只读，无副作用"
        ),
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "查询词，例如话题或对象名"},
                "fact_id": {
                    "type": "string",
                    "description": (
                        "记忆标识，取自上一跳结果的 assertion.id、superseded_by 或 "
                        "previous_versions[].id（证据的 evidence_id 不能用在这里）"
                    ),
                },
            },
            # 两者必须给且只给一个：schema 里不表达这条约束时，模型会发出空参数
            # 或两个都给，handler 抛 ValueError，整次调用变成一次工具失败。
            "anyOf": [{"required": ["query"]}, {"required": ["fact_id"]}],
        },
        handler=_memory_expand_tool,
    ),
    ToolSpec(
        name="skill_view",
        toolset="skills",
        risk="low",
        requires_approval=False,
        description="读取一个技能的具体做法（正文）；只读，不产生副作用",
        parameters={
            "type": "object",
            "properties": {
                "skill_id": {"type": "string", "description": "技能 id（索引行首的标识）"}
            },
            "required": ["skill_id"],
        },
        handler=_skill_view_tool,
    ),
    ToolSpec(
        name="skill_write",
        toolset="skills",
        risk="medium",
        requires_approval=True,
        description="学习/保存一个技能到本地（写盘，需用户批准）",
        parameters={
            "type": "object",
            "properties": {
                "skill_id": {
                    "type": "string",
                    "description": "技能 id，小写字母/数字/-/_，1-64 位",
                },
                "name": {"type": "string", "description": "技能名称"},
                "description": {"type": "string", "description": "一行描述（进索引）"},
                "content": {"type": "string", "description": "技能正文：具体做法"},
            },
            "required": ["skill_id", "content"],
        },
        handler=_skill_write_tool,
    ),
)

_BUILTIN_TOOLSETS: tuple[ToolsetSpec, ...] = (
    ToolsetSpec(
        name="core",
        description="桌面陪伴核心工具：通知、开链接、笔记、记忆展开",
        tools=("notify", "open_link", "save_note", "memory_expand"),
    ),
    # H5 skills: her operational knowledge (SKILL.md files under the data
    # root). Progressive disclosure -- the prompt carries only the index;
    # bodies are read through skill_view on demand (skill-system §1.2).
    ToolsetSpec(
        name="skills",
        description="技能读取与学习：查看/保存她的日常流程",
        tools=("skill_view", "skill_write"),
    ),
)


def build_default_registry() -> ToolRegistry:
    """Explicit bootstrap (no import-time discovery): assemble the built-ins."""
    registry = ToolRegistry()
    for toolset in _BUILTIN_TOOLSETS:
        registry.register_toolset(toolset)
    for spec in _BUILTIN_SPECS:
        registry.register(spec)
    return registry


DEFAULT_TOOL_REGISTRY = build_default_registry()

# Backwards-compatible views derived from the registry (single source of truth).
RISKY_TOOLS = frozenset(
    spec.name for spec in _BUILTIN_SPECS if spec.requires_approval
)
AUTO_TOOLS = frozenset(spec.name for spec in _BUILTIN_SPECS if not spec.requires_approval)


@dataclass
class PendingApproval:
    operation_id: str
    name: str
    args: dict[str, Any]
    idempotency_key: str
    expires_at: float
    run_id: str | None = None


def _hash_args(args: dict[str, Any]) -> str:
    raw = json.dumps(args, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ToolRuntime:
    def __init__(
        self,
        store: ConversationStore,
        emit: EmitFn,
        *,
        data_dir: Path,
        approval_ttl_s: float = 300.0,
        timeout_s: float = 10.0,
        registry: ToolRegistry | None = None,
        skills: Any | None = None,
        skill_store: Any | None = None,
        memory: Any | None = None,
    ) -> None:
        self._store = store
        self._emit = emit
        self._data_dir = data_dir
        self._approval_ttl_s = approval_ttl_s
        self._timeout_s = timeout_s
        self._registry = registry or DEFAULT_TOOL_REGISTRY
        # SkillGrowthStore (typed Any to avoid an import cycle); when present,
        # tools declaring ``capability=`` are hidden from the model unless the
        # capability row is enabled. This is what makes "能力成长" real: the
        # model cannot see (and therefore cannot claim) a gated tool before
        # its capability is registered and enabled.
        self._skills = skills
        # SkillFileStore (H5): file-backed operational knowledge. Injected as
        # runtime context for skill_view/skill_write -- the model never holds
        # the store itself, only validated ids.
        self._skill_store = skill_store
        # CognitionStore（链式召回）：memory_expand 的只读后端。与 skill_store
        # 同一注入纪律——模型只带 id，不持有 store，读什么由 store 决定。
        self._memory = memory
        self._pending: dict[str, PendingApproval] = {}
        self._operation_lock = asyncio.Lock()
        # Last capability-gate reading, published for the SYNCHRONOUS diagnostic
        # surfaces (capability catalog -> `capabilities.list` -> settings panel).
        # The gate itself is async because it queries SkillGrowthStore; the
        # catalog protocol is sync by design ("the catalog never learns what a
        # tool is"), so the two cannot meet and the adapter used to read the raw
        # registry instead -- reporting capability-gated tools as visible while
        # the model could not see them. `visible_manifest()` refreshes this, so
        # the snapshot always describes the turn just assembled.
        self._hidden_by_capability: frozenset[str] = frozenset()

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    def hidden_tool_names(self) -> frozenset[str]:
        """Capability-gated tool names from the most recent visibility read.

        Empty before the first turn: "not yet computed" is deliberately not
        the same as "nothing is hidden", and callers that need the truth must
        await ``visible_manifest()`` (or :meth:`refresh_visibility`) first.
        """
        return self._hidden_by_capability

    async def refresh_visibility(self) -> frozenset[str]:
        """Recompute and publish the capability-gate reading without building
        the manifest. Startup calls this so the diagnostic surface is truthful
        before any turn has run."""
        self._hidden_by_capability = frozenset(await self._capability_hidden_names())
        return self._hidden_by_capability

    async def _capability_hidden_names(self) -> set[str]:
        """Names of tools whose declared capability is missing or not enabled."""
        if self._skills is None:
            return set()
        hidden: set[str] = set()
        for name in self._registry.names():
            spec = self._registry.get(name)
            if spec is None or spec.capability is None:
                continue
            try:
                enabled = await self._skills.capability_enabled(spec.capability)
            except Exception:  # noqa: BLE001
                # Fail-closed: an unreadable capability state hides the tool
                # rather than exposing an unverified ability.
                logger.warning(
                    "capability state unreadable for tool %r; hiding it this turn", name
                )
                enabled = False
            if not enabled:
                hidden.add(name)
        return hidden

    async def visible_manifest(self) -> list[dict[str, Any]]:
        """Registry manifest minus capability-gated tools that are not enabled."""
        hidden = await self.refresh_visibility()
        return [t for t in self._registry.manifest() if t["name"] not in hidden]

    async def visible_openai_tool_defs(self) -> list[dict[str, Any]]:
        """OpenAI-format defs the model is allowed to see this turn."""
        hidden = await self.refresh_visibility()
        return [
            d for d in self._registry.openai_tool_defs() if d["function"]["name"] not in hidden
        ]

    def openai_tool_defs_sync(self) -> list[dict[str, Any]]:
        """可见工具定义，按最近一次可见性读数过滤（同步）。

        provider 会话在建连那一刻就要一份声明，那时没有 await 的机会。这里读的是
        ｜``refresh_visibility`` 发布的读数：装配期与每个回合都会刷新，所以它描述
        的是当前的可见性，不是构造时的快照。读数为空表示「还没算过」，此时返回未
        过滤的清单——把「没算过」当成「全都隐藏」会让语音回合一个工具都看不到。
        """

        hidden = self._hidden_by_capability
        defs = self._registry.openai_tool_defs()
        if not hidden:
            return defs
        return [item for item in defs if item["function"]["name"] not in hidden]

    @contextlib.asynccontextmanager
    async def memory_boundary(self):
        """Finish in-flight tools, revoke proposals, then hold off new operations."""
        async with self._operation_lock:
            for oid in list(self._pending):
                self._pending.pop(oid)
                await self._store.finish_tool_operation(
                    oid, state=ToolOpState.CANCELLED.value, error="memory context reset"
                )
                await self._emit(
                    "tool.result",
                    {"operation_id": oid, "state": "cancelled", "reason": "memory_context_reset"},
                )
            yield

    def _requires_approval(self, name: str) -> bool:
        spec = self._registry.get(name)
        return spec is not None and spec.requires_approval

    async def propose(
        self,
        *,
        name: str,
        args: dict[str, Any],
        idempotency_key: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        async with self._operation_lock:
            return await self._propose(
                name=name, args=args, idempotency_key=idempotency_key, run_id=run_id
            )

    async def _propose(
        self,
        *,
        name: str,
        args: dict[str, Any],
        idempotency_key: str | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        # 新提案进来时先收走过期的那些：没人来读清单的会话里，它们也会一直留着。
        self._retire_expired(time_mod.time())
        key = idempotency_key or str(uuid4())
        op_id = str(uuid4())
        args_hash = _hash_args(args)
        needs_approval = self._requires_approval(name)
        initial = ToolOpState.PROPOSED.value if needs_approval else ToolOpState.RUNNING.value
        claimed_id, state, is_new = await self._store.claim_tool_operation(
            operation_id=op_id,
            run_id=run_id,
            name=name,
            args_hash=args_hash,
            idempotency_key=key,
            initial_state=initial,
        )
        if not is_new:
            # 重放要指回真正执行过的那一条：给一个新 uuid 会让 approve 打空。
            return {
                "operation_id": claimed_id,
                "name": name,
                "state": state,
                "duplicate": True,
                "requires_approval": needs_approval,
            }
        if self._registry.get(name) is None:
            await self._store.finish_tool_operation(
                op_id, state=ToolOpState.FAILED.value, error=f"unknown tool {name}"
            )
            return {
                "operation_id": op_id,
                "name": name,
                "state": ToolOpState.FAILED.value,
                "duplicate": False,
                "requires_approval": False,
                "error": f"unknown tool {name}",
            }
        if not needs_approval:
            result = await self._execute(op_id, name, args, run_id=run_id)
            return {
                "operation_id": op_id,
                "name": name,
                "state": result["state"],
                "duplicate": False,
                "requires_approval": False,
                "result": result,
            }
        self._pending[op_id] = PendingApproval(
            operation_id=op_id,
            name=name,
            args=args,
            idempotency_key=key,
            expires_at=time_mod.time() + self._approval_ttl_s,
            run_id=run_id,
        )
        # cross-turn memory: the model must know it asked for approval
        await self._record(run_id, "tool_proposal", {"name": name, "args": args})
        await self._emit(
            "tool.approval_required",
            {
                "operation_id": op_id,
                "name": name,
                "args": args,
                "idempotency_key": key,
                "expires_in_s": self._approval_ttl_s,
            },
        )
        return {
            "operation_id": op_id,
            "name": name,
            "state": ToolOpState.PROPOSED.value,
            "duplicate": False,
            "requires_approval": True,
            "idempotency_key": key,
        }

    def _retire_expired(self, now: float) -> None:
        """把过期的提案从待批准表里收走：它们已经不可能被回答，留着只占内存。"""

        for oid in [oid for oid, pend in self._pending.items() if pend.expires_at < now]:
            self._pending.pop(oid, None)

    def pending_approvals(self) -> list[dict[str, Any]]:
        """把还在等人回答的提案读出来。

        `self._pending` 的投影：过期的条目已经不是「待批准」，回答它只会得到
        expired，所以读的时候顺手把它们收走，再列出剩下的。待批准属于运行时，
        不属于某一条连接——发起回合的窗口和正在看的窗口可能是两扇。
        """

        now = time_mod.time()
        self._retire_expired(now)
        return [
            {
                "operation_id": pend.operation_id,
                "name": pend.name,
                "args": pend.args,
                "expires_in_s": max(0.0, round(pend.expires_at - now, 1)),
            }
            for pend in self._pending.values()
            if pend.expires_at >= now
        ]

    async def approve(self, operation_id: str) -> dict[str, Any]:
        async with self._operation_lock:
            return await self._approve(operation_id)

    async def _approve(self, operation_id: str) -> dict[str, Any]:
        pend = self._pending.get(operation_id)
        if pend is None:
            return {"operation_id": operation_id, "state": "unknown", "error": "not pending"}
        if time_mod.time() > pend.expires_at:
            self._pending.pop(operation_id, None)
            await self._store.finish_tool_operation(
                operation_id, state=ToolOpState.FAILED.value, error="approval expired"
            )
            return {"operation_id": operation_id, "state": "failed", "error": "approval expired"}
        self._pending.pop(operation_id, None)
        return await self._execute(operation_id, pend.name, pend.args, run_id=pend.run_id)

    async def reject(self, operation_id: str) -> dict[str, Any]:
        async with self._operation_lock:
            return await self._reject(operation_id)

    async def _reject(self, operation_id: str) -> dict[str, Any]:
        pend = self._pending.pop(operation_id, None)
        if pend is None:
            return {"operation_id": operation_id, "state": "unknown"}
        await self._store.finish_tool_operation(
            operation_id, state=ToolOpState.CANCELLED.value, error="user rejected"
        )
        await self._record(
            pend.run_id, "tool_result", {"name": pend.name, "state": "cancelled", "rejected": True}
        )
        await self._emit(
            "tool.result",
            {"operation_id": operation_id, "state": "cancelled", "rejected": True},
        )
        return {"operation_id": operation_id, "state": "cancelled", "rejected": True}

    async def _record(self, run_id: str | None, kind: str, payload: dict[str, Any]) -> None:
        """Persist tool history as interaction evidence (next-turn model awareness).

        Evidence is conversation-scoped (NOT NULL column): without a resolvable
        run there is nothing to attribute, so skip instead of writing orphans.
        """
        conv = None
        if run_id:
            with contextlib.suppress(Exception):
                run = await self._store.get_run(run_id)
                conv = run.conversation_id if run else None
        if conv is None:
            return
        with contextlib.suppress(Exception):
            await self._store.insert_evidence(
                conversation_id=conv,
                run_id=run_id,
                kind=kind,
                source="tool_runtime",
                content=json.dumps(payload, ensure_ascii=False),
            )

    async def _execute(
        self,
        operation_id: str,
        name: str,
        args: dict[str, Any],
        *,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        spec = self._registry.get(name)
        deadline = self._timeout_s
        if spec is not None and spec.timeout_s is not None:
            deadline = spec.timeout_s
        try:
            result = await asyncio.wait_for(self._run_tool(name, args), timeout=deadline)
        except TimeoutError:
            # 超时不是失败：这次调用可能已经生效，只是我们没等到答复。
            # 记成 unknown，调用方与模型都不会把「不确定」当成「没做成」。
            await self._store.finish_tool_operation(
                operation_id, state=ToolOpState.UNKNOWN.value, error="timeout"
            )
            out = {"state": "unknown", "error": "timeout"}
            await self._emit("tool.result", {"operation_id": operation_id, **out})
            await self._record(
                run_id, "tool_result", {"name": name, "state": "unknown", "error": "timeout"}
            )
            return out
        except Exception as exc:  # noqa: BLE001
            await self._store.finish_tool_operation(
                operation_id, state=ToolOpState.FAILED.value, error=str(exc)
            )
            out = {"state": "failed", "error": str(exc)}
            await self._emit("tool.result", {"operation_id": operation_id, **out})
            await self._record(
                run_id, "tool_result", {"name": name, "state": "failed", "error": str(exc)}
            )
            return out
        await self._store.finish_tool_operation(operation_id, state=ToolOpState.SUCCEEDED.value)
        out = {"state": "succeeded", "result": result}
        await self._emit("tool.result", {"operation_id": operation_id, **out})
        await self._record(
            run_id,
            "tool_result",
            {"name": name, "args": args, "state": "succeeded", "result": result},
        )
        return out

    async def _run_tool(self, name: str, args: dict[str, Any]) -> Any:
        # args (model-provided) stay separate from runtime (injected) kwargs;
        # the boundary is structural, not validated.
        runtime: dict[str, Any] = {
            "data_dir": self._data_dir,
            "emit": self._emit,
            # 批准状态属于运行时，不属于模型参数：一个需要批准的工具只有在
            # propose/approve 走完之后才会执行到这里，所以这里能声明 "granted"。
            # 直接 registry.dispatch 的调用方拿不到这个键，需要批准的动作因此
            # 不会被静默执行。
            "tool_approval": "granted" if self._requires_approval(name) else "not_required",
        }
        if self._skill_store is not None:
            # Skill tools read the store through the runtime namespace, not
            # model args -- the model cannot point a skill read at an
            # arbitrary path, only at an id the store validates.
            runtime["skill_store"] = self._skill_store
        if self._skills is not None:
            # The competence ledger is injected for the same reason and under
            # the same boundary as the file store: skill_write bridges the two
            # (SkillFileStore -> capabilities), and that write must not be
            # reachable from model-supplied arguments. Injected only when the
            # runtime actually owns one, so a caller that wired no ledger keeps
            # the old argument shape instead of seeing a phantom key.
            runtime["skills"] = self._skills
        if self._memory is not None:
            runtime["memory"] = self._memory
        return await self._registry.dispatch(name, args, **runtime)


def list_tool_manifest(registry: ToolRegistry | None = None) -> list[dict[str, Any]]:
    return (registry or DEFAULT_TOOL_REGISTRY).manifest()


def openai_tool_defs(registry: ToolRegistry | None = None) -> list[dict[str, Any]]:
    """Manifest in OpenAI function-calling `tools` format."""
    return (registry or DEFAULT_TOOL_REGISTRY).openai_tool_defs()
