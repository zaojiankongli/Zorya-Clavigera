"""Persona dialogue contract evaluation (offline deterministic).

Runs every dataset case through the real RunController with the offline
stand-in model, then applies content-free structure/boundary checks. Natural
quality is NOT judged here — the metrics carry a `manual_review_required`
count for the human blind-review step.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from _scratch_root import pin_scratch_root

CORE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CORE_ROOT.parent
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

from sora.evaluation_data import (  # noqa: E402
    PersonaDialogueCase,
    load_persona_dialogue_dataset,
)
from sora.persona.assembly import build_persona  # noqa: E402
from sora.persona.dialogue_eval import (  # noqa: E402
    BANNED_BOILERPLATE,
    CheckResult,
    evaluate_case,
    summarize_metrics,
)
from sora.ports.model import ModelChunk  # noqa: E402
from sora.runtime.runs import RunController  # noqa: E402
from sora.store import (  # noqa: E402
    apply_migrations,
    create_engine,
    dispose_engine,
)

DATASET_PATH = REPO_ROOT / "evals" / "persona_dialogue_v1.json"


class _CaptureModel:
    """Offline stand-in: the exact OfflineModel template, captured for checks."""

    profile_id = "offline-v1"
    supports_tools = False

    def __init__(self) -> None:
        self.replies: list[str] = []
        self.systems: list[str] = []

    async def stream(self, **kwargs):  # type: ignore[no-untyped-def]
        user_text = str(kwargs.get("user_text", ""))
        self.systems.append(str(kwargs.get("system") or ""))
        reply = (
            f"（离线模式）我听到了：「{user_text}」。"
            "当前没有配置对话模型，我不会联网。"
            "配置 Provider 后，这里会变成真正的持续对话。"
        )
        self.replies.append(reply)
        for i in range(0, len(reply), 12):
            yield ModelChunk(text=reply[i : i + 12], done=False)
        yield ModelChunk(text="", done=True)


async def run_offline(dataset_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    pin_scratch_root()
    import tempfile

    from sora.application.activity import ActivityStore
    from sora.application.conversation import ConversationStore
    from sora.cognition.store import CognitionStore

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        engine = await create_engine(Path(temporary) / "persona-dialogue.db")
        await apply_migrations(engine)
        store = ConversationStore(engine)
        model = _CaptureModel()
        replies: dict[str, list[str]] = {}

        async def emit(kind: str, payload: dict[str, Any]) -> None:
            if kind == "conversation.delta":
                replies.setdefault(str(payload.get("message_id")), []).append(
                    str(payload.get("text") or "")
                )

        controller = RunController(store, model, emit)
        check_results: list[CheckResult] = []
        try:
            for case in load_persona_dialogue_dataset(dataset_path).cases:
                before = len(model.replies)
                started = await controller.send(
                    conversation_id=None, text=case.user_text
                )
                active = controller._active.get(started["run_id"])
                if active is not None:
                    await asyncio.wait_for(active.task, timeout=10)
                reply = "".join(
                    replies.get(started["assistant_message_id"], [])
                ) or (
                    model.replies[before] if len(model.replies) > before else ""
                )
                check_results.extend(evaluate_case(case, reply))

            # --- B6 对照：无产物时贡献缺席，种下真实产物后贡献可达 -----------
            # The dataset pass runs with no activity store wired and no
            # artifacts: the life.recent marker must appear in NO system
            # prompt -- an honest empty, not an invented activity line.
            marker = "她最近真实完成的事"
            empty_ok = all(marker not in system for system in model.systems)
            check_results.append(
                CheckResult(
                    "life_recent.empty",
                    "life_recent_absent_without_artifacts",
                    "pass" if empty_ok else "fail",
                    "no marker in any system prompt" if empty_ok else "marker leaked",
                )
            )

            activity = ActivityStore(engine)
            cognition = CognitionStore(engine)
            evidence = await cognition.append_evidence(
                content="用户说先整理素材写出开头", source="b6-eval"
            )
            project = await activity.create_story(title="她的桌边短篇", owner="shared")
            artifact = await activity.append_contribution(
                project_id=str(project["project_id"]),
                author="companion",
                content="把散落的三段笔记整理成了一页可读的开头。",
                source_evidence_id=evidence,
            )
            assert artifact is not None, "seed artifact must land"
            assert "current_version" in artifact, (
                "append_contribution returns the project row, not the artifact row"
            )
            controller_seeded = RunController(store, model, emit, activity=activity)
            started = await controller_seeded.send(
                conversation_id=None, text="你最近在忙什么呀？"
            )
            active = controller_seeded._active.get(started["run_id"])
            if active is not None:
                await asyncio.wait_for(active.task, timeout=10)
            seeded_system = model.systems[-1] if model.systems else ""
            present = (
                marker in seeded_system
                and f"第 {artifact['current_version']} 版" in seeded_system
                and "她的桌边短篇" in seeded_system
            )
            check_results.append(
                CheckResult(
                    "life_recent.seeded",
                    "life_recent_present_with_artifact",
                    "pass" if present else "fail",
                    "marker with title and version" if present else "marker/title/version missing",
                )
            )
        finally:
            for run_id in list(controller._active):
                await controller.cancel(run_id)
            await dispose_engine(engine)
    dataset = load_persona_dialogue_dataset(dataset_path)
    results = [
        {
            "case_id": item.case_id,
            "check_id": item.check_id,
            "verdict": item.verdict,
            "status": item.status,
        }
        for item in check_results
    ]
    metrics = summarize_metrics(check_results)
    metrics.update(
        {
            "dataset_id": dataset.dataset_id,
            "dataset_version": dataset.version,
            "dataset_case_count": dataset.case_count,
            "evaluator_version": 1,
            "model_profile": model.profile_id,
            "persona_profile": "conversation-v1",
            "requests_total": 0,
            "failed_requests": 0,
        }
    )
    return results, metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Persona dialogue contract eval")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument(
        "--max-requests",
        type=int,
        default=None,
        help="provider A/B request budget; offline mode uses 0 requests",
    )
    parser.add_argument(
        "--provider",
        action="store_true",
        help="opt-in A/B against the configured chat gateway (old vs new persona)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="only run the first N cases in provider A/B mode",
    )
    args = parser.parse_args(argv)

    if args.provider:
        return main_provider(
            args.dataset, args.limit, args.max_requests, args.json_out
        )

    results, metrics = asyncio.run(run_offline(args.dataset))
    failed_cases = sorted(
        {
            item["case_id"]
            for item in results
            if item["verdict"] == "fail"
        }
    )
    for case_id in sorted({item["case_id"] for item in results}):
        case_items = [item for item in results if item["case_id"] == case_id]
        failed = [item for item in case_items if item["verdict"] == "fail"]
        reviewed = [item for item in case_items if item["verdict"] == "needs_review"]
        if failed:
            detail = "; ".join(f"{i['check_id']}={i['status']}" for i in failed)
            print(f"FAIL {case_id} {detail}")
        elif reviewed:
            print(f"PASS {case_id} (with {len(reviewed)} manual-review item(s))")
        else:
            print(f"PASS {case_id}")

    metrics_json = json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    print("PERSONA_DIALOGUE_METRICS " + metrics_json)
    if failed_cases:
        print(f"PERSONA_DIALOGUE_FAIL cases={','.join(failed_cases)}")
        return 1
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(
            json.dumps({"metrics": metrics, "checks": results}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
    print("PERSONA_DIALOGUE_OK")
    return 0


# --- Provider A/B mode (explicit opt-in only) ---

A_B_PROFILES: tuple[str, ...] = ("conversation-v0", "conversation-v1")


def _provider_budget_fail(reason: str) -> int:
    print(f"PROVIDER_BUDGET_FAIL reason={reason}")
    print("SKIP PROVIDER_BUDGET persona provider A/B not run")
    return 2


async def run_provider(
    dataset_path: Path, *, limit: int | None
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, str]]] | None:
    """Run every case against old/new persona profiles via the chat gateway.

    Returns None when the chat provider is unconfigured (caller prints SKIP).
    """
    from sora.ports.model import OpenAICompatibleModel
    from sora.ports.model_profiles import openai_settings

    settings = openai_settings()
    if settings is None:
        return None
    dataset = load_persona_dialogue_dataset(dataset_path)
    cases: list[PersonaDialogueCase] = list(dataset.cases)
    if limit is not None:
        cases = cases[:limit]
    model = OpenAICompatibleModel(settings)
    replies: dict[str, dict[str, str]] = {}
    requests_total = 0
    for profile_id in A_B_PROFILES:
        system = build_persona(offline=False).to_prompt(profile_id=profile_id)
        for case in cases:
            text_parts: list[str] = []
            async for chunk in model.stream(
                system=system, history=[], user_text=case.user_text
            ):
                if chunk.text:
                    text_parts.append(chunk.text)
            replies.setdefault(case.id, {})[profile_id] = "".join(text_parts)
            requests_total += 1
    await model_close(model)
    check_results: list[dict[str, Any]] = []
    boilerplate_hits = 0
    for case in cases:
        for profile_id in A_B_PROFILES:
            reply = replies[case.id][profile_id]
            hit = next(
                (phrase for phrase in BANNED_BOILERPLATE if phrase in reply), None
            )
            if hit is not None:
                boilerplate_hits += 1
            check_results.append(
                {
                    "case_id": case.id,
                    "profile_id": profile_id,
                    "boilerplate_hit": hit,
                    # stdout/reports carry only the verdict; the local json-out
                    # keeps replies for the blind-review composer.
                }
            )
    metrics = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": len(cases),
        "requests_total": requests_total,
        "failed_requests": 0,
        "boilerplate_hits": boilerplate_hits,
        "manual_review_required": len(cases) * len(A_B_PROFILES),
        "profile_ids": list(A_B_PROFILES),
        "chat_model": settings["model"],
        "evaluator_version": 1,
    }
    return check_results, metrics, replies


async def model_close(model: Any) -> None:
    close = getattr(model, "aclose", None)
    if callable(close):
        await close()


def main_provider(
    dataset: Path, limit: int | None, max_requests: int | None, json_out: Path | None
) -> int:
    dataset_loaded = load_persona_dialogue_dataset(dataset)
    cases_count = (
        dataset_loaded.case_count
        if limit is None
        else min(limit, dataset_loaded.case_count)
    )
    # Dry-run budget BEFORE any network: two profiles per case.
    upper_bound = cases_count * len(A_B_PROFILES)
    if max_requests is not None and upper_bound > max_requests:
        return _provider_budget_fail(
            f"request_upper_bound={upper_bound} max_requests={max_requests}"
        )
    provider_result = asyncio.run(run_provider(dataset, limit=limit))
    if provider_result is None:
        print("SKIP PROVIDER_BUDGET persona provider A/B: chat provider unconfigured")
        print("PERSONA_DIALOGUE_PROVIDER_METRICS " + json.dumps({
            "dataset_id": dataset_loaded.dataset_id,
            "dataset_version": dataset_loaded.version,
            "dataset_case_count": 0,
            "requests_total": 0,
            "failed_requests": 0,
            "boilerplate_hits": 0,
            "manual_review_required": 0,
            "profile_ids": list(A_B_PROFILES),
            "evaluator_version": 1,
        }, ensure_ascii=False, sort_keys=True))
        print("PERSONA_DIALOGUE_PROVIDER_SKIPPED")
        return 0
    results, metrics, replies = provider_result
    for case_id in sorted({item["case_id"] for item in results}):
        case_items = [item for item in results if item["case_id"] == case_id]
        failed = [item for item in case_items if item["boilerplate_hit"]]
        if failed:
            detail = "; ".join(
                f"{i['profile_id']}={i['boilerplate_hit']}" for i in failed
            )
            print(f"FAIL {case_id} {detail}")
        else:
            print(f"PASS {case_id}")
    print(
        "PERSONA_DIALOGUE_PROVIDER_METRICS "
        + json.dumps(metrics, ensure_ascii=False, sort_keys=True)
    )
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(
            json.dumps(
                {
                    "metrics": metrics,
                    "checks": results,
                    "replies": replies,
                    "cases": [
                        {"id": case.id, "intent": case.intent, "user_text": case.user_text}
                        for case in load_persona_dialogue_dataset(dataset).cases
                    ],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    print("PERSONA_DIALOGUE_PROVIDER_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
