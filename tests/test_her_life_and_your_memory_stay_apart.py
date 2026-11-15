"""规格 §1 / §3.1：「关于你的记忆」与「她自己的活动」分开存放，互不冒充。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DB = REPO / "core" / "src" / "sora" / "store" / "db.py"
INNER = REPO / "core" / "src" / "sora" / "inner" / "inner_life.py"


def test_her_private_thoughts_have_their_own_table() -> None:
    """她自己的念头不在用户事实表里：两张表分开建。"""

    schema = DB.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS inner_thoughts" in schema
    assert "CREATE TABLE IF NOT EXISTS assertions" in schema
    assert "CREATE TABLE IF NOT EXISTS life_day_events" in schema


def test_the_inner_layer_cannot_write_user_facts() -> None:
    """私密想法那一层不碰用户事实：写入路径只走它自己的表。"""

    inner = INNER.read_text(encoding="utf-8")
    for word in ("assertions", "upsert_assertion", "append_evidence"):
        assert word not in inner, f"私密想法那一层写了用户事实：{word}"
    assert "inner_thoughts" in inner


def test_her_day_records_carry_their_own_origin() -> None:
    """她的一天里，她自己做的与用户记的例外各自带 origin。"""

    life_day = (
        REPO / "core" / "src" / "sora" / "presence" / "life_day.py"
    ).read_text(encoding="utf-8")
    assert "ORIGINS" in life_day or "origin" in life_day
    assert '"companion"' in life_day and '"user"' in life_day
