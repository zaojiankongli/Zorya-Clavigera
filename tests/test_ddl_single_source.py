"""Every table is declared by exactly one CREATE TABLE in Core (architecture-evolution §A5).

A store's in-process ``ensure_schema`` and its numbered migration must run the
same DDL. The first attempt at this (a ``register_tables`` registry) was never
read by anything, and the one feature it covered, companion_life, kept two
inlined copies whose seed rows had already drifted. The working pattern is a
shared ``ensure_*_tables(conn)`` callable both tracks execute; this test makes
"one declaration per table" a property of the source rather than a convention.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"
CREATE = re.compile(r"CREATE\s+(?:VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)")

# The migration runner creates its own ledger before it can apply 0001 (which
# also declares it, for databases built from INITIAL_SQL directly).
BOOTSTRAP = {"schema_migrations"}


def _declarations() -> Counter[str]:
    counts: Counter[str] = Counter()
    for path in SRC.rglob("*.py"):
        counts.update(CREATE.findall(path.read_text(encoding="utf-8")))
    return counts


def test_each_table_has_one_declaration() -> None:
    counts = _declarations()
    assert counts, "scanner found no CREATE TABLE at all"
    dup = sorted(f"{t} x{n}" for t, n in counts.items() if n > 1 and t not in BOOTSTRAP)
    assert not dup, f"tables declared more than once (share one ensure_*_tables): {dup}"


def test_bootstrap_exceptions_are_still_needed() -> None:
    counts = _declarations()
    assert all(counts[t] > 1 for t in BOOTSTRAP), "BOOTSTRAP entry no longer duplicated"
