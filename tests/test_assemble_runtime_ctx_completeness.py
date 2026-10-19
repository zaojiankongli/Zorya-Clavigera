"""U2: does `assemble_runtime` leave a COMPLETE ctx for the closures wired late?

WHY THIS EXISTS
---------------
`privacy-vault-conversion-design-20261019.md` U2 recorded an unaudited assumption:
`run_forever` / `assemble_runtime` attach things to the context *after* constructing it
(`steps.set_emitter(ctx.emit)`, `set_success_observer(...)`, then `ctx.runs`,
`ctx.tools`, `ctx.committer`), and nobody had checked whether any of those late-wired
pieces depend on "the context is already complete" when they run.

The audit (docs/compose/spec/assemble-runtime-ctx-completeness-20261019.md) concludes
they do not, for a structural reason this test pins:

* the emitter is `ctx.emit`, which exists at construction (the context IS the
  broadcaster — that is why it cannot be passed to a constructor in one expression);
* the success observer only fires when a STEP completes, and no heartbeat/gateway is
  started until `start_runtime`, which runs after assembly returns;
* `ctx.runs/tools/committer` are assigned before the function returns, so the first
  consumer (gateway start / heartbeat tick / IPC request) can never see None.

Static half: the assignment order inside `assemble_runtime`. Behavioural half: a real
assembly (offline providers, no network), then assert the completeness properties.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.app import assemble_runtime, finish_store, preflight_store
from sora.store import dispose_engine
from sora.store.db import set_db_key_resolver

REPO = Path(__file__).resolve().parents[1]
APP = REPO / "core" / "src" / "sora" / "app.py"


def test_the_late_wiring_happens_before_assemble_runtime_returns() -> None:
    source = APP.read_text(encoding="utf-8")
    assembler = source.split("async def assemble_runtime(", 1)[1]
    ctx_at = assembler.index("ctx = CoreContext(")
    emitter_at = assembler.index("steps.set_emitter(ctx.emit)")
    runs_at = assembler.index("ctx.runs = runs")
    tools_at = assembler.index("ctx.tools = tool_runtime")
    committer_at = assembler.index("ctx.committer = committer")
    assert ctx_at < emitter_at < runs_at < tools_at < committer_at
    # Everything above must precede the return of the runtime bundle.
    returned = assembler.index("return runtime")
    assert committer_at < returned, (
        "a consumer could observe a partial ctx if the function returns before the "
        "late assignments"
    )


@pytest.mark.asyncio
async def test_a_real_assembly_returns_a_complete_context(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    pre = await preflight_store(data_dir=data_dir, cache_dir=tmp_path / "cache")
    assert pre.sealed is False
    paths, engine, applied = await finish_store(pre)
    try:
        runtime = await assemble_runtime(
            pre, paths, engine, applied, "u2-probe-token", enable_sqlite_vec=False
        )
        ctx = runtime.ctx
        assert ctx.runs is not None, "a consumer would see None for ctx.runs"
        assert ctx.tools is not None, "a consumer would see None for ctx.tools"
        assert ctx.committer is not None, "a consumer would see None for ctx.committer"
        # The emitter is the context itself; the late wiring must have installed it.
        assert ctx.steps is not None
        emit = ctx.steps._emit  # the documented post-construction seam
        assert emit is not None, "steps has no broadcaster"
        assert getattr(emit, "__self__", None) is ctx, (
            "the step emitter must be THIS context's emit, not a stale/other one"
        )
        assert ctx.steps._success_observer is not None, (
            "the C3.2 observer is wired late too; without it finished steps never "
            "become candidate reflections"
        )
    finally:
        await dispose_engine(engine)
        set_db_key_resolver(None)
        if pre.vault_service is not None:
            pre.vault_service.close()
