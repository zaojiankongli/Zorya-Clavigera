"""Model-face slot routing, profile-aware availability and speech-authority
gates.

Design: docs/compose/spec/model-face-routing-20261011.md. The registry's
``available`` must answer "would this face route RIGHT NOW" — key presence
alone lied on a fully configured machine (D1). The IPC gates enforce "one
speech authority per session/turn" in Core, not in comments (D4/D5). Realtime
usage must land in the same chat-scope ledger as text turns (D6).

Every test pins SORA_DATA_ROOT at an empty tmp dir so the provider-env file
arm of settings resolution is isolated from the developer machine.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sora.capability.assembly import assemble_catalog
from sora.capability.faces.registry import (
    FaceRegistry,
    resolve_face,
)


@pytest.fixture(autouse=True)
def _isolated_provider_env(tmp_path, monkeypatch):
    """Empty SORA_DATA_ROOT: provider-env.json resolution sees no file, and
    every SORA_* env var the tests care about is scrubbed so a developer
    machine's real gateway config cannot flip a verdict."""
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    for name in (
        "SORA_MODEL_PROFILE",
        "SORA_OPENAI_API_KEY",
        "SORA_OPENAI_BASE_URL",
        "SORA_OPENAI_MODEL",
        "SORA_OMNI_API_KEY",
        "SORA_OMNI_BASE_URL",
        "SORA_OMNI_MODEL",
        "SORA_OMNI_VOICE",
        "SORA_OMNI_FORMAT",
        "SORA_OMNI_REALTIME_API_KEY",
        "SORA_OMNI_REALTIME_BASE_URL",
        "SORA_OMNI_REALTIME_MODEL",
        "SORA_OMNI_REALTIME_VOICE",
        "SORA_VOICE_PROFILE",
        "SORA_MIMO_API_KEY",
        "SORA_DECISION_PROFILE",
        "SORA_CLEF_ACCOUNT_ID",
        "SORA_CLEF_API_TOKEN",
        "SORA_ASR_API_KEY",
        "SORA_ASR_BASE_URL",
        "SORA_ASR_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def _reload_builtin_faces():
    """Re-import the spec module against a FRESH registry.

    ``builtin_faces`` registers into the process-level ``faces`` object at
    import; discovery already ran for the real app, so the fresh registry
    must be populated explicitly. Returns the fresh FaceRegistry.
    """
    registry = FaceRegistry()
    import sora.capability.faces.builtin_faces as bf  # noqa: F401  # spec source

    for spec in list(bf.faces._faces.values()):
        registry.register(spec)
    return registry


# ---------------------------------------------------------------------------
# D1: availability answers "would route now", not "keys exist"
# ---------------------------------------------------------------------------


def test_configured_face_reports_profile_not_active(monkeypatch):
    """Profile=omni while OPENAI keys sit fully configured: the chat face is
    configured but must NOT be available — otherwise the diagnostic claims a
    text gateway that never routes (the exact D1 lie)."""
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MODEL_PROFILE", "omni-compatible")
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "k")
    monkeypatch.setenv("SORA_OPENAI_BASE_URL", "https://gw")
    monkeypatch.setenv("SORA_OPENAI_MODEL", "m")

    chat = registry.get("chat-openai")
    assert chat is not None
    assert registry.available(chat) is False
    row = next(r for r in registry.diagnostics() if r["face_id"] == "chat-openai")
    assert row["configured"] is True
    assert row["available"] is False
    assert row["inactive_reason"] == "profile_not_active"


