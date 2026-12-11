from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

from sora.application.bili_cli import BiliCliVideoSource
from sora.application.conversation import ConversationStore
from sora.application.share_learning import BilibiliVideoSource
from sora.capability.link_reader import (
    READ_DEADLINE_S,
    READ_TOOL_TIMEOUT_S,
    READ_TRANSCRIPT_CHARS,
    format_link_result,
    link_reader_tool_specs,
    shared_link_hint,
)
from sora.capability.tools import ToolRuntime, ToolsetSpec, build_default_registry
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

VIEW_URL = "https://www.bilibili.com/video/BV1GJ411x7h7"
SHORT_URL = "https://b23.tv/JuhiV4D"
SUBTITLE_URL = "https://aisubtitle.hdslb.com/bfs/subtitle/demo.json"


def _handler(
    *,
    view_code: int = 0,
    subtitles: list[dict[str, Any]] | None = None,
    subtitle_lines: list[str] | None = None,
    delay_s: float = 0.0,
):
    lines = ["茶是温性的", "泡茶要看水温"] if subtitle_lines is None else subtitle_lines

    async def handle(request: httpx.Request) -> httpx.Response:
        if delay_s:
            await asyncio.sleep(delay_s)
        url = str(request.url)
        if url.startswith("https://b23.tv/"):
            return httpx.Response(302, headers={"Location": VIEW_URL})
        if url.startswith(VIEW_URL):
            return httpx.Response(200, text="<html>share page</html>")
        if "/x/web-interface/view" in url:
            return httpx.Response(
                200,
                json={
                    "code": view_code,
                    "data": {
                        "bvid": "BV1GJ411x7h7",
                        "aid": 80433022,
                        "cid": 137649199,
                        "title": "茶的说法",
                        "desc": "一段讲茶的说法",
                        "pages": [{"cid": 137649199, "page": 1}],
                    },
                },
            )
        if "/x/web-interface/nav" in url:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "wbi_img": {
                            "img_url": (
                                "https://i0.hdslb.com/bfs/wbi/"
                                "aaaabbbbccccddddeeeeffff00001111.png"
                            ),
                            "sub_url": (
                                "https://i0.hdslb.com/bfs/wbi/"
                                "11112222333344445555666677778888.png"
                            ),
                        }
                    },
                },
            )
        if "/x/player/wbi/v2" in url:
            rows = subtitles
            if rows is None:
                rows = [{"lan": "zh-CN", "subtitle_url": f"//{SUBTITLE_URL[8:]}"}]
            return httpx.Response(
                200, json={"code": 0, "data": {"subtitle": {"subtitles": rows}}}
            )
        if url.startswith(SUBTITLE_URL):
            return httpx.Response(
                200, json={"body": [{"content": line} for line in lines]}
            )
        return httpx.Response(404)

    return handle


def _source(**kwargs: Any) -> BilibiliVideoSource:
    return BilibiliVideoSource(transport=httpx.MockTransport(_handler(**kwargs)))


def _read_handler(source: BilibiliVideoSource):
    return link_reader_tool_specs(source)[0]


