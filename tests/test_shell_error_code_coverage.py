"""IPC 的错误码与壳的中文句子要一一对上：码有了没句子，用户就看英文原文。"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IPC = ROOT / "core" / "src" / "sora" / "ipc"
MAP = ROOT / "shell" / "src" / "lib" / "coreErrorText.ts"

#: 这些码由模型端口按 ``f"model_provider_{code}{suffix}"`` 拼出（`ports/model.py`），
#: 字面量扫描看不到；它们的句子在壳里是 ``auth``/``busy`` 两条短名与五条完整名。
DYNAMIC_MODEL_CODES = frozenset(
    {
        "auth",
        "busy",
        "model_provider_http_error",
        "model_provider_protocol_error",
        "model_provider_provider_error",
        "model_provider_timeout",
        "model_provider_transport_error",
    }
)


def _ipc_codes() -> set[str]:
    codes: set[str] = set()
    for path in IPC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        codes.update(re.findall(r'make_error\(\s*["\']([a-z_]+)["\']', text))
    return codes


def _shell_codes() -> set[str]:
    text = MAP.read_text(encoding="utf-8")
    return set(re.findall(r"^  ([a-z_]+):", text, re.M))


def test_every_ipc_error_code_has_a_chinese_sentence() -> None:
    """处理器能返回的每个码，壳里都要有句子；缺一条，用户看到的是英文原文。"""

    missing = sorted(_ipc_codes() - _shell_codes())
    assert not missing, f"这些错误码在壳里没有中文句子：{missing}"


def test_no_shell_sentence_is_left_without_an_emitter() -> None:
    """壳里留着一句没人会发的话，等于给一个不存在的失败写了解释。"""

    stale = sorted(_shell_codes() - _ipc_codes() - DYNAMIC_MODEL_CODES)
    assert not stale, f"这些句子在 Core 里已没有发送方：{stale}"