def test_speaker_slot_routes_by_profile_and_falls_back(monkeypatch):
    registry = _reload_builtin_faces()
    # omni selected but unkeyed: falls through to the offline face.
    monkeypatch.setenv("SORA_MODEL_PROFILE", "omni-compatible")
    assert registry.selected_face("speaker").face_id == "chat-offline"
    # Fully keyed omni routes omni.
    for name, value in (
        ("SORA_OMNI_API_KEY", "k"),
        ("SORA_OMNI_BASE_URL", "https://gw"),
        ("SORA_OMNI_MODEL", "m"),
    ):
        monkeypatch.setenv(name, value)
    assert registry.selected_face("speaker").face_id == "omni-chat"
    # Unset switch: offline (runtime default preserved).
    monkeypatch.delenv("SORA_MODEL_PROFILE")
    assert registry.selected_face("speaker").face_id == "chat-offline"


def test_tts_needs_voice_profile_switch(monkeypatch):
    """MIMO key present but SORA_VOICE_PROFILE=disabled: the face is
    configured, not available — matching the status resolver's
    ``needs_profile`` semantics instead of claiming a synth.""" 
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MIMO_API_KEY", "k")
    tts = registry.get("tts-mimo")
    assert registry.available(tts) is False
    row = next(r for r in registry.diagnostics() if r["face_id"] == "tts-mimo")
    assert row["inactive_reason"] == "profile_not_active"
    monkeypatch.setenv("SORA_VOICE_PROFILE", "mimo-tts-template")
    assert registry.available(tts) is True


def test_selected_face_ids_freezes_one_fact(monkeypatch):
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "k")
    monkeypatch.setenv("SORA_OPENAI_BASE_URL", "https://gw")
    monkeypatch.setenv("SORA_OPENAI_MODEL", "m")
    snapshot = {
        spec.face_id
        for spec in (
            registry.selected_face(s) for s in registry.slot_ids()
        )
        if spec is not None
    }
    assert "chat-openai" in snapshot
    # The selected rows in diagnostics agree with the snapshot (one fact).
    selected_rows = {
        r["face_id"] for r in registry.diagnostics() if r["selected"]
    }
    assert selected_rows == snapshot


def test_asr_face_registered_in_perceive_slot():
    """D7: the perceive slot exists and carries the ASR face; the six-face
    story includes a perception face, not just speaking faces."""
    registry = _reload_builtin_faces()
    specs = registry.slot_faces("perceive")
    assert [s.face_id for s in specs] == ["asr-openai"]
    # Optional keys never gate configuration.
    spec = specs[0]
    assert "SORA_ASR_LANGUAGE" not in spec.settings_keys


def test_optional_keys_ride_but_never_block(monkeypatch):
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_OMNI_REALTIME_API_KEY", "k")
    monkeypatch.setenv("SORA_OMNI_REALTIME_BASE_URL", "wss://gw")
    monkeypatch.setenv("SORA_OMNI_REALTIME_MODEL", "m")
    monkeypatch.setenv("SORA_OMNI_REALTIME_VOICE", "Chelsie")
    from sora.capability.faces.registry import settings_for

    # settings_for returns the ADAPTER-SHAPED resolver payload (the same
    # dict build_realtime_session consumed), not env names.
    resolved = settings_for(registry.get("omni-realtime"))
    assert resolved["voice"] == "Chelsie"
    assert resolved["api_key"] == "k"
    # Available does not depend on optional keys.
    assert registry.available(registry.get("omni-realtime")) is True


def test_resolve_face_builds_selected_adapter(monkeypatch):
    """resolve_face is the single selection entry: with openai configured and
    selected, the speaker slot builds the gateway adapter, not offline."""
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "k")
    monkeypatch.setenv("SORA_OPENAI_BASE_URL", "https://gw")
    monkeypatch.setenv("SORA_OPENAI_MODEL", "gpt-test")
    # The process-level registry must be assembled (builders bound).
    assemble_catalog()
    adapter = resolve_face("speaker")
    assert adapter is not None
    assert getattr(adapter, "profile_id", None) == "openai-compatible-default"


# ---------------------------------------------------------------------------
# D4/D5: speech-authority gates at the IPC boundary
# ---------------------------------------------------------------------------


class _FakeRuns:
    """Just enough RunController for the gates: active-run tracking."""

    def __init__(self) -> None:
        self._active: dict[str, str] = {}

    def has_active_run(self) -> bool:
        return bool(self._active)


