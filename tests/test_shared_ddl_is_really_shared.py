"""ADR-03 / 架构演进 §A5：一张表只有一份建表语句，两份轨道共用同一个函数。"""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "core" / "src" / "sora"
_DEF = re.compile(r"^async def (ensure_[a-z0-9_]*_tables)\(conn", re.MULTILINE)


def _ensure_functions() -> set[str]:
    """源码里定义的全部共用建表函数。"""

    names: set[str] = set()
    for path in SRC.rglob("*.py"):
        names.update(_DEF.findall(path.read_text(encoding="utf-8")))
    return names


def _call_sites(name: str) -> set[str]:
    """调用过这个名字的模块（相对 SRC 的路径）。"""

    callers: set[str] = set()
    pattern = re.compile(rf"\b{name}\(conn\)")
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            callers.add(str(path.relative_to(SRC)).replace("\\", "/"))
    return callers


#: 独立数据库的建表函数：表不在 state.db，没有迁移轨道可共用。
#: 这些函数只被自己那个库的 store 入口调用，仍然是一张表一份建表语句。
SEPARATE_DATABASE: dict[str, str] = {
    "ensure_memory_tables": (
        "独立记忆库 memory-independent.db 的表；state.db 的迁移轨道不建这些表"
    ),
}

#: 只有迁移轨道调用、没有对应 store 入口的建表函数。清单只减不增：
#: 每一项都说明那张表只在迁移里建，没有第二条路径需要它。
MIGRATION_ONLY: dict[str, str] = {
    "ensure_assertion_retrieval_stats_tables": (
        "0063 迁移单独建；写入方是检索与事实层，它们不自己建表"
    ),
}


def test_every_shared_ddl_function_is_used_by_two_tracks() -> None:
    """共用函数被两处调用：迁移轨道一处，store 自己的入口一处。"""

    functions = _ensure_functions()
    assert functions, "没有找到任何共用建表函数"

    lonely = {
        name: sorted(_call_sites(name))
        for name in sorted(functions)
        if len(_call_sites(name)) < 2
        and name not in MIGRATION_ONLY
        and name not in SEPARATE_DATABASE
    }
    assert not lonely, f"这些共用函数只有一个调用方，说明另一条轨道另写了一份：{lonely}"


def test_the_migration_only_list_has_no_stale_entries() -> None:
    """清单里多写一条同样要红：那张函数已经有第二个调用方了。"""

    stale = [
        name
        for name in MIGRATION_ONLY
        if name not in _ensure_functions() or len(_call_sites(name)) >= 2
    ]
    assert not stale, f"这些条目已经不需要了，删掉：{stale}"


def test_the_migration_track_calls_them_all() -> None:
    """迁移轨道必须逐个调用：漏一个就是两份建表语句。"""

    db = (SRC / "store" / "db.py").read_text(encoding="utf-8")
    missing = [
        name
        for name in sorted(_ensure_functions())
        if f"{name}(conn)" not in db and name not in SEPARATE_DATABASE
    ]
    assert not missing, f"迁移轨道没有调用：{missing}"


def test_no_shared_function_is_defined_twice() -> None:
    """同名函数只有一处定义。"""

    seen: dict[str, list[str]] = {}
    for path in SRC.rglob("*.py"):
        for name in _DEF.findall(path.read_text(encoding="utf-8")):
            seen.setdefault(name, []).append(str(path.relative_to(SRC)).replace("\\", "/"))
    duplicated = {name: where for name, where in seen.items() if len(where) > 1}
    assert not duplicated, f"这些共用函数被定义了不止一次：{duplicated}"
