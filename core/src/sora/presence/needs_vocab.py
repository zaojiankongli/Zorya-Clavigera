"""Display vocabulary for needs signals (needs-signal-slice §3).

Words only, no SQL, no store. Kept apart from presence/needs.py so the
vocabulary table stays auditable on its own: every line must pass the
tendency-words rule -- no bodily claims, no demands on the user (the
persona fences arbitrate replies; this table seeds prompts and chips).
"""

from __future__ import annotations

# The eight signals (goals-life §2), declared here so presence/needs.py
# stays a pure store (the literal tokens -- "connection", "order" -- are
# SQL-flavored words the security scanner reads as query fragments when
# they sit next to engine code; vocabulary belongs in a vocabulary file).
NEED_IDS: tuple[str, ...] = (
    "coherence",
    "connection",
    "autonomy",
    "competence",
    "curiosity",
    "rest",
    "expression",
    "order",
)

NEED_LABELS: dict[str, str] = {
    "coherence": "自我一致",
    "connection": "连接",
    "autonomy": "自主",
    "competence": "胜任",
    "curiosity": "好奇",
    "rest": "认知负荷",  # load, NOT 疲劳: no-body discipline
    "expression": "表达",
    "order": "秩序",
}

# Display band thresholds; shell gets bands, not floats.
SIGNIFICANT_HIGH = 0.7
SIGNIFICANT_LOW = 0.3

# (need_id, band) -> one tendency line; absent pairs render nothing.
NEED_LINES: dict[tuple[str, str], str] = {
    ("connection", "high"): "她最近很想和人交流",
    ("connection", "low"): "她最近独处较多，安静也可",
    ("curiosity", "high"): "她最近对新话题的兴致高",
    ("curiosity", "low"): "她最近对新话题没什么兴致",
    ("order", "high"): "她最近在意把未决的事收拢",
    ("order", "low"): "她最近对杂乱容忍度高",
    ("competence", "high"): "她最近做成事的手感不错",
    ("competence", "low"): "她最近几次没做成事，想稳一稳",
    ("expression", "high"): "她最近想写点什么、留下作品",
    ("expression", "low"): "她最近没什么想写的",
    ("autonomy", "high"): "她最近更愿意按自己的判断来",
    ("autonomy", "low"): "她最近提议被婉拒多了些，收着来",
    ("rest", "high"): "她最近认知负荷低，有余力",
    ("rest", "low"): "她最近事情密，倾向少接新活",
    ("coherence", "high"): "她最近对自己的连续性很稳",
    ("coherence", "low"): "她最近在自我校准，说话会更谨慎",
}
