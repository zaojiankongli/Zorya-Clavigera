"""每一条「有上限的读」都必须说清上限（P-216）。

P-215 把「截断要说」钉进了**模板**。可是截断的另一半在 **Core**：
handler 里的 `bounded_int(...,"limit")`
决定了壳最多能拿到几条。一条这样的读如果没有**总数**，
壳就永远不知道该说「还有多少」——**截断在跨层处重新变得不可见**。
**截断在跨层处重新变得不可见**。

这一片是一本账：**每条有上限的读必须落在三个桶之一**——

- `HAS_TOTAL`：回复里带真总数（壳因此可以说「还有 N」）；
- `PAGED`：有游标（`before_seq`/offset），壳可以用「往前翻」而不是「还有 N」；
- `CAPPED_UNDISCLOSED`：**既没有总数也没有游标**——
  这是**登记在案的缺口**，每一项都要能说出为什么今天不算账。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HANDLERS = ROOT / "core" / "src" / "sora" / "ipc" / "handlers"
DOC = ROOT / "docs" / "compose" / "spec" / "limited-reads-inventory-20261026.md"

#: Reads whose reply carries a true total. The shell can say 「还有 N 条」.
HAS_TOTAL = frozenset({"curiosity.list"})

#: Reads that answer "were there more than you showed?" without pretending to know the
#: exact total (P-217): the store is asked for one more than the display cap.
HAS_MORE_FLAG = frozenset(
    {"memory.search", "identity.history", "evidence.recent", "conversation.list"}
)

#: Reads with a cursor: the shell pages instead of counting a remainder.
PAGED = frozenset({"conversation.history", "project.step.execute"})

#: Reads that are capped and say nothing. Declared, not hidden.
CAPPED_UNDISCLOSED = frozenset(
    {
        "metacog.claims",
        "memory.insights",
        # 知识候选按状态分档读，应答里只有 shown（这次给了几条），没有总数也没有
        # 游标。管理端把上限写在面板上（「这一档最多 50 条；Core 不返回还有多少条」），
        # 壳不假装自己知道总数。
        "memory.candidates",
    }
)

BUCKETS = {
    "HAS_TOTAL": HAS_TOTAL,
    "PAGED": PAGED,
    "HAS_MORE_FLAG": HAS_MORE_FLAG,
    "CAPPED_UNDISCLOSED": CAPPED_UNDISCLOSED,
}


def _limited_reads() -> list[tuple[str, str]]:
    """(handler function name, source) for every read bounded by a `limit`."""

    found: list[tuple[str, str]] = []
    for path in sorted(HANDLERS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            limited = False
            for call in ast.walk(node):
                if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Name):
                    continue
                if call.func.id != "bounded_int" or len(call.args) < 2:
                    continue
                key = call.args[1]
                if isinstance(key, ast.Constant) and key.value == "limit":
                    limited = True
            if limited:
                found.append((node.name, ast.get_source_segment(text, node) or ""))
    return found


def _command_names() -> dict[str, str]:
    """handler function -> the command string it answers (from HANDLERS tables)."""

    mapping: dict[str, str] = {}
    for path in sorted(HANDLERS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"CommandType\.([A-Z_]+):\s*([a-z_]+),", text):
            mapping.setdefault(match.group(2), match.group(1))
    protocol = (ROOT / "core" / "src" / "sora" / "protocol" / "messages.py").read_text(
        encoding="utf-8"
    )
    values = dict(re.findall(r'^    ([A-Z_]+) = "([a-z0-9_.]+)"', protocol, re.M))
    return {func: values.get(const, const).lower() for func, const in mapping.items()}


def test_every_limited_read_is_in_a_bucket() -> None:
    names = _command_names()
    read_names = {func for func, _source in _limited_reads()}
    commands = {names.get(func, func) for func in read_names}
    classified = set().union(*BUCKETS.values())
    unclassified = sorted(commands - classified)
    assert not unclassified, (
        "these reads are capped and nobody said whether the cap is disclosed:"
        f" {unclassified}"
    )


def test_the_buckets_do_not_overlap_and_hold_no_stale_entries() -> None:
    seen: dict[str, str] = {}
    for name, bucket in BUCKETS.items():
        for command in bucket:
            assert command not in seen, f"{command} in both {seen[command]} and {name}"
            seen[command] = name
    names = _command_names()
    commands = {names.get(func, func) for func, _source in _limited_reads()}
    gone = sorted(command for command in seen if command not in commands)
    assert not gone, f"these reads no longer exist: {gone}"


def test_has_total_really_carries_a_total() -> None:
    names = _command_names()
    for func, source in _limited_reads():
        if names.get(func, func) not in HAS_TOTAL:
            continue
        assert "_total" in source, f"{func} is filed as HAS_TOTAL but has no total"


def test_a_more_flag_really_asks_for_one_extra() -> None:
    names = _command_names()
    for func, source in _limited_reads():
        if names.get(func, func) not in HAS_MORE_FLAG:
            continue
        assert "limit + 1" in source, f"{func} is filed as HAS_MORE_FLAG but reads only limit"


def test_paged_really_has_a_cursor() -> None:
    names = _command_names()
    for func, source in _limited_reads():
        if names.get(func, func) not in PAGED:
            continue
        assert "before_seq" in source or "watermark" in source, (
            f"{func} is filed as PAGED but takes no cursor"
        )


def test_the_document_lists_the_backlog() -> None:
    doc = DOC.read_text(encoding="utf-8")
    total = len(HAS_TOTAL) + len(PAGED) + len(HAS_MORE_FLAG) + len(CAPPED_UNDISCLOSED)
    assert f"有上限的读：{total} 条" in doc
    assert f"HAS_TOTAL：{len(HAS_TOTAL)} 条" in doc
    assert f"PAGED：{len(PAGED)} 条" in doc
    assert f"CAPPED_UNDISCLOSED：{len(CAPPED_UNDISCLOSED)} 条" in doc
    for command in sorted(CAPPED_UNDISCLOSED):
        assert command in doc, f"the backlog must name {command}"

#: The markers that make a read NOT silent: a cursor, a more-flag, a total.
DISCLOSURE_MARKERS = (
    "before_seq",
    "watermark",
    "has_more",
    "more",
    "_total",
)


def test_capped_reads_really_disclose_nothing() -> None:
    """P-227: the bucket is a claim, so check the claim.

    A CAPPED entry says "capped and silent". If the handler actually carries a
    cursor, a more-flag or a total, the entry is a lie -- and P-226 showed the
    ledger can be wrong: project.step.execute sat here while carrying has_more.
    """

    names = _command_names()
    offenders: list[str] = []
    for func, source in _limited_reads():
        if names.get(func, func) not in CAPPED_UNDISCLOSED:
            continue
        found = [marker for marker in DISCLOSURE_MARKERS if marker in source]
        if found:
            offenders.append(f"{func}: {found}")
    assert not offenders, (
        "these are filed as capped-and-silent but do carry a disclosure: "
        f"{offenders}"
    )

DISCLOSURE_KEYS = ("total", "has_more", "cursor", "next_cursor")


def _discloses(source: str) -> bool:
    """P-267: does this handler tell the person the list was capped?"""

    return any(key in source for key in DISCLOSURE_KEYS)


def test_a_declared_gap_must_still_be_a_gap() -> None:
    """The registry must be emptied as fixes land, or it becomes decoration."""

    sources = dict(_limited_reads())
    names = {name for name, _ in _limited_reads()}
    fixed = sorted(n for n in CAPPED_UNDISCLOSED if n in names and _discloses(sources[n]))
    assert not fixed, (
        "these reads disclose now, so the entry is stale -- delete it: " + repr(fixed)
    )

def test_the_disclosure_probe_sees_both_shapes() -> None:
    """A negative control: the probe must say yes and no."""

    assert _discloses('{"total": n}') is True
    assert _discloses("claims = await ctx.metacog.last_claims(limit=limit)") is False


def _overshoots(source: str) -> bool:
    """P-269: does this read ask for one more than it shows, then decide from that?"""

    asks_more = "limit + 1" in source or "limit+1" in source
    decides = "has_more" in source or "more = len(" in source or "capped" in source
    return asks_more and decides


def test_a_more_flag_reads_one_more_than_it_shows() -> None:
    """P-269: `has_more` must come from the SAME read as the list (P-217/P-268)."""

    sources = dict(_limited_reads())
    names = {name for name, _ in _limited_reads()}
    missing = sorted(n for n in HAS_MORE_FLAG if n in names and not _overshoots(sources[n]))
    assert not missing, (
        "these read their list and their truth in two reads: " + repr(missing)
    )
    """A negative control: a two-read list must be rejected by the probe."""

    assert _overshoots("rows = await s.list(limit=limit + 1)\nmore = len(rows) > limit") is True
    assert _overshoots("rows = await s.list(limit=limit)\nmore = len(rows) > limit") is False


def test_the_overshoot_probe_sees_both_shapes() -> None:
    """A negative control: a two-read list must be rejected by the probe."""

    assert _overshoots("rows = await s.list(limit=limit + 1)\nmore = len(rows) > limit") is True
    assert _overshoots("rows = await s.list(limit=limit)\nmore = len(rows) > limit") is False
