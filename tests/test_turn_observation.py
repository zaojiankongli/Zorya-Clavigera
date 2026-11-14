"""B3: the observation points are read-only, and that is enforced by type.

The survey's acceptance line for B3 was "类型上无法返回修改后的 payload（不是靠约定）"
-- the type system, not a code-review convention. That is what most of this file
checks. The rest checks the properties that make such a bus worth having at all:
it cannot carry content, it cannot fail a turn, and one broken subscriber cannot
blind the others.
"""

from __future__ import annotations

import dataclasses
import inspect
import typing
from pathlib import Path

import pytest

from sora.runtime.turn_observation import (
    DEFAULT_TURN_OBSERVATIONS,
    TurnObservation,
    TurnObservationBus,
    TurnObserver,
    publish_turn_observation,
)

REPO = Path(__file__).resolve().parents[1]


def _observation(**overrides: object) -> TurnObservation:
    payload: dict[str, object] = {"moment": "turn_begin", "run_id": "run-1"}
    payload.update(overrides)
    return TurnObservation(**payload)  # type: ignore[arg-type]


# --- the acceptance line: an observer cannot return a modified payload ------


def test_the_observer_protocol_returns_none() -> None:
    """Pinned as a SIGNATURE, not as an intention.

    If someone widens this to return anything -- a prompt, a message, a tool
    result -- the gate that "an observer cannot rewrite the turn" is gone, and
    its absence would not show up as a behaviour change until a plugin used it.
    """

    # Resolve the annotation, do not read the raw string: with
    # "from __future__ import annotations" the signature carries 'None' (a str),
    # and comparing that to None would fail even when the type is correct -- and,
    # worse, a comparison against the STRING 'None' would pass for a wrong
    # annotation that merely happened to spell it. get_type_hints is the only
    # reader that answers "is this actually the None type".
    hints = typing.get_type_hints(TurnObserver.__call__)
    returned = hints.get("return")
    assert returned is type(None), (
        "TurnObserver.__call__ must return None; returning anything re-opens the"
        f" rewriting half of AstrBot's hooks, which this design refuses (got {returned!r})"
    )
    # Exactly the observation, nothing else -- no second parameter to mutate.
    params = list(inspect.signature(TurnObserver.__call__).parameters.values())[1:]
    assert [p.name for p in params] == ["observation"], params


def test_the_observation_is_frozen_and_slotted() -> None:
    """Mutating what a later observer sees must be impossible, not discouraged."""

    with pytest.raises(dataclasses.FrozenInstanceError):
        _observation().run_id = "run-2"  # type: ignore[misc]
    assert not hasattr(_observation(), "__dict__"), (
        "TurnObservation gained a __dict__; slots was dropped and with it the"
        " guarantee that an observer cannot attach state"
    )


def test_every_observation_field_is_typed_and_content_free() -> None:
    """No dict[str, Any] escape hatch, and no field that invites free text.

    The observation is designed to be logged, so a free-text field would put a
    prompt, a private thought or a secret one logger call away from a log file.
    """

    for entry in dataclasses.fields(TurnObservation):
        assert entry.type != "dict[str, Any]", (
            f"{entry.name} is an untyped dict; that is the escape hatch this"
            " module exists to avoid"
        )
    names = {entry.name for entry in dataclasses.fields(TurnObservation)}
    for forbidden in ("text", "content", "prompt", "message", "body", "args"):
        assert forbidden not in names, (
            f"TurnObservation.{forbidden} would carry content into a structure"
            " designed to be logged"
        )


def test_the_moment_vocabulary_is_closed() -> None:
    """A closed Literal, so two call sites cannot name one moment differently."""

    hints = typing.get_type_hints(TurnObservation)
    assert typing.get_origin(hints["moment"]) is typing.Literal
    assert set(typing.get_args(hints["moment"])) == {
        "turn_begin",
        "model_request",
        "tool_result",
        "turn_end",
    }


# --- the bus must never fail the turn it is watching ------------------------


def test_a_broken_observer_does_not_raise_out_of_publish() -> None:
    bus = TurnObservationBus()

    def broken(_observation: TurnObservation) -> None:
        raise RuntimeError("observer defect")

    bus.subscribe("broken", broken)
    bus.publish(_observation())  # must not raise
    assert bus.failure_count("broken") == 1


def test_one_broken_observer_does_not_blind_the_others() -> None:
    """The failure mode that would matter: diag goes silent because a plugin broke.

    Ordering is declared first -- broken second, so this would pass if publisher
    stopped at the first exception. It stops only because publish() catches per
    subscriber.
    """

    bus = TurnObservationBus()
    seen: list[str] = []
    bus.subscribe("recorder", lambda obs: seen.append(obs.moment))

    def broken(_observation: TurnObservation) -> None:
        raise RuntimeError("observer defect")

    bus.subscribe("broken", broken)
    bus.publish(_observation())
    assert seen == ["turn_begin"], "the working observer must run after a broken one"
    assert bus.failure_count("broken") == 1
    assert bus.failure_count("recorder") == 0


def test_an_anonymous_subscription_is_refused() -> None:
    bus = TurnObservationBus()
    with pytest.raises(ValueError):
        bus.subscribe("", lambda _o: None)


