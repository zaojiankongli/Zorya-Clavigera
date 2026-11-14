"""Content pack manifests: identity, API version, permissions, resource hashes.

What a "content pack" is here
-----------------------------
A DATA package -- a persona, a theme, a voice kit. Not a program. ADR section 6
draws that line and this module holds the guard rail: content packs are data,
code plugins are programs, and metadata declarations are NOT a security sandbox.

The second half is what matters for review: a manifest that declares no
permissions is making a CLAIM, not an enforcement. Nothing here makes a pack
safe; what it does is refuse a pack whose claim cannot be checked, and refuse
a pack carrying a known-executable file suffix (a blacklist, not a proof of
completeness). Anyone reading this module looking for a sandbox should leave
with "there is no sandbox, there is a door policy".

Why a manifest at all
---------------------
The skill system already proved the shape works: a directory under the data root
is the fact source, deleting it is the uninstall, and no database row is needed.
A content pack adds exactly one thing skills did not need: it is SHARED -- a pack
has an author, an API version and resource bytes that must not be tampered with.
Those are properties of the whole package, so they belong in a manifest read
before anything else.

The AstrBot discipline this borrows
-----------------------------------
Its market spec is "verify the identity at install; if verification fails, the
install fails". The borrowed half is the strictness -- a pack that cannot be
verified is not installed "with a warning". The NOT-borrowed half is the
marketplace, ratings, distribution and update checks: the product spec says no
plugin market in the first release.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

from sora.persona.registry import (
    DEFAULT_PERSONA_PROFILE_REGISTRY,
    PersonaBlockSpec,
    PersonaProfile,
    PersonaProfileRegistry,
)

logger = logging.getLogger(__name__)

PackKind = Literal["persona", "theme", "voice"]

PACK_KINDS: tuple[PackKind, ...] = ("persona", "theme", "voice")

MANIFEST_NAME = "manifest.json"

SUPPORTED_API_VERSIONS: tuple[str, ...] = ("1",)

_PACK_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

#: 已知可直接执行或脚本化的文件后缀黑名单（Windows 在列的是应用实际发布
#: 平台）。这是黑名单，穷举从来不是完备证明——它的承诺是「这些后缀的包
#: 一律拒收」，读它时不要当成「除这些之外都安全」。
_EXECUTABLE_SUFFIXES = frozenset(
    {
        ".py",
        ".pyc",
        ".pyd",
        ".dll",
        ".so",
        ".exe",
        ".sh",
        ".ps1",
        ".bat",
        ".cmd",
        ".com",
        ".scr",
        ".msi",
        ".vbs",
        ".wsh",
        ".lnk",
        ".js",
        ".jar",
    }
)


@dataclass(frozen=True, slots=True)
class PackRefusal:
    """Why a pack was not accepted. A reason code, never a free sentence."""

    code: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class ResourceDigest:
    """One declared resource file and the digest the manifest claims for it."""

    path: str
    sha256: str
    bytes: int


@dataclass(frozen=True, slots=True)
class PackManifest:
    """A verified manifest. Only constructible through load_manifest()."""

    pack_id: str
    kind: PackKind
    api_version: str
    name: str
    author: str
    platform: str
    entry: str
    capabilities: tuple[str, ...]
    permissions: tuple[str, ...]
    resources: tuple[ResourceDigest, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.pack_id,
            "kind": self.kind,
            "api_version": self.api_version,
            "name": self.name,
            "author": self.author,
            "platform": self.platform,
            "entry": self.entry,
            "capabilities": list(self.capabilities),
            "permissions": list(self.permissions),
            "resources": [
                {"path": item.path, "sha256": item.sha256, "bytes": item.bytes}
                for item in self.resources
            ],
        }


def valid_pack_id(pack_id: str) -> bool:
    return bool(_PACK_ID.match(pack_id))


class _Refused(Exception):
    """Internal control flow: turns into a PackRefusal at the boundary."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail

def _require_str(raw: dict[str, Any], key: str, *, allow_empty: bool = False) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise _Refused(f"field_{key}_missing", f"{key} must be a string")
    if not value and not allow_empty:
        raise _Refused(f"field_{key}_empty", f"{key} must not be empty")
    return value


