"""R8–R13: the QQ official adapter's real link -- fake QQ service, real Core run.

What is real here
-----------------
Every case drives the adapter over a **real** local network stack: a real
``websockets`` server socket and a real ``httpx`` client, on ``127.0.0.1``. Only
the *platform* is fake (:mod:`qq_fake_server`). No case contacts QQ: there are
no real credentials and no outbound internet use.

The core evidence is R8: an event pushed by the fake QQ service reaches Core,
Core runs a **real turn** (``RunController`` + ``ConversationStore`` +
``CognitionStore`` -- ``submit()`` is NOT mocked), and the reply is split and
sent back over REST to the fake service. R13 pins the product semantics the user
asked for: cognition is shared across channels while conversation history stays
per-route.

What is *not* proven
--------------------
That real QQ works. Endpoint shapes, opcodes and intents come from model
knowledge and were never checked against the official docs on this machine
(slice doc §4). "链路测试通过" is not "QQ 已接通".
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
import pytest_asyncio
from qq_fake_server import QqFakeServer, c2c_event, group_at_event
from sqlalchemy import text

from sora.application.conversation import ConversationStore
from sora.cognition.store import CognitionStore
from sora.gateway.adapters import qq_protocol as qp
from sora.gateway.adapters.qq_bot import PAIRING_CANDIDATE_LIMIT, QqBotAdapter
from sora.gateway.adapters.qq_protocol import (
    MAX_PASSIVE_REPLIES_C2C,
    MAX_PASSIVE_REPLIES_GROUP,
    MAX_QQ_TEXT_CHARS,
    TRUNCATION_NOTICE,
    split_reply,
)
from sora.gateway.config import (
    QQ_API_BASE_DEFAULT,
    QQ_TOKEN_BASE_DEFAULT,
    Binding,
    GatewayConfig,
    IncomingMessage,
    QqBotConfig,
)
from sora.gateway.http import GatewayError
from sora.gateway.service import LocalChannelGateway
from sora.gateway.store import route_key
from sora.gateway.viewers import ViewerRegistry
from sora.ipc import CoreContext
from sora.ports.model import ModelChunk
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

SHELL_TOKEN = "desktop-session-only-qq-tests"
APP_ID = "qq-test-app-1024"
APP_SECRET = "qq-test-app-secret-private"
OPENID = "owner-qq-openid"
GROUP_OPENID = "group-qq-openid"
TOKEN = "gateway-test-secret-32-characters-long"

QQ_BINDINGS = (
    Binding(channel="qq", account_id=APP_ID, sender_id=OPENID),
    Binding(channel="wechat", account_id=APP_ID, sender_id=OPENID),
)


class EchoModel:
    """A real model double -- like ``test_gateway.py``'s, not a stubbed gateway.

    ``calls`` is the evidence that Core actually ran a turn: a mock at the
    ``submit()`` boundary would never populate it.
    """

    profile_id = "qq-adapter-test"
    supports_tools = False

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.ready = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()
        self.reply: str | None = None

    async def stream(self, **kwargs):
        self.calls.append(kwargs)
        self.ready.set()
        yield ModelChunk(text="partial:")
        await self.release.wait()
        yield ModelChunk(text=self.reply or kwargs["user_text"], done=True)


def qq_config(**changes) -> QqBotConfig:
    values = {
        "enabled": True,
        "app_id": APP_ID,
        "app_secret": APP_SECRET,
        "allowed_senders": (OPENID,),
    }
    values.update(changes)
    return QqBotConfig(**values)


@pytest_asyncio.fixture
async def setup(tmp_path):
    engine = await create_engine(tmp_path / "state.db")
    await apply_migrations(engine)
    store = ConversationStore(engine)
    cognition = CognitionStore(engine)
    model = EchoModel()

    async def health() -> bool:
        return True

    ctx = CoreContext(
        token=SHELL_TOKEN,
        data_dir=str(tmp_path),
        health_fn=health,
        conversations=store,
        cognition=cognition,
    )
    runs = RunController(store, model, ctx.emit, cognition=cognition, max_retries=0)
    ctx.runs = runs
    # No adapter yet: each case attaches one pointed at its own fake service.
    # The loopback listener stays off throughout, so these cases also prove the
    # adapter does not need it (slice doc §2.2).
    gateway = LocalChannelGateway(ctx, engine, GatewayConfig())
    ctx.gateway = gateway
    await gateway.start()
    assert gateway.state == "disabled" and gateway.adapters == {}
    try:
        yield SimpleNamespace(
            engine=engine,
            store=store,
            cognition=cognition,
            model=model,
            ctx=ctx,
            runs=runs,
            gateway=gateway,
            adapter=None,
        )
    finally:
        for adapter in list(gateway.adapters.values()):
            await adapter.close()
        await gateway.close()
        for run_id in list(runs._active):
            await runs.cancel(run_id)
        await dispose_engine(engine)


# ---------------------------------------------------------------------------
# R8 -- the core evidence: event -> real Core turn -> reply sent back.
# ---------------------------------------------------------------------------


async def test_r8_event_runs_a_real_core_turn_and_the_reply_is_sent_back(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        event = c2c_event(message_id="qq-msg-1", openid=OPENID, content="你好，早空")
        await fake.push(event)

        sends = await fake.wait_for_sends(1)
        # What Core actually ran: one real turn, driven by the adapter's submit.
        assert len(s.model.calls) == 1
        assert s.model.calls[0]["user_text"] == "你好，早空"
        # What went back out, on the single-chat endpoint for this openid.
        assert sends[0]["kind"] == "c2c"
        assert sends[0]["target"] == OPENID
        assert sends[0]["content"] == "partial:你好，早空"
        assert sends[0]["msg_id"] == "qq-msg-1"
        # And the turn is durably on the adapter's own route, not some desktop one.
        route = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-msg-1",
                text="你好，早空",
            ),
            APP_ID,
        )
        row = await s.gateway.store.get(route, "qq-msg-1")
        assert row["status"] == "completed" and row["run_id"]
        # The fake records the request before it answers, so the adapter's own
        # counter settles a moment later -- wait for it rather than racing it.
        await _wait_for(lambda: s.adapter.status()["sent_messages"] == 1, 5)
        assert s.adapter.status()["accepted_messages"] == 1


async def test_r8_group_message_replies_to_the_group_endpoint(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(
            group_at_event(
                message_id="qq-group-1",
                member_openid=OPENID,
                group_openid=GROUP_OPENID,
                content="<@!bot> 在吗",
            )
        )
        sends = await fake.wait_for_sends(1)
        assert sends[0]["kind"] == "group" and sends[0]["target"] == GROUP_OPENID
        # The @ prefix is stripped before it reaches the model.
        assert s.model.calls[0]["user_text"] == "在吗"
        assert sends[0]["content"] == "partial:在吗"


async def test_r8_a_slow_turn_resends_pending_then_delivers_the_reply(setup):
    """202 + pending is the documented bridge reading: repeat, do not re-id.

    A real turn slower than the wait window answers ``202 pending`` with no
    ``reply_text``; the adapter must repeat the *same* request (idempotent,
    ``duplicate=True``, no second run) until it gets ``200 completed``. Without
    this, every long real-world turn would silently get no reply.
    """
    s = setup
    s.model.release.clear()
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, resend_interval_s=0.05, reply_timeout_s=10)
        await fake.push(c2c_event(message_id="qq-msg-slow", openid=OPENID, content="慢慢来"))
        await asyncio.wait_for(s.model.ready.wait(), 5)
        # While the turn is parked, nothing has been sent yet and no reply exists.
        await asyncio.sleep(0.2)
        assert fake.sent == []
        s.model.release.set()
        sends = await fake.wait_for_sends(1, timeout=10)
        assert sends[0]["content"] == "partial:慢慢来"
        # Exactly one turn ran despite the repeats.
        assert len(s.model.calls) == 1


# ---------------------------------------------------------------------------
# R9 -- idempotency: the same platform message id never opens a second run.
# ---------------------------------------------------------------------------


async def test_r9_replayed_message_id_does_not_run_twice(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        event = c2c_event(message_id="qq-msg-dup", openid=OPENID, content="重放我")
        await fake.push(event, seq=1)
        await fake.wait_for_sends(1)
        await fake.push(event, seq=1)
        await asyncio.sleep(0.3)
        # Core ran one turn and the adapter sent one bubble even though QQ
        # (or a resume) pushed the same stable message id twice.
        assert len(s.model.calls) == 1
        assert len(fake.sent) == 1
        assert s.adapter.status()["duplicate_messages"] == 1


async def test_r9_a_different_message_id_does_run(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-msg-a", openid=OPENID, content="一"))
        await fake.wait_for_sends(1)
        await fake.push(c2c_event(message_id="qq-msg-b", openid=OPENID, content="二"), seq=2)
        await fake.wait_for_sends(2)
        assert [call["user_text"] for call in s.model.calls] == ["一", "二"]


async def test_r9_a_replay_after_core_restart_does_not_duplicate_the_bubble(setup):
    """The hard half of R9: ``_delivered`` is process-local, the claim is not.

    QQ re-pushes its unacked event backlog after a gateway resume, and a resume is
    exactly what a **Core restart** produces -- which the shell now performs
    automatically the moment a user adopts their pairing openid. ``_delivered``
    dies with the old process, so the durable claim in SQLite is the only thing
    still standing between a replay and a second chat bubble.

    Core's claim does stop a second *run* (``duplicate=True``, no second model
    call). But the claim also remembers the **completed reply**, and ``_answer``
    returns that text for the 202/200 reply it gets back -- so the adapter happily
    sends the same reply again. The user sees her answer twice.

    A duplicate bubble is not a cosmetic bug: it is the same sentence appearing
    twice in a relationship that is supposed to feel continuous, and it is
    user-visible in a way the counter is not.
    """
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        event = c2c_event(message_id="qq-msg-restart", openid=OPENID, content="重启之后")
        await fake.push(event, seq=1)
        await fake.wait_for_sends(1)
        assert len(s.model.calls) == 1

        # Wait for the *send record* to land before "restarting". The bubble
        # becoming visible to the platform and the record being written are two
        # steps, and a crash between them costs at most one duplicate -- but the
        # test must not race them, or it asserts against a half-finished first
        # delivery rather than against the replay behaviour it is testing.
        _r0 = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-msg-restart",
                text="重启之后",
            ),
            APP_ID,
        )
        loop = asyncio.get_running_loop()
        _deadline = loop.time() + 5
        while not await s.gateway.store.reply_was_sent(_r0, "qq-msg-restart"):
            assert loop.time() < _deadline, "the first reply was never recorded as sent"
            await asyncio.sleep(0.02)

        # The restart: a brand-new adapter over the SAME database, so the claim
        # survives exactly as it does across a real Core restart. This is the same
        # rebuild `_attach_config` does for the pairing cases.
        await s.adapter.close()
        s.gateway.adapters.clear()
        await _attach_live(s, fake)

        # QQ replays the unacked event after the resume.
        await fake.push(event, seq=1)
        await asyncio.sleep(0.5)

        assert len(s.model.calls) == 1, "the durable claim must stop a second run"
        assert len(fake.sent) == 1, (
            "a replayed message duplicated her reply after a restart: "
            f"{[send['content'] for send in fake.sent]}"
        )

        # Negative control, in the same case: the replay above must be suppressed
        # because it was *already answered*, not because the adapter has gone deaf
        # after a restart. Without this the "fix" could silently swallow every
        # message that arrives post-restart and nothing here would notice -- a
        # dropped message is a worse failure than a duplicated one.
        await fake.push(
            c2c_event(message_id="qq-msg-after-restart", openid=OPENID, content="新的"),
            seq=2,
        )
        await fake.wait_for_sends(2)
        assert [call["user_text"] for call in s.model.calls] == ["重启之后", "新的"]
        assert [send["content"] for send in fake.sent][1] == "partial:新的"

        # Second control, against the *other* way this fix could be wrong: the
        # suppression must key on `completed`, not on "a row merely exists".
        #
        # A row can exist without a bubble ever having been sent -- the clearest
        # case is a claim that was never finished. Assert the discriminator
        # directly rather than through a delivery assertion: `submit` owns the
        # policy for an already-consumed id (it answers 409 and refuses to re-run,
        # which is correct), so a delivery-level assertion here would be testing
        # `submit`, not this fix.
        fresh = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-msg-pending",
                text="还没回过",
            ),
            APP_ID,
        )
        pending_conv = await s.gateway.store.conversation(fresh, "qq")
        await s.gateway.store.claim(fresh, "qq-msg-pending", "digest", pending_conv)
        adapter = s.gateway.adapters["qq"]
        pending_message = IncomingMessage(
            channel="qq",
            sender_id=OPENID,
            conversation_key=OPENID,
            message_id="qq-msg-pending",
            text="还没回过",
        )
        assert not await adapter._already_replied(pending_message), (
            "a claim that was never completed must not be treated as already "
            "replied: that would silently drop the message"
        )
        # A finished *run* is still not a delivered bubble: Core can complete the
        # turn and then have the platform reject the send. `_already_replied`
        # therefore keys on the send record, not on `status`.
        await s.gateway.store.finish(fresh, "qq-msg-pending", "completed")
        assert not await adapter._already_replied(pending_message), (
            "a completed claim is 'the run finished', not 'the reader saw it': "
            "treating it as delivered would swallow the retry after a rejected send"
        )
        await s.gateway.store.mark_reply_sent(fresh, "qq-msg-pending")
        assert await adapter._already_replied(pending_message), (
            "once the reply actually reached the platform it must be recognised, "
            "or the replay-after-restart duplicate bubble comes back"
        )


# ---------------------------------------------------------------------------
# R10 -- an unauthorized openid never reaches Core.
# ---------------------------------------------------------------------------


async def test_r10_unauthorized_openid_is_rejected_before_core(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(
            c2c_event(message_id="qq-msg-evil", openid="some-other-openid", content="hi")
        )
        await asyncio.sleep(0.3)
        assert s.model.calls == []
        assert fake.sent == []
        assert s.adapter.status()["rejected_messages"] == 1
        assert s.adapter.status()["accepted_messages"] == 0
        async with s.engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM gateway_requests")) == 0


async def test_r10_blank_content_and_unknown_events_are_dropped(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-blank", openid=OPENID, content="<@!bot>   "))
        await fake.push({"t": "AT_MESSAGE_CREATE", "d": {"id": "x"}}, seq=2)
        await asyncio.sleep(0.3)
        assert s.model.calls == [] and fake.sent == []
        assert s.adapter.status()["rejected_messages"] == 2


# ---------------------------------------------------------------------------
# R11 -- zero configuration opens no connection and lists no adapter.
# ---------------------------------------------------------------------------


def test_r11_no_credentials_means_disabled_and_no_adapter():
    config = QqBotConfig.from_env(environ={})
    assert config == QqBotConfig() and not config.configured and config.error is None
    # Without credentials the factory produces no adapter, so native_adapters
    # stays empty -- there is no object that could ever connect.
    gateway = LocalChannelGateway(SimpleNamespace(token="t"), None, GatewayConfig())
    assert gateway.adapters == {}
    assert gateway.status()["native_adapters"] == []


async def test_r11_no_credentials_never_attempts_a_connection(setup, monkeypatch):
    """The strong reading, with a positive control in the same case.

    No credentials means **no adapter object exists**, so there is no code path
    that could open a socket. The control patches the transport's two network
    entry points and counts calls: zero with no credentials, and non-zero once
    credentials are supplied -- otherwise "zero" would only prove the probe was
    broken.
    """
    from sora.gateway.adapters import qq_bot

    calls = {"http": 0, "ws": 0}

    class FakeTokenResponse:
        status_code = 200

        @staticmethod
        def json() -> dict:
            return {"access_token": "probe-token"}

    class FakeGatewayResponse:
        status_code = 200

        @staticmethod
        def json() -> dict:
            return {"url": "ws://127.0.0.1:1/ws"}

    async def counting_post(self, *args, **kwargs):
        calls["http"] += 1
        return FakeTokenResponse()

    async def counting_get(self, *args, **kwargs):
        calls["http"] += 1
        return FakeGatewayResponse()

    def counting_connect(*args, **kwargs):
        calls["ws"] += 1
        raise OSError("no real network in tests")

    monkeypatch.setattr(qq_bot.httpx.AsyncClient, "post", counting_post)
    monkeypatch.setattr(qq_bot.httpx.AsyncClient, "get", counting_get)
    monkeypatch.setattr(qq_bot, "connect", counting_connect)

    zero = LocalChannelGateway(
        setup.ctx,
        setup.engine,
        GatewayConfig(),
        qq_config=QqBotConfig.from_env(environ={}),
    )
    assert "qq" not in zero.status()["native_adapters"]
    assert zero.adapters == {} and calls == {"http": 0, "ws": 0}
    await zero.start()  # nothing to start, and still nothing contacted
    assert calls == {"http": 0, "ws": 0}

    # Positive control: the same probes DO fire once credentials exist, so the
    # zero above is a property of the configuration, not of a dead probe.
    bare = QqBotAdapter(
        setup.gateway, qq_config(api_base="http://127.0.0.1:1"), reconnect_initial_s=30
    )
    await bare.start()
    try:
        await _wait_for(lambda: calls["http"] > 0, 5)
        assert calls["ws"] > 0, "a configured adapter must reach the connection step"
    finally:
        await bare.close()


async def test_r11_partial_credentials_report_an_error_and_do_not_pretend(setup):
    s = setup
    config = QqBotConfig.from_env(environ={"SORA_QQ_APP_ID": APP_ID})
    assert config.error == "invalid_credentials" and not config.enabled and config.configured
    gateway = LocalChannelGateway(s.ctx, s.engine, GatewayConfig(), qq_config=config)
    await gateway.start()
    try:
        adapter = gateway.adapters["qq"]
        await asyncio.sleep(0.05)
        # Visible as an adapter, honest about not being connected, and it never
        # opened a session (attempts counts sessions actually started).
        assert gateway.status()["native_adapters"] == ["qq"]
        assert adapter.status()["state"] == "error"
        assert adapter.status()["error"] == "invalid_credentials"
        assert adapter.status()["connected"] is False
        assert adapter.status()["attempts"] == 0
    finally:
        await gateway.close()


async def test_r11_credentials_without_an_allowed_sender_refuse_to_connect(setup):
    s = setup
    config = QqBotConfig.from_env(
        environ={"SORA_QQ_APP_ID": APP_ID, "SORA_QQ_APP_SECRET": APP_SECRET}
    )
    assert config.error == "no_authorized_senders"
    gateway = LocalChannelGateway(s.ctx, s.engine, GatewayConfig(), qq_config=config)
    await gateway.start()
    try:
        adapter = gateway.adapters["qq"]
        await asyncio.sleep(0.05)
        assert adapter.status()["attempts"] == 0
        assert adapter.status()["state"] == "error"
    finally:
        await gateway.close()


# ---------------------------------------------------------------------------
# openid 配对窗口（task-11）：零名单时可连，陌生人不进 Core，桌面一键采纳
# ---------------------------------------------------------------------------


def test_pairing_is_off_by_default_and_the_existing_refusal_stands():
    """(1) No pairing flag => the old fail-closed behaviour, byte for byte.

    The strict rule is what keeps an unconfigured adapter from looking alive.
    The pairing window is the ONLY exception, and it must be requested.
    """
    env = {"SORA_QQ_APP_ID": APP_ID, "SORA_QQ_APP_SECRET": APP_SECRET}
    config = QqBotConfig.from_env(environ=env)
    assert config.enabled is False
    assert config.error == "no_authorized_senders"
    assert config.pairing is False
    assert config.allowed_senders == ()
    # Explicitly false / junk values are just as off as absent.
    for value in ("0", "false", "off", "no", "", "maybe"):
        assert QqBotConfig.from_env(environ={**env, "SORA_QQ_PAIRING": value}).enabled is False


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
def test_pairing_opens_the_window_when_the_allowlist_is_empty(value):
    """(2) Opt-in pairing with zero senders: connect, and say the window is open."""
    config = QqBotConfig.from_env(
        environ={
            "SORA_QQ_APP_ID": APP_ID,
            "SORA_QQ_APP_SECRET": APP_SECRET,
            "SORA_QQ_PAIRING": value,
        }
    )
    assert config.enabled is True
    assert config.error is None
    assert config.pairing is True
    # It must not claim an authorized sender it does not have.
    assert config.allowed_senders == ()


async def test_pairing_window_actually_connects(setup):
    """(2) The window is worthless unless the adapter opens the outbound session."""
    s = setup
    async with QqFakeServer() as fake:
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        assert config.enabled and config.pairing
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            assert fake.connections > 0
            assert s.adapter.status()["connected"] is True
            assert s.adapter.status()["pairing"] is True
            assert s.adapter.status()["authorized_senders"] == 0
        finally:
            await adapter.close()


async def test_an_unknown_sender_becomes_a_candidate_but_never_reaches_core(setup):
    """(3) The security core: a stranger is *seen*, never *admitted*."""
    s = setup
    async with QqFakeServer() as fake:
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            await fake.push(
                c2c_event(message_id="qq-pair-1", openid="stranger-openid", content="你好")
            )
            await _wait_for(
                lambda: s.adapter.status()["pairing_candidates"] == ["stranger-openid"], 5
            )
            # Nothing reached Core and nothing was sent back.
            assert s.model.calls == []
            assert fake.sent == []
            async with s.engine.connect() as conn:
                assert await conn.scalar(text("SELECT count(*) FROM gateway_requests")) == 0
            status = s.adapter.status()
            assert status["pairing_candidates"] == ["stranger-openid"]
            assert status["rejected_messages"] == 1
            assert status["accepted_messages"] == 0
        finally:
            await adapter.close()


async def test_the_adopted_openid_then_reaches_core(setup):
    """The window is only useful if adopting its output actually lets you in."""
    s = setup
    async with QqFakeServer() as fake:
        pairing = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, pairing)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            await fake.push(c2c_event(message_id="qq-adopt-1", openid=OPENID, content="是我"))
            await _wait_for(lambda: s.adapter.status()["pairing_candidates"] == [OPENID], 5)
            assert s.model.calls == []
        finally:
            await adapter.close()
        # The desktop adopted the candidate: allowlist set, window closed.
        adopted = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        assert adopted.enabled and not adopted.pairing
        adapter = await _attach_config(s, adopted)
        try:
            await fake.wait_for_connection()
            await fake.push(
                c2c_event(message_id="qq-adopt-2", openid=OPENID, content="现在进来了")
            )
            sends = await fake.wait_for_sends(1)
            assert sends[0]["content"] == "partial:现在进来了"
            assert len(s.model.calls) == 1
        finally:
            await adapter.close()


def test_pairing_is_ignored_once_an_allowlist_exists():
    """(4) Pairing must not widen an already-restricted adapter."""
    config = QqBotConfig.from_env(
        environ={
            "SORA_QQ_APP_ID": APP_ID,
            "SORA_QQ_APP_SECRET": APP_SECRET,
            "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
            "SORA_QQ_PAIRING": "1",
        }
    )
    assert config.enabled and config.allowed_senders == (OPENID,)
    assert config.pairing is False
    assert config.allows(OPENID) and not config.allows("stranger-openid")


async def test_pairing_ignored_means_no_candidates_for_a_stranger(setup):
    """(4) Same thing observed end to end: the flag cannot smuggle anyone in."""
    s = setup
    async with QqFakeServer() as fake:
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            await fake.push(
                c2c_event(message_id="qq-ignored", openid="stranger-openid", content="hi")
            )
            await _wait_for(lambda: s.adapter.status()["rejected_messages"] == 1, 5)
            assert s.adapter.status()["pairing"] is False
            assert s.adapter.status()["pairing_candidates"] == []
            assert s.model.calls == []
        finally:
            await adapter.close()


async def test_candidates_are_empty_when_the_window_is_closed(setup):
    """(5) A closed window must not keep remembering who wrote in."""
    s = setup
    async with QqFakeServer() as fake:
        # No pairing flag, but a configured sender: the window is closed.
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            assert adapter.status()["pairing_candidates"] == []
            # Even if something were recorded internally, a closed window hides
            # it rather than retaining it in the payload.
            adapter._remember_pairing_candidate("leftover-openid")
            assert adapter.status()["pairing_candidates"] == []
        finally:
            await adapter.close()


async def test_candidates_are_bounded_and_evict_the_oldest(setup):
    """(6) Unbounded candidates would let anyone grow memory through the window."""
    s = setup
    async with QqFakeServer() as fake:
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            for index in range(PAIRING_CANDIDATE_LIMIT + 1):
                await fake.push(
                    c2c_event(
                        message_id=f"qq-bound-{index}",
                        openid=f"stranger-{index}",
                        content="hi",
                    ),
                    seq=index + 1,
                )
                await _wait_for(
                    lambda n=index: s.adapter.status()["pairing_candidates"]
                    and s.adapter.status()["pairing_candidates"][-1] == f"stranger-{n}",
                    5,
                )
            candidates = s.adapter.status()["pairing_candidates"]
            assert len(candidates) == PAIRING_CANDIDATE_LIMIT
            # The oldest was evicted; the rest are in arrival order.
            assert "stranger-0" not in candidates
            assert candidates == [f"stranger-{i}" for i in range(1, PAIRING_CANDIDATE_LIMIT + 1)]
            assert s.model.calls == []
        finally:
            await adapter.close()


def test_a_repeated_candidate_does_not_consume_a_slot():
    """Dedup: the same person writing twice must not evict the other candidates."""
    gateway = LocalChannelGateway(SimpleNamespace(token="t"), None, GatewayConfig())
    adapter = QqBotAdapter(gateway, qq_config(pairing=True, allowed_senders=()))
    for _ in range(10):
        adapter._remember_pairing_candidate("same-person")
    assert list(adapter.pairing_candidates) == ["same-person"]
    adapter._remember_pairing_candidate("second")
    # Re-seeing the first moves it to the end but keeps both.
    adapter._remember_pairing_candidate("same-person")
    assert list(adapter.pairing_candidates) == ["second", "same-person"]


async def test_r12_pairing_status_carries_no_secret(setup):
    """(7) R12 does not regress: the window adds an openid, never a credential."""
    s = setup
    async with QqFakeServer() as fake:
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_PAIRING": "1",
                "SORA_QQ_API_BASE": fake.rest_base,
                "SORA_QQ_TOKEN_BASE_URL": fake.token_base,
            }
        )
        adapter = await _attach_config(s, config)
        try:
            await fake.wait_for_connection()
            await fake.wait_for_identify()
            await fake.push(
                c2c_event(message_id="qq-secret", openid="stranger-openid", content="hi")
            )
            await _wait_for(
                lambda: s.adapter.status()["pairing_candidates"] == ["stranger-openid"], 5
            )
            serialized = json.dumps(s.gateway.status(), ensure_ascii=False)
            for secret in (APP_SECRET, fake.access_token):
                assert secret not in serialized
            # The allowlist itself is never echoed -- only its count.
            assert OPENID not in serialized
            assert s.gateway.status()["adapters"]["qq"]["authorized_senders"] == 0
        finally:
            await adapter.close()


async def test_r11_a_failed_session_is_reported_honestly(setup):
    """Credentials present but the platform refuses: state says so, never 'connected'."""
    s = setup
    async with QqFakeServer(reject_token=True) as fake:
        adapter = await _attach(s, fake, reconnect_initial_s=30)
        try:
            await _wait_for(lambda: adapter.status()["state"] == "error", 5)
            status = adapter.status()
            assert status["connected"] is False
            assert status["error"] == "token_rejected"
            assert status["attempts"] >= 1
        finally:
            await adapter.close()


# ---------------------------------------------------------------------------
# 官方文档核对后的五处协议修正（task-10）
# ---------------------------------------------------------------------------


async def test_token_is_requested_on_the_token_host_not_the_business_base(setup):
    """(1) The access-token endpoint is a *separate* host.

    access-token.html: ``POST https://api.bot.qq.com/app/getAppAccessToken``.
    The business OpenAPI base (api.sgroup.qq.com) must never receive it. The
    fake serves the two bases on two servers and counts misroutes, so this
    fails loudly if the token call is folded back into ``api_base``.
    """
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        assert fake.token_requests >= 1
        assert fake.misrouted_token_requests == 0, (
            "the token call was sent to the business base (api_base)"
        )
        # The business base did get the gateway lookup, so the split is real
        # rather than the token host being used for everything.
        assert fake.gateway_requests >= 1


async def test_token_base_is_configurable(setup):
    """The two doc pages disagree, so the token host must stay overridable."""
    env = {
        "SORA_QQ_APP_ID": APP_ID,
        "SORA_QQ_APP_SECRET": APP_SECRET,
        "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
        "SORA_QQ_TOKEN_BASE_URL": "https://bots.qq.com",
    }
    config = QqBotConfig.from_env(environ=env)
    assert config.token_base == "https://bots.qq.com"
    # Default follows the page dedicated to the token endpoint.
    env.pop("SORA_QQ_TOKEN_BASE_URL")
    assert QqBotConfig.from_env(environ=env).token_base == "https://api.bot.qq.com"
    # And it is a *different* host from the business base by default.
    default = QqBotConfig.from_env(environ=env)
    assert default.token_base != default.api_base
    # Malformed values fail closed rather than starting a session against them.
    # ``urlsplit`` raises on these, which must become a rejection, not a crash
    # during Core startup.
    for bad in ("http://[::1].evil.com", "http://[]", "ftp://x", "not-a-url"):
        broken = QqBotConfig.from_env(
            environ={**env, "SORA_QQ_TOKEN_BASE_URL": bad}
        )
        assert broken.error == "invalid_token_base_url", bad
        assert not broken.enabled
    # Loopback over plain http stays allowed (the fake server needs it).
    loopback = QqBotConfig.from_env(
        environ={**env, "SORA_QQ_TOKEN_BASE_URL": "http://127.0.0.1:1"}
    )
    assert loopback.enabled and loopback.token_base == "http://127.0.0.1:1"


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (100016, "token_rejected"),  # invalid appid or secret
        (100007, "token_rejected"),  # appid invalid
        (10004, "token_rejected"),  # bot does not exist
        (100001, "token_rate_limited"),  # too many requests
    ],
)
async def test_token_business_error_inside_http_200_is_honest(setup, code, expected):
    """(2) A failed token call still returns HTTP 200; check the body ``code``.

    The old code only looked at the status, so 100016 fell through to "no
    access_token" and was misreported as ``token_malformed``. The adapter must
    say what actually happened, and must not surface ``message``.
    """
    s = setup
    async with QqFakeServer(token_business_code=code) as fake:
        adapter = await _attach(s, fake, reconnect_initial_s=30)
        try:
            await _wait_for(lambda: adapter.status()["state"] == "error", 5)
            status = adapter.status()
            assert status["error"] == expected
            assert status["connected"] is False
            assert fake.token_requests >= 1
            # The human-facing `message` is diagnostic noise, never surfaced.
            serialized = json.dumps(status, ensure_ascii=False)
            assert "internal diagnostic text" not in serialized
        finally:
            await adapter.close()


async def test_rate_limited_and_bad_secret_are_reported_distinctly(setup):
    """The two business failures get different codes (they are not the same bug).

    ``100001`` is a rate limit -- worth another attempt and reported as such;
    ``100016`` is bad credentials, reported as a rejection. Both sessions retry
    under the same bounded backoff (that is transport policy, not credential
    policy), so what this pins is the *reported* code telling the truth.
    """
    s = setup
    async with QqFakeServer(token_business_code=100001) as fake:
        adapter = await _attach(s, fake, reconnect_initial_s=0.05, reconnect_max_s=0.1)
        try:
            # Rate limiting keeps getting retried: more than one token request.
            await _wait_for(lambda: fake.token_requests >= 2, 5)
            assert adapter.status()["error"] == "token_rate_limited"
            assert adapter.status()["connected"] is False
        finally:
            await adapter.close()
    async with QqFakeServer(token_business_code=100016) as fake:
        adapter = await _attach(s, fake, reconnect_initial_s=0.05, reconnect_max_s=0.1)
        try:
            await _wait_for(lambda: adapter.status()["error"] is not None, 5)
            # A wrong secret is reported for what it is, never as a success and
            # never as the transport-shaped "malformed response".
            assert adapter.status()["error"] == "token_rejected"
            assert adapter.status()["connected"] is False
        finally:
            await adapter.close()


async def test_identify_frame_carries_shard_and_properties(setup):
    """(4) op=2 needs ``shard`` ([0,1] when not sharding) and ``properties``."""
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        frame = fake.identify_frames[0]
        data = frame["d"]
        assert data["shard"] == [0, 1]
        assert isinstance(data["properties"], dict) and data["properties"]
        assert data["intents"] == 1 << 25
        assert data["token"].startswith("QQBot ")


async def test_sent_body_carries_msg_type_text(setup):
    """(5) The send body must include ``msg_type: 0`` and a 1-based msg_seq."""
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-msgtype", openid=OPENID, content="hi"))
        sends = await fake.wait_for_sends(1)
        assert sends[0]["msg_type"] == 0
        assert sends[0]["msg_seq"] == 1
        assert sends[0]["msg_id"] == "qq-msgtype"


async def test_c2c_reply_is_capped_at_four_shards(setup):
    """(3) Passive replies are capped per message: c2c 4, group 5.

    A long reply would otherwise be split into more shards than the platform
    accepts for one passive reply; only the first 4 may go out and the rest are
    dropped *and counted* (never silently).
    """
    s = setup
    s.model.reply = "字" * (1500 * 10)
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards > MAX_PASSIVE_REPLIES_C2C  # the case is actually interesting
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-cap-c2c", openid=OPENID, content="长话"))
        sends = await fake.wait_for_sends(MAX_PASSIVE_REPLIES_C2C)
        await _wait_for(lambda: s.adapter.status()["truncated_messages"] > 0, 5)
        # Give any stray extra send a chance to arrive before asserting the cap.
        await asyncio.sleep(0.2)
        assert len(sends) == MAX_PASSIVE_REPLIES_C2C
        assert [send["msg_seq"] for send in sends] == [1, 2, 3, 4]
        assert len(fake.sent) == MAX_PASSIVE_REPLIES_C2C
        status = s.adapter.status()
        assert status["sent_messages"] == MAX_PASSIVE_REPLIES_C2C
        assert status["truncated_messages"] == total_shards - MAX_PASSIVE_REPLIES_C2C
        # The dropped shards are counted, never carried in the status payload.
        assert s.model.reply[-50:] not in json.dumps(status, ensure_ascii=False)


async def test_group_reply_is_capped_at_five_shards(setup):
    s = setup
    s.model.reply = "字" * (1500 * 9)
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards > MAX_PASSIVE_REPLIES_GROUP
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(
            group_at_event(
                message_id="qq-cap-group",
                member_openid=OPENID,
                group_openid=GROUP_OPENID,
                content="长话",
            )
        )
        sends = await fake.wait_for_sends(MAX_PASSIVE_REPLIES_GROUP)
        await _wait_for(lambda: s.adapter.status()["truncated_messages"] > 0, 5)
        await asyncio.sleep(0.2)
        assert len(sends) == MAX_PASSIVE_REPLIES_GROUP
        assert len(fake.sent) == MAX_PASSIVE_REPLIES_GROUP
        assert [send["msg_seq"] for send in sends] == [1, 2, 3, 4, 5]
        status = s.adapter.status()
        assert status["truncated_messages"] == total_shards - MAX_PASSIVE_REPLIES_GROUP


async def test_a_reply_that_fits_the_cap_is_not_counted_as_truncated(setup):
    """The complement: the cap must not fire on an ordinary long reply."""
    s = setup
    s.model.reply = "字" * (1500 * 3)
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards <= MAX_PASSIVE_REPLIES_C2C
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-under-cap", openid=OPENID, content="长话"))
        sends = await fake.wait_for_sends(total_shards)
        await asyncio.sleep(0.2)
        assert len(sends) == len(fake.sent) == total_shards
        assert s.adapter.status()["truncated_messages"] == 0


async def test_a_truncated_reply_tells_the_reader_it_was_cut_off(setup):
    """A dropped shard must be visible **to the person reading it**.

    Counting drops in `status()` is not enough: the counts are on the Core side,
    while the person on QQ just sees her sentence stop mid-thought and reads it
    as her having finished. The final shard therefore carries a notice.
    """
    s = setup
    s.model.reply = "字" * (1500 * 10)
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards > MAX_PASSIVE_REPLIES_C2C
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-notice", openid=OPENID, content="长话"))
        sends = await fake.wait_for_sends(MAX_PASSIVE_REPLIES_C2C)
        await _wait_for(lambda: s.adapter.status()["truncated_messages"] > 0, 5)
        assert len(sends) == MAX_PASSIVE_REPLIES_C2C
        # Only the last shard admits the cut; the earlier ones are her words.
        assert TRUNCATION_NOTICE in sends[-1]["content"]
        assert all(TRUNCATION_NOTICE not in send["content"] for send in sends[:-1])
        # The notice must not break the per-message size limit.
        for send in sends:
            assert len(send["content"].encode("utf-16-le")) // 2 <= MAX_QQ_TEXT_CHARS


async def test_the_truncation_notice_never_appears_when_nothing_is_dropped(setup):
    """Negative control: the marker means "cut off", so it must not cry wolf.

    A reply that fits the cap (including one that fills the last shard exactly)
    must go out byte-for-byte as she wrote it.
    """
    s = setup
    s.model.reply = "字" * (1500 * 3)  # fills 3 shards + the start of a 4th
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards <= MAX_PASSIVE_REPLIES_C2C
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-no-notice", openid=OPENID, content="长话"))
        sends = await fake.wait_for_sends(total_shards)
        await asyncio.sleep(0.2)
        assert s.adapter.status()["truncated_messages"] == 0
        assert "".join(send["content"] for send in sends) == expected


async def test_a_rejected_send_does_not_mark_the_message_as_answered(setup):
    """A send that the platform refused must not look like a delivered reply.

    The adapter cannot retry on its own (a failed send is terminal for this
    event), but it must not *pretend* it succeeded: `_delivered` is what
    suppresses the next delivery of the same event, so remembering a send that
    never landed turns a transient 429 into "she silently never answers" --
    QQ re-pushes the event and the adapter eats it.
    """
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        fake.send_rejects = 1
        await fake.push(c2c_event(message_id="qq-reject", openid=OPENID, content="在吗"))
        await _wait_for(lambda: s.adapter.status()["error"] == "send_rejected", 5)
        assert fake.sent == []
        # The platform now accepts: a re-push of the same event must get through.
        # (Assert the consequence first -- the whole point is the *swallowed*
        # replay, which is what the person on QQ actually experiences.)
        await fake.push(c2c_event(message_id="qq-reject", openid=OPENID, content="在吗"))
        sends = await fake.wait_for_sends(1)
        assert sends[0]["msg_id"] == "qq-reject"


async def test_r11_reconnects_with_bounded_backoff_after_a_drop(setup):
    s = setup
    async with QqFakeServer() as fake:
        adapter = await _attach(s, fake, reconnect_initial_s=0.05, reconnect_max_s=0.2)
        try:
            await _wait_for(lambda: adapter.status()["connected"] is True, 5)
            assert adapter.status()["attempts"] == 1
            await fake.drop_sessions()
            # Bounded, finite backoff: a second session starts rather than
            # spinning or giving up for good.
            await _wait_for(lambda: adapter.status()["attempts"] >= 2, 5)
            await _wait_for(lambda: adapter.status()["connected"] is True, 5)
            assert fake.connections >= 2
        finally:
            await adapter.close()


# ---------------------------------------------------------------------------
# R12 -- adapter state carries no secret and no openid.
# ---------------------------------------------------------------------------


async def test_r12_status_never_carries_the_secret_or_an_openid(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-msg-secret", openid=OPENID, content="hi"))
        await fake.wait_for_sends(1)
        serialized = json.dumps(s.gateway.status(), ensure_ascii=False)
        for secret in (APP_SECRET, fake.access_token, OPENID, GROUP_OPENID, APP_ID):
            assert secret not in serialized, f"{secret!r} leaked into gateway.status()"
        assert s.gateway.status()["adapters"]["qq"]["authorized_senders"] == 1
        # The identify frame DOES carry the secret (that is its job) -- proof
        # that the assertion above is about status, not about suppression.
        assert fake.identify_frames[0]["d"]["token"].endswith(fake.access_token)


def test_r12_config_repr_hides_every_credential():
    config = qq_config()
    assert APP_SECRET not in repr(config) and APP_ID not in repr(config)


# ---------------------------------------------------------------------------
# R13 -- cognition shared across channels, conversation history per route.
# ---------------------------------------------------------------------------


async def test_r13_cognition_is_shared_but_history_stays_per_route(setup):
    """The user's own words: shared memory underneath, separate transcripts.

    Same owner (one openid), two channels. A fact learned on QQ must be
    retrievable from the WeChat route — cognition is global — while neither
    conversation's *history* contains the other's messages.
    """
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(
            c2c_event(message_id="qq-msg-fact", openid=OPENID, content="我喜欢咖啡。")
        )
        await fake.wait_for_sends(1)

        # The fiction that the same owner also talks on the loopback bridge.
        wechat = IncomingMessage(
            channel="wechat",
            sender_id=OPENID,
            conversation_key="wechat-thread",
            message_id="wechat-msg-1",
            text="刚才说了什么？",
        )
        payload, status = await s.gateway.submit(wechat, APP_ID)
        assert status == 200 and payload["reply_text"]

        qq_route = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-msg-fact",
                text="我喜欢咖啡。",
            ),
            APP_ID,
        )
        wechat_route = route_key(wechat, APP_ID)
        assert qq_route != wechat_route
        qq_row = await s.gateway.store.get(qq_route, "qq-msg-fact")
        wechat_row = await s.gateway.store.get(wechat_route, "wechat-msg-1")
        assert qq_row["conversation_id"] != wechat_row["conversation_id"]

        qq_history = await s.store.history(qq_row["conversation_id"])
        wechat_history = await s.store.history(wechat_row["conversation_id"])
        assert [m.content for m in qq_history if m.role == "user"] == ["我喜欢咖啡。"]
        assert [m.content for m in wechat_history if m.role == "user"] == ["刚才说了什么？"]
        assert not any(m.content == "刚才说了什么？" for m in qq_history)

        # Cognition is shared: the fact written from the QQ turn answers a
        # query that did not come from QQ at all.
        hits = await s.cognition.search_active("咖啡")
        assert hits, "the fact learned over QQ must be visible to the other channel"
        assert any(hit.subject == "user" for hit in hits)

        # The WeChat turn's model call carried its own history only.
        assert s.model.calls[-1]["user_text"] == "刚才说了什么？"
        assert "我喜欢咖啡。" not in [
            message["content"] for message in s.model.calls[-1]["history"]
        ]


async def test_r13_two_qq_conversations_do_not_share_a_transcript(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-dm-1", openid=OPENID, content="单独聊"))
        await fake.wait_for_sends(1)
        await fake.push(
            group_at_event(
                message_id="qq-grp-1",
                member_openid=OPENID,
                group_openid=GROUP_OPENID,
                content="群里聊",
            ),
            seq=2,
        )
        await fake.wait_for_sends(2)
        dm_route = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-dm-1",
                text="单独聊",
            ),
            APP_ID,
        )
        group_route = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=GROUP_OPENID,
                message_id="qq-grp-1",
                text="群里聊",
            ),
            APP_ID,
        )
        dm = await s.gateway.store.get(dm_route, "qq-dm-1")
        group = await s.gateway.store.get(group_route, "qq-grp-1")
        assert dm["conversation_id"] != group["conversation_id"]
        dm_history = [m.content for m in await s.store.history(dm["conversation_id"])]
        group_history = [m.content for m in await s.store.history(group["conversation_id"])]
        assert "单独聊" in dm_history and "群里聊" not in dm_history
        assert "群里聊" in group_history and "单独聊" not in group_history


# ---------------------------------------------------------------------------
# Contract details that R8-R13 depend on.
# ---------------------------------------------------------------------------


def test_protocol_and_config_agree_on_the_default_bases():
    """The pure-protocol constants and the config/transport defaults must agree.

    Three modules carry pieces of the same wire contract; drift between them is
    how the token call ended up on the wrong host in the first place.
    """
    from sora.gateway.adapters import qq_bot

    assert qp.API_BASE_DEFAULT == QQ_API_BASE_DEFAULT
    assert qp.TOKEN_BASE_DEFAULT == QQ_TOKEN_BASE_DEFAULT
    assert qp.TOKEN_PATH == qq_bot.TOKEN_PATH
    assert qp.TOKEN_BASE_DEFAULT != qp.API_BASE_DEFAULT

async def test_hello_is_found_even_when_it_is_not_the_first_frame(setup):
    """A frame before Hello must not be parsed as a heartbeat interval.

    Reading it as Hello would either raise ``ProtocolError`` or install a
    garbage interval -- a failure that looks like "connected but silent".
    """
    s = setup
    async with QqFakeServer(hello_after_ping=True) as fake:
        adapter = await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-after-ping", openid=OPENID, content="在吗"))
        sends = await fake.wait_for_sends(1)
        assert sends[0]["content"] == "partial:在吗"
        assert adapter.status()["error"] is None
        assert adapter.status()["connected"] is True


async def test_backpressure_is_retried_not_dropped(setup, monkeypatch):
    """`conversation_busy` is backpressure, not a rejection.

    On the HTTP bridge the caller sees 409 + retry. A QQ message that hit the
    same shape must not simply vanish -- the user's words would be gone with no
    trace. The adapter retries inside its deadline and then delivers the reply.
    """
    s = setup
    real_submit = s.gateway.submit
    attempts = {"count": 0}

    async def busy_once(message, account_id):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise GatewayError("conversation_busy", 409, retry=True)
        return await real_submit(message, account_id)

    monkeypatch.setattr(s.gateway, "submit", busy_once)
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, resend_interval_s=0.05, reply_timeout_s=10)
        await fake.push(c2c_event(message_id="qq-busy", openid=OPENID, content="等一下"))
        sends = await fake.wait_for_sends(1)
        assert sends[0]["content"] == "partial:等一下"
        assert attempts["count"] >= 2
        assert len(s.model.calls) == 1


async def test_a_terminal_rejection_is_not_retried(setup, monkeypatch):
    """The complement: a non-retryable code is terminal and is recorded."""
    s = setup
    calls = {"count": 0}

    async def denied(message, account_id):
        calls["count"] += 1
        raise GatewayError("binding_not_allowed", 403)

    monkeypatch.setattr(s.gateway, "submit", denied)
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, resend_interval_s=0.05, reply_timeout_s=5)
        await fake.push(c2c_event(message_id="qq-denied", openid=OPENID, content="hi"))
        await _wait_for(lambda: s.adapter.status()["unanswered_messages"] == 1, 5)
        assert calls["count"] == 1  # no retry loop on a terminal code
        assert fake.sent == []
        assert s.adapter.status()["error"] == "binding_not_allowed"


async def test_backpressure_that_outlasts_the_deadline_is_not_a_failure(setup, monkeypatch):
    """Backpressure past the deadline is "still busy", not "she failed to answer".

    `conversation_busy` means the previous turn on this route is still running.
    The adapter retries inside its deadline, and `_answer` then gives up and
    returns None -- which the caller records as `unanswered_messages += 1` with
    `last_error` set to the backpressure code.

    That conflates two different things for whoever reads the status surface:
    a terminal rejection (the platform refused; nothing is coming) and running
    out of patience (the turn is still going; a reply may still arrive). The
    message is not lost -- QQ re-pushes it -- but reporting it as a failure is
    wrong, and `last_error` is the field the settings panel shows.
    """
    s = setup

    async def always_busy(message, account_id):
        raise GatewayError("conversation_busy", 409, retry=True)

    monkeypatch.setattr(s.gateway, "submit", always_busy)
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, resend_interval_s=0.05, reply_timeout_s=0.3)
        await fake.push(c2c_event(message_id="qq-busy-out", openid=OPENID, content="在吗"))
        await _wait_for(lambda: s.adapter.status()["unanswered_messages"] == 1, 5)

        status = s.adapter.status()
        assert fake.sent == []
        assert status["error"] != "conversation_busy", (
            "backpressure outlasting the deadline is not a failure: the turn is "
            "still running, and reporting it as an error misreads to the user"
        )


async def test_an_unacknowledged_heartbeat_drops_a_half_dead_connection(setup):
    """A socket that stops answering must not stay "connected" forever.

    `_heartbeat_loop` sends unconditionally and `_receive_loop` ignores
    `OP_HEARTBEAT_ACK`, so nothing ever checked that the platform is still
    answering. When a connection dies in a way the OS does not report (NAT
    timeout, partition, a silently wedged peer) the socket stays open, the
    heartbeats go into the void, and the adapter keeps reporting
    `connected: true` while receiving nothing.

    For the person on QQ that is the worst outcome: she looks online, and
    their messages go nowhere until something else happens to break the socket.
    """
    s = setup
    async with QqFakeServer(heartbeat_interval_ms=50) as fake:
        fake.ack_heartbeats = False
        await _attach_live(s, fake)
        assert s.adapter.status()["connected"] is True

        # The server sends events but never answers a heartbeat. The adapter
        # must give up on this session and reconnect on its own.
        await _wait_for(lambda: fake.connections >= 2, 5)
        assert len(fake.heartbeat_frames) >= 1, "the adapter should have tried"
        # Poll for the new session being up. `connections` counts accepted
        # sockets, which happens *before* Hello/identify, so asserting
        # `connected` right after it is a race -- it lost once under load.
        await _wait_for(lambda: s.adapter.status()["connected"] is True, 5)


async def test_the_adapter_answers_a_server_requested_heartbeat(setup):
    """`op=1` from the server means "send a heartbeat now".

    This exit was never walked: the fake server only ever *received* heartbeats,
    never asked for one, so nothing proved the adapter answers a request.
    """
    s = setup
    # A long *periodic* interval, so any heartbeat the adapter sends in the
    # window must be an answer to the request rather than its own timer.
    async with QqFakeServer(heartbeat_interval_ms=60_000) as fake:
        fake.ask_heartbeat_every_s = 0.01
        await _attach_live(s, fake)
        await _wait_for(lambda: len(fake.heartbeat_frames) >= 1, 5)


async def test_a_server_requested_heartbeat_does_not_count_as_an_ack(setup):
    """Asking us to heartbeat is not the same as answering ours.

    `op=1` is used two ways (our timer, and the server demanding one) and both
    are answered with the same `op=11`, so an ACK for a *requested* heartbeat
    could satisfy the wait for a *periodic* one and hold a dead connection open.
    A server that keeps asking but never answers must still be given up on.

    This is the check on the check from the previous fix.
    """
    s = setup
    async with QqFakeServer(heartbeat_interval_ms=50) as fake:
        fake.ack_heartbeats = False
        fake.ask_heartbeat_every_s = 0.01
        await _attach_live(s, fake)
        await _wait_for(lambda: fake.connections >= 2, 5)
        await _wait_for(lambda: s.adapter.status()["connected"] is True, 5)


async def test_reply_is_split_at_the_platform_limit(setup):
    s = setup
    s.model.reply = "字" * 3500  # over MAX_QQ_TEXT_CHARS (1500) -> 3 parts
    expected = "partial:" + s.model.reply
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-long", openid=OPENID, content="长话"))
        sends = await fake.wait_for_sends(3)
        assert [send["msg_seq"] for send in sends] == [1, 2, 3]
        assert "".join(send["content"] for send in sends) == expected
        assert all(len(send["content"]) <= 1500 for send in sends)


async def test_reply_shards_never_split_a_surrogate_pair(setup):
    """Emoji must survive sharding whole.

    Kept under the passive-reply cap on purpose: this case is about UTF-16
    boundaries, so the reply must actually be delivered in full for the
    round-trip comparison to mean anything (the cap itself is covered
    separately). A family emoji is many code points with astral characters on
    both sides, so a naive code-unit split lands mid-surrogate.
    """
    s = setup
    s.model.reply = "👨‍👩‍👧‍👦" * 90
    expected = "partial:" + s.model.reply
    total_shards = len(split_reply(expected))
    assert total_shards <= MAX_PASSIVE_REPLIES_C2C  # nothing is dropped below
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-emoji", openid=OPENID, content="emoji"))
        sends = await fake.wait_for_sends(total_shards)
        assert len(sends) == len(fake.sent) == total_shards
        assert "".join(send["content"] for send in fake.sent) == expected
        assert s.adapter.status()["truncated_messages"] == 0
        # Every shard survives a UTF-8 → UTF-16 round trip, i.e. no lone
        # surrogate and no replacement character.
        for send in fake.sent:
            assert send["content"].encode("utf-8").decode("utf-8") == send["content"]
            assert "\ufffd" not in send["content"]
            assert not _has_lone_surrogate(send["content"])


async def test_close_cancels_an_inflight_core_run(setup):
    """Shutdown must not leave an unclaimed run behind (``cancel()`` reuse)."""
    s = setup
    s.model.release.clear()
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, reply_timeout_s=30)
        await fake.push(c2c_event(message_id="qq-inflight", openid=OPENID, content="慢慢答"))
        await asyncio.wait_for(s.model.ready.wait(), 5)
        assert s.gateway.status()["inflight"] == 1
        await s.adapter.close()
        assert s.adapter.status()["connected"] is False
        assert s.gateway.status()["inflight"] == 0
        # The run was actually cancelled, not abandoned mid-flight.
        route = route_key(
            IncomingMessage(
                channel="qq",
                sender_id=OPENID,
                conversation_key=OPENID,
                message_id="qq-inflight",
                text="慢慢答",
            ),
            APP_ID,
        )
        row = await s.gateway.store.get(route, "qq-inflight")
        assert row["status"] in {"cancelled", "interrupted"}


async def test_gateway_close_closes_its_adapters(setup):
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.wait_for_connection()
        await s.gateway.close()
        assert s.adapter.status()["connected"] is False
        assert s.adapter._task is None


async def test_adapter_works_without_the_loopback_listener(setup):
    """The whole point of §2.2: no HTTP listener, no loopback token needed."""
    s = setup
    assert s.gateway.port is None and s.gateway.state == "disabled"
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        await fake.push(c2c_event(message_id="qq-no-listener", openid=OPENID, content="没有监听器"))
        sends = await fake.wait_for_sends(1)
        assert sends[0]["content"] == "partial:没有监听器"


async def test_unavailable_storage_is_reported_not_hidden(setup):
    """Credentials cannot make an adapter work when Core itself is unavailable."""
    s = setup
    ctx = SimpleNamespace(token=SHELL_TOKEN, runs=None, conversations=None)
    gateway = LocalChannelGateway(ctx, s.engine, GatewayConfig(), qq_config=qq_config())
    await gateway.start()
    try:
        adapter = gateway.adapters["qq"]
        await asyncio.sleep(0.05)
        assert adapter.status()["error"] == "core_unavailable"
        assert adapter.status()["attempts"] == 0
    finally:
        await gateway.close()


async def test_submit_reports_unavailable_before_storage_is_ready(setup):
    s = setup
    message = IncomingMessage(
        channel="qq", sender_id=OPENID, conversation_key=OPENID, message_id="m", text="hi"
    )
    ctx = SimpleNamespace(token=SHELL_TOKEN, runs=s.runs, conversations=s.store)
    gateway = LocalChannelGateway(ctx, s.engine, GatewayConfig())
    with pytest.raises(GatewayError):
        await gateway.submit(message, APP_ID)


async def test_config_from_env_reads_the_provider_config_file(tmp_path, monkeypatch):
    """Same precedence as every other provider: env > the local config file."""
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("SORA_QQ_APP_ID", raising=False)
    monkeypatch.delenv("SORA_QQ_APP_SECRET", raising=False)
    monkeypatch.delenv("SORA_QQ_ALLOWED_SENDERS", raising=False)
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "provider-env.json").write_text(
        json.dumps(
            {
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_SANDBOX": "true",
            }
        ),
        encoding="utf-8",
    )
    config = QqBotConfig.from_env(environ={})
    assert config.enabled and config.allowed_senders == (OPENID,)
    assert config.sandbox and config.api_base == "https://sandbox.api.sgroup.qq.com"
    # A malformed allowlist file fails closed rather than connecting to nobody.
    (config_dir / "provider-env.json").write_text(
        json.dumps({"SORA_QQ_APP_ID": APP_ID, "SORA_QQ_APP_SECRET": APP_SECRET,
                    "SORA_QQ_ALLOWED_SENDERS": "{not-a-list}"}),
        encoding="utf-8",
    )
    assert QqBotConfig.from_env(environ={}).error == "invalid_allowlist"


@pytest.mark.parametrize(
    "change,code",
    [
        ({"SORA_QQ_APP_ID": ""}, None),
        ({"SORA_QQ_APP_ID": "id", "SORA_QQ_APP_SECRET": "s", "SORA_QQ_API_BASE": "ftp://x"},
         "invalid_api_base"),
        ({"SORA_QQ_APP_ID": "id", "SORA_QQ_APP_SECRET": "s",
          "SORA_QQ_ALLOWED_SENDERS": "[]"}, "invalid_allowlist"),
        ({"SORA_QQ_APP_ID": "id", "SORA_QQ_APP_SECRET": "s",
          "SORA_QQ_ALLOWED_SENDERS": '["*"]'}, "invalid_allowlist"),
        ({"SORA_QQ_APP_SECRET": "s"}, "invalid_credentials"),
    ],
)
def test_config_fails_closed(change, code):
    config = QqBotConfig.from_env(environ=change)
    assert config.error == code and not config.enabled


def test_plaintext_http_to_a_remote_host_is_refused():
    """An http:// base would put the bearer token of every send on the wire."""
    config = QqBotConfig.from_env(
        environ={
            "SORA_QQ_APP_ID": APP_ID,
            "SORA_QQ_APP_SECRET": APP_SECRET,
            "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
            "SORA_QQ_API_BASE": "http://api.sgroup.qq.com",
        }
    )
    assert config.error == "invalid_api_base"
    # Loopback stays allowed: the whole suite runs against the fake server.
    loopback = QqBotConfig.from_env(
        environ={
            "SORA_QQ_APP_ID": APP_ID,
            "SORA_QQ_APP_SECRET": APP_SECRET,
            "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
            "SORA_QQ_API_BASE": "http://127.0.0.1:1234",
        }
    )
    assert loopback.enabled and loopback.api_base == "http://127.0.0.1:1234"


