from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.application.share_learning import (
    BilibiliVideoSource,
    ShareLearningService,
    extract_shared_links,
)
from sora.cognition.world_learning import WorldLearningStore
from sora.memory.contract import MemoryQuery
from sora.memory.providers.independent.provider import IndependentMemoryProvider
from sora.memory.scope import AccessContext
from sora.ports.model import ModelChunk
from sora.ports.voice import DisabledRecognizer
from sora.store import apply_migrations, create_engine, dispose_engine

CLAIMS = ["茶是温性的饮料", "泡茶的水温影响口感", "绿茶不适合长时间浸泡"]
VIEW_URL = "https://www.bilibili.com/video/BV1GJ411x7h7"


class StaticModel:
    profile_id = "configured-test-model"

    def __init__(self, claims: list[str] | None = None) -> None:
        self.claims = list(CLAIMS if claims is None else claims)
        self.calls: list[dict[str, Any]] = []

    async def stream(self, **kwargs: Any):
        self.calls.append(kwargs)
        yield ModelChunk(text=json.dumps(self.claims, ensure_ascii=False), done=False)
        yield ModelChunk(text="", done=True)


class OfflineOnlyModel:
    profile_id = "offline-v1"

    async def stream(self, **kwargs: Any):
        yield ModelChunk(text="（离线模式）", done=True)


class RecordingRecognizer:
    profile_id = "openai-asr-template"

    def __init__(self, transcript: str = "视频里说茶是温性的") -> None:
        self.transcript = transcript
        self.calls: list[tuple[bytes, str]] = []

    async def transcribe(self, *, audio: bytes, mime_type: str = "audio/webm") -> str:
        self.calls.append((audio, mime_type))
        return self.transcript


def _bilibili_handler(
    *,
    view_code: int = 0,
    playurl_code: int = 0,
    subtitles: list[dict[str, Any]] | None = None,
    audio: bytes = b"fake-audio-bytes",
    requests: list[httpx.Request] | None = None,
):
    def handle(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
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
        if "/pgc/view/web/season" in url:
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "result": {
                        "season_title": "茶纪录片",
                        "episodes": [
                            {
                                "ep_id": 326910,
                                "cid": 197871327,
                                "aid": 498443481,
                                "bvid": "BV1sK411p7xr",
                                "title": "正片",
                                "long_title": "第一集",
                                "link": "https://www.bilibili.com/bangumi/play/ep326910",
                            }
                        ],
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
            return httpx.Response(
                200,
                json={"code": 0, "data": {"subtitle": {"subtitles": subtitles or []}}},
            )
        if "/x/player/playurl" in url:
            return httpx.Response(
                200,
                json={
                    "code": playurl_code,
                    "data": {
                        "dash": {
                            "audio": [
                                {
                                    "id": 30216,
                                    "baseUrl": (
                                        "https://upos-sz-mirrorcoso1.bilivideo.com/audio.m4s"
                                    ),
                                }
                            ]
                        }
                    },
                },
            )
        if url.startswith("https://upos-sz-mirrorcoso1.bilivideo.com/"):
            return httpx.Response(200, content=audio)
        if url.startswith("https://aisubtitle.hdslb.com/"):
            return httpx.Response(
                200,
                json={"body": [{"content": "茶是温性的"}, {"content": "泡茶要看水温"}]},
            )
        return httpx.Response(404)

    return handle


def _subtitle_list() -> list[dict[str, Any]]:
    return [
        {
            "lan": "zh-CN",
            "lan_doc": "中文（中国）",
            "subtitle_url": "//aisubtitle.hdslb.com/bfs/subtitle/demo.json",
        }
    ]


@pytest_asyncio.fixture
async def setup(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    applied = await apply_migrations(engine)
    assert "0071_share_learning" in applied
    conversations = ConversationStore(engine)
    conversation_id = await conversations.create_conversation()
    world = WorldLearningStore(engine)
    provider = IndependentMemoryProvider(tmp_path / "memory.db")
    await provider.open()
    yield engine, conversations, conversation_id, world, provider
    await provider.close()
    await dispose_engine(engine)


def _service(
    *,
    engine: Any,
    conversations: ConversationStore,
    world: WorldLearningStore,
    provider: Any,
    model: Any,
    recognizer: Any,
    handler: Any,
    events: list[tuple[str, dict[str, Any]]],
) -> tuple[ShareLearningService, BilibiliVideoSource]:
    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    source = BilibiliVideoSource(transport=httpx.MockTransport(handler))
    service = ShareLearningService(
        engine=engine,
        conversations=conversations,
        world=world,
        model=model,
        recognizer=recognizer,
        memory=provider,
        emit=emit,
        source=source,
    )
    return service, source


async def _task_row(engine: Any, task_id: str) -> dict[str, Any]:
    async with engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("SELECT * FROM share_learning_tasks WHERE task_id = :task_id"),
                    {"task_id": task_id},
                )
            )
            .mappings()
            .first()
        )
    assert row is not None
    return dict(row)