def _require_str_list(raw: dict[str, Any], key: str) -> tuple[str, ...]:
    value = raw.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _Refused(f"field_{key}_not_strings", f"{key} must be a list of strings")
    return tuple(value)


def _parse_manifest(raw: Any, *, directory_id: str) -> PackManifest:
    if not isinstance(raw, dict):
        raise _Refused("manifest_not_an_object")

    pack_id = _require_str(raw, "id")
    if not valid_pack_id(pack_id):
        raise _Refused("id_invalid", f"id {pack_id!r} does not match the pack-id rule")
    # The directory name IS the identity (skill_files precedent). Two names for
    # one pack would let a pack be installed under a name its own manifest does
    # not agree with, and the prompt would cite one while the UI showed the other.
    if pack_id != directory_id:
        raise _Refused(
            "id_directory_mismatch",
            f"manifest says {pack_id!r} but the directory is {directory_id!r}",
        )

    kind = _require_str(raw, "kind")
    if kind not in PACK_KINDS:
        raise _Refused("kind_unknown", f"kind {kind!r} is not one of {PACK_KINDS}")

    api_version = _require_str(raw, "api_version")
    if api_version not in SUPPORTED_API_VERSIONS:
        raise _Refused(
            "api_version_unsupported",
            f"api_version {api_version!r} is not one of {SUPPORTED_API_VERSIONS}",
        )

    resources_raw = raw.get("resources", [])
    if not isinstance(resources_raw, list):
        raise _Refused("resources_not_a_list")
    resources: list[ResourceDigest] = []
    seen: set[str] = set()
    for entry in resources_raw:
        if not isinstance(entry, dict):
            raise _Refused("resource_not_an_object")
        path = _require_str(entry, "path")
        digest = _require_str(entry, "sha256")
        size = entry.get("bytes")
        # bool 是 int 子类："bytes": true 会冒充 1 通过（与 persona block 的
        # order 同一纪律：显式排除 bool）。
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise _Refused(
                "resource_bytes_invalid", f"{path}: bytes must be a non-negative int"
            )
        if len(digest) != 64 or not all(ch in "0123456789abcdef" for ch in digest):
            raise _Refused(
                "resource_digest_malformed", f"{path}: sha256 is not 64 lowercase hex"
            )
        # A resource path is a RELATIVE path inside the pack. Absolute paths and
        # ".." would let a manifest point the verifier at a file outside the pack
        # -- the verification would then be of the wrong bytes. The rule is
        # textual and platform-independent: a Windows drive letter ("C:/x",
        # "C:x") and a UNC root ("//server/share") are absolute forms too, and
        # backslashes are separators on the platform this app ships on.
        text = path.replace("\\", "/")
        if (
            text.startswith("/")
            or ".." in PurePosixPath(text).parts
            or PureWindowsPath(text).drive
        ):
            raise _Refused("resource_path_escapes", f"{path}: must stay inside the pack")
        if text in seen:
            # 去重键用归一化后的 text：Windows 上 `a/b.json` 与 `a\b.json`
            # 是同一个文件，按原始 path 去重挡不住反斜杠变体。
            raise _Refused("resource_duplicate", f"{path} is declared twice")
        seen.add(text)
        resources.append(ResourceDigest(path=path, sha256=digest, bytes=size))

    return PackManifest(
        pack_id=pack_id,
        kind=kind,  # type: ignore[arg-type]
        api_version=api_version,
        name=_require_str(raw, "name"),
        author=_require_str(raw, "author", allow_empty=True),
        platform=_require_str(raw, "platform", allow_empty=True),
        entry=_require_str(raw, "entry", allow_empty=True),
        capabilities=_require_str_list(raw, "capabilities"),
        permissions=_require_str_list(raw, "permissions"),
        resources=tuple(resources),
    )


def load_manifest(pack_dir: Path) -> PackManifest | PackRefusal:
    """Parse and verify one pack directory. Never raises, never imports.

    Returns either the manifest or the refusal -- an exception here would make
    "this pack is bad" look like "the loader is broken", which are different
    things to a person reading a diagnostic.
    """

    directory_id = pack_dir.name
    if not valid_pack_id(directory_id):
        return PackRefusal("directory_id_invalid", directory_id)
    manifest_path = pack_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        return PackRefusal("manifest_missing", MANIFEST_NAME)
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return PackRefusal("manifest_unreadable", str(exc))
    try:
        return _parse_manifest(raw, directory_id=directory_id)
    except _Refused as refusal:
        return PackRefusal(refusal.code, refusal.detail)