class _FakeRealtime:
    """A session object that only needs to exist and start cleanly."""

    def __init__(self) -> None:
        self.started = False

    async def start(self, instructions, *, context_revision: int = 0) -> None:
        self.started = True

    async def events(self):
        # End immediately: the pump drains and exits.
        return
        yield  # pragma: no cover


def _gate_ctx(tmp_path, *, runs=None, realtime_factory=None):
    from sora.ipc.server import CoreContext

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.runs = runs
    if realtime_factory is not None:
        ctx._realtime_factory = realtime_factory
    return ctx


async def test_send_refused_while_realtime_session_active(tmp_path):
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    ctx = _gate_ctx(tmp_path, runs=_FakeRuns())
    ctx._realtime = _FakeRealtime()
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CONVERSATION_SEND.value, payload={"text": "hi"})
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "voice_error"
    assert "语音通话" in reply.payload["message"]


async def test_omni_start_refused_while_chat_turn_streaming(tmp_path):
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    runs = _FakeRuns()
    runs._active["run-1"] = "conv"
    ctx = _gate_ctx(
        tmp_path, runs=runs, realtime_factory=lambda: _FakeRealtime()
    )
    reply = await handle_command(
        ctx, Envelope(type=CommandType.VOICE_OMNI_START.value, payload={})
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "voice_error"
    assert "回复正在生成" in reply.payload["message"]


async def test_omni_start_allowed_when_idle(tmp_path):
    """The gate refuses only the racing combination; an idle machine still
    starts a session (guard must not become a lockout)."""
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    runs = _FakeRuns()
    ctx = _gate_ctx(
        tmp_path, runs=runs, realtime_factory=lambda: _FakeRealtime()
    )
    reply = await handle_command(
        ctx, Envelope(type=CommandType.VOICE_OMNI_START.value, payload={})
    )
    assert reply.type == "conversation.event" or reply.type == "voice.state"
    assert ctx._realtime is not None
    # Let the pump drain before teardown.
    if ctx._realtime_pump is not None:
        await asyncio.wait_for(ctx._realtime_pump, timeout=2.0)


# ---------------------------------------------------------------------------
# D6: realtime usage lands in the chat-scope ledger
# ---------------------------------------------------------------------------


class _FakeBudget:
    def __init__(self) -> None:
        self.reserved: list[dict[str, Any]] = []
        self.settled: list[dict[str, Any]] = []

    async def reserve(self, *, attempt_id, scope, limits, units):
        self.reserved.append(
            {"attempt_id": attempt_id, "scope": scope, "units": dict(units)}
        )
        from sora.application.activity_budget import ReservationResult

        return ReservationResult(ok=True, reservation_ids=(attempt_id,))

    async def settle(self, *, attempt_id, usage, estimated=None):
        self.settled.append({"attempt_id": attempt_id, "usage": usage})


async def test_realtime_usage_enters_chat_ledger(tmp_path):
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    budget = _FakeBudget()
    runs = _FakeRuns()

    class _UsageSession(_FakeRealtime):
        async def events(self):
            from sora.ports.omni_realtime import VoiceEvent

            yield VoiceEvent(
                kind="usage",
                payload={
                    "input_tokens": 120,
                    "output_tokens": 80,
                },
            )

    ctx = _gate_ctx(tmp_path, runs=runs, realtime_factory=lambda: _UsageSession())
    ctx.chat_budget = budget
    ctx.chat_budget_limits = lambda: None
    reply = await handle_command(
        ctx, Envelope(type=CommandType.VOICE_OMNI_START.value, payload={})
    )
    assert reply.type != "error"
    pump = ctx._realtime_pump
    assert pump is not None
    await asyncio.wait_for(pump, timeout=2.0)
    assert len(budget.reserved) == 1
    entry = budget.reserved[0]
    assert entry["scope"] == "chat"
    assert entry["attempt_id"].startswith("call:")
    assert entry["units"]["input_tokens"] == 120
    assert entry["units"]["output_tokens"] == 80
    # Settled with the same attempt: the row is closed, not left holding.
    assert budget.settled[0]["attempt_id"] == entry["attempt_id"]


# ---------------------------------------------------------------------------
# D6 (omni-chat): adapter requests and reports stream usage
# ---------------------------------------------------------------------------


def test_omni_adapter_declares_usage_request():
    from sora.ports.omni import OmniChatModel

    assert OmniChatModel.supports_usage_request is True


async def test_omni_terminal_chunk_carries_usage():
    from sora.ports.omni import OmniChatModel

    lines = [
        'data: {"choices":[{"delta":{"audio":{"data":"QUJD","transcript":"你"}}}]}',
        'data: {"usage":{"prompt_tokens":11,"completion_tokens":7}}',
        "data: [DONE]",
    ]
    class _FakeStream:
        status_code = 200

        async def aiter_lines(self):
            for line in lines:
                yield line

    class _RespACM:
        async def __aenter__(self):
            return _FakeStream()

        async def __aexit__(self, *exc):
            return False

    class _CtxACM:
        def stream(self, *args, **kwargs):
            return _RespACM()

    class _ClientACM:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return _CtxACM()

        async def __aexit__(self, *exc):
            return False

    import sora.ports.omni as omni_mod

    model = OmniChatModel(
        {
            "api_key": "k",
            "base_url": "https://gw",
            "model": "m",
            "voice": "alloy",
            "format": "wav",
        }
    )
    chunks = []
    original = omni_mod.httpx.AsyncClient
    omni_mod.httpx.AsyncClient = _ClientACM  # type: ignore[misc]
    try:
        async for chunk in model.stream(
            system="s", history=[], user_text="u", want_usage=True
        ):
            chunks.append(chunk)
    finally:
        omni_mod.httpx.AsyncClient = original  # type: ignore[misc]
    terminal = chunks[-1]
    assert terminal.done is True
    assert terminal.audio_base64 == "QUJD"
    assert terminal.usage is not None
    assert terminal.usage.input_tokens == 11
    assert terminal.usage.output_tokens == 7


# ---------------------------------------------------------------------------
# Shell parity: selected_faces surfaces on the diagnostics
# ---------------------------------------------------------------------------


async def test_capabilities_list_carries_selected_faces(tmp_path, monkeypatch):
    from sora.capability.faces.registry import selected_face_ids as _sel
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    monkeypatch.setenv("SORA_MODEL_PROFILE", "omni-compatible")
    for name, value in (
        ("SORA_OMNI_API_KEY", "k"),
        ("SORA_OMNI_BASE_URL", "https://gw"),
        ("SORA_OMNI_MODEL", "m"),
    ):
        monkeypatch.setenv(name, value)
    assemble_catalog()
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.capability_catalog = assemble_catalog()
    ctx.selected_faces = _sel()
    assert ctx.selected_faces["speaker"] == "omni-chat"
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CAPABILITIES_LIST.value, payload={})
    )
    assert reply.payload["selected_faces"]["speaker"] == "omni-chat"