def test_a_malformed_api_base_is_an_error_not_a_startup_crash():
    """Malformed bracketed netlocs must fail closed, not raise.

    ``urlsplit`` raises ``ValueError`` on these. This config is read during Core
    startup, so an escaping error aborts the process instead of reporting
    ``invalid_api_base`` and leaving the adapter disabled -- the opposite of the
    fail-closed contract. Found by an independent verifier against a real Core
    start (exit 1); the fix wraps the parse, not just the ``.hostname`` read.
    """
    for bad in (
        "http://[::1].evil.com",
        "http://[::1]evil.com",
        "http://[::1",
        "http://[]",
        "http://[zzzz]",
        "https://[::1].evil.com",
    ):
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_API_BASE": bad,
            }
        )
        assert config.error == "invalid_api_base", bad
        assert not config.enabled, bad


def test_a_legitimate_ipv6_api_base_still_connects():
    """The crash fix must not reject brackets outright: valid IPv6 is fine."""
    for good in ("http://[::1]:8080", "https://[2001:db8::1]"):
        config = QqBotConfig.from_env(
            environ={
                "SORA_QQ_APP_ID": APP_ID,
                "SORA_QQ_APP_SECRET": APP_SECRET,
                "SORA_QQ_ALLOWED_SENDERS": json.dumps([OPENID]),
                "SORA_QQ_API_BASE": good,
            }
        )
        assert config.enabled and config.error is None, good


