# 失败日志不许留在 debug：默认级别看不见的失败等于没有留痕。这条门禁把正在发生的损失
# 挡在默认级别之上，只放行两类明确记录在案的高频/无害情形。

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core" / "src" / "sora"

FAILURE_WORDS = re.compile(
    r"fail|skip|unavailable|could not|lost|dropped|rejected|gave up"
    r"|失败|跳过|读不到|读不出来|不可用|没写|丢了"
)

#: 允许留在 debug 的失败日志。两类：逐条消息的高频路径（计数与 last_error 已进 status），
#: 以及只影响一次计数或一次缓存命中的情形。新增条目必须写明为什么允许它安静。
ALLOWED_DEBUG_FAILURES = {
    # 记不上只差一次使用计数；逐条弹幕都会触发，提到警告会淹没日志。
    ("runtime/runs.py", "meme use count skipped"),
    # QQ 每收/发一条消息都会走这些路径；rejected_messages / unanswered_messages /
    # last_error / dropped_attachments 已经在 status() 里，提到警告等于每条都刷屏。
    ("gateway/adapters/qq_bot.py", "qq adapter could not fetch an attachment"),
    ("gateway/adapters/qq_bot.py", "qq adapter could not store an attachment"),
    ("gateway/adapters/qq_bot.py", "qq adapter truncated"),
    ("gateway/adapters/qq_bot.py", "qq adapter send failed (transport)"),
    ("gateway/adapters/qq_bot.py", "qq adapter send rejected status"),
    ("gateway/adapters/qq_bot.py", "qq adapter rejected an unauthorized sender"),
    ("gateway/adapters/qq_bot.py", "qq adapter gave up waiting"),
    ("gateway/adapters/qq_bot.py", "qq adapter submit rejected"),
    # 一次会话失败后适配器会重连；失败本身进了 status() 的 state 与 error 字段，
    # 这里只记异常类名作为每次重试的细节。
    ("gateway/adapters/qq_bot.py", "qq adapter session failed"),
}


def _debug_failure_lines():
    """每个 debug 级日志调用，整段取下来看是不是在记失败。

    只看一行会漏掉跨行的调用：``logger.debug(`` 单独占一行、失败的话在后面一行，
    单行扫描看不到它，一条只在 debug 级留痕的失败就能混过去。
    """

    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        if "evaluation" in relative:
            continue
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "debug"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "logger"
            ):
                continue
            segment = ast.get_source_segment(source, node) or ""
            flat = " ".join(segment.split())
            if not FAILURE_WORDS.search(flat):
                continue
            yield relative, node.lineno, flat


def test_no_failure_is_logged_only_at_debug() -> None:
    """出现一条没登记在案的 debug 级失败日志就红。"""

    offenders = [
        f"{relative}:{number}: {line}"
        for relative, number, line in _debug_failure_lines()
        if not any(
            relative == allowed_file and message in line
            for allowed_file, message in ALLOWED_DEBUG_FAILURES
        )
    ]
    assert not offenders, "这些失败只记在 debug 级：" + "; ".join(offenders)


def test_the_allow_list_still_matches_real_lines() -> None:
    """放行条目必须对应真实存在的行，否则名单会替一个不存在的失败长期开绿灯。"""

    lines = list(_debug_failure_lines())
    for allowed_file, message in ALLOWED_DEBUG_FAILURES:
        assert any(
            relative == allowed_file and message in line
            for relative, _number, line in lines
        ), f"放行条目在源码里找不到对应的行：{allowed_file} / {message}"
