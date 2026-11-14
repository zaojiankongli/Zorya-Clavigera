# 触发式记忆通道（SillyTavern world info 借题，调研 §3 第 3 条）。
#
# 查询驱动检索回答「用户此刻问了什么」；本通道回答「最近聊到的事里，
# 有哪些事实值得留在上下文」。最近若干条对话（不含当前消息——当前消息
# 归查询通道）的关键词经 FTS5 匹配活动断言，命中者作为候选进入记忆事实
# 管线，与查询检索事实共用预算、优先级更低。
#
# 条目级语义的无状态形式：窗口即 sticky（关键词留在最近 8 条消息里就
# 保持触发），深度即 delay（只有历史消息触发，当前消息不触发）。窗口
# 离开即失效，关键词回来即重新触发；每轮 2 条的上限让反复进入有界。

from __future__ import annotations

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncEngine

from sora.cognition.retrieval import (
    _ANSWERABLE,
    _COLUMNS,
    _EVENT_JOIN,
    _MAX_TERMS,
    _SALIENCE_JOIN,
    _STATS_JOIN,
    _WORDS,
)
from sora.cognition.store import (
    PREPROCESS_VERSION,
    Assertion,
    _assertion_from_row,
    preprocess_chinese,
)

#: 关键词窗口：最近这么多条消息（不含当前消息）的内容参与触发。
TRIGGER_WINDOW_MESSAGES = 8
#: 每轮最多带入的触发事实条数。
TRIGGER_LIMIT = 2
#: 排除已入选事实之前的 SQL 候选池。
_TRIGGER_POOL = 8
#: 候选的排序子句。单独声明是因为 explain 探针按同一字符串量计划：
# 探针手抄一份会在运行时改排序后静默量一个已经不存在的查询。
TRIGGER_ORDER = "ORDER BY COALESCE(sal.level, 0) DESC, event_time_order DESC, a.rowid DESC"


async def triggered_assertions(
    engine: AsyncEngine,
    context_text: str,
    *,
    exclude_ids: set[str],
    limit: int = TRIGGER_LIMIT,
) -> list[Assertion]:
    """最近对话内容被动触发的活动断言，按显著性排序、去掉已入选者。

    与查询路由同一套 answerable 过滤（tombstone、证据存活）：被遗忘的
    事实不会因为对话里提到就复活。分词与查询路由同一个 preprocess 版本。
    """

    # 取尾部而不是头部：`context_text` 按时间正序拼接（旧 → 新），而中文分词
    # 逐字给出词项，`_MAX_TERMS` 在中文里大约就是几十个字。8 条消息通常远超
    # 这个长度，从头部截会保留最旧那一段，把最近几条消息里的关键词裁掉——
    # 与本通道「最近窗口里出现就触发」的语义相反。
    terms = list(
        dict.fromkeys(_WORDS.findall(preprocess_chinese(context_text, version=PREPROCESS_VERSION)))
    )[-_MAX_TERMS:]
    if not terms or limit <= 0:
        return []
    literal_query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
    # 排除条件下推进 SQL：`a.id NOT IN :exclude` 在数据库侧就把已入选者排除掉，
    # 所以下面按 `limit` 直接截取即可。池子仍按 `limit + len(exclude)` 放大——
    # 不是为了剔除，而是为了让「关键词命中的都是已入选的高显著事实」时，
    # 通道还能从池外取到足够条目。
    pool = max(_TRIGGER_POOL, limit + len(exclude_ids))
    excluded = sorted(exclude_ids)
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(f"""
                    SELECT {_COLUMNS}
                    FROM assertion_search s JOIN assertions a ON a.id = s.assertion_id
                    {_EVENT_JOIN}
                    {_SALIENCE_JOIN}
                    {_STATS_JOIN}
                    WHERE assertion_search MATCH :q AND {_ANSWERABLE}
                      AND a.id NOT IN :exclude
                    {TRIGGER_ORDER}
                    LIMIT :lim
                """).bindparams(bindparam("exclude", expanding=True)),
                {"q": literal_query, "lim": pool, "exclude": excluded or [""]},
            )
        ).mappings().all()
    return [_assertion_from_row(dict(row)) for row in rows[:limit]]