def test_senders_default_to_the_qq_bindings():
    bindings = (Binding(channel="qq", account_id=APP_ID, sender_id=OPENID),)
    config = QqBotConfig.from_env(
        environ={"SORA_QQ_APP_ID": APP_ID, "SORA_QQ_APP_SECRET": APP_SECRET},
        bindings=bindings,
    )
    assert config.enabled and config.allowed_senders == (OPENID,)
    assert config.allows(OPENID) and not config.allows("someone-else")


def test_status_payload_shape_is_stable():
    gateway = LocalChannelGateway(SimpleNamespace(token="t"), None, GatewayConfig())
    assert gateway.status()["adapters"] == {}
    assert set(gateway.status()["native_adapters"]) == set()


async def test_gateway_status_exposes_adapter_state_to_the_shell(setup):
    """`ChannelsPanel.vue` reads exactly these keys; keep them present."""
    s = setup
    async with QqFakeServer() as fake:
        await _attach_live(s, fake)
        status = s.gateway.status()
        assert status["native_adapters"] == ["qq"]
        adapter = status["adapters"]["qq"]
        for key in ("state", "connected", "error", "accepted_messages", "sent_messages"):
            assert key in adapter
        # The shell renders a row from these two transitions: enabled but not
        # connected, then connected.
        assert adapter["state"] == "connected" and adapter["connected"] is True
        await fake.drop_sessions()
        await _wait_for(lambda: s.adapter.status()["connected"] is False, 5)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _has_lone_surrogate(text: str) -> bool:
    """True when a shard carries an unpaired UTF-16 code unit (broken emoji)."""
    encoded = text.encode("utf-16-le", errors="surrogatepass")
    units = [int.from_bytes(encoded[i : i + 2], "little") for i in range(0, len(encoded), 2)]
    index = 0
    while index < len(units):
        unit = units[index]
        if 0xD800 <= unit <= 0xDBFF:
            if index + 1 >= len(units) or not 0xDC00 <= units[index + 1] <= 0xDFFF:
                return True
            index += 2
            continue
        if 0xDC00 <= unit <= 0xDFFF:
            return True
        index += 1
    return False


