"""Model-backed step execution (11.5 R2, design §8).

This is where a paid call becomes possible, so the guards live here rather than
being left to the caller:

1. **No Provider, no request.** The executor is only constructed when a model is
   configured. With no provider the step path has no executor at all, so there
   is nothing to accidentally call (AGENTS hard constraint).
2. **The adapter must declare it enforces limits.** An adapter that ignores
   ``max_output_tokens`` would make the budget fiction, so capability is checked
   before dispatch and the step fails with ``provider_unconfigured``-class
   refusal rather than spending against a promise.
3. **One request, no tools.** A background step gets ``tools=None`` and a single
   generation. Tool use would be a second capability requiring its own consent.
4. **Model text is a candidate, never a fact.** The executor returns a draft
   string; authority to record it comes from the step service, which re-verifies
   consent and revision before committing.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from sora.application.activity_execution import StepCommand
from sora.ports.model import (
    ConversationModel,
    ModelAdapterCapabilities,
    ModelProviderError,
    ModelRequestLimits,
)

# A background step is a bounded amount of work. These are deliberately small:
# the first paid slice should be cheap to be wrong about.
DEFAULT_MAX_OUTPUT_TOKENS = 800
DEFAULT_DEADLINE_S = 60.0

STORY_KIND = "story"
READING_KIND = "reading"

_ACTIVITY_PROMPTS = {
    STORY_KIND: (
        "你在继续一个属于自己的短篇项目。请接着已有内容写下一个片段，"
        "只输出片段正文，不要解释你的过程，不要声称你读了没有给你的材料。"
    ),
    READING_KIND: (
        "你在整理一份被授权的材料。请只依据下面给出的材料范围写下你的理解，"
        "明确区分材料原文与你的推测，不要补充材料之外的事实。"
    ),
}


class ModelStepTimeout(ModelProviderError):
    """Wall-clock deadline carrying whatever partial text was already generated.

    The port's error class stays content-free by contract (ports/model.py:
    never attach response bodies). This application-layer subclass is what lets
    the step service keep an honest checkpoint of a paid-for, cut-off
    generation without widening the port boundary: ``code`` stays "timeout" so
    every upstream mapping is untouched, and ``partial_output`` is read by the
    step service alone (design: step-checkpoint-design-20261009).
    """

    def __init__(self, *, partial_output: str = "") -> None:
        super().__init__("timeout")
        self.partial_output = partial_output


@dataclass(frozen=True, slots=True)
class ControlledCallPolicy:
    """Per-execution ceilings and the evidence a step must be able to cite."""

    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS
    deadline_s: float = DEFAULT_DEADLINE_S
    max_material_chars: int = 4000
    # If a step cannot report usage, the reservation is charged in full. Set
    # False only for a provider whose absence of usage is genuinely harmless.
    require_usage_reporting: bool = True


class ModelStepExecutor:
    """Runs one bounded, single-request generation for a step."""

    def __init__(
        self,
        *,
        kind: str,
        model: ConversationModel,
        policy: ControlledCallPolicy | None = None,
        capabilities: ModelAdapterCapabilities | None = None,
    ) -> None:
        if kind not in _ACTIVITY_PROMPTS:
            raise ValueError(f"unknown model activity kind: {kind}")
        self.kind = kind
        self._model = model
        self._policy = policy or ControlledCallPolicy()
        # Published so the budget layer can size a reservation from what this
        # executor will actually cost, instead of a hardcoded guess.
        self.max_output_tokens = self._policy.max_output_tokens
        self.max_input_tokens = self._policy.max_material_chars // 2
        # Declared data wins over probing, so an adapter cannot pass by accident.
        self._capabilities = capabilities or getattr(
            model, "capabilities", ModelAdapterCapabilities()
        )
        # Set by the last run; read by the budget layer when settling.
        self.last_usage: Any | None = None

    def refusal_reason(self) -> str | None:
        """Why this executor may not dispatch, or None if it may.

        Split out from ``run`` so the step service can refuse a step at accept
        time -- before any reservation is written -- instead of failing after
        holding budget.
        """

        reason = self._capabilities.missing_for(
            needs_usage=self._policy.require_usage_reporting
        )
        if reason is not None:
            return reason
        # A declared capability is a promise about this adapter class; a measured
        # ceiling breach is evidence about *this gateway*. Refusing on the evidence
        # is the same provider_unconfigured-class refusal the module docstring
        # describes -- spending again against a promise already shown false is not.
        breach = getattr(self._model, "ceiling_breach", None)
        return str(breach) if breach else None

    async def run(self, *, command: StepCommand, project: dict[str, Any]) -> str:
        reason = self.refusal_reason()
        if reason is not None:
            raise ModelProviderError("provider_error")

        material = self._material_for(project)
        limits = ModelRequestLimits(
            max_output_tokens=self._policy.max_output_tokens,
            deadline_s=self._policy.deadline_s,
            max_transport_attempts=1,
        )
        parts: list[str] = []
        usage = None
        stream = self._model.stream(
            system=_ACTIVITY_PROMPTS[self.kind],
            history=[],
            user_text=material,
            # No tools: a background step gets exactly one text generation.
            tools=None,
            limits=limits,
        )
        # The deadline is enforced HERE, as wall-clock, and not only inside the
        # adapter. Two reasons, both learned the hard way:
        #
        # 1. An adapter's transport timeout is per-operation, not wall-clock. A
        #    provider that sends a chunk every 29s under a 30s read timeout
        #    never trips it, and the call runs forever.
        # 2. A hung call is not an exception, so nothing upstream can recover
        #    from it. The heartbeat awaits this step directly, so one wedged
        #    generation would end autonomy permanently -- the feature's own
        #    liveness depends on this returning.
        #
        # Timing out is not free: the request may already have been billed, so
        # the caller must treat the units as unknown rather than released. The
        # step service does that for any provider failure, and this raises the
        # same class of error.
        try:
            async with asyncio.timeout(self._policy.deadline_s):
                async for chunk in stream:
                    if chunk.usage is not None:
                        usage = chunk.usage
                    if chunk.text:
                        parts.append(chunk.text)
                    if _exceeds(parts, self._policy.max_output_tokens):
                        # Stop consuming rather than pay for output we discard.
                        break
        except TimeoutError as exc:
            # Awaits inside the block are cancelled, so the stream is abandoned
            # rather than left dangling. Reported as a provider ``timeout``
            # because that is the port's vocabulary; the step service translates
            # it into the step reason ``deadline_exceeded``.
            self.last_usage = usage
            raise ModelStepTimeout(partial_output="".join(parts)) from exc
        self.last_usage = usage
        return "".join(parts).strip()

    def _material_for(self, project: dict[str, Any]) -> str:
        """Only what the project already holds, and only within the cap.

        No chat history, no unrelated memories, no private inner: an autonomous
        step's input is its own project. The cap keeps a long project from
        turning into an unbounded bill.
        """

        pieces: list[str] = []
        versions = project.get("versions") or []
        if versions:
            latest = versions[-1]
            pieces.append(f"【当前最新版本 v{latest.get('version', '?')}】")
            pieces.append(str(latest.get("content", "")))
        next_step = project.get("next_step")
        if next_step:
            pieces.append(f"【下一步】{str(next_step.get('text', ''))[:300]}")
        questions = [
            q for q in (project.get("open_questions") or []) if q.get("status") == "open"
        ]
        if questions:
            pieces.append(
                "【待解问题】"
                + "；".join(str(q.get("question", ""))[:80] for q in questions[:3])
            )
        text = "\n\n".join(pieces) or "（这个项目还没有内容）"
        return text[: self._policy.max_material_chars]


def _exceeds(parts: list[str], max_output_tokens: int) -> bool:
    """Cheap local ceiling while streaming.

    A character count is not a token count, so this only guards against a
    runaway stream. It cannot guard the bill: a thinking gateway generates its
    chain of thought before any text arrives, and does not bound it with
    ``max_tokens`` (measured: ceiling 32 billed 204). That overrun is invisible
    here and is caught by ``OpenAICompatibleModel.ceiling_breach`` on usage.
    """

    # ~2 characters per token for mixed Chinese/English is conservative enough
    # that this trips before the wire limit, not after.
    return sum(len(p) for p in parts) > max_output_tokens * 2
