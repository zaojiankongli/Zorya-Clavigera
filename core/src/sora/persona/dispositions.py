"""每个标尺触发器的归宿：接线 / 只当通知 / 故意不接（P-135）。

人格审计发现过一类不会自己报错的问题：标尺声明了 15 个触发器，引擎里 5 个根本没有路径——
没有任何东西拿语料对照说话侧，所以缺的那几条只是「没人说」，不是「红了」。

这张表把每条触发器的归宿写成数据：

- `WIRED_TRIGGERS`：说话侧真的能说出来。测试会读 `initiative_speaker.py` 的源码，
  要求每个名字都出现——声明了却没有 producer（或 producer 改名了）→ 红；
- `NOTICE_ONLY_TRIGGERS`：语料句被用，但不是被挑出来说的。`chat.user_interrupt` 是
  `slow_reply_notice()` 那句的来源（慢首字提示 P-109、忙时停车提示 P-131）；
- `INTENTIONALLY_UNWIRED`：**必须带理由**；测试要求它的字符串**不**出现在说话侧
  （真接了却不改声明 → 红）。

这个模块不 import 任何东西：它只描述，不执行。
"""

from __future__ import annotations

WIRED_TRIGGERS: frozenset[str] = frozenset(
    {
        "agenda.anniversary",
        "app.first_launch",
        "app.launch",
        "clock.late",
        "emotion.user_low",
        "idle.long",
        "life.energy_low",
        "life.reflection",
        "memory.pending_commitment",
        "memory.recall_pending",
        "presence.continuous_work",
        "presence.return",
        "relationship.neglect",
    }
)

#: The corpus entries that are said as a NOTICE, never picked.
NOTICE_ONLY_TRIGGERS: frozenset[str] = frozenset({"chat.user_interrupt"})

#: Triggers with no honest path yet -- and the reason, so the gap is a decision.
INTENTIONALLY_UNWIRED: dict[str, str] = {
    "life.activity": (
        "the corpus's reading / listening / dazing activities have no source in "
        "the engine (her day records steps, not leisure), so a line about what "
        "she is doing would be invented. Needs a model of her own activities "
        "before it can be wired."
    ),
}
