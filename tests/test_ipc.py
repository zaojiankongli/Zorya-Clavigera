from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest_asyncio
from starlette.testclient import TestClient

from sora.application.activity import ActivityStore
from sora.application.copresence import CoPresenceStore, JointAttentionStore
from sora.application.life import InitiativeStore
from sora.config import PROVIDER_STATUS
from sora.ipc import CoreContext, create_ipc_app
from sora.protocol import CommandType
from sora.store import apply_migrations, create_engine, dispose_engine, health_probe


@pytest_asyncio.fixture
async def ctx(tmp_path: Path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)

    async def health() -> bool:
        return await health_probe(engine)

    yield CoreContext(
        token="test-token-secret",
        data_dir=str(tmp_path),
        health_fn=health,
        activity=ActivityStore(engine),
        joint_attention=JointAttentionStore(engine),
        copresence=CoPresenceStore(engine),
        initiatives=InitiativeStore(engine),
    )
    await dispose_engine(engine)


def test_ws_requires_token(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        request_id = str(uuid4())
        ws.send_json({"v": 1, "id": request_id, "revision": 0, "type": "hello", "payload": {}})
        data = ws.receive_json()
        assert data["type"] == "error"
        assert data["payload"]["code"] == "unauthorized"
        assert data["reply_to"] == request_id


def test_ws_auth_then_hello(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        request_id = str(uuid4())
        ws.send_json(
            {
                "v": 1,
                "id": request_id,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        ack = ws.receive_json()
        assert ack["type"] == "hello.ack"
        assert ack["reply_to"] == request_id
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "health.get",
                "payload": {},
            }
        )
        health = ws.receive_json()
        assert health["type"] == "health.state"
        assert health["payload"]["providers"] == PROVIDER_STATUS


def test_a_raising_handler_does_not_kill_the_connection(ctx: CoreContext) -> None:
    """One bad command must not take the whole session down with it.

    `handle_command` had no error boundary and the read loop caught only
    WebSocketDisconnect, so any handler exception propagated out of the loop and
    closed the socket. The client's only symptom is a dropped connection: no
    error frame, nothing naming the command that failed.

    This is reachable without a synthetic handler -- the backup handlers call
    straight into store code that raises (an encrypted db opened while the vault
    is sealed), which is exactly the path rounds 6-7 made exercisable.
    """
    from sora.ipc import server as ipc_server

    async def _boom(_ctx, _envelope):
        raise RuntimeError("handler exploded")

    # Patch the registry entry, not the module, so the real dispatch path runs.
    # Keys are `str(command)` (see `_merged_command_handlers`).
    ipc_server._REGISTERED_HANDLERS[str(CommandType.HEALTH_GET)] = _boom
    try:
        client = TestClient(create_ipc_app(ctx))
        with client.websocket_connect("/ws") as ws:
            ws.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "auth",
                    "payload": {"token": "test-token-secret"},
                }
            )
            assert ws.receive_json()["type"] == "hello.ack"

            ws.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "health.get",
                    "payload": {},
                }
            )
            reply = ws.receive_json()
            assert reply["type"] == "error", (
                "a raising handler produced no error frame; the client just "
                "loses the connection and cannot tell what failed"
            )
            assert reply["payload"]["code"] == "internal_error"

            # And the connection must still work for the next command. `hello` is
            # served by the same context and touches no optional domain.
            ws.send_json(
                {
                    "v": 1,
                    "id": str(uuid4()),
                    "revision": 0,
                    "type": "hello",
                    "payload": {},
                }
            )
            assert ws.receive_json()["type"] != "error"
    finally:
        ipc_server._REGISTERED_HANDLERS.pop(str(CommandType.HEALTH_GET), None)
        ipc_server._REGISTERED_HANDLERS.update(ipc_server._merged_command_handlers())


def test_ws_presentation_set(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "presentation.set",
                "payload": {"emotion": "thinking", "gaze": {"x": 0.2, "y": -0.1}},
            }
        )
        st = ws.receive_json()
        assert st["type"] == "presentation.state"
        assert st["payload"]["emotion"] == "thinking"
        assert abs(st["payload"]["gaze"]["x"] - 0.2) < 1e-6
        ws.send_json({"v": 1, "revision": 0, "type": "presentation.reset", "payload": {}})
        st = ws.receive_json()
        assert st["payload"]["emotion"] == "neutral"


def test_ws_url_token_rejected(ctx: CoreContext) -> None:
    """ADR-06: token must not authenticate via URL query string."""
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws?token=test-token-secret") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "health.get",
                "payload": {},
            }
        )
        data = ws.receive_json()
        assert data["type"] == "error"
        assert data["payload"]["code"] == "unauthorized"