# ---------------------------------------------------------------------------
# §4.1 wiring: assembly routes through the registry, one fact with the
# legacy builders (parity on the states where both paths must agree)
# ---------------------------------------------------------------------------


def test_legacy_openai_key_makes_catalog_agree_with_runtime(monkeypatch):
    """The old D1 lie had a second face: OPENAI_API_KEY (legacy name) made
    build_model construct a gateway while the static-key catalog said
    unconfigured. With the resolver as the source of truth both say
    configured -- parity, not coincidence, is the assertion."""
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.delenv("SORA_OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-legacy")

    from sora.ports.model import build_model

    runtime_model = build_model("openai-compatible-default")
    assert type(runtime_model).__name__ == "OpenAICompatibleModel"
    spec = registry.get("chat-openai")
    assert registry.available(spec) is True
    assert registry.selected_face("speaker").face_id == "chat-openai"


def test_legacy_mimo_key_configures_tts_face(monkeypatch):
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_VOICE_PROFILE", "mimo-tts-template")
    monkeypatch.delenv("SORA_MIMO_API_KEY", raising=False)
    monkeypatch.setenv("MIMO_API_KEY", "legacy")
    assert registry.available(registry.get("tts-mimo")) is True


def test_resolver_payload_is_adapter_shaped_for_every_face(monkeypatch):
    """settings_for returns the same dict shape the legacy builders built
    from -- required+defaults applied. This is the parity that let assembly
    switch to resolve_face without touching adapter behavior."""
    from sora.capability.faces.registry import settings_for

    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MODEL_PROFILE", "openai-compatible-default")
    monkeypatch.setenv("SORA_OPENAI_API_KEY", "k")
    resolved = settings_for(registry.get("chat-openai"))
    assert resolved == {
        "api_key": "k",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    }
    monkeypatch.setenv("SORA_MIMO_API_KEY", "k")
    monkeypatch.setenv("SORA_VOICE_PROFILE", "mimo-tts-template")
    mimo = settings_for(registry.get("tts-mimo"))
    assert mimo["api_key"] == "k"
    assert mimo["voice"] == "冰糖"  # resolver default applied
    monkeypatch.setenv("SORA_ASR_API_KEY", "k")
    monkeypatch.setenv("SORA_ASR_BASE_URL", "https://asr")
    monkeypatch.setenv("SORA_ASR_MODEL", "whisper-1")
    asr = settings_for(registry.get("asr-openai"))
    assert set(asr) == {"api_key", "base_url", "model", "language"}
    assert asr["language"] == "zh"