async def _insert_task(
    engine: Any,
    *,
    task_id: str,
    video_key: str,
    status: str,
    conversation_id: str,
    source_url: str = VIEW_URL,
) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO share_learning_tasks
                    (task_id, video_key, source_url, page, conversation_id, scope,
                     source_kind, status, claims_written, created_at)
                VALUES
                    (:task_id, :video_key, :source_url, 0, :conversation_id, 'private',
                     'private_share', :status, 0, :ts)
                """
            ),
            {
                "task_id": task_id,
                "video_key": video_key,
                "source_url": source_url,
                "conversation_id": conversation_id,
                "status": status,
                "ts": "2026-11-19T00:00:00+00:00",
            },
        )


def test_extract_shared_links_recognizes_all_forms() -> None:
    text_in = (
        "看这个 https://www.bilibili.com/video/BV1GJ411x7h7?p=2 和 b23.tv/abc123、"
        "av80433022、ep326910，还有 BV1GJ411x7h7"
    )
    links = extract_shared_links(text_in)
    assert [(link.video_key, link.page) for link in links] == [
        ("bv:BV1GJ411x7h7:p2", 2),
        ("b23:abc123", 0),
        ("av:80433022", 0),
        ("ep:326910", 0),
        ("bv:BV1GJ411x7h7", 0),
    ]
    assert links[0].url == "https://www.bilibili.com/video/BV1GJ411x7h7?p=2"


def test_extract_shared_links_ignores_plain_chat() -> None:
    assert extract_shared_links("今天天气不错，我们聊点别的") == []
    assert extract_shared_links("这个 av 画质一般") == []


@pytest.mark.asyncio
async def test_cookie_header_is_sent_when_configured() -> None:
    seen: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("cookie"))
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "bvid": "BV1GJ411x7h7",
                    "aid": 80433022,
                    "cid": 137649199,
                    "title": "茶的说法",
                    "desc": "",
                },
            },
        )

    source = BilibiliVideoSource(
        cookie="SESSDATA=abc;\nbili_jct=def",
        transport=httpx.MockTransport(handler),
    )
    try:
        page = await source.open(extract_shared_links(VIEW_URL)[0])
        assert page.cid == 137649199
    finally:
        await source.aclose()
    assert seen == ["SESSDATA=abc; bili_jct=def"]


@pytest.mark.asyncio
async def test_subtitle_uses_the_signed_player_endpoint() -> None:
    """字幕走 wbi 签名的播放接口。

    未签名的 /x/player/v2 对部分视频返回的是别的视频的字幕（实测同一条视频每次
    取到不同内容），这条测试钉住签名参数与接口路径，防止退回未签名版本。
    """

    requests: list[httpx.Request] = []
    source = BilibiliVideoSource(
        transport=httpx.MockTransport(
            _bilibili_handler(subtitles=_subtitle_list(), requests=requests)
        )
    )
    try:
        page = await source.open(extract_shared_links(VIEW_URL)[0])
        transcript = await source.fetch_subtitle(page)
    finally:
        await source.aclose()

    assert transcript == "茶是温性的\n泡茶要看水温"
    player_calls = [r for r in requests if "/x/player/wbi/v2" in str(r.url)]
    assert player_calls, "字幕必须走签名接口"
    query = dict(player_calls[0].url.params)
    assert query.get("w_rid")
    assert query.get("wts")
    assert not [r for r in requests if str(r.url).split("?")[0].endswith("/x/player/v2")]

@pytest.mark.asyncio
async def test_note_turn_registers_once_and_keeps_scope(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        first = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        second = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        assert len(first) == 1
        assert second == []
        group = await service.note_turn(
            conversation_id=conversation_id,
            text_in="https://www.bilibili.com/video/BV1xx411c7mD",
            memory_scope="group:42",
        )
        assert len(group) == 1
        await service.drain()
        async with engine.connect() as conn:
            rows = (
                (
                    await conn.execute(
                        text(
                            "SELECT scope, source_kind, status FROM share_learning_tasks "
                            "ORDER BY created_at"
                        )
                    )
                )
                .mappings()
                .all()
            )
        assert [(row["scope"], row["source_kind"]) for row in rows] == [
            ("private", "private_share"),
            ("group", "group"),
        ]
        assert {row["status"] for row in rows} == {"completed"}
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_private_share_learning_writes_private_knowledge_silently(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        assert len(task_ids) == 1
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "completed"
        assert row["claims_written"] == 3
        assert row["source_kind"] == "private_share"
        claims = await world.active_claims()
        assert {claim["source_kind"] for claim in claims} == {"private_share"}
        async with engine.connect() as conn:
            refs = (
                (await conn.execute(text("SELECT source_ref FROM world_claims")))
                .scalars()
                .all()
            )
        assert set(refs) == {VIEW_URL}

        private_result = await provider.recall(
            MemoryQuery(
                text="茶",
                scope="world",
                budget=8,
                access=AccessContext(scene="private"),
            )
        )
        assert any("茶是温性的饮料" in hit.item["narrative"] for hit in private_result.hits)
        group_result = await provider.recall(
            MemoryQuery(
                text="茶",
                scope="world",
                budget=8,
                access=AccessContext(scene="group"),
            )
        )
        assert not any("茶是温性的饮料" in hit.item["narrative"] for hit in group_result.hits)

        history = await conversations.history(conversation_id, limit=10)
        assert all(message.role != "assistant" for message in history)
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a_conflicting_shared_claim_waits_for_review(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    await world.add_claim(claim="茶是寒性的饮料", source_kind="user")
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "completed"
        active = await world.active_claims()
        assert "茶是温性的饮料" not in {claim["claim"] for claim in active}
        pending = await world.list_candidates(status="candidate")
        assert [item["reason"] for item in pending] == ["conflict"]
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_group_share_becomes_public_knowledge(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id,
            text_in=VIEW_URL,
            memory_scope="group:42",
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "completed"
        claims = await world.active_claims()
        assert {claim["source_kind"] for claim in claims} == {"group"}
        group_result = await provider.recall(
            MemoryQuery(
                text="茶",
                scope="world",
                budget=8,
                access=AccessContext(scene="group", participants=("group:42",)),
            )
        )
        assert any("茶是温性的饮料" in hit.item["narrative"] for hit in group_result.hits)
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_shared_video_leaves_approved_candidates_with_evidence(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        candidates = await world.list_candidates(status="approved")
        assert len(candidates) == 3
        assert {row["visibility"] for row in candidates} == {"private"}
        assert {row["source_ref"] for row in candidates} == {VIEW_URL}
        assert all(row["evidence"] for row in candidates)
        assert all(row["reason"] == "shared_video" for row in candidates)
        assert await _task_row(engine, task_ids[0]) is not None
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_a_candidate_stays_out_of_world_until_approved(setup) -> None:
    _, _, _, world, _ = setup
    candidate = await world.add_candidate(
        claim="曼波是曼波鱼",
        evidence="曼波是曼波鱼",
        source_kind="group",
        source_ref="group:42",
        visibility="public",
    )
    assert await world.active_claims() == []
    approved = await world.review_candidate(
        str(candidate["candidate_id"]), status="approved"
    )
    assert approved is not None
    assert [claim["claim"] for claim in await world.active_claims()] == ["曼波是曼波鱼"]


@pytest.mark.asyncio
async def test_missing_video_is_skipped_with_reason(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(view_code=-404),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "skipped"
        assert row["error"] == "video_not_found"
        history = await conversations.history(conversation_id, limit=10)
        assert history == []
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_member_video_is_skipped_with_reason(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    requests: list[httpx.Request] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(playurl_code=-404, requests=requests),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "skipped"
        assert row["error"] == "login_required"
        assert row["claims_written"] == 0
        assert await world.active_claims() == []
        history = await conversations.history(conversation_id, limit=10)
        assert history == []
        assert any("/x/player/playurl" in str(request.url) for request in requests)
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_missing_subtitle_and_disabled_asr_skips_before_audio(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    requests: list[httpx.Request] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=DisabledRecognizer(),
        handler=_bilibili_handler(requests=requests),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "skipped"
        assert row["error"] == "asr_unavailable"
        assert not any("/x/player/playurl" in str(request.url) for request in requests)
        history = await conversations.history(conversation_id, limit=10)
        assert history == []
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_offline_model_skips_without_network(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    requests: list[httpx.Request] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=OfflineOnlyModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list(), requests=requests),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "skipped"
        assert row["error"] == "model_unavailable"
        assert requests == []
        assert await world.active_claims() == []
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_invalid_model_output_marks_failed(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel([]),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "failed"
        assert row["error"] == "model_output_invalid"
        history = await conversations.history(conversation_id, limit=10)
        assert history == []
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_asr_path_when_subtitles_are_missing(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    recognizer = RecordingRecognizer("视频里说茶是温性的")
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=recognizer,
        handler=_bilibili_handler(audio=b"audio-bytes"),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "completed"
        assert recognizer.calls == [(b"audio-bytes", "audio/mp4")]
        assert len(await world.active_claims()) == 3
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_short_link_to_already_learned_video_is_skipped(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        first = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        assert len(first) == 1
        await service.drain()
        second = await service.note_turn(
            conversation_id=conversation_id,
            text_in="https://b23.tv/abc123",
            memory_scope="private",
        )
        assert len(second) == 1
        await service.drain()
        row = await _task_row(engine, second[0])
        assert row["status"] == "skipped"
        assert row["error"] == "already_learned"
        assert len(await world.active_claims()) == 3
    finally:
        await service.aclose()


class BlockingSource(BilibiliVideoSource):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def open(self, link: Any):
        self.started.set()
        await self.release.wait()
        return await super().open(link)


@pytest.mark.asyncio
async def test_note_turn_returns_before_learning_starts(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    source = BlockingSource(transport=httpx.MockTransport(_bilibili_handler()))
    service = ShareLearningService(
        engine=engine,
        conversations=conversations,
        world=world,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        memory=provider,
        emit=emit,
        source=source,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        assert len(task_ids) == 1
        await asyncio.wait_for(source.started.wait(), timeout=5)
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "running"
        source.release.set()
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] in {"completed", "failed"}
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_recover_interrupted_marks_running_failed(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=[],
    )
    try:
        await _insert_task(
            engine,
            task_id="task-running",
            video_key="bv:BV1GJ411x7h7",
            status="running",
            conversation_id=conversation_id,
        )
        assert await service.recover_interrupted() == 1
        row = await _task_row(engine, "task-running")
        assert row["status"] == "failed"
        assert row["error"] == "interrupted_by_restart"
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_resume_pending_processes_leftover_tasks(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=[],
    )
    try:
        await _insert_task(
            engine,
            task_id="task-pending",
            video_key="bv:BV1GJ411x7h7",
            status="pending",
            conversation_id=conversation_id,
        )
        assert await service.resume_pending() == ["task-pending"]
        await service.drain()
        row = await _task_row(engine, "task-pending")
        assert row["status"] == "completed"
        assert row["claims_written"] == 3
    finally:
        await service.aclose()


@pytest.mark.asyncio
async def test_run_controller_registers_link_turns(setup) -> None:
    from sora.runtime.runs import RunController

    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    model = StaticModel()
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=model,
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )

    async def emit(kind: str, payload: dict[str, Any]) -> None:
        events.append((kind, payload))

    runs = RunController(
        conversations,
        model,
        emit,
        share_learning=service,
    )
    try:
        started = await runs.send(
            conversation_id=conversation_id,
            text=f"看看这个 {VIEW_URL}",
            memory_scope="private",
        )
        async with engine.connect() as conn:
            count = (
                await conn.execute(text("SELECT COUNT(*) FROM share_learning_tasks"))
            ).scalar_one()
        assert count == 1
        active = runs._active.get(started["run_id"])
        assert active is not None
        await asyncio.wait_for(active.task, timeout=15)
        await service.drain()
        assert len(await world.active_claims()) == 3
    finally:
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await service.aclose()

@pytest.mark.asyncio
async def test_a_short_video_may_learn_only_one_claim(setup) -> None:
    engine, conversations, conversation_id, world, provider = setup
    events: list[tuple[str, dict[str, Any]]] = []
    service, _ = _service(
        engine=engine,
        conversations=conversations,
        world=world,
        provider=provider,
        model=StaticModel(["茶是温性的饮料"]),
        recognizer=RecordingRecognizer(),
        handler=_bilibili_handler(subtitles=_subtitle_list()),
        events=events,
    )
    try:
        task_ids = await service.note_turn(
            conversation_id=conversation_id, text_in=VIEW_URL, memory_scope="private"
        )
        await service.drain()
        row = await _task_row(engine, task_ids[0])
        assert row["status"] == "completed"
        assert row["claims_written"] == 1
        assert [claim["claim"] for claim in await world.active_claims()] == [
            "茶是温性的饮料"
        ]
    finally:
        await service.aclose()