def test_http_health(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["db_ok"] is True
    assert body["providers"] == PROVIDER_STATUS


def test_ws_shared_project_lifecycle_commands(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.create",
                "payload": {"title": "IPC 项目", "shared_goal": "完成一章"},
            }
        )
        created = ws.receive_json()
        assert created["type"] == "project.state"
        project = created["payload"]["project"]
        project_id = project["project_id"]
        assert project["shared_goal"] == "完成一章"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.append",
                "payload": {
                    "project_id": project_id,
                    "author": "companion",
                    "content": "未执行的完成",
                    "status": "completed",
                },
            }
        )
        rejected = ws.receive_json()
        assert rejected["type"] == "error"
        assert rejected["payload"]["code"] == "project_error"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.question.add",
                "payload": {"project_id": project_id, "question": "选哪条线？"},
            }
        )
        question_state = ws.receive_json()
        assert question_state["type"] == "project.state"
        assert len(question_state["payload"]["project"]["open_questions"]) == 1

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "project.next_step.set",
                "payload": {
                    "project_id": project_id,
                    "text": "等待用户选择",
                    "status": "waiting",
                    "waiting_on": "user",
                },
            }
        )
        next_state = ws.receive_json()
        assert next_state["type"] == "project.state"
        assert next_state["payload"]["project"]["next_step"]["waiting_on"] == "user"


def test_ws_initiative_arbitrate_and_decide(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        # The shell asks whether the proposed candidate may surface now: the
        # arbiter answers through the typed gate and records the surfacing.
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "initiative.arbitrate",
                "payload": {"candidate_id": "missing"},
            }
        )
        missing = ws.receive_json()
        assert missing["type"] == "initiative.state"
        assert missing["payload"]["allowed"] is False
        assert missing["payload"]["reason"] == "state"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "initiative.list",
                "payload": {},
            }
        )
        listed = ws.receive_json()
        assert listed["type"] == "initiative.state"
        assert listed["payload"]["candidates"] == []


def test_ws_copresence_start_end_and_focus_gate(ctx: CoreContext) -> None:
    client = TestClient(create_ipc_app(ctx))
    with client.websocket_connect("/ws") as ws:
        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "auth",
                "payload": {"token": "test-token-secret"},
            }
        )
        assert ws.receive_json()["type"] == "hello.ack"

        ws.send_json(
            {
                "v": 1,
                "revision": 0,
                "type": "copresence.start",
                "payload": {"mode": "focus", "declared_activity": "各自写稿"},
            }
        )
        started = ws.receive_json()
        assert started["type"] == "copresence.state"
        assert started["payload"]["session"]["mode"] == "focus"
        assert started["payload"]["session"]["status"] == "active"

        ws.send_json({"v": 1, "revision": 0, "type": "copresence.status", "payload": {}})
        active = ws.receive_json()
        assert active["payload"]["session"]["declared_activity"] == "各自写稿"

        ws.send_json(
            {"v": 1, "revision": 0, "type": "copresence.end", "payload": {"reason": "user_exit"}}
        )
        ended = ws.receive_json()
        assert ended["payload"]["ended"] is True

        ws.send_json({"v": 1, "revision": 0, "type": "copresence.status", "payload": {}})
        cleared = ws.receive_json()
        assert cleared["payload"]["session"] is None

        ws.send_json(
            {"v": 1, "revision": 0, "type": "copresence.start", "payload": {"mode": "party"}}
        )
        bad = ws.receive_json()
        assert bad["type"] == "error"
        assert bad["payload"]["code"] == "copresence_error"

# --- P-317: her face follows her mood unless the person pinned it -----------


class _FakeEmotion:
    """A mood source that answers the REAL shape, stamp included.

    P-337: it used to return only `{valence, arousal}`. The real store also carries
    `updated_at`, and once the face started honouring mood freshness (a stale row is
    not "now" -- mood_vocab owns that rule) the missing stamp made every mood read as
    stale. P-318 was the same class of mistake: a fake that is easier than the real
    thing stops measuring it.
    """

    def __init__(self, mood: dict[str, float] | None, *, fresh: bool = True) -> None:
        if mood is None:
            self._mood = None
            return
        stamp = datetime.now(UTC) if fresh else datetime(2020, 1, 1, tzinfo=UTC)
        self._mood = {**mood, "updated_at": stamp.isoformat()}

    async def current_mood(self):  # noqa: ANN201 - the shape is Core's dict
        return self._mood


