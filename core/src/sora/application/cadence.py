from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

from sora.persona.initiatives import (
    COOLDOWN_MIN_DEFAULT,
    DAILY_INITIATIVE_CAP,
    daily_cap_for_stage,
)

#: 两种节奏。同一份人格、同一份记忆，只是「多久能开一次口」不同：
#:
#: * ``companion`` 是产品默认：一天上限 5 条、冷却 45 分钟（带抖动），
#:   与 `docs/spec/value-policy-v1.md` 的安静纪律一致。
#: * ``stage`` 是直播与长时间在场的节奏：上限与冷却都放宽，但**仍然有上限**。
#:   把 stage 做成「无限制」会让两种节奏的差别消失，也会把陪伴侧的预算承诺
#:   悄悄带坏。
#:
#: ``poll_interval_s`` 与 ``min_gap_s`` 是给高频决策循环用的：多快看一次信号，
#: 以及两次开口之间至少隔多久。它们不由本模块的消费者解释，留给循环那一层。


@dataclass(frozen=True, slots=True)
class CadencePolicy:
    name: str
    #: 这一档每天最多主动开口多少次（关系阶段只允许再往下压，不允许顶破它）。
    daily_cap: int
    #: 两次开口之间的基准冷却分钟；实际值按 (日子, 触发, 当天第几句) 抖动。
    cooldown_min: int
    #: 决策循环的轮询间隔。
    poll_interval_s: float
    #: 两次开口之间最少隔多久（秒），循环用它挡住「刚说完又开口」。
    min_gap_s: float
    #: 是否再按关系阶段表压一次上限。companion 要（那张表量的是「对同一个人
    #: 多久打扰一次」）；stage 不叠乘——直播面对的是观众，不是同一个人。
    respects_stage_table: bool = True
    #: 一小时内最多开口多少次；None 表示这一档不按小时分。
    #:
    #: 直播的开口分布在时间上是均匀的：只有当天上限时，前两小时可以说掉一半，
    #: 后面十小时只剩沉默。小时窗把开口摊开，当天上限退为最后一道保险。
    #: 它必须小于「60 / cooldown_min」，否则冷却先生效，这条声明永远是死值。
    per_hour_cap: int | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("cadence policy needs a name")
        if self.daily_cap <= 0:
            raise ValueError("daily_cap must be positive")
        if self.cooldown_min <= 0:
            raise ValueError("cooldown_min must be positive")
        if self.poll_interval_s <= 0 or self.min_gap_s < 0:
            raise ValueError("poll_interval_s must be positive and min_gap_s non-negative")
        if self.per_hour_cap is not None and self.per_hour_cap <= 0:
            raise ValueError("per_hour_cap must be positive when declared")

    def cap_for_stage(self, stage: str) -> int:
        """The day's allowance at one relationship stage, capped by this policy."""

        if not self.respects_stage_table:
            return self.daily_cap
        return min(daily_cap_for_stage(stage), self.daily_cap)


COMPANION = CadencePolicy(
    name="companion",
    daily_cap=DAILY_INITIATIVE_CAP,
    cooldown_min=COOLDOWN_MIN_DEFAULT,
    poll_interval_s=1.0,
    min_gap_s=90.0,
)

STAGE = CadencePolicy(
    name="stage",
    # 直播一天能开六十次口，仍然不是无限制：每次之间还有 5 分钟冷却与 8 秒
    # 最小间隔，重复拦截与送出前复核一条不减。
    daily_cap=60,
    cooldown_min=5,
    poll_interval_s=0.2,
    min_gap_s=8.0,
    respects_stage_table=False,
    # 一小时十句：六小时的量正好等于当天上限，两档约束在不同时间尺度上
    # 同时有效——小时窗管「别把整场的份额说在前两小时」，当天上限管总量。
    # 它必须严格小于 60 / cooldown_min（=12），否则冷却先生效，这条是死值。
    per_hour_cap=10,
)

POLICIES: dict[str, CadencePolicy] = {
    COMPANION.name: COMPANION,
    STAGE.name: STAGE,
}


def policy_from_env(env: Mapping[str, str] | None = None) -> CadencePolicy:
    """Active cadence, from ``SORA_CADENCE``; unknown values keep the default.

    A typo must not silently switch her into a faster rhythm: unrecognized
    values return the companion policy, which is the quieter of the two.
    """

    raw = (os.environ if env is None else env).get("SORA_CADENCE", "").strip().lower()
    return POLICIES.get(raw, COMPANION)
