"""Command dispatch is table-only (architecture-evolution v2.1 §A2, R1).

Mechanism + assembly pins: every protocol command resolves through a domain
handler table, and handle_command itself carries no per-command branches.
"""

from __future__ import annotations

import ast
import inspect

from sora.ipc import server
from sora.protocol import CommandType

# Declared in the protocol but never served (pre-dates the R1 move: the
# if-chain had no branch for it either). Remove once a handler exists.
KNOWN_UNHANDLED = {"identity.snapshot"}


def test_every_command_type_has_a_handler() -> None:
    registered = set(server._REGISTERED_HANDLERS)
    missing = {str(c) for c in CommandType} - registered - KNOWN_UNHANDLED
    assert not missing, f"CommandType without a handler: {sorted(missing)}"


def test_known_unhandled_list_is_not_stale() -> None:
    assert not KNOWN_UNHANDLED & set(server._REGISTERED_HANDLERS)


def test_handle_command_has_no_per_command_branches() -> None:
    tree = ast.parse(inspect.getsource(server.handle_command))
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            text = ast.unparse(node)
            assert "envelope.type" not in text, f"if-chain branch crept back: {text}"
