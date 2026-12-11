# 盲评素材：把真实对话匿名化后写成一份可读的评审表，人来打分。
#
# 自动化指标只能指出哪里可疑；「像不像人」只有人能判。这个脚本不做判定，
# 只把素材排好：场景、她的回复、对方的下一句（反应），以及四类常见问题的
# 关键词提示，供评审者勾选。

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

PROBLEMS: dict[str, tuple[str, ...]] = {
    "客服腔": ("希望这能帮到你", "作为一个", "很高兴", "还有什么需要", "综上所述"),
    "急着给建议": ("你可以试试", "建议你", "不如先", "最好是", "应该先"),
    "总结腔": ("总之", "总的来说", "总结一下", "这一轮"),
    "没有具体内容": (),
}


def load(db_path: Path, limit: int) -> list[dict[str, object]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT conversation_id, role, content, created_at
        FROM messages
        WHERE status = 'complete' AND content != ''
        ORDER BY rowid DESC
        LIMIT :limit
        """,
        {"limit": limit},
    ).fetchall()
    conn.close()
    return [dict(row) for row in reversed(rows)]


def pairs(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """把消息配成 (对方说的, 她的回复, 对方下一句) 的回合。"""

    out: list[dict[str, object]] = []
    for index, row in enumerate(rows):
        if row["role"] != "assistant":
            continue
        before = rows[index - 1] if index > 0 else None
        after = rows[index + 1] if index + 1 < len(rows) else None
        out.append(
            {
                "conversation_id": row["conversation_id"],
                "user": str(before["content"]) if before and before["role"] == "user" else "",
                "assistant": str(row["content"]),
                "next_user": str(after["content"]) if after and after["role"] == "user" else "",
                "created_at": row["created_at"],
            }
        )
    return out


def flags(reply: str) -> list[str]:
    hits = [
        name for name, needles in PROBLEMS.items() if needles and any(n in reply for n in needles)
    ]
    return hits


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int, default=200)
    args = parser.parse_args()
    rows = load(Path(args.db), args.limit)
    items = pairs(rows)
    for index, item in enumerate(items, start=1):
        item["index"] = index
        item["flags"] = flags(str(item["assistant"]))
    Path(args.out).write_text(
        json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"turns={len(items)} flagged={sum(1 for i in items if i['flags'])}")


if __name__ == "__main__":
    main()