async def _attach(s: SimpleNamespace, fake: QqFakeServer, **kwargs) -> QqBotAdapter:
    """Register the fixture's adapter, point it at the fake service, start it.

    Registration goes through the gateway (the same object the gateway closes),
    and ``gateway.start()`` is re-entrant by design: an adapter added after the
    first call still needs the shared claim tables prepared before it can
    submit. That is also how a platform registered at runtime would be wired.
    Does **not** wait for the session: a case whose credentials the fake
    rejects must be able to observe the failure.
    """
    adapter = QqBotAdapter(
        s.gateway,
        # Both bases are set explicitly: the token host and the business host
        # are separate servers in the fake, exactly as they are upstream. If the
        # adapter ever sends the token call to ``api_base`` again, the fake's
        # misroute counter catches it instead of the test passing by accident.
        qq_config(api_base=fake.rest_base, token_base=fake.token_base, enabled=True),
        **kwargs,
    )
    s.gateway.adapters["qq"] = adapter
    s.adapter = adapter
    await s.gateway.start()
    return adapter


async def _attach_live(s: SimpleNamespace, fake: QqFakeServer, **kwargs) -> QqBotAdapter:
    """``_attach`` plus "the session is up", for every case that pushes events."""
    adapter = await _attach(s, fake, **kwargs)
    await fake.wait_for_connection()
    await fake.wait_for_identify()
    return adapter


