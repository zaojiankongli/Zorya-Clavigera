"""盲评表要能收回来，也要能揭盲（审计 G-06）。

Before: the composer shuffled the two arms with a fixed seed and then THREW THE
ORDER AWAY -- the sheet's reveal section was a row of placeholders, so a
reviewer could not match a variant back to a profile and the human judgement
this A/B exists for could not be used. Worse, the shipped arms differ only by
the droppable output-rules block; in a tight window both arms are the same
prompt, and "no difference" would be a property of the window.

本文件钉住：

- **表是盲的**（不出现 profile id），**答案在旁边的揭盲文件里**；
- **同一种子重放同一顺序**，**不同种子会换边**；
- **揭盲能还原表里的顺序**（mapping -> 变体 -> profile）；
- **表头声明两臂差什么**（从已发货的注册表算，不用散文）；
- **两臂完全相同会被点名**（「不能说明人格差异」）；
- **产物里没有生效读数时，表说"无法确认"**，不假装。

Nothing here runs a Provider.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "core"
    / "scripts"
    / "compose_persona_review.py"
)
CORE_DIR = SCRIPT.parents[1]

REPLIES = {
    "PERS-01": {"conversation-v1": "甲回复", "conversation-v2": "乙回复"},
    "PERS-02": {"conversation-v1": "丙回复", "conversation-v2": "丁回复"},
}


def _fixture(
    path: Path,
    *,
    profiles: tuple[str, ...] = ("conversation-v1", "conversation-v2"),
    with_arm_readings: bool = True,
) -> dict:
    metrics: dict = {
        "dataset_id": "sora-persona-dialogue-v1",
        "dataset_version": 2,
        "chat_model": "test-model",
        "profile_ids": list(profiles),
    }
    if with_arm_readings:
        metrics["cases_judged"] = 2
        metrics["cases_with_differing_arms"] = 2
    data = {
        "metrics": metrics,
        "checks": [],
        "replies": {
            case_id: {
                profile_id: text
                for profile_id, text in by_profile.items()
                if profile_id in profiles
            }
            for case_id, by_profile in REPLIES.items()
        },
        "cases": [
            {"id": "PERS-01", "intent": "short_greeting", "user_text": "早"},
            {"id": "PERS-02", "intent": "multi_topic", "user_text": "今天好累"},
        ],
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def _run(
    tmp_path: Path,
    source: Path,
    *,
    seed: int | None = None,
    mapping: Path | None = None,
    out: Path | None = None,
) -> tuple[Path, Path]:
    sheet = out or tmp_path / "sheet.md"
    args = [sys.executable, str(SCRIPT), "--from", str(source), "--out", str(sheet)]
    if seed is not None:
        args += ["--seed", str(seed)]
    if mapping is not None:
        args += ["--mapping-out", str(mapping)]
    # The child must speak UTF-8 on Windows too: its default console encoding is
    # the ANSI code page, and `text=True, encoding="utf-8"` then breaks on the
    # first non-ASCII byte the script happens to print.
    completed = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        cwd=CORE_DIR,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert completed.returncode == 0, completed.stderr
    mapping_path = mapping or sheet.with_name(sheet.stem + ".mapping.json")
    return sheet, mapping_path


def _variants(sheet_text: str, case_id: str) -> dict[str, str]:
    """variant slot -> reply text, parsed from the sheet."""

    # The case separator is a line of its own; the scoring table's `|---|`` row
    # also contains dashes, so a bare split("---") would cut the section short.
    section = sheet_text.split(f"## {case_id}", 1)[1].split("\n---\n", 1)[0]
    chunks = section.split("### 变体 ")
    found: dict[str, str] = {}
    for chunk in chunks[1:]:
        slot = chunk[0]
        body = [line for line in chunk[1:].splitlines() if line.strip()]
        found[slot] = body[0].strip()
    return found


def test_the_sheet_stays_blind_and_the_sidecar_has_the_answer(tmp_path: Path) -> None:
    """**表里没有 profile id**；**揭盲文件里有**（盲态）。"""

    source = tmp_path / "ab.json"
    _fixture(source)
    sheet, mapping_path = _run(tmp_path, source)
    text = sheet.read_text(encoding="utf-8")
    assert "conversation-v1" not in text
    assert "conversation-v2" not in text
    assert "揭盲文件" in text and "不要打开揭盲文件" in text

    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))
    assert mapping["seed"] == 20260926
    assert set(mapping["mapping"]) == {"PERS-01", "PERS-02"}
    for slots in mapping["mapping"].values():
        assert set(slots) == {"A", "B"}
        assert set(slots.values()) == {"conversation-v1", "conversation-v2"}


def test_the_mapping_reconstructs_the_sheet_order(tmp_path: Path) -> None:
    """**mapping + 表 → 每个变体是哪个 profile**（评审人填完分能对回去）。"""

    source = tmp_path / "ab.json"
    _fixture(source)
    sheet, mapping_path = _run(tmp_path, source)
    text = sheet.read_text(encoding="utf-8")
    mapping = json.loads(mapping_path.read_text(encoding="utf-8"))["mapping"]
    for case_id, by_profile in REPLIES.items():
        variants = _variants(text, case_id)
        for slot, profile_id in mapping[case_id].items():
            assert variants[slot] == by_profile[profile_id], (case_id, slot, profile_id)


def test_the_same_seed_replays_the_same_order(tmp_path: Path) -> None:
    """**同一种子重放同一顺序**（表与揭盲文件都一致）。"""

    source = tmp_path / "ab.json"
    _fixture(source)
    first_sheet, first_mapping = _run(tmp_path, source, seed=7)
    first_text = first_sheet.read_text(encoding="utf-8")
    first_map = first_mapping.read_text(encoding="utf-8")
    second_sheet, second_mapping = _run(tmp_path, source, seed=7)
    assert second_sheet.read_text(encoding="utf-8") == first_text
    assert second_mapping.read_text(encoding="utf-8") == first_map


def test_a_different_seed_changes_sides(tmp_path: Path) -> None:
    """**不同种子会换边**（揭盲因此必须记种子）。"""

    source = tmp_path / "ab.json"
    _fixture(source)
    _sheet_a, mapping_a = _run(tmp_path, source, seed=20260926, out=tmp_path / "a.md")
    _sheet_b, mapping_b = _run(tmp_path, source, seed=7, out=tmp_path / "b.md")
    plan_a = json.loads(mapping_a.read_text(encoding="utf-8"))["mapping"]
    plan_b = json.loads(mapping_b.read_text(encoding="utf-8"))["mapping"]
    assert plan_a != plan_b


def test_the_header_declares_the_arm_difference(tmp_path: Path) -> None:
    """**表头声明两臂差什么**：静态块差异与可丢的那一块分别报出来。"""

    import sys

    sys.path.insert(0, str(SCRIPT.parent))
    from compose_persona_review import arm_difference

    difference = arm_difference(["conversation-v1", "conversation-v2"])
    source = tmp_path / "ab.json"
    _fixture(source)
    sheet, _mapping = _run(tmp_path, source)
    text = sheet.read_text(encoding="utf-8")
    assert "两臂差异" in text
    for block_id in difference["differing_blocks"]:
        assert f"静态人格块 **{block_id}** 不同" in text
    if not difference["differing_blocks"]:
        assert "静态人格**完全相同**" in text
    assert "只在 1/2 臂上有" in text
    assert "2/2 个 case" in text
    assert "真的不同" in text


def test_identical_arms_are_called_out(tmp_path: Path) -> None:
    """**两臂完全相同要明说**：那份 A/B 不能说明人格差异。"""

    source = tmp_path / "ab.json"
    _fixture(source, profiles=("conversation-v1", "conversation-v1"))
    sheet, _mapping = _run(tmp_path, source)
    text = sheet.read_text(encoding="utf-8")
    assert "两臂的人格与规则完全相同" in text
    assert "不能说明人格差异" in text


def test_an_old_artifact_is_called_out(tmp_path: Path) -> None:
    """**产物里没有生效读数时**：表说「无法确认」，不假装。"""

    source = tmp_path / "ab.json"
    _fixture(source, with_arm_readings=False)
    sheet, _mapping = _run(tmp_path, source)
    text = sheet.read_text(encoding="utf-8")
    assert "无法确认" in text
    assert "旧的评测脚本" in text or "旧版评测脚本" in text


def test_the_mapping_lands_beside_the_sheet_by_default(tmp_path: Path) -> None:
    """**默认揭盲文件就在表旁边**（评审人不用猜路径）。"""

    source = tmp_path / "ab.json"
    _fixture(source)
    sheet, mapping = _run(tmp_path, source)
    assert mapping.exists()
    assert mapping.parent == sheet.parent
    assert mapping.name == "sheet.mapping.json"
