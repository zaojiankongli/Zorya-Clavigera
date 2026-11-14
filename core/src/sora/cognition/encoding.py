"""Bounded, local rules for explicit Chinese user assertions and promises.

These templates deliberately abstain on ambiguous wording. They do not perform
open-domain semantic analysis, resolve pronouns, or expand preference lists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sora.cognition.predicates import (
    MULTI_VALUED_PREDICATES,
    VERB_PHRASE_PREDICATES,
    alternation,
)
from sora.cognition.salience import (
    ImportanceSignal,
    extract_importance_signal,
    importance_signal_refers_to_previous_fact,
)

_QUOTE_PAIRS = {'"': '"', "'": "'", "`": "`", "“": "”", "‘": "’", "「": "」", "『": "』"}
_MASK = "\x00"
_BLOCKQUOTE = re.compile(r"(?m)^[ \t]*>[^\n]*(?:\n(?![ \t]*\r?$)[^\n]+)*")
_SENTENCES = re.compile(r"[^。.!！?？]+[。.!！?？]*")
_CLAUSES = re.compile(r"[，,；;：:\n]|(?:而且|并且|但是|不过|另外|同时|还有|以及|但|和)(?=\s*我)")
_LEADING = re.compile(
    r"^(?:(?:你好|您好|记住|请记住|请记一下|更正一下|纠正一下|其实|现在|目前|以后|"
    r"而且|并且|但是|不过|另外|同时|还有|但)\s*[：:,，]?\s*)*"
)
_FICTION = re.compile(r"角色扮演|角色设定|扮演|假装|演戏|剧本|台词|故事里|故事中|小说里|小说中")
_OPEN_FRAME = re.compile(
    r"(?:说|说道|说过|问|写道|声称|表示|转述|引用|假设|假如|举例|例如|比如)"
    r"\s*[:：]\s*(?!\s*\x00)"
)
# Scope direction, not a second word list. A hedge or report colours what *follows* it,
# so it may only disqualify its own clause and the clauses after it: 「我喜欢摄影，也许
# 周末会下雨。」 states a hobby and then wonders about the weather, and reading the whole
# sentence as uncertain made a comma decide whether a fact existed. 开玩笑/翻译/这句话
# point the other way -- they disown or reframe what was already said -- so those still
# suppress the entire sentence. Each family is declared once and interpolated by name;
# :data:`_NON_ASSERTION` is their union, so the two scopes cannot drift apart.
_HEDGES = (
    "如果", "假如", "假设", "假定", "倘若", "要是", "即使", "若是", "也许", "或许",
    "可能", "大概", "好像", "似乎", "听说", "据说", "传闻", "举例", "比如", "例如", "比方",
)
# Reporting is a shape rather than a word: the verb only disqualifies what follows when
# a comma or colon hands over to it (他说， / 朋友说： / 写道，). The hand-over punctuation is
# optional at end of clause because the clause splitter has already consumed it -- 朋友说，
# 我叫阿策 reaches this pattern as the bare clause 朋友说, and a reporting verb that cannot
# match its own clause would hand the reported sentence back as the user's fact.
_REPORTING = (
    r"(?:他|她|他们|她们|有人|别人)说",
    r"(?:说|说道|说过|说了|问|写道|写着|声称|表示|提到|告诉我)\s*(?:[，,:：]|$)",
)
_DISAVOWALS = (
    "这句话", "例句", "翻译", "复述", "转述", "引用", "转告",
    "开玩笑", "骗你", "不是真的", "并非事实",
)
_HEDGE = re.compile(rf"{alternation(_HEDGES)}|(?:{'|'.join(_REPORTING)})")
_DISAVOWAL = re.compile(alternation(_DISAVOWALS))
_NON_ASSERTION = re.compile(rf"(?:{_HEDGE.pattern})|(?:{_DISAVOWAL.pattern})")
_QUESTION = re.compile(
    r"[?？吗么呢吧]|是否|是不是|会不会|能不能|可不可以|对不对|好不好|"
    r"为什么|怎么|怎样|如何|什么|谁|哪|多少"
)
_VALUE = r"[^\s，,。.!！?？；;：:\x00\"'`“”‘’「」『』（）()\[\]{}]"
# Shared slots. Each is declared once here and interpolated by name, so a degree word
# or a season is one list edit rather than an edit to every frame that reads the slot.
# The generality dataset (evals/extractor_generality_cn_v1.json) measures what these
# families still miss.
_DEGREE = ("最", "很", "非常", "特别", "超", "太", "真的", "比较")
_HABIT = ("平时", "平常", "一般", "通常", "最近", "现在", "下班后", "周末")
# Only adverbs that make a sentence habitual. 现在/最近 are excluded on purpose:
# 「我现在有点累」 is a state, and storing it as 作息 would be an invented pattern.
_ROUTINE_ADVERBS = (
    "平时", "平常", "每天", "每天早上", "每天晚上", "一般", "通常",
    "周末", "工作日", "下班后", "晚上", "早上",
)
_SEASONS = (
    "春天", "夏天", "秋天", "冬天", "春季", "夏季", "秋季", "冬季",
    "春", "夏", "秋", "冬",
)
_REACTIONS = ("起疹子", "起红疹", "起红点", "长痘", "拉肚子", "不舒服", "难受", "过敏", "有反应")
_OCCUPATION_SUFFIX = (
    "工程师", "设计师", "程序员", "产品经理", "数据分析师", "分析师", "老师", "教师",
    "医生", "护士", "会计", "运营", "策划", "研究员", "律师", "销售",
)
# 爱 is also the first half of 爱人 (spouse) and 爱好 (hobby). Reading those as
# 爱 + object turned 「我爱人做会计」 into likes:人做会计, which is the expensive
# direction: a fact the user never claimed about themselves.
_AMBIGUOUS_AFTER_AIS = ("人", "好")
# Words that mark a further predication, never a noun phrase. A value carrying one of
# these has run past the object into a clause: 花种草都挺在行的, 狗叫豆豆.
_FURTHER_PREDICATION = ("都", "挺", "在行", "很", "需要", "叫", "得")
_QUANTIFIER_HEAD = re.compile(r"^(?:[一两三四五六七八九十几\d]+(?:只|条|个|头|群|窝|匹|棵))")
# Concrete classifiers only, and the frame consumes them itself. 个/件 are how a
# thought or a task reads (我有一个问题 / 我有一件事想说), so a possession frame built
# on them would store an intention as an owned object; 只/条/头/棵 belong to has_pet.
_POSSESSION_CLASSIFIERS = ("台", "辆", "部", "架", "本", "套", "副", "枚", "张", "双", "块")
# The noun a cleft names between 的 and 是 (我喜欢的歌手是陈绮贞). A negation marker is
# excluded on purpose: if 不 could be the head, 「我喜欢的不是咖啡」 would be consumed as a
# positive likes/咖啡 instead of falling through to the veto guard.
_CLEFT_HEAD = r"[^\s，,。.!！?？；;：:\x00\"'`“”‘’「」『』（）()\[\]{}不没别是]"
# 数词+量词 opening a possession. Kept separate from _QUANTIFIER_HEAD on purpose: that
# one strips a prefix off an already-captured value for every multi-valued predicate, so
# teaching it 台/辆 would also strip 「一辆」 inside unrelated objects. The possession
# frame consumes this itself instead.
_POSSESSION_HEAD = re.compile(
    r"[一两三四五六七八九十几\d]+(?:" + "|".join(_POSSESSION_CLASSIFIERS) + r")"
)
# A value opening with an aspect or degree marker has swallowed the verb's own tail:
# under the 做 frame, 「我做了五年数据清洗」 hands back 了五年数据清洗. Duration heads
# are blocked for the same reason -- no object a person names begins with 五年.
_VALUE_HEAD = re.compile(
    r"^(?:了|过|得|的|地|很|都|挺|[一两三四五六七八九十几\d]+(?:年|个月|周|天))"
)
# Aspect sits between the verb and the object (养过猫, 喜欢过咖啡, 做了客服). Frames
# consume it themselves so a value never has to carry it.
_ASPECT = r"(?:了|过|着)?"
_DEGREE_ALT = alternation(_DEGREE) + "?"
_HABIT_ALT = alternation(_HABIT) + "?"
# A duration sits on either side of the skill (做了五年数据清洗 / 写 Python 五年了).
_DURATION = r"[一两三四五六七八九十几\d]+(?:年|个月)"
# 亲属称谓是封闭表，而「我有一个问题」里的问题不是一个人：关系槽必须封闭，
# 否则每一个「我有一个…」都会被记成一段人际关系。
_KINSHIP = (
    "爸爸", "妈妈", "父亲", "母亲", "爸妈", "父母", "哥哥", "姐姐", "弟弟", "妹妹",
    "儿子", "女儿", "孩子", "宝宝", "爷爷", "奶奶", "外公", "外婆", "姥姥", "姥爷",
    "老公", "老婆", "爱人", "丈夫", "妻子", "男朋友", "女朋友", "对象", "伴侣",
    "双胞胎", "兄弟姐妹",
)
# 未来时间词只服务于计划槽，并且后面必须跟一个意图或朝向动词；只写时间不写
# 动词的「我明天很忙」是状态，不是计划。
_FUTURE_TIME = (
    "明天早上", "明天上午", "明天下午", "明天晚上", "明天", "明晚",
    "后天", "大后天", "今晚", "今天晚上",
    "下周", "下星期", "下个月", "下周一", "下周二", "下周三", "下周四", "下周五",
    "下周六", "下周日", "这个周末", "这周末", "周末",
)
_INTENT_VERBS = ("要去一趟", "要去", "要", "会", "得", "准备", "打算", "计划", "约了", "预约了")
# 身体状态是一份策展词表，只收常见的自述症状。累、烦、心情不好故意不在表里：
# 它们是状态而不是症状，收进来会让每一句抱怨变成一条病历。
_HEALTH_TERMS = (
    "感冒", "发烧", "发热", "低烧", "头疼", "头痛", "嗓子疼", "嗓子痛", "喉咙痛",
    "咳嗽", "胃疼", "胃痛", "肚子疼", "腰疼", "牙疼", "失眠", "睡不着", "落枕",
    "中暑", "拉肚子", "浑身疼", "不舒服",
)
_HEALTH_TIME = ("这几天一直", "这几天", "这两天", "最近", "今天", "昨天", "前天")
# 近期经历用封闭动词表，而不是「过去时间词 + 任意残串」：后者会把
# 「我昨天在书里看到」记成经历。表里每一项都是一个人真的会报告的自述动作。
_EVENT_VERBS = (
    "通宵加班", "加班", "出差", "搬家", "旅行", "旅游", "开会", "面试", "考试",
    "值班", "通宵", "去医院", "看病", "体检", "健身", "跑步", "游泳", "爬山",
    "聚会", "聚餐", "交了稿", "交稿", "答辩", "汇报", "读完", "看完",
    "换了工作", "辞职", "入职",
)
_EVENT_TIME = (
    "昨天下午", "昨天上午", "昨天晚上", "昨天", "昨晚", "前天",
    "今天下午", "今天上午", "今天", "刚刚", "刚才",
    "上周", "上星期", "上个月", "前几天",
)
# 人生节点：不可重复发生的那一类。与近期经历分开，因为「我什么时候毕业的」
# 需要一个只装里程碑的槽，而不是在一堆日常动作里翻。
_MILESTONES = (
    "毕业", "结婚", "订婚", "离婚", "当了爸爸", "当了妈妈", "升职", "转正",
    "考上", "通过答辩", "搬了新家", "买了房", "买了车", "创业", "退休",
)
_RULES = (
    (
        "name_avoid",
        re.compile(rf"(?:请)?(?:别|不要)(?:再)?(?:叫|称呼)我\s*(?P<value>{_VALUE}{{1,16}})"),
    ),
    (
        "name",
        re.compile(
            rf"(?:我叫(?:作)?|我的(?:名字|姓名|昵称)(?:是|叫)|"
            rf"(?:请(?:你)?|你可以)?叫我|(?:请)?称呼我)\s*(?P<value>{_VALUE}{{1,16}})"
        ),
    ),
    # Season preference precedes the general preference frames: the retrieval side
    # filters 她喜欢哪个季节 on likes_season, so storing 秋天 as a plain likes fact
    # answers nothing.
    (
        "likes_season",
        re.compile(
            rf"我(?:还|也)?{_DEGREE_ALT}喜欢(?:的)?季节(?:是|为|就是)?\s*"
            rf"(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes_season",
        re.compile(rf"我(?:还|也)?{_DEGREE_ALT}喜欢(?P<value>{alternation(_SEASONS)})(?:季)?"),
    ),
    (
        "dislikes",
        re.compile(rf"我不再喜欢\s*(?P<value>{_VALUE}{{1,24}}?)(?:了)?"),
    ),
    (
        "dislikes",
        re.compile(rf"我(?:也|还)?(?:不喜欢|讨厌)(?P<value>{_VALUE}{{1,24}})"),
    ),
    (
        "dislikes",
        re.compile(
            rf"我{_DEGREE_ALT}(?:不太|不怎么|不能)(?:能)?(?:吃|喝)(?P<value>{_VALUE}{{1,24}}?)"
            rf"(?:的)?(?:了)?"
        ),
    ),
    (
        "sensitive_to",
        re.compile(
            rf"我(?:对|对于)\s*(?P<value>{_VALUE}{{1,24}}?)(?:也|都)?{_DEGREE_ALT}?"
            rf"(?:敏感|过敏|有反应|不耐)"
        ),
    ),
    (
        "sensitive_to",
        re.compile(
            rf"我(?:吃|喝|闻|接触到)(?P<value>{_VALUE}{{1,24}}?)(?:会|就)"
            rf"{alternation(_REACTIONS)}"
        ),
    ),
    (
        "sensitive_to",
        re.compile(rf"我(?P<value>{_VALUE}{{1,24}}?)不耐(?:受)?"),
    ),
    (
        "skill",
        re.compile(rf"我(?P<value>{_VALUE}{{1,24}}?)(?:很|比较|还挺|蛮|挺)?在行(?:的)?"),
    ),
    (
        "skill",
        re.compile(
            rf"我(?:做|写|学|玩|画|跑)(?:了|过)?{_DURATION}"
            rf"\s*(?P<value>{_VALUE}{{1,24}})(?:\s*了)?"
        ),
    ),
    (
        "works_as",
        re.compile(
            rf"我(?:以前|之前|现在|目前)?(?:是|在)?(?:一名|一位|一个|个)?(?:做|从事)"
            rf"{_ASPECT}\s*(?P<value>{_VALUE}{{1,24}}?)(?:的)?(?:工作)?"
        ),
    ),
    (
        "works_as",
        re.compile(
            rf"我(?:是|现为|目前是)(?:一名|一位|一个|个)?(?P<value>{_VALUE}{{1,24}}?"
            rf"{alternation(_OCCUPATION_SUFFIX)})"
        ),
    ),
    (
        "works_as",
        re.compile(rf"我(?:是|做)(?P<value>{_VALUE}{{1,24}}?)(?:方向的|方向|专业的)"),
    ),
    # Cleft structure (我喜欢的歌手是陈绮贞) sits ahead of the general preference frame
    # because that frame's greedy value starts at 的, gets vetoed by the leading-aspect
    # guard, and a veto is neither stored nor handed to the semantic path -- the clause
    # disappeared entirely. This frame eats the 的 + optional head noun + 是 itself so the
    # value is only the thing named. The head may not be 不/没/别/是, so 「我喜欢的不是
    # 咖啡」 still falls through to the general frame and is vetoed rather than stored.
    (
        "likes",
        re.compile(
            rf"我(?:也|还)?{_HABIT_ALT}{_DEGREE_ALT}"
            rf"(?:喜欢|喜爱|爱(?!{alternation(_AMBIGUOUS_AFTER_AIS)})){_ASPECT}的"
            rf"(?:{_CLEFT_HEAD}{{0,12}}?)是\s*(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes",
        re.compile(
            rf"我(?:也|还)?{_HABIT_ALT}{_DEGREE_ALT}(?:喜欢|喜爱|爱(?!{alternation(_AMBIGUOUS_AFTER_AIS)}))"
            rf"{_ASPECT}(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    (
        "likes",
        re.compile(
            rf"我(?:对|对于)\s*(?P<value>{_VALUE}{{1,24}}?)(?:也)?{_DEGREE_ALT}?"
            rf"(?:着迷|痴迷|上瘾|感兴趣)"
        ),
    ),
    ("likes", re.compile(rf"我(?:最近|现在)?迷上了(?P<value>{_VALUE}{{1,24}})")),
    (
        "likes",
        re.compile(rf"我(?:最大)?(?:的)?爱好(?:是|为)\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    # 关系：亲属称谓封闭表 + 有。「我有一个弟弟」在 possession 那里因为 个 不是具体
    # 量词而弃权，这里才是它的家；「我有一个问题」仍旧弃权，因为问题不在表里。
    (
        "relation_person",
        re.compile(
            rf"我(?:家)?(?:里)?(?:也|还)?有(?:一个|一位|个|两个)?"
            rf"(?P<value>{alternation(_KINSHIP)})"
        ),
    ),
    # 宠物帧排在关系帧之后：它的「我家…」分支把量词写成可选，先跑会把
    # 「我家有弟弟」「我家里有两个孩子」吃成 has_pet=弟弟 / has_pet=孩子，
    # 关系帧对「我家…」这种说法永远不可达。关系值只来自亲属封闭表，
    # 不匹配时自然回落到下面这两条。
    (
        "has_pet",
        re.compile(rf"我(?:家里|家中|家)?(?:也)?养(?:了|着|过)?\s*(?P<value>{_VALUE}{{1,16}})"),
    ),
    (
        "has_pet",
        re.compile(
            rf"我(?:家里|家中|家)(?:里)?(?:也)?有(?:了)?(?:只|一只)?(?P<value>{_VALUE}{{1,16}})"
        ),
    ),
    (
        "origin",
        re.compile(rf"我(?:的)?老家(?:在|是|就是)?\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    # Ownership needs a concrete classifier, which the frame eats before the value. 个/件
    # are deliberately absent: 我有一个问题/一件事想说/一个想法 are thoughts and tasks
    # someone merely has, and the abstain cases for them are what pin that exclusion.
    # 只/条/头/棵 stay in has_pet where they already live. The classifier is consumed
    # rather than left for the multi-valued stripper, because _QUANTIFIER_HEAD is shared
    # by every multi-valued predicate and widening it would edit their objects too.
    (
        "possession",
        re.compile(
            rf"我(?:也|还)?有(?:了)?\s*(?P<classifier>{_POSSESSION_HEAD.pattern})"
            rf"(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    # Team size or make-up. 我带的团队很拼 is a state, not a roster: the value there starts
    # with 很 and _VALUE_HEAD vetoes the whole clause rather than adding an exemption.
    (
        "team",
        re.compile(
            rf"我(?:管理|负责|带领|带)(?:的|了|着)?团队(?:有|是|一共|大概|差不多)?\s*"
            rf"(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    (
        "team",
        re.compile(
            rf"我(?:管理|带领)(?:的|了|着)?(?:一个|一支|一支小|一个小的)?团队\s*"
            rf"(?:有|是|一共)?\s*(?P<value>{_VALUE}{{1,20}})"
        ),
    ),
    # 宠物名字。真正带嵌套小句的「我家有只狗叫豆豆」由 has_pet 帧的嵌套切分处理，
    # 这一帧管的是「我家猫叫咪咪」这类直接陈述。
    (
        "pet_name",
        re.compile(
            rf"我(?:的)?(?:家)?(?:猫|狗|仓鼠|兔子|鹦鹉|乌龟|宠物)"
            rf"(?:的名字)?(?:叫|名字是|名叫)\s*(?P<value>{_VALUE}{{1,12}})"
        ),
    ),
    # 计划摆在作息之前：「我周末要去爬山」在作息帧里会被读成 routine=要去爬山
    # （周末属于作息副词），而计划槽才是它能回答「我周末要干嘛」的地方。
    (
        "upcoming_plan",
        re.compile(
            rf"我(?:{alternation(_FUTURE_TIME)})(?:{alternation(_INTENT_VERBS)})"
            rf"\s*(?P<value>{_VALUE}{{2,24}})"
        ),
    ),
    # 身体状态：时间词与程度词都可选，症状只来自策展表。
    (
        "health_state",
        re.compile(
            rf"我(?:{alternation(_HEALTH_TIME)})?(?:有点|有些|总是|一直)?"
            rf"(?P<value>{alternation(_HEALTH_TERMS)})(?:了|得厉害|得难受)?"
        ),
    ),
    # 近期经历：过去时间词 + 封闭动词表。「我昨天很开心」不在表里，所以弃权。
    (
        "recent_event",
        re.compile(
            rf"我(?:{alternation(_EVENT_TIME)})(?:去|在)?(?:又)?"
            rf"(?P<value>{alternation(_EVENT_VERBS)})(?:了|过)?"
        ),
    ),
    # 人生节点：不可重复发生的那一类，单独一个槽。
    (
        "milestone",
        re.compile(
            rf"我(?:今年|去年|前年|已经|刚刚|终于)?"
            rf"(?P<value>{alternation(_MILESTONES)})了?"
        ),
    ),
    # Habitual adverbs only. 现在/最近 are deliberately excluded: 「我现在有点累」 is a
    # transient state, and storing it as a routine would be the expensive direction.
    (
        "routine",
        re.compile(
            rf"我(?:{alternation(_ROUTINE_ADVERBS)})(?:{alternation(_HABIT)})?"
            rf"(?:一般|通常)?\s*(?P<value>{_VALUE}{{1,24}})"
        ),
    ),
    ("lives_in", re.compile(rf"我住(?:在)?\s*(?P<value>{_VALUE}{{1,24}})")),
)
_DEPENDENT_VALUE = re.compile(r"^(?:的|得|地|了$|在$|作$)|我(?:叫|喜欢|不喜欢|不再喜欢|讨厌|住)")
_NOT_A_NOUN_PHRASE = re.compile(alternation(_FURTHER_PREDICATION))
_NOT_A_NAME = re.compile(r"^(?:你|他|她|它|了|醒|来|去)")
_INTENTION_LEADING = re.compile(r"^(?:(?:你好|您好|记住|请记住|请记一下)\s*[：:,，]?\s*)*")
_CONTINUE_INTENTION = re.compile(
    r"下次(?:我们)?(?P<cue>.+?)的时候(?:请)?提醒我(?P<action>.+)$"
)
_TIME_THEN_REMIND = re.compile(
    r"(?:请)?(?:记得)?(?P<when>明天|后天|今晚)提醒我(?P<action>.+)$"
)
_REMIND_THEN_TIME = re.compile(
    r"(?:请)?提醒我(?P<when>明天|后天|今晚)(?P<action>.+)$"
)
_NEXT_REMIND = re.compile(r"(?:请)?(?:记得)?(?P<when>下次|以后)提醒我(?P<action>.+)$")
# 双方约定：「明晚我们继续写故事」是在许一个未来的约，不是一条提醒。它与提醒帧
# 分开，因为 cue 是人自己会再提起的那个话题词，而不是「提醒我」后面那句话。
_AGREEMENT = re.compile(
    rf"(?P<when>{alternation(_FUTURE_TIME)}|下次)(?:我们|咱们)?(?:再|继续)"
    rf"(?P<action>{_VALUE}{{2,24}})"
)
# 近期日程：「我明天下午去面试」。到期后由 life_loop 的 intention_due 生产者
# 转成跟进候选，与提醒同一条链。
_SCHEDULE = re.compile(
    rf"我(?P<when>{alternation(_FUTURE_TIME)})"
    rf"(?:{alternation(_INTENT_VERBS)}|去|参加)(?P<action>{_VALUE}{{2,24}})"
)
#: 时间词 -> 天数偏移。最长优先：大后天 必须排在 后天 之前被读到。
#: 与 `_FUTURE_TIME` 逐项对齐：词表里能抽出来的每个时间词都必须能算出到期
#: 时刻，否则 `due_at` 为 None，`due_intentions` 的 `due_at IS NOT NULL` 把
#: 这条计划整条挡在到期生产者之外，用户设的提醒静默消失。
_WHEN_OFFSET_DAYS: tuple[tuple[str, int], ...] = (
    ("大后天", 3), ("后天", 2), ("明天", 1), ("今天", 0), ("今晚", 0),
)
#: 「明晚」不是一个独立的偏移量：它同时给出日期（明天）与时段（晚上）。
#: 按前缀拆成两半分别走日期与时段两条表，才不会退化成「当天结束」。
_WHEN_REWRITES: tuple[tuple[str, str, str], ...] = (("明晚", "明天", "晚上"),)
#: 「下周X」按星期几算：星期名 -> date.weekday() 的序号。它不能进上面的偏移表
#: （那是个固定天数，而「下周一」离今天多远取决于今天是星期几）。
_WEEKDAY_NAMES: tuple[tuple[str, int], ...] = (
    ("一", 0), ("二", 1), ("三", 2), ("四", 3), ("五", 4), ("六", 5), ("日", 6), ("天", 6),
)
#: 时段后缀 -> 该时段的起始小时。没有后缀时沿用「当天结束」这一既有约定。
_DAY_PART_HOURS: tuple[tuple[str, int], ...] = (
    ("早上", 9), ("上午", 9), ("中午", 12), ("下午", 15), ("晚上", 20),
)
_WEEKEND_WORDS = ("周末", "这周末", "这个周末")
_TRAILING_PUNCT = re.compile(r"[。.!！?？，,、；;]+$")
# A sentence-final 了 is the verb's change-of-state marker, never part of the object:
# under 不喜欢 and 养 it turned 「我不喜欢咖啡了」 into dislikes/咖啡了, which then failed to
# collide with the stored likes/咖啡 and left the retracted fact answerable. Only 了: 着
# belongs inside an object (我喜欢坐着), and 过 is consumed by the frames that carry it.
_TRAILING_CHANGE_OF_STATE = re.compile(r"了$")
# Withdrawal frames: a negation of a predicate that can already be stored. Negation is
# invisible to the rule table (「我没有养猫」 matches no frame), so nothing ever took the
# stored has_pet/猫 back -- the user corrected themselves and the companion kept answering
# the old fact. These frames name the predicate they retire instead of inventing a
# negative one, so no new vocabulary reaches the store, the retrieval labels or the shell.
# The 我 anchor stays required after _LEADING stripping, which only removes a leading
# 以后/现在 when it opens the clause (「以后我不养猫了」 still keeps its 我).
_WITHDRAWAL_FRAMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "has_pet",
        re.compile(
            rf"我(?:已经|早就|早|现在|目前|以后|今后|将来)?(?:就)?(?:没有|没|不再|不)(?:再)?"
            rf"养(?:了|着|过)?\s*(?P<value>{_VALUE}{{1,16}}?)(?:了)?"
        ),
    ),
    # 「我没有弟弟了」撤回的是关系本身。关系撤回收窄到亲属表，
    # 所以「我没有养猫」仍旧由 has_pet 那一帧处理，不会因为新增表项而改变归属。
    (
        "relation_person",
        re.compile(
            rf"我(?:已经|早就|现在|目前)?(?:没有|没)(?:了)?"
            rf"(?P<value>{alternation(_KINSHIP)})(?:了)?"
        ),
    ),
    # 「我明天不去面试了」撤回的是计划。它必须带上当初那个未来时间词，否则
    # 任意一句「我不去了」都会去删一条已经不存在的计划。
    (
        "upcoming_plan",
        re.compile(
            rf"我(?:{alternation(_FUTURE_TIME)})(?:不|不再)(?:要|去|会|打算|准备)?"
            rf"\s*(?P<value>{_VALUE}{{2,24}}?)(?:了)?"
        ),
    ),
    # 「我感冒好了」是一条撤回，不是一条新的 health_state。
    (
        "health_state",
        re.compile(rf"我(?:的)?(?P<value>{alternation(_HEALTH_TERMS)})(?:已经)?好了"),
    ),
)


def _mask_quotes(message: str) -> str:
    """Keep quoted punctuation from creating new assertion boundaries."""
    # An unmarked continuation line can still belong to a Markdown quotation.
    message = _BLOCKQUOTE.sub(lambda match: _MASK * len(match.group()), message)
    masked: list[str] = []
    closing: list[str] = []
    for char in message:
        if closing:
            if char == closing[-1]:
                closing.pop()
            elif char in _QUOTE_PAIRS and char not in {'"', "'", "`"}:
                closing.append(_QUOTE_PAIRS[char])
            masked.append(_MASK)
        elif char in _QUOTE_PAIRS:
            closing.append(_QUOTE_PAIRS[char])
            masked.append(_MASK)
        else:
            masked.append(char)
    return "".join(masked)


def _claimable_sentences(text: str) -> list[list[tuple[str, ImportanceSignal | None]]]:
    """The clauses every extraction strategy may consider, grouped per sentence.

    Shared by the rule table and by :func:`unclaimed_clauses` so a second strategy
    cannot grow its own idea of what counts as a claim: fictional framing, an open
    frame after a colon, reported/hypothetical/uncertain wording and questions are
    suppressed here, once, for everyone. The uncertainty and reporting families suppress
    from the clause that carries them to the end of the sentence; questions and
    disavowals suppress the whole sentence. Leading tokens are already stripped; empty
    clauses are kept because the salience pass treats them as "the cue rode on the
    previous clause".
    """
    masked = _mask_quotes(text.strip())
    if not masked or _FICTION.search(masked) or _OPEN_FRAME.search(masked):
        return []
    sentences: list[list[tuple[str, ImportanceSignal | None]]] = []
    for match in _SENTENCES.finditer(masked):
        sentence = match.group().strip()
        if _QUESTION.search(sentence) or _DISAVOWAL.search(sentence):
            continue
        clauses: list[tuple[str, ImportanceSignal | None]] = []
        hedged = False
        for raw_clause in _CLAUSES.split(sentence.rstrip("。.!！")):
            clause = _LEADING.sub("", raw_clause.strip())
            if hedged or _HEDGE.search(clause):
                # Blank the clause rather than drop it: the salience pass reads an empty
                # clause as "the cue rode on the previous fact", and a hedged clause must
                # not raise that earlier fact's importance either.
                hedged = True
                clauses.append(("", None))
                continue
            clauses.append((clause, extract_importance_signal(raw_clause)))
        sentences.append(clauses)
    return sentences


@dataclass(frozen=True, slots=True)
class RuleOutcome:
    """What the rule table decided about one clause.

    ``vetoed`` is not the same as ``claimed=False``. A veto means a frame did match and a
    guard then rejected the span it captured, so the clause is shaped like a fact but is
    not one. The distinction exists for :func:`unclaimed_clauses`: without it, handing
    guard-rejected clauses to a second strategy would convert a precision guard into a
    recall opportunity.
    """

    claimed: bool = False
    vetoed: bool = False
    predicate: str = ""
    value: str = ""
    #: 一个子句可以同时陈述两件事（我家有只狗叫豆豆 = 有狗 + 狗叫豆豆）。副元组只
    #: 在主元组通过全部守卫之后才产出，所以它继承主元组那一套精确性。
    secondary: tuple[str, str] | None = None

    def facts(self) -> tuple[tuple[str, str], ...]:
        """Every triple this clause asserts, primary first."""
        if not self.claimed:
            return ()
        if self.secondary is None:
            return ((self.predicate, self.value),)
        return ((self.predicate, self.value), self.secondary)


#: 嵌套小句：宠物 + 叫 + 名字。名字与宠物两半各自过与主值相同的守卫。
_NESTED_NAME = re.compile(rf"(?P<pet>{_VALUE}{{1,12}}?)叫(?P<name>{_VALUE}{{1,12}})")


def _split_nested_pet_name(value: str) -> tuple[str, str] | None:
    """Split 狗叫豆豆 into the pet and the name it was given.

    「我家有只狗叫豆豆」 used to abstain whole: 叫 marks a second predication, the
    noun-phrase guard vetoed the object, and the pet itself was lost with it. The
    clause states two durable facts and both are recoverable without semantics, so
    the split happens here rather than by relaxing the guard.
    """

    matched = _NESTED_NAME.fullmatch(value)
    if matched is None:
        return None
    pet = matched.group("pet").strip()
    name = matched.group("name").strip()
    if not pet or not name:
        return None
    return pet, name


def _match_rule(clause: str) -> RuleOutcome:
    """The one rule a clause claims, or None when the table abstains.

    Guards reject the whole clause rather than falling through to the next predicate:
    a value that starts with an aspect marker or carries a second predication is not
    salvageable by trying a different frame.
    """
    for predicate, pattern in _RULES:
        candidate = pattern.fullmatch(clause)
        if candidate is None:
            continue
        value = candidate.group("value")
        if _DEPENDENT_VALUE.search(value) or _VALUE_HEAD.search(value):
            return RuleOutcome(vetoed=True)
        # A pet named inside the object clause states two facts. Split before the
        # noun-phrase guard so the 叫 that used to veto the whole clause names the
        # second fact instead of destroying the first.
        if predicate == "has_pet":
            split = _split_nested_pet_name(value)
            if split is not None:
                pet, name = split
                if (
                    not _DEPENDENT_VALUE.search(pet)
                    and not _VALUE_HEAD.search(pet)
                    and not _NOT_A_NOUN_PHRASE.search(pet)
                    and not _NOT_A_NAME.search(name)
                ):
                    pet = _QUANTIFIER_HEAD.sub("", pet).strip()
                    if pet:
                        return RuleOutcome(
                            claimed=True,
                            predicate=predicate,
                            value=pet,
                            secondary=("pet_name", name),
                        )
        # The further-predication guard encodes "an object is a noun phrase". That is
        # right for 喜欢/养 and wrong for 作息/技能, where the value is a verb phrase and
        # 都/很 belong to it (我平时十二点以后都睡不着).
        if (
            predicate not in VERB_PHRASE_PREDICATES
            and _NOT_A_NOUN_PHRASE.search(value)
        ):
            # The span ran past the object into a new predication
            # (花种草都挺在行的, 狗叫豆豆). Storing it would keep a clause as
            # if it were a fact, so the clause abstains instead.
            return RuleOutcome(vetoed=True)
        if predicate in MULTI_VALUED_PREDICATES:
            value = _QUANTIFIER_HEAD.sub("", value).strip()
            if not value:
                return RuleOutcome(vetoed=True)
        if predicate == "name" and _NOT_A_NAME.search(value):
            return RuleOutcome(vetoed=True)
        # Stripped after every guard, so no guard ever judges a value a cleaner has
        # already edited. 作息 is exempt: its value is a verb phrase and carries its own
        # aspect tail (我平时十二点以后都睡不着).
        if predicate not in VERB_PHRASE_PREDICATES:
            value = _TRAILING_CHANGE_OF_STATE.sub("", value).strip()
            if not value:
                return RuleOutcome(vetoed=True)
        elif predicate == "upcoming_plan":
            # 计划的值是一个动作短语，句尾「了」是变化标记而不是动作的一部分：
            # 「我明天要去面试了」存成 面试了，而撤回帧「我明天不去面试了」
            # 抽到的是 面试，多值键按值区分，这条计划就永远撤不掉。
            value = _TRAILING_CHANGE_OF_STATE.sub("", value).strip()
            if not value:
                return RuleOutcome(vetoed=True)
        return RuleOutcome(claimed=True, predicate=predicate, value=value)
    return RuleOutcome()


def unclaimed_clauses(message: str) -> list[str]:
    """Clauses no frame matched at all -- not the ones a frame matched and rejected.

    This is the seam a semantic strategy reads. It exists so that strategy inherits
    the suppression guards above instead of re-deriving them -- a second copy of
    "is this something the user asserted" is a second place to get reported speech
    or a question wrong.

    Vetoed clauses are excluded deliberately. A veto means the sentence is *shaped*
    like a fact but the guards refused it (「我做了五年数据清洗」), so it is not material
    for a fuzzier second opinion either. And a clause whose residue is not a name-like
    object is dropped here rather than handed over, because 「我没有养猫」 matches no frame
    at all -- negation is invisible to the table -- yet its only possible object,
    没有养猫, states the absence of a fact. Screening it here means the semantic path
    never even receives the clause.
    """
    outcomes = [
        (clause, _match_rule(clause))
        for sentence in _claimable_sentences(message)
        for clause, _signal in sentence
        if clause
    ]
    return [
        clause
        for clause, outcome in outcomes
        if not outcome.claimed and not outcome.vetoed and residual_span(clause) is not None
    ]


# Every alternative is anchored. An earlier version wrote the habit and degree branches
# without ^, and because re.sub replaces the first match anywhere, the stripper removed
# degree adverbs from the MIDDLE of a residue -- deleting precisely the marker the
# predicate-free-object guard downstream looks for. 我家猫很可爱 came back as 家猫可爱 and
# passed. A cleaner that erases the evidence a guard checks is worse than no guard.
_FRAME_HEAD = re.compile(
    rf"^(?:我(?:自己|们)?(?:{alternation(_HABIT)})?(?:{alternation(_DEGREE)})?"
    rf"|(?:{alternation(_HABIT)})|(?:{alternation(_DEGREE)}))"
)
# What a residue may not look like. Mask characters are quote placeholders, so a residue
# made of them means the "object" is a quoted span the masking pass hid. A negation head
# (没有养猫, 不吃香菜) states the absence of a fact, which is not a fact of that predicate.
_NOT_A_RESIDUE = re.compile(r"[\x00]|^(?:没|没有|不|别|未|无|非|很|都|也|太)")
_TRAILING_ASPECT = re.compile(r"(?:了|过|着)$")
_NAMED_THING = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
# A residue that opens with another person is not a fact about the user, whatever verb
# follows it. 我 only marks the clause as first-person; 「我女儿喜欢跳舞」 is about the
# daughter. This is the same error class the reported-speech guards already refuse, and
# it is the expensive direction: the companion would store someone else's preference as
# the user's own.
_THIRD_PARTY_HEAD = re.compile(
    "^(?:他|她|它|人家|"
    "(?:女儿|儿子|闺女|孩子|宝宝|婴儿|妈妈|爸爸|妈|爸|父亲|母亲|父母|爸妈|家人|家属|"
    "哥哥|姐姐|弟弟|妹妹|老婆|老公|妻子|丈夫|爱人|女朋友|男朋友|"
    "同事|朋友|队友|室友|客户|学生|老师|老板|领导|医生|律师))"
)


def residual_span(clause: str) -> str | None:
    """Strip subject and framing so a semantic strategy can compare like with like.

    ``我周末一般去跑步`` yields ``去跑步``. Returns None when nothing name-like survives:
    a residue that still carries a negation head, an aspect tail, the quote mask, a
    further predication, or no real characters at all is rejected for the same reason
    the rule table rejects it -- an embedding may pick a predicate, it must not license
    a clause as an object.
    """
    text = clause.strip()
    while True:
        stripped = _FRAME_HEAD.sub("", text, count=1).strip(" ，,、的")
        if stripped == text:
            break
        text = stripped
    text = _QUANTIFIER_HEAD.sub("", text).strip()
    text = _TRAILING_ASPECT.sub("", text)
    if len(text) < 2 or len(text) > 24:
        return None
    if _NOT_A_RESIDUE.search(text) or _NOT_A_NOUN_PHRASE.search(text):
        return None
    if _THIRD_PARTY_HEAD.search(text):
        return None
    if not _NAMED_THING.search(text):
        return None
    return text


def extract_user_assertions(message: str) -> list[dict[str, str | int]]:
    """Extract supported self-statements, retaining distinct preference objects.

    Quoted spans (including unclosed quotes) and Markdown quote blocks up to a
    blank line are ignored. Known fictional framing or an unquoted report/example
    after a colon suppresses the message. Other hypothetical, reported, uncertain
    or interrogative framing suppresses its sentence, including continuation
    lines. Only complete clauses match, so embedded self-statements are not mined
    for facts. Names and locations keep their last explicit value; multi-valued
    predicates deduplicate exact triples without replacing other objects.
    Results follow last-occurrence order.
    """
    assertions: dict[tuple[str, str], dict[str, str | int]] = {}
    # Hoisted to message scope. Per-sentence reset made 「我对花粉敏感。这事很重要。」 a
    # no-op while 「我对花粉敏感，这事很重要。」 worked -- and the two-period form is how
    # people actually type it (found by driving the real browser, not by a unit test).
    # Inheriting is still gated by importance_signal_refers_to_previous_fact(), so a plain
    # new fact sentence never picks up an earlier cue.
    sentence_keys: list[tuple[str, str]] = []
    # 后置的重要性线索属于「这个子句说的是哪条事实」，也就是主元组。一个子句
    # 同时产出主元组与嵌套名字（我家有只狗叫豆豆 → has_pet/狗 + pet_name/豆豆）
    # 时，`sentence_keys[-1]` 是嵌套名字，线索会落错位置。
    sentence_primary_keys: list[tuple[str, str]] = []
    pending_signal: ImportanceSignal | None = None
    for sentence in _claimable_sentences(message):
        produced_in_sentence = False
        for clause, signal in sentence:
            matched = _match_rule(clause)
            matched_fact = matched.claimed
            # One clause may assert more than one triple; the secondary triple rides
            # on the same clause signal only for ordering, never for importance --
            # an explicit cue marked the fact the clause is ABOUT, and handing it to
            # the nested name too would invent a second "this matters" the user
            # never said.
            for position, (predicate, value) in enumerate(matched.facts()):
                key = (
                    predicate,
                    value if predicate in MULTI_VALUED_PREDICATES else "",
                )
                if predicate == "name_avoid":
                    previous_name = assertions.get(("name", ""))
                    if previous_name is not None and previous_name["object"] == value:
                        del assertions[("name", "")]
                assertion: dict[str, str | int] = {
                    "subject": "user",
                    "predicate": predicate,
                    "object": value,
                }
                fact_signal = (signal or pending_signal) if position == 0 else None
                if fact_signal is not None:
                    assertion["importance_level"] = int(fact_signal.level)
                    assertion["importance_basis"] = fact_signal.basis.value
                assertions.pop(key, None)
                assertions[key] = assertion
                sentence_keys.append(key)
                if position == 0:
                    sentence_primary_keys.append(key)
                produced_in_sentence = True
            if matched_fact:
                pending_signal = None
            if signal is not None and not matched_fact:
                primary = sentence_primary_keys or sentence_keys
                if not clause and primary:
                    prior = assertions.get(primary[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                elif not clause:
                    pending_signal = signal
                elif primary and importance_signal_refers_to_previous_fact(clause):
                    prior = assertions.get(primary[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                    pending_signal = None
                else:
                    pending_signal = None
            elif not matched_fact:
                pending_signal = None
        if not produced_in_sentence:
            # Bound the reach to one sentence. Hoisting the tracking list to message
            # scope fixed 「我对花粉敏感。这事很重要。」 but also let a cue reach back
            # across unrelated chatter -- 「我是做平面设计的。今天挺忙的。下周有交付。
            # 这事很重要。」 raised the job fact three sentences on. A sentence that
            # asserts nothing closes the antecedent, so inheritance crosses one boundary
            # and no further: wrong importance is the expensive direction.
            sentence_keys.clear()
            sentence_primary_keys.clear()
    return list(assertions.values())


def extract_user_retractions(message: str) -> list[dict[str, str]]:
    """Triples the user withdrew, naming the predicate each one retires.

    Runs through :func:`_claimable_sentences`, so a question, a hedge, a report, a joke or
    a quoted span withdraws nothing -- the withdrawal path inherits the fact path's guards
    instead of re-deriving them, which is how the interest bypass used to fail. Abstains
    when the object span fails the same noun-phrase and aspect guards the rule table uses.
    """
    withdrawn: dict[tuple[str, str], dict[str, str]] = {}
    for sentence in _claimable_sentences(message):
        for clause, _signal in sentence:
            if not clause:
                continue
            for predicate, frame in _WITHDRAWAL_FRAMES:
                matched = frame.fullmatch(clause)
                if matched is None:
                    continue
                value = matched.group("value")
                if _DEPENDENT_VALUE.search(value) or _VALUE_HEAD.search(value):
                    continue
                if _NOT_A_NOUN_PHRASE.search(value):
                    continue
                value = _QUANTIFIER_HEAD.sub("", value).strip()
                if not value:
                    continue
                withdrawn[(predicate, value)] = {
                    "subject": "user",
                    "predicate": predicate,
                    "object": value,
                }
    return list(withdrawn.values())


def _clean_span(value: str) -> str:
    value = _TRAILING_PUNCT.sub("", value.strip())
    value = re.sub(r"^(?:一下|一声)\s*", "", value)
    return value.strip()


def _due_at(when: str, now: datetime) -> str | None:
    """When the named moment arrives, as an absolute UTC instant.

    Calendar arithmetic runs in the zone the caller handed in -- 「明天下午」 means
    the afternoon of the user's tomorrow, and at 00:30 Beijing time the UTC date is
    still the previous afternoon. The result is normalised back to UTC because
    every other timestamp in the database is UTC and the SQL comparisons against
    them are ordered strings.

    Table-driven so a new time word is one tuple entry instead of a new branch. A
    time word with no recognised day prefix returns None -- an unrecognised moment
    must not become "sometime today".
    """

    day = now.date()
    word = when.strip()
    for prefix, day_word, part_word in _WHEN_REWRITES:
        if word == prefix:
            word = day_word + part_word
            break
    base: date | None = None
    for prefix, days in _WHEN_OFFSET_DAYS:
        if word.startswith(prefix):
            base = day + timedelta(days=days)
            word = word[len(prefix) :]
            break
    if base is None and word.startswith(("下周", "下星期")):
        remainder = word[2:]
        weekday = next((index for name, index in _WEEKDAY_NAMES if remainder == name), None)
        if weekday is None:
            base, word = day + timedelta(days=7), ""
        else:
            # 「下周一」= 下一个自然周里的周一：先跳到下周一，再补足到目标星期几。
            monday = day + timedelta(days=(7 - day.weekday()))
            base, word = monday + timedelta(days=weekday), ""
    if base is None and word == "下个月":
        base, word = day + timedelta(days=30), ""
    if base is None and word in _WEEKEND_WORDS:
        # 周六：weekday() 里周六是 5。今天就是周六时约定的是下一个周六。
        saturday = day + timedelta(days=(5 - day.weekday()) % 7)
        base = saturday if saturday > day else saturday + timedelta(days=7)
        word = ""
    if base is None:
        return None
    hour, minute, second = 23, 59, 59
    if word:
        for suffix, start_hour in _DAY_PART_HOURS:
            if word == suffix:
                hour, minute, second = start_hour, 0, 0
                break
        else:
            return None
    return (
        datetime(base.year, base.month, base.day, hour, minute, second, tzinfo=now.tzinfo)
        .astimezone(UTC)
        .isoformat()
    )


#: 新抽取帧（约定与日程）的动作短语不能以状态词开头：「我明天会很忙」不是计划，
#: 它是一条状态。提醒帧不受这条守卫约束，那是既有行为，收窄它会让真实的
#: 「下次提醒我别忘带伞」消失。
_NOT_AN_ACTION_HEAD = re.compile(r"^(?:很|都|也|太|在)")


def _parse_intention(sentence: str, now: datetime) -> dict[str, str | None] | None:
    sentence = _INTENTION_LEADING.sub("", sentence.strip())
    cue = ""
    action = ""
    due: str | None = None
    strict_action = False
    matched = _CONTINUE_INTENTION.fullmatch(sentence)
    if matched:
        cue = _clean_span(matched.group("cue"))
        action = _clean_span(matched.group("action"))
    else:
        matched = _TIME_THEN_REMIND.fullmatch(sentence) or _REMIND_THEN_TIME.fullmatch(sentence)
        if matched:
            action = _clean_span(matched.group("action"))
            cue = action
            due = _due_at(matched.group("when"), now)
        else:
            matched = _NEXT_REMIND.fullmatch(sentence)
            if matched is not None:
                action = _clean_span(matched.group("action"))
                cue = action
            else:
                # 约定与日程共用同一条抽取缝，先约定后日程。cue 取动作本身：「写故事」
                # 是用户下次真的会再说出来的那个词。
                matched = _AGREEMENT.fullmatch(sentence)
                if matched is not None:
                    action = _clean_span(matched.group("action"))
                    cue = action
                    due = _due_at(matched.group("when"), now)
                    strict_action = True
                else:
                    matched = _SCHEDULE.fullmatch(sentence)
                    if matched is None:
                        return None
                    action = _clean_span(matched.group("action"))
                    cue = action
                    due = _due_at(matched.group("when"), now)
                    strict_action = True
    if len(cue) < 2 or len(action) < 2:
        return None
    if strict_action and (_NOT_AN_ACTION_HEAD.search(action) or _VALUE_HEAD.search(action)):
        return None
    return {"cue": cue[:24], "action": action[:48], "due_at": due}


def extract_user_intentions(
    message: str, *, now: datetime | None = None
) -> list[dict[str, str | None]]:
    """Extract explicit reminder promises. Questions and reported speech abstain."""
    # 保留调用方时区：'明天' 指的是用户那个时区的明天。
    moment = now or datetime.now().astimezone()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    text = _mask_quotes(message.strip())
    if not text or _FICTION.search(text) or _OPEN_FRAME.search(text):
        return []
    found: dict[tuple[str, str], dict[str, str | None]] = {}
    for match in _SENTENCES.finditer(text):
        sentence = match.group().strip()
        if _QUESTION.search(sentence) or _NON_ASSERTION.search(sentence):
            continue
        parsed = _parse_intention(sentence.rstrip("。.!！"), moment)
        if parsed is None:
            continue
        found[(str(parsed["cue"]), str(parsed["action"]))] = parsed
    return list(found.values())
