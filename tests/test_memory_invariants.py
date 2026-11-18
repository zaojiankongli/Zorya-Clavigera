from __future__ import annotations

import pytest

from sora.memory.graphs import _graphs_from_rows
from sora.memory.invariants import check_invariants


def _row(**overrides):
    row = {
        "item_id": "item-1",
        "owner": "user",
        "subject": "user",
        "audience_json": '["private"]',
        "context": "private",
        "relation": "familiar",
        "sensitivity": "normal",
        "role": "friend",
    }
    row.update(overrides)
    return row


def test_valid_graphs_have_no_violations() -> None:
    graphs = _graphs_from_rows([_row()])
    assert check_invariants(graphs) == []


def test_public_sensitive_is_a_violation() -> None:
    graphs = _graphs_from_rows(
        [
            _row(
                audience_json='["public"]',
                context="live",
                sensitivity="sensitive",
            )
        ]
    )
    violations = check_invariants(graphs)
    assert any("uncertain_conservative" in item for item in violations)


def test_empty_audience_is_a_violation() -> None:
    graphs = _graphs_from_rows([_row(audience_json="[]")])
    violations = check_invariants(graphs)
    assert any("default_deny" in item for item in violations)


def test_public_outside_live_is_a_violation() -> None:
    graphs = _graphs_from_rows(
        [_row(audience_json='["public"]', context="private")]
    )
    violations = check_invariants(graphs)
    assert any("minimal_visibility" in item for item in violations)
