from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

from sora.application.conversation import ConversationStore, ToolOpState

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]

# Tools that require explicit user approval before side effects.
RISKY_TOOLS = frozenset({"open_link", "save_note"})
AUTO_TOOLS = frozenset({"notify"})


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
    ) -> None:
        self._store = store
        self._emit = emit
        self._data_dir = data_dir
        self._approval_ttl_s = approval_ttl_s
        self._timeout_s = timeout_s
        self._pending: dict[str, PendingApproval] = {}
        self._operation_lock = asyncio.Lock()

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
        key = idempotency_key or str(uuid4())
        op_id = str(uuid4())
        args_hash = _hash_args(args)
        needs_approval = name in RISKY_TOOLS
        initial = ToolOpState.PROPOSED.value if needs_approval else ToolOpState.RUNNING.value
        state, is_new = await self._store.claim_tool_operation(
            operation_id=op_id,
            run_id=run_id,
            name=name,
            args_hash=args_hash,
            idempotency_key=key,
            initial_state=initial,
        )
        if not is_new:
            return {
                "operation_id": op_id,
                "name": name,
                "state": state,
                "duplicate": True,
                "requires_approval": name in RISKY_TOOLS,
            }
        if name in AUTO_TOOLS:
            result = await self._execute(op_id, name, args, run_id=run_id)
            return {
                "operation_id": op_id,
                "name": name,
                "state": result["state"],
                "duplicate": False,
                "requires_approval": False,
                "result": result,
            }
        if name not in RISKY_TOOLS:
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
        import time

        self._pending[op_id] = PendingApproval(
            operation_id=op_id,
            name=name,
            args=args,
            idempotency_key=key,
            expires_at=time.time() + self._approval_ttl_s,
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

    async def approve(self, operation_id: str) -> dict[str, Any]:
        async with self._operation_lock:
            return await self._approve(operation_id)

    async def _approve(self, operation_id: str) -> dict[str, Any]:
        pend = self._pending.get(operation_id)
        if pend is None:
            return {"operation_id": operation_id, "state": "unknown", "error": "not pending"}
        import time

        if time.time() > pend.expires_at:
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
        try:
            result = await asyncio.wait_for(self._run_tool(name, args), timeout=self._timeout_s)
        except TimeoutError:
            await self._store.finish_tool_operation(
                operation_id, state=ToolOpState.FAILED.value, error="timeout"
            )
            out = {"state": "failed", "error": "timeout"}
            await self._emit("tool.result", {"operation_id": operation_id, **out})
            await self._record(
                run_id, "tool_result", {"name": name, "state": "failed", "error": "timeout"}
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
        if name == "notify":
            title = str(args.get("title", "早空"))
            body = str(args.get("body", ""))
            # Shell may surface this; Core records a local notification log.
            path = self._data_dir / "notifications.log"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"title": title, "body": body}, ensure_ascii=False) + "\n")
            return {"logged": True}
        if name == "open_link":
            url = str(args.get("url", ""))
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"}:
                raise ValueError("only http(s) links allowed")
            # Do not auto-navigate in headless CI; emit event for shell.
            await self._emit("shell.open_url", {"url": url})
            return {"queued": True, "url": url}
        if name == "save_note":
            text = str(args.get("text", ""))
            key = str(args.get("idempotency_key", "")) or str(uuid4())
            notes = self._data_dir / "notes"
            notes.mkdir(parents=True, exist_ok=True)
            p = notes / f"{key}.json"
            p.write_text(
                json.dumps({"text": text, "idempotency_key": key}, ensure_ascii=False),
                encoding="utf-8",
            )
            return {"path": str(p)}
        raise ValueError(f"unknown tool {name}")


def list_tool_manifest() -> list[dict[str, Any]]:
    return [
        {
            "name": "notify",
            "risk": "low",
            "requires_approval": False,
            "description": "写入本地通知日志，壳可展示",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "通知标题"},
                    "body": {"type": "string", "description": "通知正文"},
                },
                "required": ["title", "body"],
            },
        },
        {
            "name": "open_link",
            "risk": "medium",
            "requires_approval": True,
            "description": "请求壳打开 http(s) 链接（需批准）",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string", "description": "要打开的 http(s) 链接"}},
                "required": ["url"],
            },
        },
        {
            "name": "save_note",
            "risk": "low",
            "requires_approval": True,
            "description": "在应用数据目录写入笔记（幂等键）",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "笔记内容"},
                    "idempotency_key": {"type": "string", "description": "可选幂等键"},
                },
                "required": ["text"],
            },
        },
    ]


def openai_tool_defs() -> list[dict[str, Any]]:
    """Manifest in OpenAI function-calling `tools` format."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": (
                    f"{t['description']}（风险等级 {t['risk']}；"
                    + ("需用户批准" if t["requires_approval"] else "自动执行")
                    + "）"
                ),
                "parameters": t["parameters"],
            },
        }
        for t in list_tool_manifest()
    ]