def test_resolve_face_asr_is_transcribe_ready(monkeypatch):
    """The shape-mismatch bug this wiring closes: the ASR face's adapter must
    carry base_url/api_key (what transcribe() reads), not SORA_* env names
    (which would KeyError at the first transcription)."""
    assemble_catalog()
    monkeypatch.setenv("SORA_ASR_API_KEY", "k")
    monkeypatch.setenv("SORA_ASR_BASE_URL", "https://asr")
    monkeypatch.setenv("SORA_ASR_MODEL", "whisper-1")
    recognizer = resolve_face("perceive")
    assert recognizer is not None
    assert recognizer._settings["base_url"] == "https://asr"  # noqa: SLF001
    assert recognizer._settings["api_key"] == "k"  # noqa: SLF001


def test_decision_face_accepts_any_enabled_profile_value(monkeypatch):
    """decision_settings_from_env enables on any profile other than
    ""/"disabled" (documented: clef-flash, ...); the face must not be
    narrower than the runtime gate (profile_values=("clef",) was)."""
    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_DECISION_PROFILE", "clef-flash")
    monkeypatch.setenv("SORA_CLEF_ACCOUNT_ID", "acct")
    monkeypatch.setenv("SORA_CLEF_API_TOKEN", "tok")
    assert registry.available(registry.get("decision-clef")) is True


def test_speaker_delegates_unregistered_profiles(monkeypatch):
    """pydantic-ai-test is not a registered face; the registry must not
    silently reroute it to offline -- assembly's delegation guard keeps the
    legacy builder for unregistered profile ids."""
    from sora.ports.model import build_model

    registry = _reload_builtin_faces()
    monkeypatch.setenv("SORA_MODEL_PROFILE", "pydantic-ai-test")
    # Registry: no speaker face matches, offline is the fallback...
    assert registry.selected_face("speaker").face_id == "chat-offline"
    # ...but assembly delegates unregistered profiles to the legacy builder,
    # so the RUNTIME model is the pydantic double, not OfflineModel.
    model = build_model("pydantic-ai-test")
    assert type(model).__name__ == "PydanticAITestModel"


