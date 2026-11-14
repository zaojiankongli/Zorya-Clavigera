"""B3 follow-up: the observation bus has a real consumer, and it reaches the page.

B3 landed the bus with zero subscribers -- a design with no capability. That is
the failure mode this file exists to prevent from coming back: every check here
fails if the bus is once again something nothing consumes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.runtime.turn_diagnostics import DEFAULT_WINDOW, TurnDiagnosticsWindow
from sora.runtime.turn_observation import (
    DEFAULT_TURN_OBSERVATIONS,
    TurnObservation,
    TurnObservationBus,
    publish_turn_observation,
)

REPO = Path(__file__).resolve().parents[1]


def _ended(run_id: str, *, outcome: str = "complete", stages: int = 7) -> TurnObservation:
    return TurnObservation(
        moment="turn_end",
        run_id=run_id,
        outcome=outcome,  # type: ignore[arg-type]
        counters=(("stages", stages),),
    )


# --- the subscriber actually stores what it is handed -----------------------


def test_a_finished_turn_lands_in_the_window() -> None:
    window = TurnDiagnosticsWindow()
    window(_ended("run-1"))
    snapshot = window.snapshot()
    assert snapshot["turns_seen"] == 1
    assert snapshot["turns"][0]["run_id"] == "run-1"
    assert snapshot["turns"][0]["outcome"] == "complete"
    assert snapshot["turns"][0]["stages"] == 7


def test_the_window_is_bounded() -> None:
    """An unbounded list on a long-running Core is a leak nobody notices until
    the app gets heavy. The bound is structural (deque maxlen), not a pruning
    step that could be forgotten."""

    window = TurnDiagnosticsWindow(window=3)
    for index in range(10):
        window(_ended(f"run-{index}"))
    snapshot = window.snapshot()
    assert len(snapshot["turns"]) == 3
    # Newest first, and the oldest three were dropped -- not the newest.
    assert [t["run_id"] for t in snapshot["turns"]] == ["run-9", "run-8", "run-7"]


def test_non_terminal_moments_are_counted_but_not_summarised() -> None:
    """The bus broadcasts every moment; the window summarises finished turns.

    Counting the other moments is what distinguishes "delivering, nothing
    finished yet" from "the bus is dead" -- two states that look identical if
    only turn_end is recorded.
    """

    window = TurnDiagnosticsWindow()
    window(TurnObservation(moment="turn_begin", run_id="run-1"))
    snapshot = window.snapshot()
    assert snapshot["turns_seen"] == 0
    assert snapshot["moments"] == {"turn_begin": 1}


def test_a_zero_window_is_refused() -> None:
    with pytest.raises(ValueError):
        TurnDiagnosticsWindow(window=0)


# --- the wiring: production subscribes, and the page can read it ------------


def test_production_subscribes_the_window_to_the_default_bus() -> None:
    """The exact regression: a bus with no subscribers.

    Reads app.py because that is where composition happens -- the window is
    built there, and if this line is dropped the diagnostic page silently goes
    back to "还没读到" while every unit test above still passes.
    """

    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    assert "TurnDiagnosticsWindow()" in source, "the window is no longer constructed"
    assert ".subscribe_to(DEFAULT_TURN_OBSERVATIONS)" in source, (
        "the window is built but never subscribed; the bus is unconsumed again"
    )
    assert "ctx.turn_diagnostics = turn_diagnostics" in source, (
        "the window is not on the context, so diag.get cannot reach it"
    )


def test_diag_get_reports_the_turns() -> None:
    handler = (
        REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "system.py"
    ).read_text(encoding="utf-8")
    block = handler.split("async def diag_get", 1)[1].split("async def ", 1)[0]
    assert "turn_diagnostics" in block, "diag_get stopped reading the window"
    assert '"turns": turn_state' in block, "diag_get no longer sends the turns field"


def test_the_settings_page_renders_the_turns() -> None:
    """A field nothing displays is the same problem one level up.

    A diag.state key the page ignores would be write-only from the user's side,
    which is precisely what the presence row was before P-145.
    """

    page = (REPO / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert "diag-turns" in page, "the diagnostics page no longer shows the turns row"
    assert "turnSummaryLine(diag.turns)" in page
    # "not measured" must be distinguishable from "measured zero".
    assert "还没读到" in page
    assert "turns_seen === 0" in page


# --- an end-to-end pass through the real bus --------------------------------


def test_an_observation_published_on_the_bus_reaches_the_window() -> None:
    """Wires the two halves together, rather than testing each in isolation.

    Uses its own bus, not the process-wide one, so the test cannot be affected
    by -- or leave state in -- whatever else subscribed.
    """

    bus = TurnObservationBus()
    window = TurnDiagnosticsWindow()
    window.subscribe_to(bus, name="diagnostics")

    publish_turn_observation(
        "turn_end", run_id="run-42", outcome="complete", counters={"stages": 5}, bus=bus
    )

    snapshot = window.snapshot()
    assert snapshot["turns_seen"] == 1
    assert snapshot["turns"][0]["run_id"] == "run-42"
    assert snapshot["turns"][0]["stages"] == 5
    assert bus.subscribers == ("diagnostics",)


def test_a_broken_window_never_breaks_the_turn() -> None:
    """The observer runs inside the turn's finally block.

    An exception escaping here would turn "the turn ended" into "the turn
    failed to end", which is worse than losing an observation.
    """

    bus = TurnObservationBus()

    def broken(_observation: TurnObservation) -> None:
        raise RuntimeError("window defect")

    bus.subscribe("broken", broken)
    publish_turn_observation("turn_end", run_id="run-1", bus=bus)  # must not raise
    assert bus.failure_count("broken") == 1


def test_the_default_window_size_is_small_enough_to_stay_a_window() -> None:
    assert 1 <= DEFAULT_WINDOW <= 100, (
        "a large window invites treating the ring as history; it is a window"
    )
    assert DEFAULT_TURN_OBSERVATIONS is not None