@pytest_asyncio.fixture
async def store(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    cs = ConversationStore(engine)
    await cs.ensure_schema()
    yield cs
    await dispose_engine(engine)


@pytest_asyncio.fixture
async def source():
    made = _source()
    yield made
    await made.aclose()


@pytest.mark.asyncio
async def test_reads_title_description_and_subtitle(source) -> None:
    spec = _read_handler(source)
    result = await spec.handler({"url": VIEW_URL})

    assert result["ok"] is True
    assert result["kind"] == "video"
    assert result["title"] == "茶的说法"
    assert result["description"] == "一段讲茶的说法"
    assert result["transcript"] == "茶是温性的\n泡茶要看水温"
    assert result["transcript_truncated"] is False
    assert result["url"] == VIEW_URL


@pytest.mark.asyncio
async def test_short_link_is_resolved_before_reading() -> None:
    made = _source()
    try:
        spec = _read_handler(made)
        result = await spec.handler({"url": SHORT_URL})
    finally:
        await made.aclose()
    assert result["ok"] is True
    assert result["url"] == VIEW_URL
    assert result["title"] == "茶的说法"


@pytest.mark.asyncio
async def test_a_video_without_subtitle_reports_only_metadata() -> None:
    made = _source(subtitles=[])
    try:
        result = await _read_handler(made).handler({"url": VIEW_URL})
    finally:
        await made.aclose()
    assert result["ok"] is True
    assert result["title"] == "茶的说法"
    assert result["transcript"] is None
    assert "没有字幕" in result["note"]


@pytest.mark.asyncio
async def test_a_missing_video_reports_its_reason_code() -> None:
    made = _source(view_code=-404)
    try:
        result = await _read_handler(made).handler({"url": VIEW_URL})
    finally:
        await made.aclose()
    assert result["ok"] is False
    assert result["reason"] == "video_not_found"
    assert result["note"]


@pytest.mark.asyncio
async def test_a_non_bilibili_link_is_refused_without_a_request() -> None:
    spec = _read_handler(_source())
    result = await spec.handler({"url": "https://example.com/article"})
    assert result["ok"] is False
    assert result["reason"] == "unsupported_link"


@pytest.mark.asyncio
async def test_a_slow_fetch_ends_at_the_deadline() -> None:
    made = _source(delay_s=READ_DEADLINE_S + 5.0)
    assert READ_DEADLINE_S < READ_TOOL_TIMEOUT_S, "工具期限必须小于执行期限"
    try:
        result = await _read_handler(made).handler({"url": VIEW_URL})
    finally:
        await made.aclose()
    assert result["ok"] is False
    assert result["reason"] == "timeout"
    assert "没读完" in result["note"]


@pytest.mark.asyncio
async def test_a_long_subtitle_is_trimmed_for_the_tool_result() -> None:
    made = _source(subtitle_lines=["茶" * 100] * 100)
    try:
        result = await _read_handler(made).handler({"url": VIEW_URL})
    finally:
        await made.aclose()
    assert result["transcript_truncated"] is True
    assert len(result["transcript"]) <= READ_TRANSCRIPT_CHARS


@pytest.mark.asyncio
async def test_the_tool_is_auto_executed_and_carries_no_approval(source) -> None:
    spec = _read_handler(source)
    assert spec.requires_approval is False
    assert spec.risk == "low"


def test_the_hint_names_the_link_only_when_one_is_present() -> None:
    assert shared_link_hint("今天天气不错") is None
    hint = shared_link_hint(f"看看这个 {VIEW_URL}")
    assert hint is not None
    assert VIEW_URL in hint
    assert "read_link" in hint


class _ToolModel:
    """两轮脚本：先要求读链接，读到结果后再回答。"""

    profile_id = "openai-compatible-default"
    supports_tools = True

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        if len(self.calls) == 1:
            yield ModelChunk(
                text="",
                tool_call={
                    "id": "call_read",
                    "name": "read_link",
                    "arguments": {"url": VIEW_URL},
                },
            )
            return
        yield ModelChunk(text="那个视频讲的是茶。", done=True)


@pytest.mark.asyncio
async def test_the_model_reads_the_link_and_answers_in_the_same_turn(
    store, tmp_path: Path
) -> None:
    made = _source()
    events: list[tuple[str, dict]] = []

    async def emit(kind: str, payload: dict) -> None:
        events.append((kind, payload))

    registry = build_default_registry()
    registry.register_toolset(
        ToolsetSpec(name="link", description="读链接", tools=("read_link",))
    )
    for spec in link_reader_tool_specs(made):
        registry.register(spec)
    tools = ToolRuntime(store, emit, data_dir=tmp_path, registry=registry)
    model = _ToolModel()
    runs = RunController(store, model, emit=emit, tools=tools)
    try:
        started = await runs.send(
            conversation_id=None, text=f"看看这个 {VIEW_URL}"
        )
        await runs._active[started["run_id"]].task
    finally:
        await made.aclose()

    # 提示词里已经有预读的内容，工具面里也确实有这个工具。
    assert "read_link" in str(model.calls[0]["system"])
    assert "B 站视频读取结果" in str(model.calls[0]["system"])
    assert "茶的说法" in str(model.calls[0]["system"])
    assert "read_link" in {d["function"]["name"] for d in model.calls[0]["tools"]}
    # 工具真的执行了，结果回到第二轮模型输入里。
    tool_messages = [
        h for h in model.calls[1]["history"] if h.get("role") == "tool"
    ]
    assert tool_messages
    payload = json.loads(tool_messages[0]["content"])
    assert payload["state"] == "succeeded"
    assert "茶的说法" in tool_messages[0]["content"]
    assert "茶是温性的" in tool_messages[0]["content"]
    # 没有走批准流程：自动执行完继续同一回合。
    assert not [kind for kind, _ in events if kind == "tool.approval_required"]

class _FakeVision:
    profile_id = "openai-compatible"

    def __init__(self, text: str = "两个人坐在桌边，其中一个抬手指碰自己的嘴唇") -> None:
        self.text = text
        self.calls: list[dict[str, Any]] = []

    async def describe(self, *, images, prompt: str) -> str:
        self.calls.append({"images": images, "prompt": prompt})
        return self.text


class _DisabledVision:
    profile_id = "disabled"

    async def describe(self, *, images, prompt: str) -> str:
        raise RuntimeError("vision_disabled")


def _cli_payload(*, sheet: str = "", summary: str = "情侣互动中涂唇膏的趣味场景。"):
    return {
        "ok": True,
        "data": {
            "bvid": "BV1GJ411x7h7",
            "title": "茶的说法",
            "desc": "一段讲茶的说法",
            "owner": {"mid": 1, "name": "茶频道"},
            "duration": 39,
            "ai_summary": summary,
            "transcript": {"source": "subtitle:ai-zh", "text": "茶是温性的\n泡茶要看水温"},
            "frames_sheet": sheet,
            "hot_comments": [{"user": "甲", "content": "这个说法有意思"}],
        },
    }


def _cli_source(payload, *, executable: str = "bili"):
    async def runner(argv, timeout_s):
        return 0, json.dumps(payload, ensure_ascii=False), ""

    return BiliCliVideoSource(executable=executable, runner=runner)


@pytest.mark.asyncio
async def test_the_cli_path_returns_summary_transcript_and_visual(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet.jpg"
    sheet.write_bytes(b"fake-jpg")
    vision = _FakeVision()
    spec = link_reader_tool_specs(
        _source(), cli=_cli_source(_cli_payload(sheet=str(sheet))), vision=vision
    )[0]

    result = await spec.handler({"url": VIEW_URL})

    assert result["ok"] is True
    assert result["source"] == "bili-cli"
    assert result["title"] == "茶的说法"
    assert result["ai_summary"] == "情侣互动中涂唇膏的趣味场景。"
    assert result["transcript"] == "茶是温性的\n泡茶要看水温"
    assert result["visual"].startswith("两个人坐在桌边")
    assert result["hot_comments"] == ["这个说法有意思"]
    assert vision.calls and vision.calls[0]["images"][0][1] == "image/jpeg"


@pytest.mark.asyncio
async def test_without_vision_the_result_says_so(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet.jpg"
    sheet.write_bytes(b"fake-jpg")
    spec = link_reader_tool_specs(
        _source(), cli=_cli_source(_cli_payload(sheet=str(sheet))), vision=_DisabledVision()
    )[0]
    result = await spec.handler({"url": VIEW_URL})
    assert result["ok"] is True
    assert result["visual"] is None
    assert result["visual_note"]


@pytest.mark.asyncio
async def test_a_cli_failure_is_reported_with_its_reason() -> None:
    spec = link_reader_tool_specs(
        _source(),
        cli=_cli_source({"ok": False, "error": {"code": "invalid_argument", "message": "坏链接"}}),
    )[0]
    result = await spec.handler({"url": VIEW_URL})
    assert result["ok"] is False
    assert result["reason"] == "bili_cli_failed"
    assert result["note"] == "坏链接"


@pytest.mark.asyncio
async def test_a_missing_cli_falls_back_to_the_public_api() -> None:
    spec = link_reader_tool_specs(
        _source(), cli=_cli_source(_cli_payload(), executable="")
    )[0]
    result = await spec.handler({"url": VIEW_URL})
    assert result["ok"] is True
    assert result["source"] == "bilibili-api"


def test_lyric_only_subtitles_are_not_dumped_into_the_prompt() -> None:
    text = format_link_result(
        {
            "ok": True,
            "title": "测试",
            "transcript": "♪ 灯光太耀眼 ♪\n♪ 音乐在耳边转个圈圈 ♪\n♪ 慢慢的往前 ♪",
        }
    )
    assert "歌词，不是对白" in text
    assert "♪ 灯光太耀眼" not in text


def test_dialogue_subtitles_stay_in_the_prompt() -> None:
    text = format_link_result(
        {
            "ok": True,
            "title": "测试",
            "transcript": "嘴巴好干啊\n嘴唇干不要直接舔啦",
        }
    )
    assert "嘴巴好干啊" in text
    assert "歌词，不是对白" not in text

