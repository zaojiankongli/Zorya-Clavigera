"""Per-domain command handler tables (architecture-evolution v2.1 §A2).

Each module in this package exports ``HANDLERS: dict[CommandType, Handler]``
for one domain; ``sora.ipc.server.handle_command`` resolves commands through
the merged table first and falls back to the legacy if-chain while domains
migrate. Handlers are plain ``async def (ctx, envelope) -> Envelope`` -- the
CoreContext is the dependency bundle, unchanged.

Migration discipline: MOVE ONLY. A domain's branches are copied verbatim
from the if-chain (same guards, same error codes, same payloads); the wire
surface is pinned by the protocol regeneration having no diff and by the
existing IPC tests staying green.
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