def _ctx_with(mood: dict[str, float] | None):
    from sora.ipc.server import CoreContext

    async def _healthy() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy)
    ctx.emotion = _FakeEmotion(mood)
    return ctx


async def test_the_face_follows_her_mood_by_default() -> None:
    """Measured 2026-10-28: it never did.

    Nothing in production called `presentation.set`, so `presentation.get`
    answered "neutral" for the whole life of the app while Core computed a real
    mood every turn. The mapping existed (`presentation_from_mood`) and was used
    for the diary -- the face just never asked.
    """
    from sora.ipc.handlers.presentation import presentation_get
    from sora.protocol import Envelope

    ctx = _ctx_with({"valence": 0.6, "arousal": 0.3})

    reply = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))

    assert reply.payload["emotion"] == "happy"


async def test_an_explicit_emotion_is_not_overwritten_by_her_mood() -> None:
    """`presentation_from_mood` says it is "not a replacement for user set"."""
    from sora.ipc.handlers.presentation import presentation_get, presentation_set
    from sora.protocol import Envelope

    ctx = _ctx_with({"valence": -0.6, "arousal": 0.3})

    await presentation_set(
        ctx, Envelope(type="presentation.set", payload={"emotion": "happy"})
    )
    reply = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))

    assert reply.payload["emotion"] == "happy"


async def test_resetting_hands_the_face_back_to_her_mood() -> None:
    """Reset means "back to how she is", not "back to a blank slate"."""
    from sora.ipc.handlers.presentation import (
        presentation_get,
        presentation_reset,
        presentation_set,
    )
    from sora.protocol import Envelope

    ctx = _ctx_with({"valence": 0.6, "arousal": 0.3})
    await presentation_set(
        ctx, Envelope(type="presentation.set", payload={"emotion": "sad"})
    )
    await presentation_reset(ctx, Envelope(type="presentation.reset", payload={}))
    reply = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))

    assert reply.payload["emotion"] == "happy"


async def test_a_mood_that_says_nothing_leaves_the_face_alone() -> None:
    """No mood (a fresh install) must not invent an emotion."""
    from sora.ipc.handlers.presentation import presentation_get
    from sora.protocol import Envelope

    ctx = _ctx_with(None)
    reply = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))

    assert reply.payload["emotion"] == "neutral"

async def test_the_face_follows_the_REAL_emotion_store(tmp_path: Path) -> None:
    """P-318: the four tests above use a fake mood source.

    That is a real weakness: `presentation_from_mood` does `mood["valence"]`, so if
    the real `current_mood()` ever returned a different shape, the KeyError would be
    swallowed by the handler's fail-soft catch and her face would quietly stay
    "neutral" -- the exact defect P-317 fixed -- while every fake-based test stayed
    green. Measured 2026-10-28 against the real store: mood ->
    {"valence": 0.6, "arousal": 0.3, "updated_at": ...}, face -> "happy".

    This test pins that with the REAL store, so a shape change breaks here instead
    of silently stilling her face.
    """
    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.ipc.handlers.presentation import presentation_get
    from sora.ipc.server import CoreContext
    from sora.protocol import Envelope
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)

        async def _healthy() -> bool:
            return True

        ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy)
        ctx.emotion = emotion

        # No mood yet: the face must not invent one.
        first = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
        assert first.payload["emotion"] == "neutral"

        # A clearly positive mood, written the way production writes it.
        await emotion.update_mood(valence=0.6, arousal=0.3)
        second = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
        assert second.payload["emotion"] == "happy"

        # Mood moves by an EMA (alpha=0.25), so it does NOT jump: from 0.6 one
        # -0.6 step lands on 0.3, which is still the neutral band. Measured here
        # 2026-10-28 -- the first version of this test asserted "sad" after one
        # step and was simply wrong about the store. Her face therefore changes
        # gradually, and the test says so instead of pretending otherwise.
        await emotion.update_mood(valence=-0.6, arousal=0.3)
        gradual = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
        assert gradual.payload["emotion"] == "neutral"

        # Repeated bad news does reach the sad band.
        for _ in range(6):
            await emotion.update_mood(valence=-1.0, arousal=0.3)
        third = await presentation_get(ctx, Envelope(type="presentation.get", payload={}))
        assert third.payload["emotion"] == "sad"
    finally:
        await dispose_engine(engine)

