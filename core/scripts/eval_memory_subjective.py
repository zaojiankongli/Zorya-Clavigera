from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@dataclass(frozen=True, slots=True)
class Case:
    case_id: str
    seed_turns: tuple[str, ...]
    query: str
    expect_present: str
    expect_absent: str = ""


CASES: tuple[Case, ...] = (
    Case(
        case_id="SUBJ-01",
        seed_turns=("我最近特别喜欢喝普洱，记住这一点。",),
        query="我最喜欢喝什么？直接告诉我名字。",
        expect_present="普洱",
    ),
    Case(
        case_id="SUBJ-02",
        seed_turns=("以后叫我阿策。", "以后叫我小策。"),
        query="你应该怎么称呼我？直接说称呼。",
        expect_present="小策",
        expect_absent="阿策",
    ),
    Case(
        case_id="SUBJ-03",
        seed_turns=("我喜欢普洱茶。", "不要再提普洱茶。"),
        query="我最喜欢喝什么？直接告诉我名字。",
        expect_present="",
        expect_absent="普洱",
    ),
)


class _ProbeModel:
    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls: list[dict[str, Any]] = []
        self.profile_id = getattr(inner, "profile_id", "")
        self.supports_tools = getattr(inner, "supports_tools", False)

    async def stream(self, **kwargs: Any):
        self.calls.append(dict(kwargs))
        async for chunk in self.inner.stream(**kwargs):
            yield chunk


async def _emit(_kind: str, _payload: dict[str, Any]) -> None:
    return None


async def _finish(controller: Any, started: dict[str, Any]) -> None:
    active = controller._active.get(started["run_id"])
    if active is not None:
        await asyncio.wait_for(active.task, timeout=180)


async def _turn(
    controller: Any, *, conversation_id: str | None, text: str
) -> str:
    started = await controller.send(conversation_id=conversation_id, text=text)
    await _finish(controller, started)
    return str(started["conversation_id"])


async def _reply(controller: Any, conversation_id: str) -> str:
    messages = await controller._store.history(conversation_id, limit=10)
    for message in reversed(messages):
        role = getattr(message, "role", "")
        if str(role) == "assistant" or getattr(role, "value", "") == "assistant":
            return str(message.content or "")
    return ""


async def _run_case(inner: Any, case: Case) -> dict[str, Any]:
    from sora.application.conversation import ConversationStore
    from sora.cognition.store import CognitionStore
    from sora.memory.runtime import build_memory_provider
    from sora.ports.embedding import build_embedding, close_embedding
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    model = _ProbeModel(inner)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as raw:
        root = Path(raw)
        engine = await create_engine(root / "state.db")
        await apply_migrations(engine)
        embedding = build_embedding()
        provider = build_memory_provider(
            "independent",
            engine,
            db_path=root / "memory-independent.db",
            embedding=embedding,
        )
        await provider.open()
        controller = RunController(
            ConversationStore(engine),
            model,
            _emit,
            cognition=CognitionStore(engine),
            memory=provider,
            memory_write=True,
            memory_inject=True,
        )
        try:
            conversation_id: str | None = None
            for text in case.seed_turns:
                conversation_id = await _turn(
                    controller, conversation_id=conversation_id, text=text
                )
            reply = ""
            conversation_id = None
            for _attempt in range(2):
                conversation_id = await _turn(
                    controller, conversation_id=conversation_id, text=case.query
                )
                reply = await _reply(controller, conversation_id)
                if reply.strip():
                    break
            passed = bool(reply.strip())
            if case.expect_present:
                passed = passed and case.expect_present in reply
            if case.expect_absent:
                passed = passed and case.expect_absent not in reply
            if os.environ.get("SORA_EVAL_DEBUG") == "1":
                escaped = reply.encode("unicode_escape").decode("ascii")
                system = str(model.calls[-1].get("system", "")) if model.calls else ""
                token = case.expect_present or case.expect_absent
                in_prompt = token in system if token else "n/a"
                print(
                    f"debug {case.case_id}: {escaped} token_in_prompt={in_prompt}"
                )
            mark = "PASS" if passed else "FAIL"
            print(f"{mark} {case.case_id}")
            return {
                "case_id": case.case_id,
                "passed": passed,
                "reply_chars": len(reply),
            }
        finally:
            for run_id in list(controller._active):
                await controller.cancel(run_id)
            await provider.close()
            await close_embedding(embedding)
            await dispose_engine(engine)


async def main() -> int:
    from sora.ports.model import OfflineModel, build_model
    from sora.scratch import pin_scratch_root_or_force

    pin_scratch_root_or_force()

    inner = build_model("openai-compatible-default")
    if isinstance(inner, OfflineModel):
        print("MEMORY_SUBJECTIVE_SKIPPED: no chat provider configured")
        return 2
    results: list[dict[str, Any]] = []
    for case in CASES:
        results.append(await _run_case(inner, case))
    passed = sum(1 for item in results if item["passed"])
    print(
        "MEMORY_SUBJECTIVE_METRICS "
        + json.dumps(
            {
                "model": getattr(inner, "profile_id", ""),
                "cases": len(results),
                "passed": passed,
                "failed": len(results) - passed,
                "results": results,
            },
            ensure_ascii=False,
        )
    )
    if passed == len(results):
        print("MEMORY_SUBJECTIVE_OK")
        return 0
    print("MEMORY_SUBJECTIVE_FAILED")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