def verify_resources(pack_dir: Path, manifest: PackManifest) -> tuple[PackRefusal, ...]:
    """Check every declared resource against the digest the manifest claims.

    Returns ALL mismatches, not the first: a pack where three files were edited
    should say three, or the author fixes them one install at a time.

    An UNLISTED file is not an error -- a pack may carry a README. What is an
    error is (a) a declared file that is missing or differs, and (b) executable
    code anywhere in the pack, listed or not.
    """

    refusals: list[PackRefusal] = []
    root = pack_dir.resolve()
    for item in manifest.resources:
        target = (pack_dir / item.path).resolve()
        # Re-check containment after resolve(): a symlink inside the pack can
        # point outside it, and the path check in the parser only sees the text.
        if root not in target.parents and target != root:
            refusals.append(PackRefusal("resource_path_escapes", item.path))
            continue
        if not target.is_file():
            refusals.append(PackRefusal("resource_missing", item.path))
            continue
        try:
            data = target.read_bytes()
        except OSError as exc:
            refusals.append(PackRefusal("resource_unreadable", f"{item.path}: {exc}"))
            continue
        actual = hashlib.sha256(data).hexdigest()
        if actual != item.sha256:
            refusals.append(
                PackRefusal(
                    "resource_digest_mismatch",
                    f"{item.path}: {actual} != {item.sha256}",
                )
            )
        elif len(data) != item.bytes:
            refusals.append(
                PackRefusal(
                    "resource_size_mismatch", f"{item.path}: {len(data)} != {item.bytes}"
                )
            )

    # 不跟随符号链接目录（os.walk + 剪枝）：本仓 requires-python 是 3.12，
    # Path.rglob("**") 在 3.12 会跟进目录链接——包内一个指向包外的链接会把
    # 扫描带到宿主机（成环则以 RecursionError 抛出，违背本函数「返回
    # refusal 而不抛」的形状）。声明的资源路径已做 resolve 包含校验，这里
    # 是同一防护在黑名单扫描一侧的补齐。
    for dirpath, dirnames, filenames in os.walk(pack_dir):
        parent = Path(dirpath)
        for name in tuple(dirnames):
            if (parent / name).is_symlink():
                dirnames.remove(name)
        for name in filenames:
            candidate = parent / name
            if candidate.is_symlink():
                continue
            if candidate.suffix.lower() in _EXECUTABLE_SUFFIXES:
                rel = candidate.relative_to(pack_dir).as_posix()
                refusals.append(PackRefusal("pack_carries_code", rel))
    return tuple(refusals)


def inspect_pack(pack_dir: Path) -> tuple[PackManifest | None, tuple[PackRefusal, ...]]:
    """Full check: manifest first, then resources. Install fails on any refusal."""

    loaded = load_manifest(pack_dir)
    if isinstance(loaded, PackRefusal):
        return None, (loaded,)
    refusals = verify_resources(pack_dir, loaded)
    if refusals:
        return None, refusals
    return loaded, ()

#: Where packs live under the data root: beside "skills" for the same reason
#: skills are there -- a directory IS the installation, and deleting it is the
#: uninstall. Mounted read-only: nothing in this module writes to a pack.
PACKS_DIRNAME = "packs"


@dataclass(frozen=True, slots=True)
class InstalledPack:
    """One pack that verified cleanly, ready to be read from."""

    manifest: PackManifest
    root: Path


@dataclass(frozen=True, slots=True)
class PackScan:
    """The result of scanning a packs directory: what is usable, what is not."""

    installed: tuple[InstalledPack, ...]
    refused: tuple[tuple[str, tuple[PackRefusal, ...]], ...]

    def by_kind(self, kind: PackKind) -> tuple[InstalledPack, ...]:
        return tuple(item for item in self.installed if item.manifest.kind == kind)


