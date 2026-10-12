"""ADR §5 table groups match the schema a fresh migration produces.

The ADR's "建议的表组" listed 40-odd tables that went unchecked for months:
18 were never built under those names and 70 real tables were in no group.
The table now has a third column (实际) bound to the migrated database, both
ways, the same way test_adr_packages binds §3.1 to pyproject.
"""

from __future__ import annotations

import re
from pathlib import Path

from sqlalchemy import text

from sora.store import apply_migrations, create_engine, dispose_engine

ADR = Path(__file__).resolve().parents[1] / "docs" / "spec" / "companion-architecture-v2.md"


def _rows() -> list[tuple[list[str], str]]:
    doc = ADR.read_text(encoding="utf-8")
    section = doc[doc.index("### ADR-04") : doc.index("### ADR-05")]
    rows: list[tuple[list[str], str]] = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] == "原建议表组" or set(cells[0]) <= {"-"}:
            continue
        proposed = [n.strip() for n in cells[0].split(",") if re.fullmatch(r"\s*[a-z_*]+\s*", n)]
        rows.append((proposed, cells[2]))
    return rows


async def _schema(tmp_path: Path) -> set[str]:
    engine = await create_engine(tmp_path / "adr.db")
    try:
        await apply_migrations(engine)
        async with engine.connect() as conn:
            rows = (
                await conn.execute(text("SELECT name, sql FROM sqlite_master WHERE type = 'table'"))
            ).all()
    finally:
        await dispose_engine(engine)
    virtual = [n for n, sql in rows if (sql or "").upper().startswith("CREATE VIRTUAL")]
    # FTS5 shadow tables belong to their virtual table.
    return {
        n
        for n, _ in rows
        if not n.startswith("sqlite_") and not any(n.startswith(f"{v}_") for v in virtual)
    }


async def test_adr_table_groups_match_schema(tmp_path: Path) -> None:
    rows = _rows()
    assert len(rows) > 10, "ADR §5 table not found"
    actual = await _schema(tmp_path)
    problems: list[str] = []
    listed: set[str] = set()
    for proposed, mapped in rows:
        names = set(re.findall(r"`([a-z_]+)`", mapped))
        listed |= names
        problems += [f"ADR lists `{n}` but the schema has no such table" for n in names - actual]
        if mapped.startswith("未建"):
            built = [p for p in proposed if p in actual]
            problems += [f"row says 未建 but `{p}` now exists" for p in built]
    problems += [f"table `{t}` is in no ADR §5 row" for t in sorted(actual - listed)]
    assert not problems, "\n".join(problems)
