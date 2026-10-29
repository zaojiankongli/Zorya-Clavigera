"""Print one or more REAL diary drafts for a human to read (P-112 / audit G-09).

The diary writer shipped in P-110 with fake-model tests: it proves the
mechanics, not the quality. The ruler (docs/persona/diary-samples.md) says the
engine's output must be judged by a person -- 具体细节 / 主观偏见 / 没说完的话 --
and there is no machine check for that. This script exists to produce the
artifact a person can read: it seeds a few REAL-shaped day facts, calls the
CONFIGURED chat provider once per draft, and writes the exact stored page
(header tags + prose) to a markdown file.

It never touches the user's data directory: every draft gets its own temporary
database, and the provider settings are read from the normal config path (the
key is never printed). With no provider it prints SKIP and exits 0 -- the same
honest-empty rule the product uses.

Run:
    uv run python scripts/diary_preview.py --count 3 --out ../dist/diary-preview.md
"""

from __future__ import annotations

import argparse
import asyncio
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# The preview builds its own databases; keep temp files out of the repo.
from sora.scratch import pin_scratch_root_or_force

#: Three facts a real day could produce. They are ordinary on purpose: the
#: ruler's examples are small, specific moments, not achievements.
SEED_FACTS: tuple[str, ...] = (
    "我把「桌边短篇」的第二段写完了，比上一段短，但我自己更愿意读。",
    "下午整理一份材料的标注，还剩两页没看完，眼睛有点酸。",
    "晚上在窗边站了一会儿，楼下有人在练琴，弹错了好几次。",
)

MOOD = {"valence": 0.42, "arousal": 0.55}


async def _one_draft() -> dict[str, Any] | None:
    from sqlalchemy import text

    from sora.application.diary import DiaryStore, DiaryWriter
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.cognition.relationship import SelfRelationshipStore
    from sora.ports.model import OpenAICompatibleModel
    from sora.ports.model_profiles import openai_settings
    from sora.presence.life_day import LifeDayStore
    from sora.store import apply_migrations, create_engine, dispose_engine

    settings = openai_settings()
    if settings is None:
        return None
    now = datetime.now(UTC)
    with tempfile.TemporaryDirectory(
        prefix="sora-diary-preview-", ignore_cleanup_errors=True
    ) as temporary:
        engine = await create_engine(Path(temporary) / "diary-preview.db")
        await apply_migrations(engine)
        try:
            life_day = LifeDayStore(engine)
            await life_day.ensure_schema()
            for fact in SEED_FACTS:
                await life_day.append(kind="step_completed", summary=fact, at=now)
            emotion = AppraisalEmotionStore(engine)
            await emotion.update_mood(
                valence=float(MOOD["valence"]),
                arousal=float(MOOD["arousal"]),
                alpha=1.0,
            )
            relationship = SelfRelationshipStore(engine)
            await relationship.ensure_row()
            async with engine.begin() as conn:
                await conn.execute(
                    text(
                        "UPDATE relationship_state SET trust = 0.55, "
                        "familiarity = 0.2 WHERE id = 1"
                    )
                )
            store = DiaryStore(engine)
            writer = DiaryWriter(
                store,
                OpenAICompatibleModel(settings),
                life_day=life_day,
                emotion=emotion,
                relationship=relationship,
                deadline_s=120.0,
            )
            entry = await writer.maybe_write(now)
            if entry is None:
                return {"error": "writer produced nothing (provider failure or empty day)"}
            entry["model"] = str(getattr(settings, "model", "") or "")
            return entry
        finally:
            await dispose_engine(engine)


def _render(drafts: list[dict[str, Any]], out: Path) -> None:
    lines = [
        "# 真模型日记草稿（P-112）",
        "",
        "这张纸是**给你读的**：日记的质量没有机器判词（三条硬要求：有具体细节／",
        "有主观偏见／有没说完的话），所以这里把**引擎真实存下来的那一页**原样摆出来。",
        "",
        "Seed（合成的、不是你的真实数据）：",
        "",
    ]
    for fact in SEED_FACTS:
        lines.append(f"- {fact}")
    lines.append("")
    lines.append(
        "情绪读数：valence "
        f"{MOOD['valence']:+.2f} / arousal {MOOD['arousal']:+.2f}；关系阶段：朋友。"
    )
    lines.append("")
    for index, draft in enumerate(drafts, start=1):
        lines.append(f"## 草稿 {index}")
        lines.append("")
        if "error" in draft:
            lines.append(f"（没有写成：{draft['error']}）")
            lines.append("")
            continue
        lines.append(
            f"`{draft['day']}` `{draft['stage']}` `{draft['mood']}` "
            f"`{draft['activity']}` `anchors: {'、'.join(draft['anchors'])}`"
        )
        lines.append("")
        lines.append(str(draft["content"]))
        lines.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {out}")


def main() -> int:
    pin_scratch_root_or_force()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3, help="how many drafts (requests)")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "dist" / "diary-preview.md",
    )
    args = parser.parse_args()
    count = max(1, min(int(args.count), 5))
    drafts: list[dict[str, Any]] = []
    for _ in range(count):
        draft = asyncio.run(_one_draft())
        if draft is None:
            print(
                "SKIP DIARY_PREVIEW: chat provider unconfigured "
                "(no SORA_OPENAI_API_KEY / provider-env.json)"
            )
            return 0
        drafts.append(draft)
    print(f"DIARY_PREVIEW_DRAFTS {len(drafts)}")
    _render(drafts, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