async def _attach_config(s: SimpleNamespace, config: QqBotConfig, **kwargs) -> QqBotAdapter:
    """Register an adapter built from an already-resolved ``QqBotConfig``.

    For cases that care about how ``from_env`` resolved the pairing window
    rather than about the fixture's default credentials.
    """
    adapter = QqBotAdapter(s.gateway, config, **kwargs)
    s.gateway.adapters["qq"] = adapter
    s.adapter = adapter
    await s.gateway.start()
    return adapter


async def _wait_for(predicate, timeout: float) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() >= deadline:
            raise AssertionError("condition not met before the deadline")
        await asyncio.sleep(0.02)

async def test_a_parked_reply_reaches_the_person_when_the_event_is_pushed_again(
    setup, monkeypatch
) -> None:
    """P-331: does the line she said while parked ever reach the person?

    Before P-315 the gateway row stayed `deferred` with `run_id=None` forever, so
    every resubmit answered 202 and this adapter's window always expired: the late
    reply was unreachable, and a QQ user simply never got the answer to a message she
    had deliberately kept (`deferred-reply-20261015.md` §known-limits).

    P-315 closed the link. Its store-level test and the HTTP test added in P-327 prove
    that the row becomes collectable; THIS is the user-visible half, on the only real
    channel -- and it has two beats, both of which matter:

      1. parked: the adapter runs out of patience, sends nothing, and records
         `unanswered_messages` (it must NOT remember the key -- remembering a reply
         nobody saw is how the message would be lost for good);
      2. the platform re-pushes the same event: this time Core has the answer, so the
         bubble goes out.

    Step 2 is the one nobody had tested. "QQ re-pushes it" was asserted in prose in
    `test_backpressure_that_outlasts_the_deadline_is_not_a_failure`, never measured.
    """

    s = setup
    # A FLAG, not a call count: the adapter retries every 0.05 s inside a 0.2 s
    # window, so "answer on the second call" would answer the first push rather than
    # modelling a park at all (measured: that version fails with zero unanswered).
    # The park lasts until SHE answers, which is what the flag models.
    answered = {"now": False}

    async def parked_then_answered(message, account_id):
        if not answered["now"]:
            return ({"status": "pending", "duplicate": False}, 202)
        # She is around again: the same request now carries the reply it produced.
        return ({"status": "completed", "duplicate": True, "reply_text": "我在"}, 200)

    monkeypatch.setattr(s.gateway, "submit", parked_then_answered)
    async with QqFakeServer() as fake:
        await _attach_live(s, fake, resend_interval_s=0.05, reply_timeout_s=0.2)
        event = c2c_event(message_id="qq-parked-1", openid=OPENID, content="在吗")
        await fake.push(event, seq=1)

        # Beat 1: parked, patience ran out, nothing sent.
        await _wait_for(lambda: s.adapter.status()["unanswered_messages"] == 1, 5)
        assert fake.sent == [], "a parked message has no answer to send yet"

        # Beat 2: she answered, and the platform re-pushes the same event.
        answered["now"] = True
        await fake.push(event, seq=1)
        sends = await fake.wait_for_sends(1, timeout=10)
        assert sends[0]["content"] == "我在"