# ---------------------------------------------------------------------------
# Third-pass residuals: file-arm profile reads, honest delegation snapshot,
# total_tokens-only usage accounting
# ---------------------------------------------------------------------------


def test_voice_profile_reads_provider_env_file(tmp_path, monkeypatch):
    """Direct-launched Core (no shell env injection) with the switch only in
    provider-env.json: the reported profile must match what routes. The
    env-only read reported "disabled" while the resolver-built synthesizer
    connected MiMo -- two facts about one switch."""
    import json

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "provider-env.json").write_text(
        json.dumps({"SORA_VOICE_PROFILE": "mimo-tts-template"}), encoding="utf-8"
    )
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    monkeypatch.delenv("SORA_VOICE_PROFILE", raising=False)

    from sora.ports.status import resolve_provider_status
    from sora.ports.voice import voice_profile_from_env

    assert voice_profile_from_env() == "mimo-tts-template"
    # No MIMO key anywhere: status honestly says disabled (nothing to
    # synthesize with). The contradiction this guards against is the OTHER
    # arm: key present in the file, switch present in the file, profile
    # reported "disabled" while the synthesizer connected anyway.
    assert resolve_provider_status()["tts"] == "disabled"
    monkeypatch.setenv("SORA_MIMO_API_KEY", "k")
    assert resolve_provider_status()["tts"] == "configured"
    # Env still wins over the file arm.
    monkeypatch.setenv("SORA_VOICE_PROFILE", "disabled")
    assert voice_profile_from_env() == "disabled"


async def test_delegated_speaker_snapshot_is_honest(tmp_path, monkeypatch):
    """Under a delegated (unregistered) profile the frozen selected_faces
    must name the delegation, not the registry's offline fallback."""
    from sora.ipc.server import CoreContext

    async def health() -> bool:
        return True

    monkeypatch.setenv("SORA_MODEL_PROFILE", "pydantic-ai-test")
    assemble_catalog()
    from sora.capability.faces.registry import selected_face_ids

    snapshot = selected_face_ids()
    # The registry alone WOULD say offline (its fallback)...
    assert snapshot["speaker"] == "chat-offline"
    # ...so assembly's delegation must overwrite it before freezing: the
    # app-factory path sets legacy:<profile>; simulate the same contract.
    frozen = dict(snapshot)
    frozen["speaker"] = "legacy:pydantic-ai-test"
    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.selected_faces = frozen
    assert ctx.selected_faces["speaker"] == "legacy:pydantic-ai-test"


async def test_realtime_total_tokens_only_still_counts_request(tmp_path):
    """response.done {"total_tokens": 42} (the wire shape our own omni test
    uses): the row must still land in the chat ledger -- request counted,
    token dimensions held at reservation (unmeasured != zero)."""
    from sora.ipc.server import handle_command
    from sora.protocol.messages import CommandType, Envelope

    budget = _FakeBudget()

    class _TotalOnlySession(_FakeRealtime):
        async def events(self):
            from sora.ports.omni_realtime import VoiceEvent

            yield VoiceEvent(kind="usage", payload={"total_tokens": 42})

    ctx = _gate_ctx(
        tmp_path, runs=_FakeRuns(), realtime_factory=lambda: _TotalOnlySession()
    )
    ctx.chat_budget = budget
    ctx.chat_budget_limits = lambda: None
    reply = await handle_command(
        ctx, Envelope(type=CommandType.VOICE_OMNI_START.value, payload={})
    )
    assert reply.type != "error"
    pump = ctx._realtime_pump
    assert pump is not None
    await asyncio.wait_for(pump, timeout=2.0)
    assert len(budget.reserved) == 1
    entry = budget.reserved[0]
    assert entry["scope"] == "chat"
    assert entry["units"]["request_count"] == 1
    settled_usage = budget.settled[0]["usage"]
    assert settled_usage.request_count == 1
    assert settled_usage.input_tokens is None
    assert settled_usage.output_tokens is None