def test_resubscribing_the_same_name_replaces_and_does_not_raise() -> None:
    """A process-wide bus plus a re-composable Core makes this a correctness rule.

    `app.py` composes a new context on every vault unlock, and tests compose it
    dozens of times, all sharing one module-level bus. Raising on the second
    subscribe made startup fail with "already subscribed", which then showed up
    as sixteen unrelated vault/conversion failures -- the cause three screens
    away from the symptom.
    """

    bus = TurnObservationBus()
    first: list[str] = []
    second: list[str] = []
    bus.subscribe("diagnostics", lambda o: first.append(o.run_id))
    bus.subscribe("diagnostics", lambda o: second.append(o.run_id))
    assert bus.subscribers == ("diagnostics",)
    bus.publish(_observation())
    assert first == [], "the replaced subscriber must stop receiving"
    assert second == ["run-1"], "the newest subscriber must be the live one"


def test_publishing_never_raises_even_for_a_bad_payload() -> None:
    """publish_turn_observation is called from inside a turn's finally block.

    Anything that escaped here would turn "the turn ended" into "the turn
    failed to end", which is strictly worse than losing an observation.
    """

    bus = TurnObservationBus()
    bus.subscribe("ok", lambda _o: None)
    publish_turn_observation("turn_begin", run_id="r", bus=bus)
    # An unknown moment is not in the Literal; at runtime it must still not raise.
    publish_turn_observation("not-a-moment", run_id="r", bus=bus)  # type: ignore[arg-type]


def test_counters_are_sorted_tuples_so_observations_compare_stably() -> None:
    bus = TurnObservationBus()
    seen: list[TurnObservation] = []
    bus.subscribe("rec", seen.append)
    publish_turn_observation(
        "turn_begin", run_id="r", counters={"b": 2, "a": 1}, bus=bus
    )
    assert seen[0].counters == (("a", 1), ("b", 2))
    assert seen[0].counter("a") == 1
    assert seen[0].counter("missing") == 0


# --- the wiring: turn end actually reaches the bus --------------------------


def test_the_runtime_publishes_turn_end_from_the_existing_trace() -> None:
    """B3's落地面 is the turn's existing finally block, not new instrumentation.

    Building the observation from the trace that already exists is what stops
    the two views of one turn from disagreeing; if this ever moves to its own
    bookkeeping, that guarantee is gone.
    """

    source = (REPO / "core" / "src" / "sora" / "runtime" / "runs.py").read_text(
        encoding="utf-8"
    )
    publish = source.split("def _publish_timing_trace", 1)[1].split("async def", 1)[0]
    assert 'publish_turn_observation(' in publish
    assert '"turn_end"' in publish
    assert "trace.get(\"stages\")" in publish


def test_the_runtime_publishes_model_request_before_each_model_call() -> None:
    """model_request 的生产发布点在 stream 调用之前（_consume 闭包内）。

    每轮一次：subject 是模型 profile（counts + id，content-free），删除
    这个发布点会让诊断窗的 model_request 计数恒为零——「在投递但还没有
    回合结束」与「总线死了」就分不开了。
    """

    source = (REPO / "core" / "src" / "sora" / "runtime" / "runs.py").read_text(
        encoding="utf-8"
    )
    body = source.split("async def _consume", 1)[1].split("def test", 1)[0]
    assert '"model_request"' in body, "model_request 的发布点不在 _consume 内"
    assert 'publish_turn_observation(' in body
    assert 'stream = self._model.stream(' in body
    # 发布在 stream 调用之前：先观察后请求。
    assert body.index('"model_request"') < body.index("stream = self._model.stream(")


def test_the_runtime_publishes_tool_result_after_a_successful_commit() -> None:
    """tool_result 的生产发布点在 _commit_tool_results 的提交成功之后。

    提交失败（commit 抛异常）时不发布：观察面报告的是已记账的事实，
    失败轮由 turn_end 的 outcome 表达，两个面不说矛盾的话。
    """

    source = (REPO / "core" / "src" / "sora" / "runtime" / "runs.py").read_text(
        encoding="utf-8"
    )
    body = source.split("async def _commit_tool_results", 1)[1]
    body = body.split("async def _legacy_owner_writes", 1)[0]
    assert 'publish_turn_observation(' in body, "tool_result 的发布点不在 _commit_tool_results 内"
    # commit 之后才 publish：提交失败（异常走 except）不发布。
    commit_pos = body.index("self._committer.commit(")
    publish_pos = body.index("publish_turn_observation(")
    except_pos = body.index("except Exception:")
    assert commit_pos < publish_pos < except_pos, (
        "tool_result 的发布必须排在 commit 成功之后、异常处理之前"
    )
    # moment 字面量出现在发布调用里（counters 用条数，不用结果内容）。
    assert '"tool_result_count"' in body


def test_the_default_bus_accumulates_at_most_one_diagnostics_window() -> None:
    """The process-wide bus must not grow a subscriber per composition.

    First written as "starts with no observers", which failed once production
    subscribed -- and the failure was right for the wrong reason. The property
    that matters is not emptiness (composition may have happened already) but
    that repeated composition REPLACES instead of stacking.
    """

    from sora.runtime.turn_diagnostics import TurnDiagnosticsWindow

    before = DEFAULT_TURN_OBSERVATIONS.subscribers
    for _ in range(5):
        TurnDiagnosticsWindow().subscribe_to(DEFAULT_TURN_OBSERVATIONS)
    assert DEFAULT_TURN_OBSERVATIONS.subscribers == ("diagnostics",), (
        "five compositions stacked subscribers; a long-lived Core would leak one window per unlock"
    )
    if before != ("diagnostics",):  # pragma: no cover - first composition in a process
        assert before == ()
