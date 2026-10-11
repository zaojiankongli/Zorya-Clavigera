"""Two-level capability registration: catalog + model-face adapter registry.

Design: docs/compose/spec/utterance-ledger-plan-20261011.md §7-§8 (v3).
Top level follows the Hermes registry discipline (analysis doc 05) with one
deliberate divergence -- explicit ``discover_capabilities()`` instead of an
import side effect, because a frozen onedir companion wants deterministic
startup. Every fail mode here degrades: a rejected duplicate is loud but
non-fatal, a broken module means "one fewer face", a failed probe means
"this face unavailable, everything else works".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sora.capability.assembly import assemble_catalog
from sora.capability.catalog import (
    CapabilityCatalog,
    CapabilityCategory,
    _module_registers_faces,
    discover_capabilities,
)
from sora.capability.faces.registry import (
    FaceRegistry,
    FaceSpec,
    settings_for,
)


def _spec(face_id: str, family: str = "test_family", **overrides) -> FaceSpec:
    defaults = dict(
        face_id=face_id,
        family=family,
        description="测试 face",
        modalities_out=("text",),
        capabilities={"stream": True},
        context_projection="none",
        ledger_modality="text",
    )
    defaults.update(overrides)
    return FaceSpec(**defaults)


# ---------------------------------------------------------------------------
# Catalog (top level)
# ---------------------------------------------------------------------------


class _StubRegistry:
    def __init__(self, total: int, healthy: int) -> None:
        self._total = total
        self._healthy = healthy

    def entries(self) -> int:
        return self._total

    def healthy_count(self) -> int:
        return self._healthy

    def diagnostics(self):
        return [{"stub": True}]


def test_catalog_rejects_duplicate_category_by_default() -> None:
    catalog = CapabilityCatalog()
    first = CapabilityCategory("tools", "工具面", _StubRegistry(3, 3))
    dup = CapabilityCategory("tools", "重复声明", _StubRegistry(1, 1))
    assert catalog.register(first) is True
    assert catalog.register(dup) is False, "duplicate category must be rejected"
    assert catalog.register(dup, override=True) is True
    assert catalog.names() == ("tools",)


def test_catalog_overview_survives_broken_registry() -> None:
    class _Broken:
        def entries(self) -> int:
            raise RuntimeError("db gone")

        def healthy_count(self) -> int:
            raise RuntimeError("db gone")

        def diagnostics(self):
            raise RuntimeError("db gone")

    catalog = CapabilityCatalog()
    catalog.register(CapabilityCategory("broken", "坏注册表", _Broken()))
    rows = catalog.overview()  # must not raise
    assert rows[0]["entries"] == 0
    assert rows[0]["healthy"] == 0


# ---------------------------------------------------------------------------
# Face registry: conflict policy, availability, probes
# ---------------------------------------------------------------------------


def test_face_cross_family_shadow_rejected() -> None:
    registry = FaceRegistry()
    assert registry.register(_spec("omni-chat", family="a")) is True
    assert registry.register(_spec("omni-chat", family="b")) is False
    assert registry.register(_spec("omni-chat", family="b"), override=True) is True


def test_face_same_family_refreshes_silently() -> None:
    registry = FaceRegistry()
    assert registry.register(_spec("omni-chat", family="a")) is True
    refreshed = _spec("omni-chat", family="a", description="更新描述")
    assert registry.register(refreshed) is True
    assert registry.get("omni-chat").description == "更新描述"


def test_unconfigured_face_is_not_available(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in ("SORA_OMNI_API_KEY", "SORA_OMNI_BASE_URL", "SORA_OMNI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    registry = FaceRegistry()
    registry.register(
        _spec(
            "omni-chat",
            settings_keys=(
                "SORA_OMNI_API_KEY",
                "SORA_OMNI_BASE_URL",
                "SORA_OMNI_MODEL",
            ),
        )
    )
    assert registry.available_ids() == ()


def test_probe_failure_hides_only_that_face() -> None:
    registry = FaceRegistry()

    def _broken_probe() -> bool:
        raise RuntimeError("network gone")

    ok = _spec("offline")
    probed = _spec("cloud", check_fn=_broken_probe)
    # Both unprobed/unconfigured semantics aside: give both empty keys so
    # configuration passes and only the probe differs.
    registry.register(ok)
    registry.register(probed)
    ids = registry.ids()
    assert "offline" in ids
    assert registry.available(registry.get("offline")) is True
    # A raising probe is False (never propagates) -- the software lives on.
    assert registry.available(probed) is False


def test_probe_ttl_caches_verdict() -> None:
    calls: list[int] = []
    time_box = [0.0]

    def clock() -> float:
        return time_box[0]

    def flaky() -> bool:
        calls.append(1)
        return len(calls) % 2 == 1  # alternate True/False

    registry = FaceRegistry(clock=clock)
    spec = _spec("flaky", check_fn=flaky)
    first = registry.available(spec)
    second = registry.available(spec)  # within TTL: cached, no extra call
    assert first == second
    assert len(calls) == 1
    time_box[0] += 100.0  # past TTL+grace
    registry.available(spec)
    assert len(calls) == 2


def test_settings_for_requires_non_profile_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SORA_TEST_PROFILE_ONLY", "on")
    spec = _spec("x", settings_keys=("SORA_TEST_PROFILE_ONLY",))
    # Profile-only faces configure trivially; the switch decides activity.
    assert settings_for(spec) is not None
    monkeypatch.setenv("SORA_TEST_K1", "v1")
    spec2 = _spec("y", settings_keys=("SORA_TEST_K1", "SORA_TEST_K2"))
    monkeypatch.delenv("SORA_TEST_K2", raising=False)
    assert settings_for(spec2) is None
    monkeypatch.setenv("SORA_TEST_K2", "v2")
    resolved = settings_for(spec2)
    assert resolved == {"SORA_TEST_K1": "v1", "SORA_TEST_K2": "v2"}
    monkeypatch.delenv("SORA_TEST_K1", raising=False)
    monkeypatch.delenv("SORA_TEST_K2", raising=False)
    monkeypatch.delenv("SORA_TEST_PROFILE_ONLY", raising=False)


# ---------------------------------------------------------------------------
# Hermes-style discovery (explicit-call adaptation)
# ---------------------------------------------------------------------------


def test_ast_scan_detects_top_level_register(tmp_path: Path) -> None:
    registering = tmp_path / "good_face.py"
    registering.write_text(
        "from sora.capability.faces.registry import faces\n"
        "faces.register(some_spec)\n",
        encoding="utf-8",
    )
    nested = tmp_path / "helper.py"
    nested.write_text(
        "def setup():\n    faces.register(some_spec)\n",
        encoding="utf-8",
    )
    assert _module_registers_faces(registering, "faces") is True
    assert _module_registers_faces(nested, "faces") is False


def test_discover_skips_broken_module_without_dying(tmp_path: Path) -> None:
    good = tmp_path / "good_face.py"
    good.write_text(
        "from sora.capability.faces.registry import faces\n"
        "faces.register(1 if True else 2)\n",  # registers garbage: rejected
        encoding="utf-8",
    )
    broken = tmp_path / "broken_face.py"
    broken.write_text(
        "from sora.capability.faces.registry import faces\n"
        "raise ImportError('dependency missing')\n",
        encoding="utf-8",
    )
    imported = discover_capabilities(tmp_path)
    # The broken module was ATTEMPTED (it registers at top level by AST) but
    # its import fails; neither failure propagates. Modules outside the real
    # package cannot be imported by dotted name, so discovery reports none --
    # what this pins is the "broken AST-registering file does not raise"
    # contract, which is the fail-soft guarantee that matters.
    assert isinstance(imported, list)


# ---------------------------------------------------------------------------
# Assembly: real builtin faces mount under the catalog
# ---------------------------------------------------------------------------


def test_assemble_catalog_mounts_builtin_faces() -> None:
    catalog = assemble_catalog()
    names = catalog.names()
    assert "model_faces" in names
    faces_row = next(r for r in catalog.overview() if r["name"] == "model_faces")
    face_ids = {d["face_id"] for d in faces_row["detail"]}
    assert {"chat-offline", "omni-chat", "omni-realtime", "tts-mimo"} <= face_ids
    # chat-offline has no settings keys: configured and available by design.
    offline = next(d for d in faces_row["detail"] if d["face_id"] == "chat-offline")
    assert offline["available"] is True

# ---------------------------------------------------------------------------
# IPC surface: capabilities.list (read-only diagnostic view)
# ---------------------------------------------------------------------------


async def test_capabilities_list_requires_assembled_catalog(tmp_path):
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CAPABILITIES_LIST.value, payload={})
    )
    assert reply.type == "error"
    assert reply.payload["code"] == "unavailable"


async def test_capabilities_list_returns_catalog_overview(tmp_path):
    from sora.ipc.server import CoreContext, handle_command
    from sora.protocol.messages import CommandType, Envelope

    async def health() -> bool:
        return True

    ctx = CoreContext(token="t", data_dir=str(tmp_path), health_fn=health)
    ctx.capability_catalog = assemble_catalog()
    reply = await handle_command(
        ctx, Envelope(type=CommandType.CAPABILITIES_LIST.value, payload={})
    )
    assert reply.type == "cognition.state"
    categories = {row["name"] for row in reply.payload["capabilities"]}
    assert "model_faces" in categories
    face_ids = {
        d["face_id"]
        for row in reply.payload["capabilities"]
        if row["name"] == "model_faces"
        for d in row["detail"]
    }
    assert "omni-realtime" in face_ids
