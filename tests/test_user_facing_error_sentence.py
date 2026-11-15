# 技术原因在用户能读到的地方必须渲染成可读的句子。
#
# 主窗的应用级横幅（App.vue 的 role="alert"）与几处面板错误行原先用 String(cause)：
# 对 Error 会显示 "Error: 连接已断开"（中文界面里的英文前缀），对抛出的对象会显示
# "[object Object]"。两者都改成共享渲染器的 errorSentence：Error 取 message，非
# Error 把字段编码出来，什么都没有时退回共享的「操作失败」。
#
# 句子本身是 BEHAVIOUR，由 shell/e2e/user-facing-error.test.mjs 用 node 直接 import
# 真模块检查（这个壳没有 JS 测试运行器）。
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "user-facing-error.test.mjs"
COMPANION = SHELL / "src" / "composables" / "useCompanion.ts"


def test_the_sentence_check_passes_as_behaviour() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the sentence check needs it")
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"

    result = subprocess.run(
        [node, str(SCRIPT)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        timeout=180,
    )

    assert result.returncode == 0, (
        "技术原因的句子渲染坏了:\n"
        f"stdout: {result.stdout[-2000:]}\nstderr: {result.stderr[-2000:]}"
    )
    assert "USER_FACING_ERROR_OK" in result.stdout, (
        "检查必须打印自己的标记；静默通过不算通过"
    )


def test_the_main_window_does_not_print_the_english_prefix() -> None:
    source = COMPANION.read_text(encoding="utf-8")
    for ref in ("innerError", "diaryError", "goalError"):
        assert f"{ref}.value = String(" not in source, (
            f"{ref} 又用 String() 渲染技术原因了：那会显示 Error: 前缀或 [object Object]"
        )
    assert "error.value = String(" not in source, (
        "应用级横幅又用 String() 渲染技术原因了"
    )
