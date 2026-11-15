"""ADR-05：向量可以完全关闭；关闭之后词面检索照常可用，且状态说得出是哪一种。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"


def test_the_vector_switch_is_one_explicit_value() -> None:
    """一个环境变量说了算，取值是一组写明的真值。"""

    source = (CORE / "store" / "vector.py").read_text(encoding="utf-8")
    assert 'os.environ.get("SORA_SQLITE_VEC", "")' in source
    assert '{"1", "true", "yes", "on"}' in source


def test_the_status_has_three_distinct_answers() -> None:
    """启用、不可用、关闭是三种不同的答复，不能混成一个布尔。"""

    app = (CORE / "app.py").read_text(encoding="utf-8")
    assert "sqlite_vec_status" in app
    assert 'f"enabled:{version}" if ok else "unavailable"' in app
    assert 'sqlite_vec_status = "disabled"' in app


def test_the_status_reaches_the_diagnostic_surface() -> None:
    """诊断面读得到这个值：关闭要能被人看见。"""

    panel = (REPO / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert "sqlite_vec" in panel
    assert "diag.sqlite_vec" in panel


def test_the_lexical_path_does_not_depend_on_the_vector_extension() -> None:
    """词面检索不碰向量扩展：关掉它之后检索仍然成立。"""

    retrieval = (CORE / "cognition" / "retrieval.py").read_text(encoding="utf-8")
    assert "bm25(assertion_search)" in retrieval
    assert "ensure_vec" not in retrieval
    assert "sqlite_vec" not in retrieval
