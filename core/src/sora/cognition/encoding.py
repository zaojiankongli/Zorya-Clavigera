"""Bounded, local rules for explicit Chinese user assertions and promises.

These templates deliberately abstain on ambiguous wording. They do not perform
open-domain semantic analysis, resolve pronouns, or expand preference lists.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sora.cognition.predicates import MULTI_VALUED_PREDICATES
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
_NON_ASSERTION = re.compile(
    r"如果|假如|假设|假定|倘若|要是|即使|若是|也许|或许|可能|大概|好像|似乎|"
    r"听说|据说|传闻|(?:他|她|他们|她们|有人|别人)说|"
    r"(?:说|说道|说过|说了|问|写道|写着|声称|表示|提到|告诉我)\s*[，,:：]|"
    r"举例|比如|例如|比方|这句话|例句|翻译|复述|转述|引用|转告|"
    r"开玩笑|骗你|不是真的|并非事实"
)
_QUESTION = re.compile(
    r"[?？吗么呢吧]|是否|是不是|会不会|能不能|可不可以|对不对|好不好|"
    r"为什么|怎么|怎样|如何|什么|谁|哪|多少"
)
_VALUE = r"[^\s，,。.!！?？；;：:\x00\"'`“”‘’「」『』（）()\[\]{}]"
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
    (
        "dislikes",
        re.compile(rf"我不再喜欢\s*(?P<value>{_VALUE}{{1,24}}?)(?:了)?"),
    ),
    (
        "dislikes",
        re.compile(rf"我(?:也|还)?(?:不喜欢|讨厌)\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    (
        "sensitive_to",
        re.compile(
            rf"我对\s*(?P<value>{_VALUE}{{1,24}}?)(?:也)?(?:比较|很|非常|特别)?敏感"
        ),
    ),
    (
        "likes",
        re.compile(rf"我(?:(?:也|还)?(?:很|非常|特别)?喜欢|爱)\s*(?P<value>{_VALUE}{{1,24}})"),
    ),
    (
        "has_pet",
        re.compile(
            rf"我(?:家里|家中)?(?:也)?养(?:了|着)?\s*(?P<value>{_VALUE}{{1,16}})"
        ),
    ),
    ("lives_in", re.compile(rf"我住(?:在)?\s*(?P<value>{_VALUE}{{1,24}})")),
)
_DEPENDENT_VALUE = re.compile(r"^(?:的|得|地|了$|在$|作$)|我(?:叫|喜欢|不喜欢|不再喜欢|讨厌|住)")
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
_TRAILING_PUNCT = re.compile(r"[。.!！?？，,、；;]+$")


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
    text = _mask_quotes(message.strip())
    if not text or _FICTION.search(text) or _OPEN_FRAME.search(text):
        return []

    assertions: dict[tuple[str, str], dict[str, str | int]] = {}
    for match in _SENTENCES.finditer(text):
        sentence = match.group().strip()
        if _QUESTION.search(sentence) or _NON_ASSERTION.search(sentence):
            continue
        sentence = sentence.rstrip("。.!！")
        sentence_keys: list[tuple[str, str]] = []
        pending_signal: ImportanceSignal | None = None
        for raw_clause in _CLAUSES.split(sentence):
            signal = extract_importance_signal(raw_clause)
            clause = _LEADING.sub("", raw_clause.strip())
            matched_fact = False
            for predicate, pattern in _RULES:
                candidate = pattern.fullmatch(clause)
                if candidate is None:
                    continue
                value = candidate.group("value")
                if _DEPENDENT_VALUE.search(value):
                    break
                if predicate == "name" and _NOT_A_NAME.search(value):
                    break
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
                fact_signal = signal or pending_signal
                if fact_signal is not None:
                    assertion["importance_level"] = int(fact_signal.level)
                    assertion["importance_basis"] = fact_signal.basis.value
                assertions.pop(key, None)
                assertions[key] = assertion
                sentence_keys.append(key)
                pending_signal = None
                matched_fact = True
                break
            if signal is not None and not matched_fact:
                if not clause and sentence_keys:
                    prior = assertions.get(sentence_keys[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                elif not clause:
                    pending_signal = signal
                elif sentence_keys and importance_signal_refers_to_previous_fact(clause):
                    prior = assertions.get(sentence_keys[-1])
                    if prior is not None:
                        prior["importance_level"] = int(signal.level)
                        prior["importance_basis"] = signal.basis.value
                    pending_signal = None
                else:
                    pending_signal = None
            elif not matched_fact:
                pending_signal = None
    return list(assertions.values())


def _clean_span(value: str) -> str:
    value = _TRAILING_PUNCT.sub("", value.strip())
    value = re.sub(r"^(?:一下|一声)\s*", "", value)
    return value.strip()


def _due_at(when: str, now: datetime) -> str | None:
    day = now.astimezone(UTC).date()
    if when == "明天":
        day = day + timedelta(days=1)
    elif when == "后天":
        day = day + timedelta(days=2)
    elif when != "今晚":
        return None
    return datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=UTC).isoformat()


def _parse_intention(sentence: str, now: datetime) -> dict[str, str | None] | None:
    sentence = _INTENTION_LEADING.sub("", sentence.strip())
    cue = ""
    action = ""
    due: str | None = None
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
            if matched is None:
                return None
            action = _clean_span(matched.group("action"))
            cue = action
    if len(cue) < 2 or len(action) < 2:
        return None
    return {"cue": cue[:24], "action": action[:48], "due_at": due}


def extract_user_intentions(
    message: str, *, now: datetime | None = None
) -> list[dict[str, str | None]]:
    """Extract explicit reminder promises. Questions and reported speech abstain."""
    moment = now or datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    else:
        moment = moment.astimezone(UTC)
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
