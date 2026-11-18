"""架构约定 §3.4：直接读环境变量的开关必须写在那里，别处只做链接。"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "core" / "src" / "sora"
ADR = REPO / "docs" / "spec" / "companion-architecture-v2.md"

#: 内部与测试专用，不进那两张表。理由写在架构约定 §3.4 末段。
INTERNAL = frozenset(
    {
        "SORA_PNPM_SHIM_NODE",
        "SORA_PNPM_SHIM_CJS",
        "SORA_CORE_READY",
        "SORA_CONVERSION_CRASH_AT",
        "SORA_BUDGET_",
    }
)


def _provider_declared_names() -> set[str]:
    """由 provider_env.py 声明、会进设置页表单的那些名字。"""

    source = (SRC / "provider_env.py").read_text(encoding="utf-8")
    return set(re.findall(r"SORA_[A-Z0-9_]+", source))


def _direct_environ_names() -> set[str]:
    """源码里直接读环境变量的 SORA_ 名字。

    两种读取形状都算：``X.get("SORA_...", 默认)``（接收方可能是形参或三元
    表达式，所以按形状判断，不要求字面出现 environ），以及开关助手
    ``_truthy_env("SORA_...")``——它内部读的就是 os.environ，只写这一个
    调用点同样是对这个开关的直接读取（``SORA_VECTOR_RETRIEVAL`` 就是这种）。
    """

    names: set[str] = set()
    for path in SRC.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and node.args):
                continue
            if not isinstance(node.args[0], ast.Constant):
                continue
            func = node.func
            direct_get = isinstance(func, ast.Attribute) and func.attr == "get"
            truthy_helper = isinstance(func, ast.Name) and func.id == "_truthy_env"
            if not (direct_get or truthy_helper):
                continue
            value = str(node.args[0].value)
            if value.startswith("SORA_"):
                names.add(value)
    return names


def _documented_names() -> set[str]:
    """架构约定里那张表的第一列。末段提到的内部名字不算。"""

    text = ADR.read_text(encoding="utf-8")
    start = text.index("### 3.4 直接读环境变量的开关")
    end = text.index("## 4. 模块、进程与状态归属", start)
    return set(re.findall(r"(?m)^\| `(SORA_[A-Z0-9_]+)`", text[start:end]))


def test_every_direct_switch_is_documented() -> None:
    """出现一个直接读环境变量、又没人写下来的开关就红。"""

    undocumented = sorted(
        _direct_environ_names() - _documented_names() - _provider_declared_names() - INTERNAL
    )
    assert not undocumented, f"这些开关读环境变量但架构约定里没有：{undocumented}"


def test_the_table_names_no_invented_switch() -> None:
    """表里写一个代码里不存在的开关，等于给人一个找不到的旋钮。"""

    invented = sorted(_documented_names() - _direct_environ_names())
    assert not invented, f"这些名字在源码里找不到：{invented}"


def test_the_internal_list_is_not_stale() -> None:
    """内部名单里的名字必须在源码里真的出现。"""

    source = "\n".join(path.read_text(encoding="utf-8") for path in SRC.rglob("*.py"))
    source += (REPO / "shell" / "src-tauri" / "src" / "core_process.rs").read_text(
        encoding="utf-8"
    )
    stale = sorted(name for name in INTERNAL if name not in source)
    assert not stale, f"内部名单里的名字在源码里找不到：{stale}"


def test_the_provider_declaration_is_the_settings_form() -> None:
    """设置页那份声明确实就是 provider_env.py，不是别处再抄一份。"""

    declared = _provider_declared_names()
    assert "SORA_ONEBOT_ALLOWED_SENDERS" in declared
    assert "SORA_VOICE_PROFILE" in declared
    documented = _documented_names()
    assert not declared & documented, "Provider 字段不该出现在环境变量开关表里"


def test_the_table_and_the_internal_list_do_not_overlap() -> None:
    """同一个名字不能既在表里又在内部名单里。"""

    both = sorted(_documented_names() & INTERNAL)
    assert not both, f"这些名字同时在表与内部名单里：{both}"