# ---------------------------------------------------------------------------
# G7 -- viewer identification: only a genuinely accepted message is counted.
# ---------------------------------------------------------------------------


async def _settle_viewer_notes(adapter: QqBotAdapter) -> None:
    pending = list(adapter._viewer_tasks)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


async def test_an_accepted_qq_message_records_the_viewer(setup) -> None:
    s = setup
    viewers = ViewerRegistry(s.engine, enabled=True)
    await viewers.ensure_schema()
    s.ctx.viewers = viewers
    async with QqFakeServer() as fake:
        adapter = await _attach_live(s, fake)
        event = c2c_event(message_id="qq-viewer-1", openid=OPENID, content="你好")
        await fake.push(event, seq=1)
        await fake.wait_for_sends(1)
        await _settle_viewer_notes(adapter)
        viewer = await viewers.known(platform="qq", sender=OPENID)
        assert viewer is not None
        assert viewer.seen_count == 1
        # 平台重推同一条事件：判重挡下，「来过几次」不上去。
        await fake.push(event, seq=1)
        await _wait_for(lambda: adapter.duplicate_messages >= 1, 10)
        await _settle_viewer_notes(adapter)
        viewer = await viewers.known(platform="qq", sender=OPENID)
        assert viewer is not None
        assert viewer.seen_count == 1


