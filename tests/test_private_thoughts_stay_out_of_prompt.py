"""规格 §3.1 / inner-life §2：私密想法不能经提示词装配层进入模型上下文。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "src" / "sora"

#: 会装配提示词的层：runtime 的贡献者与提示词注册表。
PROMPT_LAYERS = (
    "runtime/contributors.py",
    "runtime/prompt.py",
    "runtime/runs.py",
)


def test_the_prompt_layers_never_name_a_private_table() -> None:
    """提示词装配层里不出现私密表名与导出入口。"""

    offenders: list[str] = []
    for relative in PROMPT_LAYERS:
        text = (CORE / relative).read_text(encoding="utf-8")
        for word in ("inner_thoughts", "share_decisions", "public_export"):
            if word in text:
                offenders.append(f"{relative}: {word}")
    assert not offenders, f"提示词层出现了私密内容的入口：{offenders}"


def _folded_strings(text: str) -> list[str]:
    """把源码里可静态折叠的字符串表达式折成字面量。

    `"inner_" + "thoughts"` 是 BinOp，不是 Constant；只看字面量会漏掉它。
    """

    import ast

    out: list[str] = []

    def fold(node: ast.AST) -> str | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = fold(node.left), fold(node.right)
            if left is not None and right is not None:
                return left + right
        if isinstance(node, ast.JoinedStr):
            parts = []
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    parts.append(value.value)
                else:
                    return None
            return "".join(parts)
        return None

    for node in ast.walk(ast.parse(text)):
        folded = fold(node)
        if folded is not None:
            out.append(folded)
    return out


def test_the_prompt_layers_cannot_build_the_name_at_runtime() -> None:
    """名字被拆开拼接也算：折叠之后再看一眼。"""

    guarded = ("inner_thoughts", "share_decisions", "public_export")
    for relative in PROMPT_LAYERS:
        text = (CORE / relative).read_text(encoding="utf-8")
        for folded in _folded_strings(text):
            for name in guarded:
                assert name not in folded, (
                    f"{relative} 里出现了拼装后的私密入口 {name!r}"
                )


def test_the_inner_store_is_the_only_reader_of_its_own_table() -> None:
    """读写那张表的地方只有它自己（与建表、来源登记三处）。"""

    allowed = {
        "inner/inner_life.py",
        "store/db.py",
        "cognition/sources.py",
    }
    offenders = [
        str(path.relative_to(CORE)).replace("\\", "/")
        for path in CORE.rglob("*.py")
        if "inner_thoughts" in path.read_text(encoding="utf-8")
        and str(path.relative_to(CORE)).replace("\\", "/") not in allowed
    ]
    assert not offenders, f"这些模块读了私密表：{offenders}"
