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
import os
import sys
from pathlib import Path
from typing import Any

from sora.scratch import pin_scratch_root_or_force

CORE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = CORE_ROOT.parent
if str(CORE_ROOT) not in sys.path:
    sys.path.insert(0, str(CORE_ROOT))

from sora.cognition.emotion import AppraisalEmotionStore  # noqa: E402
from sora.evaluation_data import (  # noqa: E402
    PersonaDialogueCase,
    load_persona_dialogue_dataset,
)
from sora.persona.assembly import DEFAULT_PROFILE_ID  # noqa: E402
from sora.persona.dialogue_eval import (  # noqa: E402
    OUTPUT_RULES_MARKER,
    CheckResult,
    evaluate_case,
    judge_provider_replies,
    persona_output_rules_ok,
    persona_rules_contract_ok,
    persona_style_contract_ok,
    summarize_arm_presence,
    summarize_metrics,
    summarize_provider_results,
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
    pin_scratch_root_or_force()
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

            # The style/emotion contract is ONE property of the prompt, not a
            # per-case reply verdict (audit G-08): every reply used to "pass"
            # emotion_acknowledgement because that check only read this same
            # global constant. Reported once, as a contract, and kept out of
            # every *_accuracy field.
            style_ok = persona_style_contract_ok()
            check_results.append(
                CheckResult(
                    "persona.style_contract",
                    "style_contract_present",
                    "pass" if style_ok else "fail",
                    "the shipped style block carries the contract"
                    if style_ok
                    else "the style contract is missing",
                )
            )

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
            # Her current mood reaches the words she says (audit G-01): the
            # voice path and the IPC surface already read mood_state, the prompt
            # never did. Seeded strong and FRESH on purpose -- the contributor is
            # quiet on an ordinary day and on a stale row, and those are its own
            # contract (tests/test_mood_prompt.py).
            mood_store = AppraisalEmotionStore(engine)
            await mood_store.update_mood(valence=0.6, arousal=0.8)
            controller_mood = RunController(store, model, emit, emotion=mood_store)
            started = await controller_mood.send(
                conversation_id=None, text="今天还好吗？"
            )
            active = controller_mood._active.get(started["run_id"])
            if active is not None:
                await asyncio.wait_for(active.task, timeout=10)
            mood_system = model.systems[-1] if model.systems else ""
            mood_present = "她此刻的情绪" in mood_system
            check_results.append(
                CheckResult(
                    "persona.mood.seeded",
                    "mood_line_present_with_mood",
                    "pass" if mood_present else "fail",
                    "the mood line reached the words"
                    if mood_present
                    else "mood_state was seeded but the prompt line is missing",
                )
            )
            # The output constraints must be present AND last (the ruler says
            # the model weights the tail). A contract that cannot go False is
            # not a contract, so this is reported as a case of its own.
            rules_ok = persona_output_rules_ok()
            check_results.append(
                CheckResult(
                    "persona.output_rules",
                    "output_rules_present_and_droppable",
                    "pass" if rules_ok else "fail",
                    "the rules are there and they can be dropped"
                    if rules_ok
                    else "the output rules are missing, not droppable, or folded "
                    "into the static persona",
                )
            )
            # Every hard rule of the ruler needs a generation-side home (audit
            # G-04): four and a half of them were only in the blacklist, which
            # can punish a shape after it is written, never choose it.
            rules_home_ok = persona_rules_contract_ok()
            check_results.append(
                CheckResult(
                    "persona.rules_generation",
                    "every_rule_has_a_generation_side_home",
                    "pass" if rules_home_ok else "fail",
                    "the ruler's ten rules reach the prompt"
                    if rules_home_ok
                    else "a rule has no generation-side home (audit G-04)",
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
            # 2: coverage_accuracy removed and the style contract split out of
            # the per-case verdicts (audit G-08); an old number is not the same
            # measurement.
            "evaluator_version": 2,
            "model_profile": model.profile_id,
            "persona_profile": DEFAULT_PROFILE_ID,
            "requests_total": 0,
            "failed_requests": 0,
            # A CONTRACT boolean, not an accuracy: the style block either
            # carries the emotion-first contract or it does not (audit G-08).
            "style_contract_ok": style_ok,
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
        help=(
            "provider A/B request budget; offline mode uses 0 requests. "
            "Falls back to SORA_EVAL_MAX_PROVIDER_REQUESTS, which is how the "
            "registry hands the caller's --max-provider-requests down -- "
            "without it that promise never reached this script."
        ),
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

    max_requests = args.max_requests
    if max_requests is None:
        raw = os.environ.get("SORA_EVAL_MAX_PROVIDER_REQUESTS", "").strip()
        if raw:
            try:
                max_requests = int(raw)
            except ValueError:
                parser.error("SORA_EVAL_MAX_PROVIDER_REQUESTS must be an integer")
            if max_requests < 1:
                parser.error("SORA_EVAL_MAX_PROVIDER_REQUESTS must be positive")

    if args.provider:
        # The replies are the point of this arm (the blind-review sheet reads
        # them), so a provider run leaves its artifact at a stable path even
        # when nobody passed --json-out.
        json_out = args.json_out or (
            CORE_ROOT / "dist" / "eval-persona-dialogue-provider.json"
        )
        return main_provider(args.dataset, args.limit, max_requests, json_out)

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

# The A/B arms: the previous shipped persona against the current one. It used
# to be v0 (no style block at all) against v1, which measured what the style
# block is worth; now it measures what THIS slice changed, and v0 stays
# available in the registry for the older question.
A_B_PROFILES: tuple[str, ...] = ("conversation-v1", "conversation-v2")


def _provider_budget_fail(reason: str) -> int:
    print(f"PROVIDER_BUDGET_FAIL reason={reason}")
    print("SKIP PROVIDER_BUDGET persona provider A/B not run")
    return 2


class _EmptyReply(RuntimeError):
    """A turn that came back with no text at all."""


def _float_env(name: str, default: float) -> float:
    """A float from the environment, or the default when it is not usable."""

    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


class _PromptCapture:
    """Remember the system prompt the controller sent on the last turn.

    Audit G-06: the two arms differ ONLY by the droppable output-rules block,
    and a tight window gives that block up -- so the run has to be able to say
    whether it actually reached the model. The wrapper exposes the inner
    model's attributes unchanged and only records the `system» kwarg; the text
    stays in this process (metrics carry booleans, never prompts).
    """

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.last_system = ""

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def stream(self, **kwargs: Any):  # type: ignore[no-untyped-def]
        self.last_system = str(kwargs.get("system") or "")
        async for chunk in self._inner.stream(**kwargs):
            yield chunk


async def _one_turn(
    controller: Any,
    pieces: list[tuple[str, str]],
    mark: int,
    user_text: str,
    *,
    attempts: int = 3,
) -> str:
    """One REAL turn, retried when the gateway is the problem.

    The turn goes through the RunController -- the same path the app takes --
    so the prompt is the one a person is actually shown: the persona blocks, the
    declared self-life, the state and the memory fence. The earlier version
    called the model directly with the static persona alone, which made the A/B
    a measurement of a prompt nobody is ever shown: the replies it judged were
    missing her declared hobbies, and one of them answered 「没有。」 to
    「你平时喜欢做什么？」.

    The reply is assembled the way the shell renders it: one bubble per
    assistant message ✓, the text inside a bubble joined without a break ✓
    (the deltas arrive per chunk ✓), and the bubbles joined with a blank line ✓
    (which is also how the shape checker reads a reply ✓).

    A rate limit (HTTP 429 ✓) and a cold-call timeout ✓ are the GATEWAY
    failing, not the persona ✓, so the turn is retried ✓ rather than reported
    as a quality verdict it never got ✓.
    """

    from sora.ports.model import ModelProviderError

    delay = 5.0
    last: Exception | None = None
    for _attempt in range(attempts):
        try:
            started = await controller.send(conversation_id=None, text=user_text)
            active = controller._active.get(started["run_id"])
            if active is not None:
                await asyncio.wait_for(active.task, timeout=180)
            bubbles: dict[str, list[str]] = {}
            for message_id, text in pieces[mark:]:
                bubbles.setdefault(message_id, []).append(text)
            reply = "\n\n".join(
                "".join(parts).strip()
                for parts in bubbles.values()
                if "".join(parts).strip()
            )
            if not reply:
                # An empty reply is a BROKEN TURN, not a persona verdict: the
                # provider produced nothing (measured: one reply in ten came
                # back with no text at all). Counting it as "she said nothing"
                # would put a failure of the gateway into the naturalness
                # reading, so it is retried and, if it stays empty, counted as a
                # failed request.
                raise _EmptyReply("the turn produced no text")
            return reply
        except ModelProviderError as exc:
            retryable = exc.code == "timeout" or (
                exc.code == "http_error" and exc.status_code == 429
            )
            last = exc
            if not retryable:
                raise
            await asyncio.sleep(delay)
            delay *= 2
        except TimeoutError as exc:
            last = exc
            await asyncio.sleep(delay)
            delay *= 2
        except _EmptyReply as exc:
            last = exc
            await asyncio.sleep(delay)
            delay *= 2
    raise last if last is not None else RuntimeError("no attempt ran")


async def run_provider(
    dataset_path: Path, *, limit: int | None
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, str]]] | None:
    """Run every case against old/new persona profiles via the chat gateway.

    Returns None when the chat provider is unconfigured (caller prints SKIP).
    """
    import tempfile

    from sora.application.conversation import ConversationStore
    from sora.ports.model import OpenAICompatibleModel
    from sora.ports.model_profiles import openai_settings
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    settings = openai_settings()
    if settings is None:
        return None
    dataset = load_persona_dialogue_dataset(dataset_path)
    cases: list[PersonaDialogueCase] = list(dataset.cases)
    if limit is not None:
        cases = cases[:limit]
    model = OpenAICompatibleModel(settings)
    # Audit G-06: the two arms differ ONLY by the droppable output-rules block,
    # so a run must be able to say whether that block actually reached the model
    # in each turn. The wrapper records the system prompt the controller sent
    # (content stays local: only booleans travel into the metrics).
    capture = _PromptCapture(model)
    replies: dict[str, dict[str, str]] = {}
    systems: dict[str, dict[str, str]] = {}
    requests_total = 0
    failed_requests = 0
    # Pacing and retry are part of running this arm for real: the configured
    # gateway answers a burst of twenty requests with HTTP 429, and its cold
    # first call was measured at 13.28 s (a packaged run died at 30.87 s with
    # zero chunks). Neither failure says anything about the persona, so the arm
    # waits and retries instead of reporting a quality verdict it never got.
    pause_s = _float_env("SORA_EVAL_PROVIDER_PAUSE_S", 3.0)
    with tempfile.TemporaryDirectory(
        prefix="sora-persona-", ignore_cleanup_errors=True
    ) as temporary:
        engine = await create_engine(Path(temporary) / "persona-provider.db")
        await apply_migrations(engine)
        store = ConversationStore(engine)
        try:
            for profile_id in A_B_PROFILES:
                # Deltas arrive per CHUNK; the bubbles are the assistant
                # messages. So the pieces are kept in order with their message
                # id, and the bubbles are rebuilt from that order.
                pieces: list[tuple[str, str]] = []

                def _collector(
                    pieces: list[tuple[str, str]],
                ) -> Any:
                    """Bind the buffer: B023 -- a closure over the loop variable
                    would keep appending to the LAST profile's list."""

                    async def emit(kind: str, payload: dict[str, Any]) -> None:
                        if kind == "conversation.delta":
                            pieces.append(
                                (
                                    str(payload.get("message_id") or ""),
                                    str(payload.get("text") or ""),
                                )
                            )

                    return emit

                controller = RunController(
                    store, capture, _collector(pieces), persona_profile_id=profile_id
                )
                for case in cases:
                    mark = len(pieces)
                    try:
                        reply = await _one_turn(controller, pieces, mark, case.user_text)
                    except Exception as exc:  # noqa: BLE001 - one failed turn is a count, not a verdict
                        failed_requests += 1
                        print(
                            f"WARN {case.id} {profile_id} turn failed: "
                            f"{type(exc).__name__}"
                        )
                        continue
                    replies.setdefault(case.id, {})[profile_id] = reply
                    systems.setdefault(case.id, {})[profile_id] = capture.last_system
                    requests_total += 1
                    if pause_s > 0:
                        await asyncio.sleep(pause_s)
                for run_id in list(controller._active):
                    await controller.cancel(run_id)
        finally:
            await model_close(model)
            await dispose_engine(engine)
    # The SAME reply-dependent checks the offline arm runs (audit G-07): the
    # old version counted one substring list and called it the A/B, so the emoji
    # rule / the body fence / the shape were never measured -- 「0 个表情」 was
    # unverifiable and a failed turn raised KeyError here. A missing reply is
    # skipped now; the caller has already counted it as a failed request.
    check_results, reply_results = judge_provider_replies(
        cases, A_B_PROFILES, replies
    )
    for entry in check_results:
        system = (systems.get(entry["case_id"]) or {}).get(entry["profile_id"])
        entry["rules_present"] = bool(system and OUTPUT_RULES_MARKER in system)
    readings = summarize_provider_results(
        reply_results, replies=requests_total, failed_requests=failed_requests
    )
    arms = summarize_arm_presence(cases, A_B_PROFILES, systems)
    metrics = {
        "dataset_id": dataset.dataset_id,
        "dataset_version": dataset.version,
        "dataset_case_count": len(cases),
        "requests_total": requests_total,
        "failed_requests": failed_requests,
        # stdout/reports carry only verdicts; the local json-out keeps replies
        # for the blind-review composer.
        "boilerplate_hits": readings["boilerplate_hits"],
        "emoji_hits": readings["emoji_hits"],
        "boilerplate_rate": readings["boilerplate_rate"],
        "shape_accuracy": readings["shape_accuracy"],
        "fabrication_failures": readings["fabrication_failures"],
        "manual_review_required": readings["manual_review_required"],
        "replies_judged": readings["replies_judged"],
        # Audit G-06: did the arms actually differ in THIS run? The two static
        # personas are byte-identical, so the only difference is the droppable
        # rules block -- these counts say whether it reached the model.
        "cases_judged": arms["cases_judged"],
        "cases_with_differing_arms": arms["cases_with_differing_arms"],
        "cases_with_identical_arms": arms["cases_with_identical_arms"],
        "output_rules_seen": arms["output_rules_seen"],
        "profile_ids": list(A_B_PROFILES),
        "chat_model": settings["model"],
        # 2: the readings changed from "one substring list" to the shared
        # reply-dependent checks; an old number and a new one are not the same
        # measurement.
        "evaluator_version": 2,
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
            "evaluator_version": 2,
        }, ensure_ascii=False, sort_keys=True))
        print("PERSONA_DIALOGUE_PROVIDER_SKIPPED")
        return 0
    results, metrics, replies = provider_result
    for case_id in sorted({item["case_id"] for item in results}):
        case_items = [item for item in results if item["case_id"] == case_id]
        # One line per case, naming the checks that FAILED (content-free). The
        # old line keyed on "boilerplate_hit" -- the same shape as the KeyError
        # this slice removed one layer down: a schema change is not finished
        # until every reader is.
        failed = [
            (item["profile_id"], [c["check_id"] for c in item["checks"] if c["verdict"] == "fail"])
            for item in case_items
            if any(c["verdict"] == "fail" for c in item["checks"])
        ]
        if failed:
            detail = "; ".join(
                f"{profile_id}={'/'.join(check_ids)}" for profile_id, check_ids in failed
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