async def test_stale_mood_does_not_keep_driving_the_face(tmp_path: Path) -> None:
    """P-337: a stale mood is not "now", and the face has to agree with the prompt.

    `presence/mood_vocab.py` owns this rule and says it plainly: MOOD_FRESH_MINUTES is
    12 h because "mood_state has no decay path", so an old row is not a current state.
    The prompt contributor honours it; the face did not. Measured 2026-10-28: a row aged
    past the window still answered "happy", so after a few days away the prompt stayed
    correctly silent while the avatar kept smiling a feeling from days ago.

    Two things are pinned here, and the second is the one that is easy to miss:
      1. a stale row does not START the face smiling;
      2. a face derived while the mood WAS fresh lets go once it goes stale -- the
         handler writes its answer back into `ctx.presentation`, so skipping the
         derivation alone would wear the old smile forever.
    """

    from sqlalchemy import text

    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.ipc.handlers.presentation import presentation_get
    from sora.ipc.server import CoreContext
    from sora.protocol import Envelope
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)

        async def _healthy() -> bool:
            return True

        ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy)
        ctx.emotion = emotion
        ask = Envelope(type="presentation.get", payload={})

        # A fresh row moves the face ...
        await emotion.update_mood(valence=0.6, arousal=0.3)
        assert (await presentation_get(ctx, ask)).payload["emotion"] == "happy"

        # ... and once the SAME row ages past the window, the face lets go.
        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
                {"t": "2020-01-01T00:00:00+00:00"},
            )
        assert (await presentation_get(ctx, ask)).payload["emotion"] == "neutral"

        # A row that was never fresh must not start a smile either.
        ctx2 = CoreContext(token="t", data_dir=".", health_fn=_healthy)
        ctx2.emotion = emotion
        assert (await presentation_get(ctx2, ask)).payload["emotion"] == "neutral"
    finally:
        await dispose_engine(engine)

def test_mood_if_current_is_the_one_place_that_answers_does_the_row_count() -> None:
    """P-338: the freshness rule was being re-decided at every call site."""

    from datetime import UTC, datetime, timedelta

    from sora.presence.mood_vocab import MOOD_FRESH_MINUTES, mood_if_current

    now = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
    fresh = {"valence": 0.6, "arousal": 0.3, "updated_at": now.isoformat()}
    edge = {
        "valence": 0.6,
        "arousal": 0.3,
        "updated_at": (now - timedelta(minutes=MOOD_FRESH_MINUTES)).isoformat(),
    }
    stale = {
        "valence": 0.6,
        "arousal": 0.3,
        "updated_at": (now - timedelta(minutes=MOOD_FRESH_MINUTES + 1)).isoformat(),
    }

    assert mood_if_current(fresh, now=now) == fresh
    assert mood_if_current(edge, now=now) == edge, "the window is inclusive at its edge"
    assert mood_if_current(stale, now=now) is None
    assert mood_if_current(None, now=now) is None
    assert mood_if_current({}, now=now) is None, "a row with no stamp is not current"


async def test_every_now_shaped_mood_surface_goes_quiet_together(tmp_path: Path) -> None:
    """P-338: the face stopped lying in P-337; two more surfaces still did.

    `emotion.get`'s `suggested_presentation` and the TTS style line both describe her
    state AS NOW. Measured 2026-10-28 with a row 3 days old: the face said neutral,
    the suggestion still said happy, and the style line still flavoured the voice.

    The raw row stays visible in `emotion.get` (`mood`): that is the stored fact, and a
    historical record must not be erased to make the present tense comfortable.
    """

    from sqlalchemy import text

    from sora.cognition.emotion import AppraisalEmotionStore
    from sora.ipc.handlers.self_model import emotion_get
    from sora.ipc.handlers.voice import _tts_style_line
    from sora.ipc.server import CoreContext
    from sora.protocol import Envelope
    from sora.store import apply_migrations, create_engine, dispose_engine

    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    try:
        emotion = AppraisalEmotionStore(engine)

        async def _healthy() -> bool:
            return True

        ctx = CoreContext(token="t", data_dir=".", health_fn=_healthy)
        ctx.emotion = emotion
        ask = Envelope(type="emotion.get", payload={})

        await emotion.update_mood(valence=0.6, arousal=0.4)
        live = (await emotion_get(ctx, ask)).payload
        assert live["suggested_presentation"] == "happy"
        assert await _tts_style_line(ctx) is not None

        async with engine.begin() as conn:
            await conn.execute(
                text("UPDATE mood_state SET updated_at = :t WHERE id = 1"),
                {"t": "2020-01-01T00:00:00+00:00"},
            )

        aged = (await emotion_get(ctx, ask)).payload
        assert aged["suggested_presentation"] is None, "a stale row must not suggest a face"
        assert aged["mood"] is not None, "the stored fact stays readable"
        assert await _tts_style_line(ctx) is None, "a stale row must not colour her voice"
    finally:
        await dispose_engine(engine)
