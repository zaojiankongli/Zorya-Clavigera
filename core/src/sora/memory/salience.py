from __future__ import annotations

import json
import os
from dataclasses import dataclass

from sora.cognition.vocabulary import language_terms
from sora.memory.contract import MemoryCandidate

DEFAULT_SALIENCE_WEIGHTS: dict[str, float] = {
    "user_emphasis": 0.22,
    "arousal": 0.18,
    "repetition": 0.16,
    "relationship": 0.14,
    "commitment": 0.12,
    "novelty": 0.08,
    "goal": 0.06,
    "routine": -0.10,
}


def load_weights() -> dict[str, float]:
    """取当前权重：默认值，或环境变量里覆盖的那几项。

    ``SORA_SALIENCE_WEIGHTS`` 是 JSON 对象，只允许覆盖默认表里已有的键；
    出现未知键、非数字或非有限值时直接抛错——一份写错的配置不该安静地
    退回默认值，那会让人以为自己的调整生效了。
    """

    raw = os.environ.get("SORA_SALIENCE_WEIGHTS", "").strip()
    if not raw:
        return dict(DEFAULT_SALIENCE_WEIGHTS)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("SORA_SALIENCE_WEIGHTS must be a JSON object")
    unknown = sorted(set(parsed) - set(DEFAULT_SALIENCE_WEIGHTS))
    if unknown:
        raise ValueError(f"unknown salience weights: {unknown}")
    weights = dict(DEFAULT_SALIENCE_WEIGHTS)
    for name, value in parsed.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"salience weight {name} must be numeric")
        weights[name] = float(value)
    return weights

REMEMBER_THRESHOLD = 0.65
BUFFER_THRESHOLD = 0.35
EVIDENCE_THRESHOLD = 0.15


@dataclass(frozen=True, slots=True)
class SalienceFactors:
    user_emphasis: float = 0.0
    arousal: float = 0.0
    repetition: float = 0.0
    relationship: float = 0.0
    commitment: float = 0.0
    novelty: float = 0.0
    goal: float = 0.0
    routine: float = 0.0


def score(
    factors: SalienceFactors, weights: dict[str, float] | None = None
) -> float:
    total = 0.0
    for name, weight in (weights or DEFAULT_SALIENCE_WEIGHTS).items():
        value = float(getattr(factors, name))
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"factor {name} must be between 0 and 1")
        total += weight * value
    return min(1.0, max(0.0, total))


#: 情绪词：出现即认为这一段带唤起。不是分类器，是一张封闭的线索表。
#: 情绪线索。唯一声明在 vocabulary 模块的 language resources。
_AROUSAL_MARKERS = language_terms("emotion")
#: 例行信号：重复出现、没有新信息的内容。
_ROUTINE_MARKERS = ("又", "还是", "照常", "和平时一样")


def factors_from_candidate(candidate: MemoryCandidate) -> SalienceFactors:
    """从候选本身读出显著度因子。

    用户强调用候选的置信度表达：提取器越确定，这句话越像用户明确说过的事实。
    下限 0.7 让一条普通事实落在「只留证据」档而不是被丢掉——「这条没什么
    显著度」与「这条没有内容」是两件事，只有后者才该丢。情绪、关系、计划
    各自按类型加分，例行内容减分；剩下几项在没有更细的信号来源之前保持 0，
    宁可少给分，也不假装量过。
    """

    narrative = candidate.narrative
    emphasis = 0.7 + 0.3 * min(1.0, max(0.0, candidate.confidence))
    return SalienceFactors(
        user_emphasis=emphasis,
        arousal=1.0 if any(m in narrative for m in _AROUSAL_MARKERS) else 0.0,
        relationship=1.0 if candidate.type == "relationship" else 0.0,
        commitment=1.0 if candidate.type == "plan" else 0.0,
        routine=1.0 if any(m in narrative for m in _ROUTINE_MARKERS) else 0.0,
    )


def bucket(value: float) -> str:
    if not 0.0 <= value <= 1.0:
        raise ValueError("salience must be between 0 and 1")
    if value >= REMEMBER_THRESHOLD:
        return "remember"
    if value >= BUFFER_THRESHOLD:
        return "buffer"
    if value >= EVIDENCE_THRESHOLD:
        return "evidence"
    return "drop"