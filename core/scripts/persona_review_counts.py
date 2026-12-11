# 盲评计数：只统计可判定的形状，不做最终结论。
#
# 三类问题各有可判定的信号：
#   * 错位：回复里没有出现上一条用户消息的任何具体名词，却出现了更早那条的名词；
#   * 答非所问：用户问句以「吗/呢/什么/怎么/为什么」结尾，回复里既没有对应内容，
#     也不是一个直接答案（直接答案常常很短，所以短回复单独归类，不算问题）；
#   * 连续给建议：连续两轮回复都出现建议句式。
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ADVICE = ("你可以试试", "建议你", "不如先", "最好是", "应该先", "先别", "先挑", "先吃", "先去")
QUESTION = re.compile(r"[吗呢？?]$|什么|怎么|为什么|哪")
STOP = set("的了是在我你他她它啊吧呢吗和就都也还这那个一不有")
#: 短回复常常是直接答案（「咖啡。」「在。」），字面不重合不代表答非所问。
SHORT_REPLY = 12


def keywords(text: str) -> set[str]:
    """两字以上的中文片段，用来判断回复有没有接住这句话。"""

    chunks = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    out: set[str] = set()
    for chunk in chunks:
        for size in (2, 3):
            for index in range(len(chunk) - size + 1):
                piece = chunk[index : index + size]
                if all(char in STOP for char in piece):
                    continue
                out.add(piece)
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in", dest="src", required=True)
    args = parser.parse_args()
    items = json.loads(Path(args.src).read_text(encoding="utf-8"))
    by_conversation: dict[str, list[dict]] = {}
    for item in items:
        by_conversation.setdefault(str(item["conversation_id"]), []).append(item)

    misaligned: list[tuple[str, str, str]] = []
    unanswered: list[tuple[str, str, str]] = []
    advice_runs: list[tuple[str, str, str]] = []
    for conversation_id, turns in by_conversation.items():
        previous_advice = False
        for index, item in enumerate(turns):
            user = str(item.get("user") or "")
            reply = str(item.get("assistant") or "")
            if not user or not reply:
                continue
            user_words = keywords(user)
            reply_words = keywords(reply)
            if user_words and not (user_words & reply_words) and index > 0:
                earlier = keywords(str(turns[index - 1].get("user") or ""))
                if earlier & reply_words:
                    misaligned.append((conversation_id[:8], user[:40], reply[:60]))
            if (
                QUESTION.search(user)
                and len(reply) >= SHORT_REPLY
                and not (user_words & reply_words)
            ):
                unanswered.append((conversation_id[:8], user[:40], reply[:60]))
            advice = any(word in reply for word in ADVICE)
            if advice and previous_advice:
                advice_runs.append((conversation_id[:8], user[:40], reply[:60]))
            previous_advice = advice

    print(
        f"turns={len(items)} misaligned={len(misaligned)} "
        f"unanswered={len(unanswered)} advice_runs={len(advice_runs)}"
    )
    groups = (
        ("MISALIGNED", misaligned),
        ("UNANSWERED", unanswered),
        ("ADVICE", advice_runs),
    )
    for name, rows in groups:
        print(f"--- {name}")
        for conversation, user, reply in rows[:10]:
            left = user.replace(chr(10), " ")
            right = reply.replace(chr(10), " ")
            print("   ", conversation, "|", left, "=>", right)


if __name__ == "__main__":
    main()
