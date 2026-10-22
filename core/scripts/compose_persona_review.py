"""Compose the local blind-review sheet from a provider A/B run.

Input: the --json-out artifact of `eval_persona_dialogue.py --provider`
(metrics + per-case replies for the old/new persona profiles). Output:

* a markdown review sheet with randomized variant order and NO profile labels;
* a SIDECAR mapping file (case -> variant slot -> profile), the only place the
  answer exists, plus the seed that produced the order.

Why a sidecar and not a reveal section at the bottom of the sheet: an answer
printed on the same page is one scroll away, which is not a blind review. The
previous version shuffled in memory and threw the order away -- the sheet could
be generated and could never be revealed, so the human judgement this whole A/B
exists for could not be used (audit G-06).

The header also declares WHAT the arms differ by (computed from the shipped
registry, not from prose) and, when the provider artifact carries it, how many
cases actually had two different prompts in this run. The shipped arms share
their static persona blocks, so "no difference in the replies" must not be read
as "the persona made no difference" (audit G-06).
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path
from typing import Any


def shuffle_plan(
    case_ids: list[str], profile_ids: list[str], *, seed: int
) -> dict[str, list[str]]:
    """The variant order for every case -- one function, so sheet and mapping agree."""

    rng = random.Random(seed)
    plan: dict[str, list[str]] = {}
    for case_id in case_ids:
        order = list(profile_ids)
        rng.shuffle(order)
        plan[case_id] = order
    return plan


def arm_difference(profile_ids: list[str]) -> dict[str, Any]:
    """What the A/B arms differ by, computed from the shipped registry.

    Content, not prose: the two registered profiles are compared block by block,
    and the droppable half is compared separately (it is the only thing
    `conversation-v1` and `conversation-v2` differ by in the shipped version).
    """

    from sora.persona.registry import (
        DEFAULT_PERSONA_PROFILE_REGISTRY,
        persona_output_rules,
    )

    shapes: dict[str, dict[str, str]] = {}
    droppable: dict[str, bool] = {}
    for profile_id in profile_ids:
        profile = DEFAULT_PERSONA_PROFILE_REGISTRY.select(profile_id)
        if profile is None:
            shapes[profile_id] = {}
        else:
            shapes[profile_id] = {
                block.id: block.text for block in profile.sorted_blocks()
            }
        droppable[profile_id] = bool(persona_output_rules(profile_id))

    all_ids = sorted({block_id for blocks in shapes.values() for block_id in blocks})
    differing = [
        block_id
        for block_id in all_ids
        if len({blocks.get(block_id) for blocks in shapes.values()}) > 1
    ]
    only_some = sorted(
        {profile_id for profile_id, has in droppable.items() if has}
    )
    return {
        "differing_blocks": differing,
        "droppable_profiles": only_some,
        "droppable_identical": len(set(droppable.values())) == 1,
    }


def compose(data: dict, *, seed: int, mapping_name: str) -> str:
    replies = data.get("replies") or {}
    cases = {case["id"]: case for case in data.get("cases", [])}
    metrics = data.get("metrics") or {}
    profiles = list(metrics.get("profile_ids") or ["a", "b"])
    plan = shuffle_plan(sorted(replies), profiles, seed=seed)
    lines = [
        "# Persona 盲评表（本地人工评审用）",
        "",
        f"- 数据集：{metrics.get('dataset_id')} v{metrics.get('dataset_version')}",
        f"- 模型：{metrics.get('chat_model')}",
        f"- 变体数：{len(profiles)}（标签已隐去，答案随机排列）",
        f"- 打乱种子：{seed}（同一种子会重放同一顺序）",
        "- 评分：每项 1-5 分；最后选出你更喜欢的变体。",
        "- **评完之前不要打开揭盲文件**，打开就不再是盲评。",
        f"- 揭盲文件：{mapping_name}（与本表同目录；里面是每个变体对应哪个 profile）",
        "",
    ]
    difference = arm_difference(profiles)
    if difference["differing_blocks"] or not difference["droppable_identical"]:
        static = (
            "静态人格**完全相同**"
            if not difference["differing_blocks"]
            else "静态人格块 **" + "、".join(difference["differing_blocks"]) + "** 不同"
        )
        if difference["droppable_identical"]:
            droppable = (
                "可丢的那一半**两臂都有**"
                if difference["droppable_profiles"]
                else "两臂**都没有**可丢的那一半"
            )
        else:
            droppable = (
                "可丢的那一半**只在 "
                + str(len(difference["droppable_profiles"]))
                + "/"
                + str(len(profiles))
                + " 臂上有**"
            )
        lines.append(f"- 两臂差异：{static}；{droppable}（表内不印 profile id）。")
    else:
        lines.append(
            "- 两臂差异：**两臂的人格与规则完全相同**——这份 A/B **不能说明人格差异**。"
        )
    # cases_judged is the count the arm reading itself used; older artifacts
    # (before the field existed) still carry the dataset size, which the run
    # sets to the number of cases it actually ran.
    judged = metrics.get("cases_judged", metrics.get("dataset_case_count"))
    differing = metrics.get("cases_with_differing_arms")
    if judged is not None and differing is not None:
        lines.append(
            f"- 本轮生效读数：{differing}/{judged} 个 case 的两臂提示词**真的不同**"
            f"（其余 case 里可丢的那一块被窗口丢掉了，那不是人格的结论）。"
        )
    else:
        lines.append(
            "- 本轮生效读数：产物里没有这个读数（旧版评测脚本）——"
            "**无法确认两臂提示词是否真的不同**，"
            "读出的「没差别」可能只是工具的结果。"
        )
    lines.append("")

    for case_id in sorted(replies):
        variants = replies[case_id]
        order = [profile_id for profile_id in plan[case_id] if profile_id in variants]
        case = cases.get(case_id, {})
        lines.append(f"## {case_id}（意图：{case.get('intent', '?')}）")
        lines.append("")
        lines.append(f"**用户**：{case.get('user_text', '?')}")
        lines.append("")
        for slot, profile_id in enumerate(order):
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
    lines.append(f"打开 {mapping_name} 揭盲，把分数按那里的 profile 对回去。")
    lines.append("本表不印答案（印了就不算盲评）。")
    lines.append("")
    return "\n".join(lines)


def build_mapping(data: dict, *, seed: int) -> dict[str, Any]:
    """The sidecar: reproducibility seed + the only copy of the answer."""

    replies = data.get("replies") or {}
    metrics = data.get("metrics") or {}
    profiles = list(metrics.get("profile_ids") or [])
    plan = shuffle_plan(sorted(replies), profiles, seed=seed)
    return {
        "seed": seed,
        "dataset_id": metrics.get("dataset_id"),
        "dataset_version": metrics.get("dataset_version"),
        "chat_model": metrics.get("chat_model"),
        "profile_ids": profiles,
        "mapping": {
            case_id: {
                chr(ord("A") + slot): profile_id
                for slot, profile_id in enumerate(order)
            }
            for case_id, order in plan.items()
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compose persona blind review sheet")
    parser.add_argument("--from", dest="source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20260926)
    parser.add_argument(
        "--mapping-out",
        type=Path,
        default=None,
        help="where the reveal mapping goes (default: <out>.mapping.json)",
    )
    args = parser.parse_args(argv)

    data = json.loads(args.source.read_text(encoding="utf-8"))
    mapping_path = args.mapping_out or args.out.with_name(
        args.out.stem + ".mapping.json"
    )
    sheet = compose(data, seed=args.seed, mapping_name=mapping_path.name)
    mapping = build_mapping(data, seed=args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(sheet, encoding="utf-8")
    mapping_path.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    print(f"PERSONA_REVIEW_COMPOSED {args.out}")
    print(f"PERSONA_REVIEW_MAPPING {mapping_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