def scan_packs(packs_root: Path) -> PackScan:
    """Mount every pack under packs_root that verifies. Read-only.

    A refused pack does NOT stop the scan: one broken pack must not make the
    person's other packs disappear, and the refusal is reported so the reason is
    visible instead of looking like the pack was never installed.
    """

    installed: list[InstalledPack] = []
    refused: list[tuple[str, tuple[PackRefusal, ...]]] = []
    if not packs_root.is_dir():
        return PackScan(installed=(), refused=())
    resolved_root = packs_root.resolve()
    for child in sorted(packs_root.iterdir()):
        if not child.is_dir():
            continue
        # Containment is checked BEFORE any of the pack's bytes are read: a
        # directory symlinked out of the packs root is refused without first
        # reading and hashing the outside files it points at. The mount then
        # uses the RESOLVED path, so "mounted read-only from packs/" describes
        # the directory the bytes actually live in.
        root = child.resolve()
        if root.parent != resolved_root:
            refused.append(
                (child.name, (PackRefusal("pack_escapes_packs_root", str(root)),))
            )
            continue
        manifest, refusals = inspect_pack(child)
        if manifest is None:
            refused.append((child.name, refusals))
            continue
        installed.append(InstalledPack(manifest=manifest, root=root))
    return PackScan(installed=tuple(installed), refused=tuple(refused))


