# node 的定位入口：所有 node 行为门都从这里拿可执行文件。
#
# 定位顺序的唯一声明在 sora.toolchain（PATH 之外还有 nvm-windows、标准安装目录，
# 并支持 SORA_NODE 覆盖）。只认 PATH 会让「装了 node 但 PATH 没配」的机器静默跳过
# 整组行为验证，报告里只留一个 skip。

from __future__ import annotations

import subprocess
from pathlib import Path

from sora.toolchain import find_node

__all__ = ["find_node", "run_node"]


def run_node(
    node: str, script: Path, *, cwd: Path, timeout_s: int = 180
) -> subprocess.CompletedProcess[str]:
    """跑一个 node 行为检查，输出按 UTF-8 解码。

    这台机器的进程代码页是 gbk：子进程输出里带中文时，`text=True` 的读取线程会抛
    UnicodeDecodeError，`stdout` 变成 None，测试自己构造断言消息时再抛一个 TypeError
    ——真正的原因被这层二次错误盖住（实测：把裁定校验改弱之后，红的是 TypeError）。
    显式 `encoding="utf-8"` 与 `errors="replace"` 让断言消息永远可构造。
    """

    return subprocess.run(
        [node, str(script)],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
    )
