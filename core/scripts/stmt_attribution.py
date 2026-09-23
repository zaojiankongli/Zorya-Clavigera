"""Attribute every SQL statement in a turn to the sora function that issued it.

Run: uv run --project core --directory core python scripts/_stmt_attribution.py

Counting statements per scenario says how much work happens; this says where it
comes from. It walks the Python stack at before_cursor_execute time and bills the
statement to the innermost sora.* frame, so the next optimization is aimed at a
function rather than at a guess.
"""

from __future__ import annotations

import asyncio
import collections
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

BILLING: collections.Counter = collections.Counter()


def _attribute() -> None:
    """Bill the statement to the innermost sora frame on the *async* stack.

    The DBAPI call runs inside a greenlet, so walking the stack from the
    before_cursor_execute event sees only greenlet machinery. Patching the
    async-level execute instead keeps the caller's coroutine frames in view.
    """
    frame = sys._getframe(2)
    owner = "<unknown>"
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module.startswith("sora.") or module == "sora":
            # First sora frame walking outward is the innermost caller, which is
            # the function that actually decided to issue this statement.
            owner = f"{module}:{frame.f_code.co_name}"
            break
        frame = frame.f_back
    BILLING[owner] += 1


def install() -> None:
    from sqlalchemy.ext.asyncio.engine import AsyncConnection, AsyncEngine

    for cls, name in (
        (AsyncConnection, "execute"),
        (AsyncConnection, "exec_driver_sql"),
    ):
        original = getattr(cls, name)

        def make(original):
            async def wrapper(self, *args, **kwargs):
                _attribute()
                return await original(self, *args, **kwargs)

            return wrapper

        setattr(cls, name, make(original))


async def scenario_turn(tmp: Path, turns: int) -> None:
    from sora.application.conversation import ConversationStore
    from sora.cognition.commit import CognitiveCommitter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.cognition.store import CognitionStore
    from sora.ports.model import OfflineModel
    from sora.runtime.runs import RunController
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp / "attr.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cog = CognitionStore(engine)
    controller = RunController(
        store,
        OfflineModel(),
        emit=lambda *a, **k: asyncio.sleep(0),
        cognition=cog,
        emotion=AppraisalEmotionStore(engine),
        relationship=SelfRelationshipStore(engine),
        committer=CognitiveCommitter(engine),
    )
    cid = await store.create_conversation()
    BILLING.clear()
    for i in range(turns):
        result = await controller.send(conversation_id=cid, text=f"我叫阿策，喜欢咖啡 {i}")
        run_id = result["run_id"]
        while True:
            run = await store.get_run(run_id)
            if run is not None and run.status in {"complete", "cancelled", "error"}:
                break
            await asyncio.sleep(0.001)
    await dispose_engine(engine)


async def main() -> int:
    install()
    turns = 10
    with tempfile.TemporaryDirectory(prefix="sora-attr-", ignore_cleanup_errors=True) as raw:
        await scenario_turn(Path(raw), turns)
    total = sum(BILLING.values())
    print(f"statements per turn: {total / turns:.1f}  (over {turns} turns)")
    print()
    print(f"{'statements/turn':>15}  caller")
    for owner, count in BILLING.most_common(25):
        print(f"{count / turns:>15.1f}  {owner}")
    print("\nSTMT_ATTRIBUTION_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
