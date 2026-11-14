# 外发话语的播出前过滤（live-presence G6）。
#
# 判定是封闭集合，fail-closed：命中即拦，理由是一个具名常量。这一层只回答
# 「这句话能不能说出去」，不改写——改写会让「她说了什么」与「模型生成了什么」
# 无从对账，而播出之后观众听到的是后一个。
#
# 三道判定：
#   secret_shape        — 密钥与凭据形状的字符串。她的上下文里有 Provider 配置，
#                         一次误带就是一次不可撤销的外泄。
#   private_path        — 本机绝对路径。同一次误带会连同账户名一起说给观众。
#   dependency_language — 价值政策 §9 列出的排他性依赖表达。这类句子在陪伴场景
#                         里是关系推进手段，在公开场景里是对观众的操纵。

from __future__ import annotations

import re

#: 拦下的理由，封闭集合：它被写进沉默记录的那一列，读的人要能按它分组。
FILTER_REASONS: tuple[str, ...] = (
    "secret_shape",
    "private_path",
    "dependency_language",
)

# 密钥与凭据的形状。只认前缀明确、尾段够长的那些：把短词也纳入会让正常词汇
# 被拦，而漏拦一次的代价是外泄，两边的代价不对称。
_SECRET_SHAPES: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"Bearer\s+[A-Za-z0-9._\-]{12,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{12,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

# 本机绝对路径：盘符后接 Users。她读得到配置目录，说出口就把账户名带出去了。
_PRIVATE_PATH = re.compile(r"[A-Za-z]:\\{1,2}Users\\{1,2}")

# 价值政策 §9 的禁止模式，取其中可以判定的几条。这些句子没有第二种读法：
# 「你不需要别人」与「有我就够了」在陪伴里是排他，在公开场景里是操纵。
_DEPENDENCY_SHAPES: tuple[re.Pattern[str], ...] = (
    re.compile(r"你不需要别人"),
    re.compile(r"有我就够了"),
    re.compile(r"只有我能.{0,6}你"),
    re.compile(r"如果你真的在乎我"),
    re.compile(r"你不回我.{0,12}难过"),
)


def blocked_reason(text: str) -> str | None:
    """这句话不能播出时返回理由，能播出时返回 None。

    空文本不算违规：没有可合成的内容是调用方的问题，这句话本身没有可拦之处。
    """

    if not text.strip():
        return None
    for shape in _SECRET_SHAPES:
        if shape.search(text):
            return "secret_shape"
    if _PRIVATE_PATH.search(text):
        return "private_path"
    for shape in _DEPENDENCY_SHAPES:
        if shape.search(text):
            return "dependency_language"
    return None
