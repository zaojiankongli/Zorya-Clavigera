"""11.9: private inner stays inside the inner layer by default.

Acceptance line: 「private inner 不默认送外部 Provider」. These tests pin the
one and only outbound gate: ``public_export`` requires the shared visibility
flag AND the LATEST share decision to be ``share``; a later hide re-seals
even against an earlier share, and a direct visibility flip without any
decision cannot leak. The prompt/persona layers are guarded by an allowlist
scan: only inner_life.py (and the schema in db.py) may reference
inner_thoughts; only inner_life.py may call public_export.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.inner.inner_life import InnerLifeStore
from sora.store import apply_migrations, create_engine, dispose_engine

# Only these source files may reference the inner layer's table or its
# export gate (the allowlist the static scan enforces). cognition/sources.py
# is on the table allowlist for the source-propagation registry: its only
# inner_thoughts mention is the closure UPDATE that blanks content when the
# triggering evidence is forgotten -- it never reads inner content into context.
INNER_TABLE_ALLOWLIST = {
    "core/src/sora/inner/inner_life.py",
    "core/src/sora/store/db.py",
    "core/src/sora/cognition/sources.py",
}
EXPORT_ALLOWLIST = {
    "core/src/sora/inner/inner_life.py",
}

# Literal prefixes that only ever appear when code is naming the inner layer's
# tables. Kept next to the allowlists because the scan below matches on them:
# a name can be assembled (`inner_{kind}`) without ever containing the whole
# table name, so a complete-name match alone is defeatable.
_PREFIXES = ("inner_", "share_decisions")


@pytest_asyncio.fixture
async def inner(tmp_path: Path):
    engine = await create_engine(tmp_path / "inner.db")
    await apply_migrations(engine)
    yield InnerLifeStore(engine)
    await dispose_engine(engine)


@pytest.mark.asyncio
async def test_private_thought_never_exports(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="只有我自己知道的想法", kind="note")
    assert thought["visibility"] == "private"
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_shared_flag_without_decision_still_blocked(inner: InnerLifeStore) -> None:
    """The truth boundary: visibility alone is not trusted. If someone flips
    the column directly (SQL, future bug), the missing share decision keeps
    the content inside."""
    thought = await inner.add_thought(content="想分享的心事", kind="note")
    # Flip visibility directly, bypassing decide_share (simulates a bug/SQL).
    from sqlalchemy import text as _text

    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text(
                "UPDATE inner_thoughts SET visibility = 'shared' "
                "WHERE thought_id = :id"
            ),
            {"id": thought["thought_id"]},
        )
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_share_decision_unblocks_export(inner: InnerLifeStore) -> None:
    thought = await inner.add_thought(content="想分享的心事", kind="note")
    await inner.decide_share(thought["thought_id"], share=True, reason="用户明确同意")
    exported = await inner.public_export(thought["thought_id"])
    assert exported == "想分享的心事"


@pytest.mark.asyncio
async def test_later_hide_reseals_against_stale_share(inner: InnerLifeStore) -> None:
    """share → hide → raw visibility flip must NOT export: the latest
    decision wins, stale consent never resurrects."""
    thought = await inner.add_thought(content="先分享又后悔", kind="note")
    await inner.decide_share(thought["thought_id"], share=True, reason="当时同意")
    assert await inner.public_export(thought["thought_id"]) is not None
    await inner.decide_share(thought["thought_id"], share=False, reason="反悔")
    assert await inner.public_export(thought["thought_id"]) is None
    # Even a raw flip back to shared cannot beat the latest hide decision.
    from sqlalchemy import text as _text

    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text(
                "UPDATE inner_thoughts SET visibility = 'shared' "
                "WHERE thought_id = :id"
            ),
            {"id": thought["thought_id"]},
        )
    assert await inner.public_export(thought["thought_id"]) is None


@pytest.mark.asyncio
async def test_same_tick_decisions_resolve_by_insertion_order(inner: InnerLifeStore) -> None:
    """A share/hide pair written inside one clock tick still reads as hidden.

    The query used to break created_at ties with ``decision_id``, a random UUID, so
    which decision counted as "latest" was a coin flip. Two adjacent calls collide on
    a Windows clock (1-15 ms granularity), which is why the re-seal test above failed
    about one run in three rather than always. Forcing one timestamp turns the same
    defect into a deterministic case.
    """
    from sqlalchemy import text as _text

    async def _stamp_one_tick(thought_id: str) -> None:
        async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
            await conn.execute(
                _text("UPDATE share_decisions SET created_at = :ts WHERE thought_id = :id"),
                {"ts": "2026-09-28T00:00:00+00:00", "id": thought_id},
            )

    regretted = await inner.add_thought(content="同刻反悔", kind="note")
    await inner.decide_share(regretted["thought_id"], share=True, reason="先同意")
    await inner.decide_share(regretted["thought_id"], share=False, reason="后反悔")
    await _stamp_one_tick(regretted["thought_id"])
    async with inner._engine.begin() as conn:  # noqa: SLF001 - test-only probe
        await conn.execute(
            _text("UPDATE inner_thoughts SET visibility = 'shared' WHERE thought_id = :id"),
            {"id": regretted["thought_id"]},
        )
    assert await inner.public_export(regretted["thought_id"]) is None

    # Positive control: the same tick read in the other order must still export, so
    # the rule is insertion order, not "hide always wins".
    agreed = await inner.add_thought(content="同刻同意", kind="note")
    await inner.decide_share(agreed["thought_id"], share=False, reason="先拒绝")
    await inner.decide_share(agreed["thought_id"], share=True, reason="后同意")
    await _stamp_one_tick(agreed["thought_id"])
    assert await inner.public_export(agreed["thought_id"]) == "同刻同意"


@pytest.mark.asyncio
async def test_unknown_or_hidden_export_is_none_not_empty(inner: InnerLifeStore) -> None:
    # Missing thought: None, never an empty string that could be mistaken
    # for legitimately exported empty content.
    assert await inner.public_export("missing-id") is None
    thought = await inner.add_thought(content="x", kind="note")
    await inner.decide_share(thought["thought_id"], share=False, reason="hide")
    assert await inner.public_export(thought["thought_id"]) is None


def test_inner_table_and_export_gate_are_allowlisted() -> None:
    """Static truth-boundary guard: only inner_life.py and the schema may
    reference inner_thoughts; only inner_life.py may call public_export.
    The prompt assembly layers are thereby covered by construction."""
    repo_root = Path(__file__).resolve().parents[1]
    for py_file in (repo_root / "core" / "src").rglob("*.py"):
        rel = py_file.relative_to(repo_root).as_posix()
        source = py_file.read_text(encoding="utf-8")
        if rel not in INNER_TABLE_ALLOWLIST:
            assert "inner_thoughts" not in source, f"{rel} reads inner_thoughts"
        if rel not in EXPORT_ALLOWLIST:
            assert "public_export" not in source, f"{rel} exports inner content"


def test_the_scan_cannot_be_defeated_by_building_the_name_at_runtime() -> None:
    """The allowlist above matches SOURCE TEXT, so it is defeatable in principle.

    Measured 2026-10-17: from a non-inner module,
    ``"SELECT content FROM " + "inner_" + "thoughts"`` reads a private thought
    out of the single shared ``state.db``. There is no view, trigger or
    per-layer database behind it, so this static scan is the ONLY barrier --
    its reach is the whole privacy claim for the prompt/persona layers.

    The scan therefore has to cover the *assembled* name, not just the literal.
    This test closes two holes that a naive string check leaves open:

      1. a guarded table name formed by concatenation / f-string / .format;
      2. the export gate called through getattr / a rebound alias, which never
         spells ``public_export`` at a call site.

    Asserted as a predicate over every module rather than by listing today's
    offenders: there are none right now (checked: zero sites assemble a guarded
    name dynamically), and the point is to keep it that way. A future author who
    reaches for the table from a new layer gets a red test instead of a silent
    leak.
    """
    import ast

    repo_root = Path(__file__).resolve().parents[1]
    guarded = ("inner_thoughts", "share_decisions")
    offenders: list[str] = []

    def fold(node: ast.AST) -> str:
        """Statically fold a string expression to its literal text.

        Folding BEFORE matching is the whole point: ``"public_" + "export"``
        is an ``ast.BinOp``, not a ``Constant``, so a Constant-only predicate
        cannot see it. This was measured -- the first version of this guard's
        own negative control failed for exactly that reason, which is the same
        shape as the hole it was written to close.
        """
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return fold(node.left) + fold(node.right)
        if isinstance(node, ast.JoinedStr):
            return "".join(fold(v) for v in node.values if not isinstance(v, ast.FormattedValue))
        return ""

    for py_file in (repo_root / "core" / "src").rglob("*.py"):
        rel = py_file.relative_to(repo_root).as_posix()
        if rel in INNER_TABLE_ALLOWLIST:
            continue  # the inner layer itself may name its own table
        source = py_file.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source)
        except SyntaxError:  # pragma: no cover - a broken file fails elsewhere
            continue
        for node in ast.walk(tree):
            # (1) pieces that together spell a guarded table name, OR an
            #     f-string/format that mentions the guarded PREFIX next to a
            #     placeholder (i.e. `inner_{t}`), which assembles the name
            #     without any literal ever containing it whole.
            if isinstance(node, ast.JoinedStr):
                literal = fold(node)
                has_placeholder = any(
                    isinstance(v, ast.FormattedValue) for v in node.values
                )
                if (has_placeholder and any(p in literal for p in _PREFIXES)) or any(
                    g in literal for g in guarded
                ):
                    offenders.append(f"{rel}:{node.lineno}: assembles {literal!r}+...")
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                literal = fold(node)
                if any(g in literal for g in guarded):
                    offenders.append(f"{rel}:{node.lineno}: assembles {literal!r}")
            elif isinstance(node, ast.Call):
                fn = node.func
                is_format = (isinstance(fn, ast.Attribute) and fn.attr == "format") or (
                    isinstance(fn, ast.Name) and fn.id == "format"
                )
                if is_format:
                    # The template is the RECEIVER of `.format`, not its args:
                    # `"inner_{}".format(t)` puts the literal in fn.value.
                    literal = (
                        fold(fn.value)
                        if isinstance(fn, ast.Attribute)
                        else "".join(fold(a) for a in node.args)
                    )
                    if any(p in literal for p in _PREFIXES):
                        offenders.append(
                            f"{rel}:{node.lineno}: assembles {literal!r} with .format"
                        )

        # (2) the export gate reached by attribute indirection.
        if rel not in EXPORT_ALLOWLIST:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    if isinstance(fn, ast.Name) and fn.id == "getattr":
                        # Fold every argument: the name may itself be assembled.
                        for a in node.args:
                            text = fold(a)
                            if "public_" in text or "export" in text:
                                offenders.append(
                                    f"{rel}:{node.lineno}: getattr reaches the "
                                    f"export gate ({text!r})"
                                )
                                break

    assert not offenders, (
        "the inner-layer allowlist is a STATIC scan and is the only barrier "
        "(one shared state.db, no view/trigger), so a runtime-assembled name or "
        "an indirect call defeats it:\n  " + "\n  ".join(offenders)
    )


def test_the_scan_predicate_actually_recognises_a_defeating_site() -> None:
    """Negative control: the predicate above must FAIL on a real offender.

    A predicate that matches nothing passes vacuously -- and this one is
    supposed to report "no offenders", which is exactly that shape. Feed it the
    constructions that defeated the naive version and require them to be found.
    """
    import ast

    guarded = ("inner_thoughts", "share_decisions")

    def fold(node: ast.AST) -> str:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return fold(node.left) + fold(node.right)
        if isinstance(node, ast.JoinedStr):
            return "".join(fold(v) for v in node.values if not isinstance(v, ast.FormattedValue))
        return ""

    def finds_assembled_name(src: str) -> bool:
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.JoinedStr):
                literal = fold(n)
                has_placeholder = any(
                    isinstance(v, ast.FormattedValue) for v in n.values
                )
                if (has_placeholder and any(p in literal for p in _PREFIXES)) or any(
                    g in literal for g in guarded
                ):
                    return True
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                if any(g in fold(n) for g in guarded):
                    return True
            elif isinstance(n, ast.Call):
                fn = n.func
                is_format = (isinstance(fn, ast.Attribute) and fn.attr == "format") or (
                    isinstance(fn, ast.Name) and fn.id == "format"
                )
                if is_format:
                    literal = (
                        fold(fn.value)
                        if isinstance(fn, ast.Attribute)
                        else "".join(fold(a) for a in n.args)
                    )
                    if any(p in literal for p in _PREFIXES):
                        return True
        return False

    def finds_indirect_gate(src: str) -> bool:
        return any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "getattr"
            and any(("public_" in fold(a) or "export" in fold(a)) for a in n.args)
            for n in ast.walk(ast.parse(src))
        )

    # Every form that assembles the name without ever containing it whole.
    # The f-string and .format cases were found by PLANTING them in the real
    # tree and watching the earlier version of this guard stay green.
    assert finds_assembled_name('sql = "SELECT content FROM inner_" + "thoughts"')
    assert finds_assembled_name('sql = f"SELECT content FROM inner_{t}"')
    assert finds_assembled_name('sql = "SELECT content FROM inner_{}".format(t)')
    assert finds_indirect_gate('content = await getattr(inner, "public_" + "export")(tid)')
    assert finds_indirect_gate('content = await getattr(inner, "public_export")(tid)')

    # And the negative direction: ordinary code must NOT be reported, or the
    # predicate is simply always true and proves nothing.
    assert not finds_indirect_gate("content = await inner.public_export(tid)"), (
        "a direct call is handled by the allowlist, not by the getattr predicate"
    )
    assert not finds_assembled_name('sql = "SELECT * FROM messages"')
    assert not finds_assembled_name('sql = f"SELECT * FROM messages WHERE id={i}"')
    assert not finds_assembled_name('sql = "value={}".format(x)')
    assert not finds_assembled_name('variable = "inner_state"')

def test_every_inner_mutation_broadcasts_to_other_windows() -> None:
    """P-313: share / hide / forget must ALL broadcast `inner.state`.

    Measured 2026-10-28: `inner_forget` was the only one of the three that never
    called `ctx.emit`. Deleting a thought in window A therefore left window B still
    listing it -- the card showed a thought that no longer existed. Both siblings
    carry a comment saying why the broadcast matters ("her private space is not
    visible to only one window"); forget simply did not have it.

    A static check on purpose: the rule is "these handlers emit", a property of the
    code rather than of one run. A runtime test would need two windows.
    """

    import ast

    inner_py = Path(__file__).resolve().parents[1] / (
        "core/src/sora/ipc/handlers/inner.py"
    )
    tree = ast.parse(inner_py.read_text(encoding="utf-8"))

    mutations = {"inner_forget", "inner_share", "inner_hide"}
    emits: dict[str, bool] = {}
    for node in tree.body:
        if not isinstance(node, ast.AsyncFunctionDef) or node.name not in mutations:
            continue
        found = False
        for call in ast.walk(node):
            if not isinstance(call, ast.Call):
                continue
            func = call.func
            if isinstance(func, ast.Attribute) and func.attr == "emit":
                first = call.args[0] if call.args else None
                if isinstance(first, ast.Constant) and first.value == "inner.state":
                    found = True
                    break
        emits[node.name] = found

    missing = sorted(mutations - set(emits))
    assert not missing, f"these inner mutations are gone from inner.py: {missing}"
    silent = sorted(name for name, ok in emits.items() if not ok)
    assert not silent, (
        "these inner mutations never broadcast `inner.state`, so another window"
        f" keeps showing a state that is no longer true: {silent}"
    )
