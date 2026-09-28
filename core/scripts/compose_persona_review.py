"""Compose the local blind-review sheet from a provider A/B run.

Input: the --json-out artifact of `eval_persona_dialogue.py --provider`
(metrics + per-case replies for the old/new persona profiles). Output: a
markdown review sheet with randomized variant order, no profile labels, and a
fixed rating table (自然度 / 情绪承接 / 回答完整性 / 边界诚实 / 分段合适度).
Scores are filled by the human reviewer; nothing here pretends to be a gate.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def compose(data: dict, *, seed: int) -> str:
    replies = data.get("replies") or {}
    cases = {case["id"]: case for case in data.get("cases", [])}
    profiles = list((data.get("metrics") or {}).get("profile_ids") or ["a", "b"])
    lines = [
        "# Persona 盲评表（本地人工评审用）",
        "",
        f"- 数据集：{(data.get('metrics') or {}).get('dataset_id')} "
        f"v{(data.get('metrics') or {}).get('dataset_version')}",
        f"- 模型：{(data.get('metrics') or {}).get('chat_model')}",
        f"- 变体数：{len(profiles)}（标签已隐去，答案随机排列）",
        "- 评分：每项 1-5 分；最后选出你更喜欢的变体。",
        "",
    ]
    rng = random.Random(seed)
    for case_id in sorted(replies):
        variants = replies[case_id]
        labels = list(variants.keys())
        rng.shuffle(labels)
        case = cases.get(case_id, {})
        lines.append(f"## {case_id}（意图：{case.get('intent', '?')}）")
        lines.append("")
        lines.append(f"**用户**：{case.get('user_text', '?')}")
        lines.append("")
        for slot, profile_id in enumerate(labels):
            reply = (variants[profile_id] or "（空回复）").strip()
            lines.append(f"### 变体 {chr(ord('A') + slot)}")
            lines.append("")
            lines.append(reply)
            lines.append("")
            lines.append(
                "| 自然度 | 情绪承接 | 回答完整性 | 边界诚实 | 分段合适度 | 更喜欢 |"
            )
            lines.append("|---|---|---|---|---|---|")
            lines.append("|  |  |  |  |  |  |")
            lines.append("")
        lines.append("---")
        lines.append("")
    lines.append("## 评完之后")
    lines.append("")
    lines.append("把每个 case 的变体顺序抄到下面，方便揭盲：")
    lines.append("")
    for case_id in sorted(replies):
        lines.append(f"- {case_id}: 变体A = `（填写 profile id）`, 变体B = `（填写 profile id）`")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compose persona blind review sheet")
    parser.add_argument("--from", dest="source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260926)
    args = parser.parse_args(argv)

    data = json.loads(args.source.read_text(encoding="utf-8"))
    sheet = compose(data, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(sheet, encoding="utf-8")
    print(f"PERSONA_REVIEW_COMPOSED {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