async def test_an_unauthorized_qq_sender_is_not_recorded(setup) -> None:
    s = setup
    viewers = ViewerRegistry(s.engine, enabled=True)
    await viewers.ensure_schema()
    s.ctx.viewers = viewers
    async with QqFakeServer() as fake:
        adapter = await _attach_live(s, fake)
        await fake.push(
            c2c_event(message_id="qq-viewer-2", openid="stranger-openid", content="你好"),
            seq=1,
        )
        await _wait_for(lambda: adapter.rejected_messages >= 1, 10)
        await _settle_viewer_notes(adapter)
        assert await viewers.known(platform="qq", sender="stranger-openid") is None
        async with s.engine.connect() as conn:
            rows = (
                await conn.execute(text("SELECT COUNT(*) FROM audience_identities"))
            ).scalar_one()
        assert rows == 0


async def test_a_disabled_registry_writes_nothing_on_qq(setup) -> None:
    s = setup
    viewers = ViewerRegistry(s.engine, enabled=False)
    await viewers.ensure_schema()
    s.ctx.viewers = viewers
    async with QqFakeServer() as fake:
        adapter = await _attach_live(s, fake)
        await fake.push(
            c2c_event(message_id="qq-viewer-3", openid=OPENID, content="你好"), seq=1
        )
        await fake.wait_for_sends(1)
        await _settle_viewer_notes(adapter)
        assert await viewers.count(platform="qq") == 0
        async with s.engine.connect() as conn:
            rows = (
                await conn.execute(text("SELECT COUNT(*) FROM audience_identities"))
            ).scalar_one()
        assert rows == 0
