"""Per-domain command handler tables (architecture-evolution v2.1 §A2).

Each module in this package exports ``HANDLERS: dict[CommandType, Handler]``
for one domain; ``sora.ipc.server.handle_command`` resolves every command
through the merged table (the legacy if-chain is gone). Handlers are plain
``async def (ctx, envelope) -> Envelope`` -- the CoreContext is the
dependency bundle, unchanged. A new command is a new entry in its domain's
table; a new domain is a new module listed in ``_merged_command_handlers``.

The R1 migration was MOVE ONLY: every branch body is AST-identical to the
if-chain it came from (same guards, error codes, payloads). The one dropped
branch was an unreachable duplicate ``identity.get``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

Handler = Any  # async (CoreContext, Envelope) -> Envelope; typed loosely
# because CoreContext lives in server.py (import would be circular here).


def now_local() -> datetime:
    """Local calendar clock for life-phase derivation (local day matters).

    Lives here (not server.py) so domain handlers do not import BACK into
    the server module -- the dependency arrow stays server -> handlers.
    """
    return datetime.now().astimezone()
