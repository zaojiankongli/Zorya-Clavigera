# node 的定位入口：所有 node 行为门都从这里拿可执行文件。
#
# 定位顺序的唯一声明在 sora.toolchain（PATH 之外还有 nvm-windows、标准安装目录，
# 并支持 SORA_NODE 覆盖）。只认 PATH 会让「装了 node 但 PATH 没配」的机器静默跳过
# 整组行为验证，报告里只留一个 skip。

from __future__ import annotations

from sora.toolchain import find_node

__all__ = ["find_node"]
