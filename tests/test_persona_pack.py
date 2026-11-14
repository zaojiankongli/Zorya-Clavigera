"""Persona packs: a verified content pack becomes a persona profile (P0-3/B4 follow-up).

The survey's honest list for B4 said the three pack kinds "cannot be USED yet".
This slice closes the persona half: a pack of kind "persona" declares persona
blocks as resources, and a verified pack converts into the runtime's
PersonaProfile shape — the versioned registry seam ADR already owns. No dynamic
imports: the blocks are data files read through the pack's own read_resource
guard, and the conversion is a pure function a test can pin.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from sora.capability.content_pack import (
    InstalledPack,
    PackManifest,
    ResourceDigest,
    persona_profile_from_pack,
)
from sora.persona.registry import PersonaProfile, PersonaProfileRegistry

REPO = Path(__file__).resolve().parents[1]


def _pack(
    tmp_path: Path, *, blocks: list[dict[str, Any]], pack_id: str = "calm-persona"
) -> InstalledPack:
    """One verified persona pack; every file it reads is a declared resource.

    blocks.json travels with the block files in the manifest's hash audit:
    the file that drives the prompt is itself prompt surface.
    """

    import hashlib

    pack_dir = tmp_path / pack_id
    pack_dir.mkdir(parents=True)
    files: dict[str, bytes] = {
        f"block-{index}.md": block["text"].encode("utf-8")
        for index, block in enumerate(blocks)
    }
    files["blocks.json"] = json.dumps(
        {
            "blocks": [
                {
                    "order": block["order"],
                    "section": block["section"],
                    "file": f"block-{index}.md",
                }
                for index, block in enumerate(blocks)
            ]
        }
    ).encode("utf-8")
    resources: list[ResourceDigest] = []
    for name, data in files.items():
        (pack_dir / name).write_bytes(data)
        resources.append(
            ResourceDigest(
                path=name,
                sha256=hashlib.sha256(data).hexdigest(),
                bytes=len(data),
            )
        )
    manifest = PackManifest(
        pack_id=pack_id,
        kind="persona",
        api_version="1",
        name="Calm",
        author="someone",
        platform="windows",
        entry="blocks.json",
        capabilities=[],
        permissions=[],
        resources=tuple(resources),
    )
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
                    {"path": r.path, "sha256": r.sha256, "bytes": r.bytes}
                    for r in resources
                ],
            }
        ),
        encoding="utf-8",
    )
    return InstalledPack(manifest=manifest, root=pack_dir.resolve())


def test_a_persona_pack_becomes_a_profile(tmp_path: Path) -> None:
    """Blocks land in the profile, ordered, with the pack id as profile id."""

    pack = _pack(
        tmp_path,
        blocks=[
            {"order": 20, "section": "persona", "text": "后写的。"},
            {"order": 10, "section": "persona", "text": "先写的。"},
        ],
    )
    profile = persona_profile_from_pack(pack)
    assert isinstance(profile, PersonaProfile)
    assert profile.id == "calm-persona"
    assert [b.text for b in profile.sorted_blocks()] == ["先写的。", "后写的。"]


def test_the_profile_resolves_through_a_registry(tmp_path: Path) -> None:
    """The converted profile registers and selects like a built-in one."""

    pack = _pack(
        tmp_path,
        blocks=[{"order": 10, "section": "persona", "text": "平静一点。"}],
    )
    profile = persona_profile_from_pack(pack)
    registry = PersonaProfileRegistry().register(profile)
    assert registry.select("calm-persona") is not None
    assert registry.select("calm-persona").sorted_blocks()[0].text == "平静一点。"


def test_a_block_outside_the_declared_resources_is_refused(tmp_path: Path) -> None:
    """Conversion reads ONLY declared resources — the pack's own guard.

    A blocks.json that names a file the manifest never declared would be a
    second, unaudited path into the prompt.
    """

    pack = _pack(tmp_path, blocks=[{"order": 10, "section": "persona", "text": "ok"}])
    forged = {
        "blocks": [
            {"order": 10, "section": "persona", "file": "sneaky.md"},
        ]
    }
    (pack.root / "sneaky.md").write_text("undeclared", encoding="utf-8")
    (pack.root / "blocks.json").write_text(json.dumps(forged), encoding="utf-8")
    with pytest.raises(ValueError, match="not a declared resource"):
        persona_profile_from_pack(pack)


def test_a_malformed_blocks_file_is_refused(tmp_path: Path) -> None:
    """Order/section/text shapes are validated; garbage does not reach prompts."""

    pack = _pack(tmp_path, blocks=[{"order": 10, "section": "persona", "text": "ok"}])
    (pack.root / "blocks.json").write_text(
        json.dumps({"blocks": [{"order": "ten"}]}), encoding="utf-8"
    )
    with pytest.raises(ValueError):
        persona_profile_from_pack(pack)


def test_the_scan_yields_profiles_for_the_composition(tmp_path: Path) -> None:
    """scan -> profiles is the seam the composition root will consume.

    The registry that decides WHICH profile is active does not exist yet (a
    product selection); what must exist is the conversion surviving a scan
    with mixed kinds and a broken pack -- one bad pack takes nothing down.
    """

    from sora.capability.content_pack import persona_registry_from_scan, scan_packs

    _pack(
        tmp_path,
        pack_id="calm-persona",
        blocks=[{"order": 10, "section": "persona", "text": "平静。"}],
    )
    broken = _pack(
        tmp_path,
        pack_id="broken-persona",
        blocks=[{"order": 10, "section": "persona", "text": "坏。"}],
    )
    (broken.root / "blocks.json").write_text("not json", encoding="utf-8")
    scan = scan_packs(tmp_path)
    profiles, failures = persona_registry_from_scan(scan)
    assert [p.id for p in profiles] == ["calm-persona"], (
        "one broken pack must not take the others down"
    )
    # 哈希不符的包在 scan 阶段就被拒收，到不了转换层。
    assert failures == ()
    assert [name for name, _ in scan.refused] == ["broken-persona"]


def test_a_verified_but_unconvertible_pack_is_reported(tmp_path: Path) -> None:
    """校验通过、转换失败的包必须对调用方可见。

    scan 把这种包报成 installed；如果转换层只返回 profiles，diag 会把
    「装了但用不了」说成「已装入」，用户看不到任何异常。
    """

    from sora.capability.content_pack import persona_registry_from_scan, scan_packs

    _pack(
        tmp_path,
        pack_id="calm-persona",
        blocks=[{"order": 10, "section": "persona", "text": "平静。"}],
    )
    # order 是字符串：文件哈希全部正确（scan 通过），转换的形状校验拒绝。
    _pack(
        tmp_path,
        pack_id="bad-shape",
        blocks=[{"order": "ten", "section": "persona", "text": "坏。"}],
    )
    scan = scan_packs(tmp_path)
    assert not scan.refused
    profiles, failures = persona_registry_from_scan(scan)
    assert [p.id for p in profiles] == ["calm-persona"]
    assert len(failures) == 1
    pack_id, reason = failures[0]
    assert pack_id == "bad-shape"
    assert "order" in reason


def test_a_pack_named_like_a_builtin_persona_is_a_conversion_failure(tmp_path: Path) -> None:
    """包 id 与内置人格同命名空间：重名的包转换层显式拒绝。

    之前这条路径会让装配期的 register 抛 ValueError 打挂整个 Core；
    现在它是转换失败，进 failures 清单，诊断面可见，Core 照常起来。
    """

    from sora.capability.content_pack import persona_registry_from_scan, scan_packs

    _pack(
        tmp_path,
        pack_id="conversation-v2",
        blocks=[{"order": 10, "section": "persona", "text": "冒名。"}],
    )
    scan = scan_packs(tmp_path)
    assert not scan.refused
    profiles, failures = persona_registry_from_scan(scan)
    assert profiles == ()
    assert len(failures) == 1
    pack_id, reason = failures[0]
    assert pack_id == "conversation-v2"
    assert "collides with a built-in persona profile" in reason


def test_a_non_persona_pack_is_refused(tmp_path: Path) -> None:
    """The conversion is persona-only; a theme pack is a type error."""

    pack = _pack(tmp_path, blocks=[{"order": 10, "section": "persona", "text": "x"}])
    wrong = InstalledPack(
        manifest=PackManifest(
            pack_id=pack.manifest.pack_id,
            kind="theme",
            api_version="1",
            name="Calm",
            author="someone",
            platform="windows",
            entry="blocks.json",
            capabilities=[],
            permissions=[],
            resources=pack.manifest.resources,
        ),
        root=pack.root,
    )
    with pytest.raises(ValueError, match="persona"):
        persona_profile_from_pack(wrong)


def test_an_undeclared_blocks_file_is_refused(tmp_path: Path) -> None:
    """blocks.json 本身必须在清单的哈希审计面之内。

    未声明的文件不过哈希校验；驱动提示词组装的文件留在审计面之外，
    等于给提示词开了一条可以绕过篡改检测的路径。
    """

    from dataclasses import replace

    pack = _pack(tmp_path, blocks=[{"order": 10, "section": "persona", "text": "ok"}])
    stripped = InstalledPack(
        manifest=replace(
            pack.manifest,
            resources=tuple(r for r in pack.manifest.resources if r.path != "blocks.json"),
        ),
        root=pack.root,
    )
    with pytest.raises(ValueError, match="declared resource"):
        persona_profile_from_pack(stripped)
