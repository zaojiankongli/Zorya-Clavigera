# B4 收口的运行时验证：人格包经过真实 assemble_runtime 进入提示词与 diag。
# 上一片的缺口正是「选择算出来了但没人消费」（F841）；这里过真实装配，
# 不用 stub 证明接线存在。

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from sora.app import assemble_runtime, finish_store, preflight_store
from sora.capability.content_pack import PACKS_DIRNAME
from sora.ipc.handlers.system import diag_get
from sora.persona.assembly import DEFAULT_PROFILE_ID
from sora.protocol import Envelope
from sora.runtime.runs import assemble_system_prompt
from sora.store import dispose_engine
from sora.store.db import set_db_key_resolver

_PACK_TEXT = "你是来自校验包的人格，说话平静。"


def _write_pack(packs_dir: Path, pack_id: str = "calm-persona") -> None:
    pack_dir = packs_dir / pack_id
    pack_dir.mkdir(parents=True)
    files = {
        "block-0.md": _PACK_TEXT.encode("utf-8"),
        "blocks.json": json.dumps(
            {"blocks": [{"order": 0, "section": "identity", "file": "block-0.md"}]}
        ).encode("utf-8"),
    }
    for name, data in files.items():
        (pack_dir / name).write_bytes(data)
    (pack_dir / "manifest.json").write_text(
        json.dumps(
            {
                "id": pack_id,
                "kind": "persona",
                "api_version": "1",
                "name": "Calm",
                "author": "someone",
                "platform": "windows",
                "entry": "blocks.json",
                "capabilities": [],
                "permissions": [],
                "resources": [
                    {
                        "path": name,
                        "sha256": hashlib.sha256(data).hexdigest(),
                        "bytes": len(data),
                    }
                    for name, data in files.items()
                ],
            }
        ),
        encoding="utf-8",
    )


async def _assemble(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, selection: str | None):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    _write_pack(data_dir / PACKS_DIRNAME)
    if selection is None:
        monkeypatch.delenv("SORA_PERSONA_PROFILE", raising=False)
    else:
        monkeypatch.setenv("SORA_PERSONA_PROFILE", selection)
    pre = await preflight_store(data_dir=data_dir, cache_dir=tmp_path / "cache")
    paths, engine, applied = await finish_store(pre)
    try:
        runtime = await assemble_runtime(
            pre, paths, engine, applied, "persona-pack-probe", enable_sqlite_vec=False
        )
        yield runtime
    finally:
        await dispose_engine(engine)
        set_db_key_resolver(None)
        if pre.vault_service is not None:
            pre.vault_service.close()


@pytest.mark.asyncio
async def test_a_selected_pack_persona_reaches_the_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async for runtime in _assemble(tmp_path, monkeypatch, "calm-persona"):
        ctx = runtime.ctx
        assert ctx.persona_selection is not None
        assert ctx.persona_selection.selected.id == "calm-persona"
        assert ctx.persona_selection.fallback_reason is None
        assert ctx.runs._persona_profile_id == "calm-persona"
        prompt = assemble_system_prompt(
            nickname=None,
            offline=True,
            profile_id=ctx.runs._persona_profile_id,
            persona_registry=ctx.runs._persona_registry,
        )
        assert _PACK_TEXT in prompt

        reply = await diag_get(ctx, Envelope(type="diag.get", payload={}))
        assert reply.payload["persona"] == {
            "profile_id": "calm-persona",
            "fallback_reason": None,
        }


@pytest.mark.asyncio
async def test_an_unknown_selection_falls_back_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async for runtime in _assemble(tmp_path, monkeypatch, "no-such-persona"):
        ctx = runtime.ctx
        assert ctx.persona_selection.selected.id == DEFAULT_PROFILE_ID
        assert ctx.persona_selection.fallback_reason is not None
        assert "no-such-persona" in ctx.persona_selection.fallback_reason
        assert ctx.runs._persona_profile_id == DEFAULT_PROFILE_ID
        reply = await diag_get(ctx, Envelope(type="diag.get", payload={}))
        assert reply.payload["persona"]["profile_id"] == DEFAULT_PROFILE_ID
        assert reply.payload["persona"]["fallback_reason"] is not None


@pytest.mark.asyncio
async def test_no_selection_keeps_the_shipped_persona(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async for runtime in _assemble(tmp_path, monkeypatch, None):
        ctx = runtime.ctx
        assert ctx.persona_selection.selected.id == DEFAULT_PROFILE_ID
        assert ctx.persona_selection.fallback_reason is None
        prompt = assemble_system_prompt(
            nickname=None,
            offline=True,
            profile_id=ctx.runs._persona_profile_id,
            persona_registry=ctx.runs._persona_registry,
        )
        assert _PACK_TEXT not in prompt