def persona_profile_from_pack(pack: InstalledPack) -> PersonaProfile:
    """Convert a verified persona pack into the runtime's profile shape.

    Pure function over the pack: reads ONLY declared resources through the
    pack's own containment guard, validates the blocks file's shapes, and
    returns the frozen PersonaProfile the versioned registry accepts. The
    profile id IS the pack id -- one pack, one profile, and a registry
    collision means two packs claimed one identity (the scan already forbids
    duplicate directory names).

    The conversion is data-only (no dynamic imports, no callables): the same
    line ADR draws for content packs generally, drawn again here.
    """

    if pack.manifest.kind != "persona":
        raise ValueError(
            f"persona_profile_from_pack requires kind='persona', got {pack.manifest.kind!r}"
        )
    # 声明面与读取面用同一份归一化文本：清单写成 ./blocks.json 也能通过
    # 路径校验，按原始字符串比较会让文件与哈希都正确的包以「未声明」被拒，
    # 报错与事实不符。
    declared = {
        PurePosixPath(item.path.replace("\\", "/")).as_posix()
        for item in pack.manifest.resources
    }
    # blocks.json 本身也必须是声明过的资源：它决定提示词读哪些文件、按什么
    # 顺序与段落组装。未声明的文件不过哈希校验（README 可以不带哈希），
    # 驱动提示词的文件留在审计面之外等于开了一条未经校验的注入路径。
    if "blocks.json" not in declared:
        raise ValueError(
            "persona pack blocks.json must be a declared resource; "
            "the file that drives the prompt must be covered by the manifest's hashes"
        )
    raw = json.loads(read_resource(pack, "blocks.json").decode("utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("blocks"), list):
        raise ValueError("persona pack blocks.json must be an object with a blocks list")
    blocks: list[PersonaBlockSpec] = []
    for index, block in enumerate(raw["blocks"]):
        if not isinstance(block, dict):
            raise ValueError(f"persona block {index} is not an object")
        order = block.get("order")
        section = block.get("section")
        file = block.get("file")
        if isinstance(order, bool) or not isinstance(order, int) or order < 0:
            raise ValueError(f"persona block {index}: order must be a non-negative int")
        if not isinstance(section, str) or not section.strip():
            raise ValueError(f"persona block {index}: section must be non-empty")
        if not isinstance(file, str) or not file.strip():
            raise ValueError(f"persona block {index}: file must be non-empty")
        declared_path = PurePosixPath(file.replace("\\", "/")).as_posix()
        if declared_path not in declared:
            raise ValueError(
                f"persona block {index}: {file!r} is not a declared resource; "
                "a blocks file may only reference files the manifest verified"
            )
        text = read_resource(pack, declared_path).decode("utf-8")
        if not text.strip():
            raise ValueError(f"persona block {index}: {file!r} is empty")
        blocks.append(
            PersonaBlockSpec(
                id=f"{pack.manifest.pack_id}.block-{order}",
                version=pack.manifest.api_version,
                order=order,
                section=section,
                text=text,
            )
        )
    if not blocks:
        raise ValueError("a persona pack must declare at least one block")
    if DEFAULT_PERSONA_PROFILE_REGISTRY.select(pack.manifest.pack_id) is not None:
        # 包 id 与内置人格同处一个命名空间；重名的包如果走到装配期 register
        # 会以 ValueError 打挂整个 Core。在这里显式拒绝，让它走「转换失败、
        # 诊断可见」的既有通道（scan 报 installed，failures 报 unusable）。
        raise ValueError(
            f"persona pack id {pack.manifest.pack_id!r} collides with a built-in persona profile"
        )
    return PersonaProfile(
        id=pack.manifest.pack_id,
        version=pack.manifest.api_version,
        blocks=tuple(blocks),
    )


def read_resource(pack: InstalledPack, relative: str) -> bytes:
    """Read one file from a mounted pack, refusing anything outside it.

    The manifest already checked declared paths; this is the reader's own guard,
    because a caller can ask for a path the manifest never mentioned.
    """

    target = (pack.root / relative).resolve()
    if pack.root not in target.parents and target != pack.root:
        raise ValueError(f"{relative!r} escapes the pack")
    return target.read_bytes()

def persona_registry_from_scan(
    scan: PackScan,
) -> tuple[tuple[PersonaProfile, ...], tuple[tuple[str, str], ...]]:
    """Convert every mounted persona pack; a failed conversion is skipped aloud.

    Returns PROFILES plus per-pack conversion failures ``(pack_id, reason)``,
    not a registry: building a registry is the caller's composition decision
    (which pack is ACTIVE is a product selection that does not exist yet --
    registering into DEFAULT would make the newest pack silently win, which
    is a decision nobody made).

    A pack that verified at mount time but fails conversion is logged AND
    returned in the failure list: one bad pack must not take the registry
    down, and the diag surface must be able to tell "no persona pack
    installed" from "installed but unusable" -- the scan reports it as
    installed, so only this list carries the second fact.
    """

    profiles: list[PersonaProfile] = []
    failures: list[tuple[str, str]] = []
    for item in scan.installed:
        if item.manifest.kind != "persona":
            continue
        try:
            profiles.append(persona_profile_from_pack(item))
        except (ValueError, OSError) as exc:
            # JSONDecodeError 是 ValueError 的子类，同一个捕获面已经覆盖。
            logger.warning(
                "persona pack %s failed conversion and is skipped: %s",
                item.manifest.pack_id,
                exc,
            )
            failures.append((item.manifest.pack_id, str(exc)))
            continue
    return tuple(profiles), tuple(failures)

@dataclass(frozen=True, slots=True)
class PersonaSelection:
    """The profile a turn will speak with, and why it may not be the request."""

    selected: PersonaProfile
    fallback_reason: str | None = None


def persona_registry_from_pack_selection(
    registry: PersonaProfileRegistry,
    selection: str | None,
    *,
    default_profile_id: str,
) -> PersonaSelection:
    """Resolve ONE persona id against a merged registry, fail-soft to default.

    The env selection (SORA_PERSONA_PROFILE) is a request, not a guarantee: an
    unknown id must fall back to the shipped persona AND say so (the fallback
    reason reaches diag), because silently pretending the selection does not
    exist is how "I installed a persona and she sounds the same" becomes
    unexplainable. A blank/None selection is the shipped behavior, unchanged.
    """

    requested = (selection or "").strip()
    if not requested:
        selected = (
            registry.select(default_profile_id)
            or DEFAULT_PERSONA_PROFILE_REGISTRY.select(default_profile_id)
        )
        if selected is None:
            raise ValueError(f"default persona profile not registered: {default_profile_id}")
        return PersonaSelection(selected=selected)
    candidate = registry.select(requested)
    if candidate is not None:
        return PersonaSelection(selected=candidate)
    fallback = registry.select(default_profile_id) or (
        DEFAULT_PERSONA_PROFILE_REGISTRY.select(default_profile_id)
    )
    if fallback is None:
        raise ValueError(f"default persona profile not registered: {default_profile_id}")
    return PersonaSelection(
        selected=fallback,
        fallback_reason=(f'persona {requested!r} is not a known profile; '
                         f'using {default_profile_id!r}'),
    )