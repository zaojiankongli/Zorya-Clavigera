"""视觉端口：带图片的一回合，她要么真的看见，要么明说看不见。

入站消息链把图片字节落进对象仓（`inbound-message-chain-20261103.md`），但模型
收到的仍然是文本。这一片补上「看图」这一层，并且把两种诚实的失败写在提示里：
未配置视觉模型时不许假装，看图失败时不许假装。

零 Provider 默认：`disabled` 档位不建立任何连接，`build_vision()` 在没有配置时
返回的就是它。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio

from sora.application.conversation import ConversationStore
from sora.ports.model import ModelChunk
from sora.ports.vision import (
    DisabledVision,
    OpenAICompatibleVision,
    build_vision,
)
from sora.runtime.runs import RunController
from sora.store import apply_migrations, create_engine, dispose_engine

IMAGE_ASSET = {
    "asset_id": "asset-1",
    "object_key": "sha256e:abc123",
    "media_type": "image/png",
    "alt": "一张截图",
}


class _RecordingSink:
    """与 app.py 的 `_UtteranceAssetSink` 同形的最小读口。"""

    def __init__(self, data: bytes = b"\x89PNG-fake", *, fail: bool = False) -> None:
        self._data = data
        self._fail = fail
        self.read_keys: list[str] = []

    async def store(self, data: bytes, *, media_type: str) -> dict:
        return dict(IMAGE_ASSET)

    def read(self, object_key: str) -> bytes:
        self.read_keys.append(object_key)
        if self._fail:
            raise RuntimeError("object missing")
        return self._data


class _CapturingModel:
    """记录每一回合收到的 system，让他断言「提示里到底写了什么」。"""

    profile_id = "vision-test"
    supports_tools = False

    def __init__(self) -> None:
        self.systems: list[str] = []

    async def stream(self, **kwargs):
        self.systems.append(str(kwargs.get("system", "")))
        yield ModelChunk(text="嗯。", done=True)


class _FakeVision:
    profile_id = "openai-compatible"

    def __init__(self, description: str = "一只白猫趴在窗台上", *, fail: bool = False) -> None:
        self._description = description
        self._fail = fail
        self.calls: list[tuple[int, str]] = []

    async def describe(self, *, images, prompt: str) -> str:
        self.calls.append((len(images), prompt))
        if self._fail:
            raise RuntimeError("vision_gateway_error 503")
        return self._description


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "vision.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def _run_one_turn(engine, *, vision, sink, media_assets=None, text="看这个"):
    store = ConversationStore(engine)
    await store.ensure_schema()
    model = _CapturingModel()
    out: list[tuple[str, dict]] = []

    async def emit(type_: str, payload: dict) -> None:
        out.append((type_, payload))

    runs = RunController(
        store,
        model,
        emit=emit,
        vision=vision,
        utterance_assets=sink,
    )
    started = await runs.send(
        conversation_id=None,
        text=text,
        media_assets=media_assets,
        modality="image" if media_assets else "text",
    )
    await runs._active[started["run_id"]].task
    return model, out


async def test_a_disabled_vision_says_it_cannot_see(engine) -> None:
    sink = _RecordingSink()
    model, _ = await _run_one_turn(
        engine, vision=DisabledVision(), sink=sink, media_assets=[IMAGE_ASSET]
    )
    system = model.systems[0]
    assert "你看不到图片内容" in system
    assert "不要猜测，也不要假装看见了" in system
    assert sink.read_keys == [], "未配置视觉模型时不该去读字节"


async def test_a_configured_vision_puts_the_description_in_the_prompt(engine) -> None:
    sink = _RecordingSink()
    vision = _FakeVision()
    model, _ = await _run_one_turn(
        engine, vision=vision, sink=sink, media_assets=[IMAGE_ASSET]
    )
    system = model.systems[0]
    assert "一只白猫趴在窗台上" in system
    assert system.count("对方发来 1 张图片") == 1
    assert sink.read_keys == ["sha256e:abc123"]
    assert vision.calls and vision.calls[0][0] == 1


async def test_a_text_only_turn_carries_no_vision_note(engine) -> None:
    sink = _RecordingSink()
    model, _ = await _run_one_turn(engine, vision=_FakeVision(), sink=sink)
    assert "图片" not in model.systems[0]
    assert sink.read_keys == []


async def test_a_vision_failure_is_honest_and_does_not_fail_the_turn(engine) -> None:
    sink = _RecordingSink()
    model, out = await _run_one_turn(
        engine,
        vision=_FakeVision(fail=True),
        sink=sink,
        media_assets=[IMAGE_ASSET],
    )
    system = model.systems[0]
    assert "看图失败" in system
    assert "不要假装看见了" in system
    # 回合本身照常结束：看图是增强，不是回合的前提。
    statuses = [p.get("status") for t, p in out if t == "conversation.run_state"]
    assert "error" not in statuses


async def test_the_note_order_follows_the_image_order(engine) -> None:
    """注记句序随发图顺序：前一张走缓存、后一张现看时，句子仍按张序排列。"""

    class _CountingVision:
        profile_id = "openai-compatible"

        def __init__(self) -> None:
            self.calls = 0

        async def describe(self, *, images, prompt: str) -> str:
            self.calls += 1
            return f"第{self.calls}张的观察"

    sink = _RecordingSink()
    vision = _CountingVision()
    # 第一回合只发第一张图，让「第一张的观察」进缓存。
    await _run_one_turn(
        engine,
        vision=vision,
        sink=sink,
        media_assets=[dict(IMAGE_ASSET, object_key="sha256e:abc123")],
    )
    assert vision.calls == 1
    # 第二回合发两张：第一张命中缓存，第二张现看。
    second = [
        dict(IMAGE_ASSET, object_key="sha256e:abc123"),
        dict(IMAGE_ASSET, asset_id="asset-2", object_key="sha256e:def456"),
    ]
    model, _ = await _run_one_turn(
        engine, vision=vision, sink=sink, media_assets=second
    )
    assert vision.calls == 2, "第二张是新的，必须再付一次看图调用"
    system = model.systems[0]
    first = system.index("第1张的观察")
    second_desc = system.index("第2张的观察")
    assert first < second_desc, "缓存命中项在原位：句序必须与发图顺序一致"


async def test_an_unreadable_byte_is_honest(engine) -> None:
    sink = _RecordingSink(fail=True)
    model, _ = await _run_one_turn(
        engine, vision=_FakeVision(), sink=sink, media_assets=[IMAGE_ASSET]
    )
    assert "读不出来" in model.systems[0]


def test_build_vision_is_disabled_by_default(monkeypatch) -> None:
    for name in ("SORA_VISION_PROFILE", "SORA_VISION_API_KEY", "SORA_VISION_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "sora.ports.vision.provider_env_file_settings", lambda: {}
    )
    assert build_vision().profile_id == "disabled"


def test_build_vision_builds_the_adapter_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("SORA_VISION_PROFILE", "openai-compatible")
    monkeypatch.setenv("SORA_VISION_API_KEY", "sk-test")
    monkeypatch.setattr(
        "sora.ports.vision.provider_env_file_settings", lambda: {}
    )
    client = build_vision()
    assert isinstance(client, OpenAICompatibleVision)
    assert client.profile_id == "openai-compatible"


def test_a_profile_without_a_key_stays_disabled(monkeypatch) -> None:
    monkeypatch.setenv("SORA_VISION_PROFILE", "openai-compatible")
    monkeypatch.delenv("SORA_VISION_API_KEY", raising=False)
    monkeypatch.setattr(
        "sora.ports.vision.provider_env_file_settings", lambda: {}
    )
    assert build_vision().profile_id == "disabled"


def _fresh_faces():
    """一个装了内置面、且已绑定家族构造器的新注册表（照 test_model_face_routing）。"""

    import sora.capability.faces.builtin_faces as bf
    from sora.capability.faces.registry import FaceRegistry

    registry = FaceRegistry()
    for spec in list(bf.faces._faces.values()):
        registry.register(spec)
    return registry


async def test_the_description_is_written_back_to_the_message_row(engine) -> None:
    """她看到了什么要留在记录里：写回 `media_assets[].seen`（不动 `alt`）。"""

    import json

    from sqlalchemy import text

    sink = _RecordingSink()
    await _run_one_turn(engine, vision=_FakeVision(), sink=sink, media_assets=[IMAGE_ASSET])
    async with engine.connect() as conn:
        raw = await conn.scalar(
            text(
                "SELECT media_assets FROM messages WHERE role = 'user' "
                "ORDER BY rowid DESC LIMIT 1"
            )
        )
    assets = json.loads(raw)
    assert assets[0]["seen"] == "一只白猫趴在窗台上"
    assert assets[0]["alt"] == "一张截图", "发送方的说明不许被观察结果覆盖"
    assert assets[0]["object_key"] == IMAGE_ASSET["object_key"]


async def test_the_same_image_is_not_described_twice(engine) -> None:
    """同一张图换个回合再引用：复用上次的观察，不再付一次模型调用。"""

    sink = _RecordingSink()
    vision = _FakeVision()
    first_model, _ = await _run_one_turn(
        engine, vision=vision, sink=sink, media_assets=[IMAGE_ASSET]
    )
    second_model, _ = await _run_one_turn(
        engine, vision=vision, sink=sink, media_assets=[IMAGE_ASSET]
    )
    assert len(vision.calls) == 1, "第二次引用不该再调用看图模型"
    assert "一只白猫趴在窗台上" in first_model.systems[0]
    assert "一只白猫趴在窗台上" in second_model.systems[0]
    # 缓存命中时连字节都不用读。
    assert sink.read_keys == ["sha256e:abc123"]


def test_a_cached_seen_is_found_by_content_hash(engine) -> None:
    import asyncio

    from sqlalchemy import text

    from sora.application.conversation import ConversationStore, MessageStatus

    async def _run() -> None:
        store = ConversationStore(engine)
        await store.ensure_schema()
        cid = await store.create_conversation()
        mid = await store.insert_message(
            conversation_id=cid,
            role="user",
            content="",
            status=MessageStatus.COMPLETE.value,
            modality="image",
            media_assets=[dict(IMAGE_ASSET, seen="窗台上的白猫")],
        )
        assert await store.asset_seen(IMAGE_ASSET["object_key"]) == "窗台上的白猫"
        assert await store.asset_seen("sha256e:other") is None
        assert await store.set_asset_seen(mid, IMAGE_ASSET["object_key"], "改过的描述")
        async with engine.connect() as conn:
            raw = await conn.scalar(
                text("SELECT media_assets FROM messages WHERE id = :id"), {"id": mid}
            )
        assert "改过的描述" in raw
        assert "窗台上的白猫" not in raw

    asyncio.run(_run())


async def test_an_image_only_turn_is_a_complete_turn(engine) -> None:
    """只有图片没有配文是一条完整消息：不编造文本，也不因此拒绝整条消息。"""

    sink = _RecordingSink()
    vision = _FakeVision()
    model, out = await _run_one_turn(
        engine, vision=vision, sink=sink, media_assets=[IMAGE_ASSET], text=""
    )
    assert "一只白猫趴在窗台上" in model.systems[0]
    # 用户行是空的，但回合正常收尾：不是错误，也没有被当成空消息丢掉。
    user_rows = [p for t, p in out if t == "conversation.message" and p["role"] == "user"]
    assert user_rows and user_rows[0]["content"] == ""
    assert user_rows[0]["modality"] == "image"
    statuses = [p.get("status") for t, p in out if t == "conversation.run_state"]
    assert "error" not in statuses


async def test_an_empty_text_without_media_is_still_an_error(engine) -> None:
    """空文本 + 没有附件仍然是空消息：放宽只对带附件的那一种生效。"""

    store = ConversationStore(engine)
    await store.ensure_schema()

    async def emit(_t: str, _p: dict) -> None:
        return None

    runs = RunController(store, _CapturingModel(), emit=emit, vision=DisabledVision())
    with pytest.raises(ValueError, match="empty message"):
        await runs.send(conversation_id=None, text="   ")


def test_the_see_slot_carries_the_vision_face() -> None:
    """能力目录要看得见它：`see` 槽装着视觉面，档位开关与设置键都声明了。"""

    faces = _fresh_faces().slot_faces("see")
    assert [spec.face_id for spec in faces] == ["vision-openai"]
    spec = faces[0]
    assert spec.profile_key == "SORA_VISION_PROFILE"
    assert spec.profile_values == ("openai-compatible",)
    assert "SORA_VISION_API_KEY" in spec.settings_keys
    assert spec.settings_resolver == "sora.ports.vision.vision_settings"


def test_resolve_face_builds_the_vision_adapter(monkeypatch) -> None:
    """目录说「可用」与「真的能构造」必须是同一件事。"""

    from sora.capability.assembly import assemble_catalog
    from sora.capability.faces.registry import resolve_face

    assemble_catalog()
    monkeypatch.setattr("sora.ports.vision.provider_env_file_settings", lambda: {})
    monkeypatch.setenv("SORA_VISION_PROFILE", "openai-compatible")
    monkeypatch.setenv("SORA_VISION_API_KEY", "sk-test")
    built = resolve_face("see")
    assert built is not None and built.profile_id == "openai-compatible"

    monkeypatch.delenv("SORA_VISION_API_KEY", raising=False)
    assert resolve_face("see") is None


def test_the_settings_page_shows_the_vision_reading() -> None:
    # 分离后服务读数搬到管理端概览页，从 health.get 的 providers 逐项渲染，
    # 看图这一格也在里面，不再单独硬编码一行。
    overview = (
        Path(__file__).resolve().parents[1]
        / "shell"
        / "src"
        / "admin"
        / "AdminOverview.vue"
    ).read_text(encoding="utf-8")
    assert 'props.request("health.get")' in overview
    assert "statusEntries(health.value?.providers)" in overview
    assert "未配置" not in overview


def test_provider_status_reports_vision(monkeypatch) -> None:
    from sora.ports.status import resolve_provider_status

    monkeypatch.setattr(
        "sora.ports.vision.provider_env_file_settings", lambda: {}
    )
    monkeypatch.setattr(
        "sora.ports.voice.provider_env_file_settings", lambda: {}
    )
    monkeypatch.setattr(
        "sora.ports.model_profiles.provider_env_file_settings", lambda: {}
    )
    monkeypatch.setattr(
        "sora.ports.embedding.provider_env_file_settings", lambda: {}
    )
    monkeypatch.setattr(
        "sora.ports.decision.provider_env_file_settings", lambda: {}
    )
    monkeypatch.delenv("SORA_VISION_API_KEY", raising=False)
    monkeypatch.setenv("SORA_VISION_PROFILE", "openai-compatible")
    assert resolve_provider_status()["vision"] == "disabled"

    monkeypatch.setenv("SORA_VISION_API_KEY", "sk-test")
    assert resolve_provider_status()["vision"] == "configured"

    monkeypatch.setenv("SORA_VISION_PROFILE", "disabled")
    assert resolve_provider_status()["vision"] == "needs_profile"

def test_the_vision_port_rejects_an_oversized_call_with_named_errors() -> None:
    """端口错误族与聚合上限：参数校验以具名 RuntimeError 出边界（与其余
    端口错误同族，调用方的失败日志读的是同一个错误语言），单图超限与
    四张聚合超限各自有码——聚合超限拒绝整次调用，不静默截断（丢掉第
    N 张之后的图会让「她看到的」与「对方发的」无从对账）。"""

    import asyncio

    import pytest

    from sora.ports.vision import MAX_CALL_BYTES, MAX_IMAGE_BYTES, OpenAICompatibleVision

    port = OpenAICompatibleVision(
        {"api_key": "k", "base_url": "https://x", "model": "m"}
    )
    with pytest.raises(RuntimeError, match="vision_empty_images"):
        asyncio.run(port.describe(images=[], prompt="p"))
    big = b"x" * (MAX_IMAGE_BYTES + 1)
    with pytest.raises(RuntimeError, match="vision_image_too_large"):
        asyncio.run(port.describe(images=[(big, "image/png")], prompt="p"))
    # 单张都在限内、总和超限：聚合门拒绝整次调用。
    chunk = b"x" * (MAX_IMAGE_BYTES - 1)
    with pytest.raises(RuntimeError, match="vision_call_too_large"):
        asyncio.run(
            port.describe(
                images=[(chunk, "image/png")] * (MAX_CALL_BYTES // len(chunk) + 1),
                prompt="p",
            )
        )
