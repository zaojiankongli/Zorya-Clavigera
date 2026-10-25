"""Build the progress index from the ledger (P-202).

Usage:

    uv run python scripts/build_progress_index.py            # rewrite the index
    uv run python scripts/build_progress_index.py --check    # exit 1 when it is stale
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "docs" / "compose" / "spec" / "progress-consolidation-20261019.md"
INDEX = ROOT / "docs" / "compose" / "spec" / "progress-index-20261026.md"
BUCKET = 50


def ledger_rows() -> list[tuple[str, str, list[str], str]]:
    rows: list[tuple[str, str, list[str], str]] = []
    for line in LEDGER.read_text(encoding="utf-8").split(chr(10)):
        match = re.match(r"\| (P-\d+)", line)
        if not match:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        desc = cells[1] if len(cells) > 1 else ""
        date = cells[-1] if cells else ""
        summary = re.sub(r"^P-\d+（[^）]*）", "", desc).strip()
        summary = re.sub(r"\s+", " ", summary)
        gates = sorted(
            set(re.findall(r"(test_[a-z0-9_]+\.py|scripts/[a-z0-9_]+\.py)", desc))
        )
        rows.append((match.group(1), summary[:90], gates, date))
    return rows


def bucket_of(pid: str) -> int:
    return (int(pid.split("-")[1]) // BUCKET) * BUCKET


def render(rows: list[tuple[str, str, list[str], str]]) -> str:
    out: list[str] = [
        "---",
        "feature: progress-index",
        "status: 由脚本生成（P-202）；改动请重新运行 scripts/build_progress_index.py",
        "updated: 2026-10-26",
        "---",
        "",
        "# 进度索引",
        "",
        "**这张表不是手写的。** 每一条都由 `scripts/build_progress_index.py` 从账本",
        "`progress-consolidation-20261019.md` 抽出（括号里的域、门文件名、日期），",
        "再由 `tests/test_progress_index_current.py` **双向**核对：",
        "账本多一条、索引少一条，门就红。",
        "",
        "## 怎么用",
        "",
        "- 找「某一域的门」：搜关键词，或看最后一列的门文件名；",
        "- 找「哪一片定的这条规矩」：搜规矩里的词",
        "  （「余数」「截断」「seq」「STALE」「广播」）；",
        "- 想看完整叙述：回到账本，每行末尾有日期。",
        "",
        "## 总览",
        "",
        "| 区间 | 条数 |",
        "|---|---|",
    ]
    buckets: dict[int, list[tuple[str, str, list[str], str]]] = {}
    for row in rows:
        buckets.setdefault(bucket_of(row[0]), []).append(row)
    for start in sorted(buckets):
        label = f"| P-{start} – P-{start + BUCKET - 1} | {len(buckets[start])} |"
        out.append(label)
    out.append(f"| **合计** | **{len(rows)}** |")
    out.append("")
    for start in sorted(buckets):
        out.append(f"## P-{start} – P-{start + BUCKET - 1}")
        out.append("")
        out.append("| 片 | 摘要 | 门/脚本 | 日期 |")
        out.append("|---|---|---|---|")
        for pid, summary, gates, date in buckets[start]:
            gate_cell = "、".join(f"`{gate}`" for gate in gates) if gates else "—"
            out.append(f"| {pid} | {summary} | {gate_cell} | {date} |")
        out.append("")
    return chr(10).join(out)


def main(argv: list[str]) -> int:
    rows = ledger_rows()
    rendered = render(rows)
    if "--check" in argv:
        current = INDEX.read_text(encoding="utf-8") if INDEX.exists() else ""
        if current != rendered:
            print("PROGRESS_INDEX_STALE: run scripts/build_progress_index.py")
            return 1
        print(f"PROGRESS_INDEX_CURRENT {len(rows)} rows")
        return 0
    INDEX.write_text(rendered, encoding="utf-8", newline="")
    print(f"PROGRESS_INDEX_WRITTEN {len(rows)} rows -> {INDEX.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))