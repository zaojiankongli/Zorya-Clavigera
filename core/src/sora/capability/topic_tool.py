# 话题线的写入面：她自己的工具（live-presence G9）。
#
# 线程对象有且只有两个入口：这个工具写，提示词贡献者读。没有第三个入口，所以
# 「她在讲什么」不会有两个作者。
#
# 只在 stage 节奏下可见：陪伴节奏没有「这一段在讲什么」这回事，暴露一个永远
# 用不上的工具只会让模型多一次选择。

from __future__ import annotations

from typing import Any

from sora.capability.tools import ToolSpec


def topic_tool_specs(thread: Any, *, enabled: bool) -> tuple[ToolSpec, ...]:
    """话题线的工具声明。enabled 为假时整体隐藏。"""

    async def _topic_note(args: dict[str, Any], **_runtime: Any) -> Any:
        topic = args.get("topic")
        point = args.get("point")
        question = args.get("question")
        clear = bool(args.get("clear") or False)
        if not any(value is not None for value in (topic, point, question)) and (
            not clear
        ):
            # 四个参数一个都没给：这不是一次更新，是模型发错了参数。
            raise ValueError("topic_note needs a topic, a point, a question, or clear")
        return thread.note(
            topic=None if topic is None else str(topic),
            point=None if point is None else str(point),
            question=None if question is None else str(question),
            clear=clear,
        )

    def _available() -> bool:
        return enabled

    return (
        ToolSpec(
            name="topic_note",
            toolset="topic",
            risk="low",
            requires_approval=False,
            description=(
                "记下你这一段在讲什么。换话题时给 topic（旧的要点会清空）；"
                "讲完一个要点给 point；有问题等观众答就给 question；"
                "放下这个话题给 clear=true。只在直播节奏下使用"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "topic": {
                        "type": "string",
                        "description": "这一段的话题，一句话",
                    },
                    "point": {
                        "type": "string",
                        "description": "已经讲过的一个要点，一句话",
                    },
                    "question": {
                        "type": "string",
                        "description": "你问了、还没得到回答的问题",
                    },
                    "clear": {
                        "type": "boolean",
                        "description": "放下当前话题",
                    },
                },
            },
            handler=_topic_note,
            check_fn=_available,
        ),
    )
