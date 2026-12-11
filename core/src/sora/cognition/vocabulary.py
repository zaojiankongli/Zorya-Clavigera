"""本仓唯一的词汇与领域声明。

新增一个关系、一个类别或一份语言资源时只改这里，其余模块从这些声明派生：
抽取器的封闭谓词菜单、问句线索、原型句、编码标签、单值/多值、动词短语判定、
情绪线索与时间线索都读同一份数据。派生视图（例如 ``predicate_label``）留在
消费方模块，声明本身只在这里。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PredicatePrototypeSpec:
    """一个问句原型：规范问法、可选示例句与用于覆盖检查的术语。"""

    id: str
    canonical_query: str
    exemplars: tuple[str, ...] = ()
    focus_terms: tuple[str, ...] = ()
    object_scope: str | None = None

    def __post_init__(self) -> None:
        if not self.id.strip() or not self.canonical_query.strip():
            raise ValueError("prototype id and canonical query must be non-empty")
        if any(not item.strip() for item in self.exemplars):
            raise ValueError("prototype exemplars must be non-empty")
        if any(not term.strip() for term in self.focus_terms):
            raise ValueError("prototype focus terms must be non-empty")


@dataclass(frozen=True, slots=True)
class PredicateSpec:
    """一个谓词的全部声明。"""

    id: str
    label: str
    multi_valued: bool = False
    verb_phrase: bool = False
    embed_seeds: tuple[str, ...] = ()
    query_cues: tuple[str, ...] = ()
    prototypes: tuple[PredicatePrototypeSpec, ...] = ()
    #: 整句匹配的问句正则（先剥句末语气词再 fullmatch）。
    user_question_patterns: tuple[str, ...] = ()
    #: 句内命中的属性问句正则。
    question_patterns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("predicate id must be non-empty")
        if not self.label.strip():
            raise ValueError("predicate label must be non-empty")
        if any(not seed.strip() for seed in self.embed_seeds):
            raise ValueError("predicate embed seeds must be non-empty")
        if any(not cue.strip() for cue in self.query_cues):
            raise ValueError("predicate query cues must be non-empty")
        for pattern in (*self.user_question_patterns, *self.question_patterns):
            if not pattern.strip():
                raise ValueError("predicate question patterns must be non-empty")


@dataclass(frozen=True, slots=True)
class LanguageResource:
    """一份封闭的中文语言资源（情绪词、时间词等）。"""

    id: str
    terms: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("language resource id must be non-empty")
        if not self.terms or any(not term.strip() for term in self.terms):
            raise ValueError("language resource terms must be non-empty")

PREDICATES: tuple[PredicateSpec, ...] = (
    PredicateSpec(
        id="name",
        label="称呼或名字",
        query_cues=("叫什么", "名字", "称呼",),
        user_question_patterns=(r"我(?:叫什么(?:名字)?|的名字(?:是什么|叫什么))",),
        question_patterns=(r"怎么称呼", r"的名字", r"姓名"),
        prototypes=(
            PredicatePrototypeSpec(
                "name-now",
                "现在怎么称呼",
                focus_terms=("称呼", "名字", "自称", "怎么叫", "叫",),
            ),
            PredicatePrototypeSpec(
                "name-earliest",
                "最早怎么称呼",
                focus_terms=("称呼", "名字", "自称", "怎么叫", "叫",),
            ),
        ),
    ),
    PredicateSpec(
        id="likes",
        label="喜欢的东西",
        multi_valued=True,
        embed_seeds=(
            "夜跑", "打游戏", "看老电影", "爬山", "露营", "摄影", "手冲咖啡",
            "弹吉他", "做饭", "逛博物馆", "骑行", "游泳", "看小说", "听音乐",
        ),
        query_cues=("喜欢", "爱吃", "爱喝", "爱好",),
        user_question_patterns=(r"我(?:喜欢(?:什么|哪些东西)|有什么爱好|的爱好是什么)",),
        question_patterns=(
            r"喜欢的东西", r"的爱好", r"有什么爱好", r"的口味", r"的偏好", r"的兴趣",
        ),
        prototypes=(
            PredicatePrototypeSpec(
                "likes-now",
                "喜欢的东西是什么",
                exemplars=("平常喝什么",),
                focus_terms=("喜欢", "喜爱", "爱吃", "爱喝", "饮品", "偏爱", "口味", "吃", "喝",),
            ),
            PredicatePrototypeSpec(
                "color",
                "喜欢什么颜色",
                focus_terms=("颜色",),
                object_scope="color",
            ),
        ),
    ),
    PredicateSpec(
        id="dislikes",
        label="不喜欢的东西",
        multi_valued=True,
        embed_seeds=("加班", "挤地铁", "排队", "香菜", "太吵", "开长会", "熬夜", "二手烟",),
        query_cues=("不喜欢", "讨厌", "不爱",),
        question_patterns=(r"不喜欢的东西", r"讨厌的东西"),
        prototypes=(
            PredicatePrototypeSpec(
                "dislikes-now",
                "不喜欢的东西是什么",
                exemplars=("讨厌什么",),
                focus_terms=("不喜欢", "不喜爱", "讨厌", "不爱吃", "辣", "拥挤", "态度",),
            ),
        ),
    ),
    PredicateSpec(
        id="lives_in",
        label="住址或落脚地",
        query_cues=("住在", "住址", "落脚",),
        user_question_patterns=(r"我(?:住在?(?:哪里|哪儿|什么地方)|的住址是什么)",),
        question_patterns=(r"住在哪", r"住哪", r"落脚在哪", r"落脚", r"的住址"),
        prototypes=(
            PredicatePrototypeSpec(
                "lives-in",
                "落脚在哪",
                focus_terms=("住址", "落脚", "居住",),
            ),
        ),
    ),
    PredicateSpec(
        id="sensitive_to",
        label="敏感的事物或关系边界",
        multi_valued=True,
        embed_seeds=("花粉", "猫毛", "尘螨", "海鲜", "酒精", "乳糖", "紫外线", "青霉素",),
        query_cues=("敏感", "怕",),
        question_patterns=(r"对(?:什么|哪些)(?:东西)?敏感", r"敏感的(?:东西|事物)"),
        prototypes=(
            PredicatePrototypeSpec(
                "sensitive-to",
                "对什么敏感",
                exemplars=("敏感的东西是什么", "我的舒适边界",),
                focus_terms=("敏感", "不舒服", "注意", "舒适", "环境", "重要", "怕",),
            ),
        ),
    ),
    PredicateSpec(
        id="name_avoid",
        label="不要称呼的名字",
        multi_valued=True,
        query_cues=("别叫我", "不要叫我",),
    ),
    PredicateSpec(
        id="works_as",
        label="职业",
        query_cues=("工作", "职业", "干什么",),
        prototypes=(
            PredicatePrototypeSpec(
                "job",
                "做什么工作",
                focus_terms=("工作", "职业", "从事", "干嘛",),
            ),
        ),
    ),
    PredicateSpec(
        id="has_pet",
        label="宠物",
        multi_valued=True,
        embed_seeds=("养猫", "养狗", "一只三花", "仓鼠", "兔子", "鹦鹉", "乌龟",),
        query_cues=("养", "宠物",),
        prototypes=(
            PredicatePrototypeSpec(
                "pet",
                "养了什么",
                exemplars=("家里养什么", "养了什么宠物",),
                focus_terms=("宠物", "动物", "养",),
            ),
        ),
    ),
    PredicateSpec(
        id="likes_season",
        label="季节偏好",
        query_cues=("季节",),
        prototypes=(
            PredicatePrototypeSpec(
                "season",
                "喜欢什么季节",
                exemplars=("爱什么季节",),
                focus_terms=("季节",),
            ),
        ),
    ),
    PredicateSpec(
        id="routine",
        label="作息与习惯",
        multi_valued=True,
        verb_phrase=True,
        query_cues=("作息", "习惯", "平时",),
        prototypes=(
            PredicatePrototypeSpec(
                "routine",
                "平时都做些什么",
                exemplars=("周末一般干嘛", "日常安排是什么",),
                focus_terms=("作息", "习惯", "平时", "周末", "日常", "一般", "每天",),
            ),
        ),
    ),
    PredicateSpec(
        id="origin",
        label="老家或成长地",
        query_cues=("老家", "家乡", "哪里人",),
        prototypes=(
            PredicatePrototypeSpec(
                "origin",
                "老家在哪里",
                exemplars=("哪里人", "成长的地方",),
                focus_terms=("老家", "家乡", "籍贯", "哪里人", "小时候",),
            ),
        ),
    ),
    PredicateSpec(
        id="skill",
        label="会的技能",
        multi_valued=True,
        query_cues=("擅长", "会做什么",),
        prototypes=(
            PredicatePrototypeSpec(
                "skill",
                "会做什么",
                exemplars=("擅长什么", "拿手的是什么",),
                focus_terms=("技能", "擅长", "会", "拿手", "熟练", "在行",),
            ),
        ),
    ),
    PredicateSpec(
        id="possession",
        label="拥有的物品",
        multi_valued=True,
        query_cues=("有什么", "物品",),
        prototypes=(
            PredicatePrototypeSpec(
                "possession",
                "有什么物品",
                exemplars=("都有什么东西", "添置了什么",),
                focus_terms=("物品", "东西", "设备", "器材", "家当", "添置", "拥有",),
            ),
        ),
    ),
    PredicateSpec(
        id="team",
        label="所在的团队或带的人",
        query_cues=("团队", "带队",),
        prototypes=(
            PredicatePrototypeSpec(
                "team",
                "团队情况怎么样",
                exemplars=("带多少人", "团队多大",),
                focus_terms=("团队", "带队", "带人", "管理", "规模", "人手",),
            ),
        ),
    ),
    PredicateSpec(
        id="relation_person",
        label="家人或亲近的人",
        multi_valued=True,
        query_cues=("家人", "亲人",),
        question_patterns=(
            r"家里(?:有谁|都有谁)", r"有哪些家人", r"家人有谁", r"有什么亲人",
        ),
        prototypes=(
            PredicatePrototypeSpec(
                "relation-person",
                "家里有谁",
                exemplars=("有哪些家人",),
                focus_terms=("家人", "亲人",),
            ),
        ),
    ),
    PredicateSpec(
        id="pet_name",
        label="宠物的名字",
        multi_valued=True,
        query_cues=("猫叫什么", "狗叫什么",),
        question_patterns=(
            r"宠物(?:叫|的名字)", r"猫(?:叫|的名字)", r"狗(?:叫|的名字)",
        ),
        prototypes=(
            PredicatePrototypeSpec(
                "pet-name",
                "猫叫什么",
                exemplars=("狗叫什么",),
                focus_terms=("猫叫什么", "狗叫什么",),
            ),
        ),
    ),
    PredicateSpec(
        id="upcoming_plan",
        label="近期计划",
        multi_valued=True,
        verb_phrase=True,
        query_cues=("计划", "打算",),
        question_patterns=(
            r"近期(?:的)?计划", r"最近(?:要|打算)", r"接下来(?:要|打算)",
        ),
        prototypes=(
            PredicatePrototypeSpec(
                "upcoming-plan",
                "最近有什么计划",
                exemplars=("接下来要做什么",),
                focus_terms=("计划", "打算", "接下来",),
            ),
        ),
    ),
    PredicateSpec(
        id="health_state",
        label="身体状态",
        multi_valued=True,
        verb_phrase=True,
        query_cues=("身体", "不舒服",),
        question_patterns=(r"身体(?:怎么样|还好吗|状态)", r"最近身体"),
        prototypes=(
            PredicatePrototypeSpec(
                "health-state",
                "身体怎么样",
                exemplars=("最近身体如何",),
                focus_terms=("身体", "健康", "症状",),
            ),
        ),
    ),
    PredicateSpec(
        id="recent_event",
        label="最近的经历",
        multi_valued=True,
        verb_phrase=True,
        query_cues=("最近", "近况",),
        question_patterns=(r"近况", r"最近(?:在)?忙什么", r"最近做了什么"),
        prototypes=(
            PredicatePrototypeSpec(
                "recent-event",
                "最近做了什么",
                exemplars=("近况怎么样",),
                focus_terms=("近况", "忙什么",),
            ),
        ),
    ),
    PredicateSpec(
        id="milestone",
        label="人生节点",
        multi_valued=True,
        query_cues=("人生", "毕业",),
        question_patterns=(r"人生(?:大事|节点)", r"有什么里程碑"),
        prototypes=(
            PredicatePrototypeSpec(
                "milestone",
                "有什么人生大事",
                exemplars=("经历过什么重要的事",),
                focus_terms=("人生", "里程碑", "大事",),
            ),
        ),
    ),
)

#: 产品明确不记录的问句原型：它们映射到 None，读出来就是拒答。
UNRECORDED_PROTOTYPES: tuple[PredicatePrototypeSpec, ...] = (
    PredicatePrototypeSpec(
        "age",
        "今年几岁",
        focus_terms=("年龄", "几岁"),
    ),
)

LANGUAGE_RESOURCES: tuple[LanguageResource, ...] = (
    LanguageResource(
        id="emotion",
        terms=("难过", "难受", "开心", "累", "烦", "生气", "害怕", "委屈", "焦虑"),
    ),
    LanguageResource(
        id="earliest_time",
        terms=("最早", "以前", "之前", "从前", "当初", "当年", "过去", "原先", "曾经"),
    ),
    LanguageResource(
        id="current_time",
        terms=("现在", "目前", "最新", "当前", "后来"),
    ),
)

PREDICATE_IDS: frozenset[str] = frozenset(spec.id for spec in PREDICATES)


def predicate_spec(predicate: str) -> PredicateSpec:
    """按 id 取一份谓词声明；未声明时就地抛错。"""

    for spec in PREDICATES:
        if spec.id == predicate:
            return spec
    raise ValueError(f"predicate is not declared: {predicate}")


def language_terms(resource_id: str) -> tuple[str, ...]:
    """按 id 取一份语言资源的词条；未声明时就地抛错。"""

    for resource in LANGUAGE_RESOURCES:
        if resource.id == resource_id:
            return resource.terms
    raise ValueError(f"language resource is not declared: {resource_id}")
