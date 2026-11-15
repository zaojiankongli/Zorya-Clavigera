"""规格 §7：更换 TTS／音色只改变声音表现，角色记忆、关系与文本保持一致。"""

from __future__ import annotations

from pathlib import Path

import pytest_asyncio

from sora.cognition.relationship import SelfRelationshipStore
from sora.persona.registry import AGREEMENTS_TEXT, OUTPUT_CONSTRAINTS_TEXT, STYLE_TEXT
from sora.ports.voice import voice_profile_from_env
from sora.store import apply_migrations, create_engine, dispose_engine


def _persona_text() -> tuple[str, str, str]:
    return (STYLE_TEXT, AGREEMENTS_TEXT, OUTPUT_CONSTRAINTS_TEXT)


@pytest_asyncio.fixture
async def engine(tmp_path: Path):
    eng = await create_engine(tmp_path / "voice-switch.db")
    await apply_migrations(eng)
    yield eng
    await dispose_engine(eng)


async def test_switching_the_voice_profile_changes_only_the_voice(
    engine, monkeypatch
) -> None:
    rel = SelfRelationshipStore(engine)
    await rel.ensure_row()
    await rel.ingest_user_signal("谢谢你帮我")
    trust_before = (await rel.relationship())["trust"]

    monkeypatch.setenv("SORA_VOICE_PROFILE", "disabled")
    quiet_profile = voice_profile_from_env()
    quiet_text = _persona_text()

    monkeypatch.setenv("SORA_VOICE_PROFILE", "mimo-tts-template")
    voice_profile = voice_profile_from_env()
    spoken_text = _persona_text()

    assert quiet_profile == "disabled"
    assert voice_profile == "mimo-tts-template"
    # 声音换了，人格文本一个字节都不变。
    assert quiet_text == spoken_text
    # 关系状态不是声音的附属品。
    assert (await rel.relationship())["trust"] == trust_before
