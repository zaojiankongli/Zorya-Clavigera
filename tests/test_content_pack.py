"""B4: content packs are data, verified before use, and never imported.

The survey's landing point for B4 was "manifest parsing + resource hash check,
and NOT importing pack Python under any path". The second half is the one a test
has to prove rather than assert by comment: a loader that imported a pack module
would pass every manifest check while running arbitrary code at load time.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

from sora.capability.content_pack import (
    MANIFEST_NAME,
    SUPPORTED_API_VERSIONS,
    inspect_pack,
    load_manifest,
    valid_pack_id,
    verify_resources,
)

REPO = Path(__file__).resolve().parents[1]


def _write_pack(
    root: Path,
    *,
    pack_id: str = "calm-persona",
    kind: str = "persona",
    api_version: str = "1",
    resources: dict[str, bytes] | None = None,
    declare: bool = True,
    extra: dict[str, object] | None = None,
) -> Path:
    pack_dir = root / pack_id
    pack_dir.mkdir(parents=True)
    listed = resources if resources is not None else {"prompt.md": b"you are calm\n"}
    for name, data in listed.items():
        target = pack_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = {
        "id": pack_id,
        "kind": kind,
        "api_version": api_version,
        "name": "Calm",
        "author": "someone",
        "platform": "windows",
        "entry": "prompt.md",
        "capabilities": ["chat"],
        "permissions": [],
        "resources": [
            {
                "path": name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
            for name, data in listed.items()
        ]
        if declare
        else [],
    }
    manifest.update(extra or {})
    (pack_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    return pack_dir


# --- the happy path exists, or the rest of the file proves nothing ----------


def test_a_well_formed_pack_loads(tmp_path: Path) -> None:
    manifest = load_manifest(_write_pack(tmp_path))
    assert not hasattr(manifest, "code")
    assert manifest.pack_id == "calm-persona"
    assert manifest.kind == "persona"
    assert [item.path for item in manifest.resources] == ["prompt.md"]


def test_a_well_formed_pack_passes_inspection(tmp_path: Path) -> None:
    manifest, refusals = inspect_pack(_write_pack(tmp_path))
    assert refusals == ()
    assert manifest is not None


# --- identity ---------------------------------------------------------------


def test_the_directory_name_is_the_identity(tmp_path: Path) -> None:
    """A pack must not be installable under a name its own manifest denies."""

    pack_dir = _write_pack(tmp_path, pack_id="calm-persona")
    body = json.loads((pack_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    body["id"] = "something-else"
    (pack_dir / MANIFEST_NAME).write_text(json.dumps(body), encoding="utf-8")
    loaded = load_manifest(pack_dir)
    assert getattr(loaded, "code", None) == "id_directory_mismatch"


@pytest.mark.parametrize("bad", ["../escape", "Upper", "", "a" * 65, ".hidden"])
def test_an_invalid_pack_id_is_refused(bad: str) -> None:
    assert not valid_pack_id(bad)


def test_an_unsupported_api_version_is_refused(tmp_path: Path) -> None:
    pack_dir = _write_pack(tmp_path, api_version="999")
    loaded = load_manifest(pack_dir)
    assert getattr(loaded, "code", None) == "api_version_unsupported"
    assert "999" not in SUPPORTED_API_VERSIONS


def test_an_unknown_kind_is_refused(tmp_path: Path) -> None:
    loaded = load_manifest(_write_pack(tmp_path, kind="plugin"))
    assert getattr(loaded, "code", None) == "kind_unknown"

# --- resources --------------------------------------------------------------


def test_a_tampered_resource_is_refused(tmp_path: Path) -> None:
    pack_dir = _write_pack(tmp_path)
    (pack_dir / "prompt.md").write_bytes(b"you are EVIL\n")
    manifest, refusals = inspect_pack(pack_dir)
    assert manifest is None
    assert [r.code for r in refusals] == ["resource_digest_mismatch"]


def test_every_mismatch_is_reported_not_just_the_first(tmp_path: Path) -> None:
    """Three edited files must say three, or the author fixes them one at a time."""

    pack_dir = _write_pack(
        tmp_path,
        resources={"a.md": b"a", "b.md": b"b", "c.md": b"c", "keep.md": b"k"},
    )
    for name in ("a.md", "b.md", "c.md"):
        (pack_dir / name).write_bytes(b"tampered")
    _manifest, refusals = inspect_pack(pack_dir)
    assert sorted(r.detail.split(":")[0] for r in refusals) == ["a.md", "b.md", "c.md"]


def test_a_missing_resource_is_refused(tmp_path: Path) -> None:
    pack_dir = _write_pack(tmp_path)
    (pack_dir / "prompt.md").unlink()
    _manifest, refusals = inspect_pack(pack_dir)
    assert [r.code for r in refusals] == ["resource_missing"]


def test_a_resource_path_may_not_escape_the_pack(tmp_path: Path) -> None:
    """Otherwise the verifier is checking bytes the pack does not own."""

    outside = tmp_path / "outside.md"
    outside.write_bytes(b"not yours")
    pack_dir = _write_pack(tmp_path / "packs")
    body = json.loads((pack_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    body["resources"] = [
        {
            "path": "../../outside.md",
            "sha256": hashlib.sha256(b"not yours").hexdigest(),
            "bytes": len(b"not yours"),
        }
    ]
    (pack_dir / MANIFEST_NAME).write_text(json.dumps(body), encoding="utf-8")
    loaded = load_manifest(pack_dir)
    assert getattr(loaded, "code", None) == "resource_path_escapes"


def test_verify_resources_can_be_called_on_its_own(tmp_path: Path) -> None:
    """The two halves are usable separately: a caller that already holds a
    manifest (an update check, say) must not have to re-parse the file."""

    pack_dir = _write_pack(tmp_path)
    manifest = load_manifest(pack_dir)
    assert not hasattr(manifest, "code")
    assert verify_resources(pack_dir, manifest) == ()
    (pack_dir / "prompt.md").write_bytes(b"changed")
    assert [r.code for r in verify_resources(pack_dir, manifest)] == [
        "resource_digest_mismatch"
    ]


def test_an_unlisted_file_is_allowed(tmp_path: Path) -> None:
    """A README is not an attack. Only DECLARED files are digest-checked."""

    pack_dir = _write_pack(tmp_path)
    (pack_dir / "README.txt").write_text("about this pack", encoding="utf-8")
    manifest, refusals = inspect_pack(pack_dir)
    assert refusals == ()
    assert manifest is not None


@pytest.mark.parametrize(
    "suffix",
    [
        ".py",
        ".pyc",
        ".dll",
        ".exe",
        ".ps1",
        ".sh",
        ".bat",
        ".cmd",
        ".scr",
        ".msi",
        ".vbs",
        ".lnk",
        ".js",
        ".jar",
    ],
)
def test_a_pack_carrying_executable_code_is_refused(tmp_path: Path, suffix: str) -> None:
    """ADR: content packs are DATA. A pack shipping a program is refused whether
    or not it is declared -- an undeclared .py is exactly the interesting case."""

    pack_dir = _write_pack(tmp_path)
    (pack_dir / f"sneaky{suffix}").write_bytes(b"MZ...")
    _manifest, refusals = inspect_pack(pack_dir)
    assert [r.code for r in refusals] == ["pack_carries_code"]
    assert refusals[0].detail == f"sneaky{suffix}"


# --- the acceptance line: nothing ever imports pack code --------------------


def test_the_loader_never_imports_anything(tmp_path: Path, monkeypatch) -> None:
    """A pack containing a module must not cause that module to execute.

    Proved by effect, not by reading source: a real .py file that writes a
    sentinel on import, inspected through the public API, must leave no sentinel.
    """

    pack_dir = _write_pack(tmp_path)
    sentinel = tmp_path / "IMPORTED"
    (pack_dir / "payload.py").write_text(
        f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('ran')\n",
        encoding="utf-8",
    )
    _manifest, refusals = inspect_pack(pack_dir)
    assert [r.code for r in refusals] == ["pack_carries_code"]
    assert not sentinel.exists(), "inspecting a pack IMPORTED its Python"


def test_the_module_has_no_import_machinery() -> None:
    """Statically: no importlib/exec/eval anywhere in the loader.

    The effect test above proves today's code does not run pack files; this
    proves the mechanism to do so is absent, so it cannot appear in a branch the
    test above does not reach.
    """

    source = (REPO / "core" / "src" / "sora" / "capability" / "content_pack.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    forbidden = {"importlib", "runpy", "exec", "eval", "__import__", "compile"}
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            used.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            used.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            used.add(node.func.id)
    assert not (used & forbidden), f"the pack loader can execute code: {sorted(used & forbidden)}"


def test_the_pack_loader_is_not_on_the_import_path_of_a_pack(tmp_path: Path) -> None:
    """sys.modules must not gain an entry named after the pack's directory."""

    pack_dir = _write_pack(tmp_path)
    before = set(sys.modules)
    inspect_pack(pack_dir)
    assert set(sys.modules) - before == set()
    assert pack_dir.name not in sys.modules

# --- read-only mounting -----------------------------------------------------


def test_scanning_mounts_the_good_packs(tmp_path: Path) -> None:
    from sora.capability.content_pack import scan_packs

    _write_pack(tmp_path, pack_id="calm-persona")
    _write_pack(tmp_path, pack_id="warm-theme", kind="theme")
    scan = scan_packs(tmp_path)
    assert [item.manifest.pack_id for item in scan.installed] == ["calm-persona", "warm-theme"]
    assert [item.manifest.pack_id for item in scan.by_kind("theme")] == ["warm-theme"]


def test_one_broken_pack_does_not_hide_the_others(tmp_path: Path) -> None:
    """A single tampered pack must not make the person's other packs disappear.

    The refused one is REPORTED, so "my pack is missing" has a reason attached
    instead of looking like it was never installed.
    """

    from sora.capability.content_pack import scan_packs

    _write_pack(tmp_path, pack_id="good-persona")
    bad = _write_pack(tmp_path, pack_id="bad-persona")
    (bad / "prompt.md").write_bytes(b"tampered")
    scan = scan_packs(tmp_path)
    assert [item.manifest.pack_id for item in scan.installed] == ["good-persona"]
    assert [name for name, _ in scan.refused] == ["bad-persona"]
    assert scan.refused[0][1][0].code == "resource_digest_mismatch"


def test_a_missing_packs_directory_is_an_empty_scan_not_an_error(tmp_path: Path) -> None:
    from sora.capability.content_pack import scan_packs

    scan = scan_packs(tmp_path / "does-not-exist")
    assert scan.installed == ()
    assert scan.refused == ()


def test_reading_a_resource_cannot_escape_the_pack(tmp_path: Path) -> None:
    """The reader keeps its own guard: a caller may ask for a path the manifest
    never mentioned, and the answer must not be bytes from outside the pack."""

    from sora.capability.content_pack import read_resource, scan_packs

    _write_pack(tmp_path, pack_id="calm-persona")
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"not yours")
    pack = scan_packs(tmp_path).installed[0]
    assert read_resource(pack, "prompt.md") == b"you are calm\n"
    with pytest.raises(ValueError):
        read_resource(pack, "../secret.txt")


def test_the_mount_is_read_only_in_the_sense_that_matters() -> None:
    """Nothing in the module opens a pack for writing.

    "Read-only mount" is a claim about this module, so it is checked against
    this module: no write_text / write_bytes / open(..., 'w') on pack paths.
    """

    source = (
        REPO / "core" / "src" / "sora" / "capability" / "content_pack.py"
    ).read_text(encoding="utf-8")
    for forbidden in ("write_text", "write_bytes", "mkdir(", "unlink(", "rmtree("):
        assert forbidden not in source, (
            f"the pack loader writes ({forbidden}); packs are mounted read-only"
        )

# --- the consumer: scan_packs must reach the diagnostic page ----------------


def test_diag_get_reports_the_packs() -> None:
    handler = (
        REPO / "core" / "src" / "sora" / "ipc" / "handlers" / "system.py"
    ).read_text(encoding="utf-8")
    block = handler.split("async def diag_get", 1)[1].split("async def ", 1)[0]
    assert "content_packs" in block, "diag_get stopped reading the pack scan"
    assert '"packs": packs_state' in block, "diag_get no longer sends the packs field"


def test_the_composition_root_actually_scans() -> None:
    """The exact B4 gap: a verified loader with no caller.

    The scan could be perfect and still prove nothing if nothing ever calls it
    -- which is what the slice doc recorded before this round.
    """

    source = (REPO / "core" / "src" / "sora" / "app.py").read_text(encoding="utf-8")
    assert "scan_packs(paths.data / PACKS_DIRNAME)" in source, (
        "nothing scans the packs directory; the loader has no consumer again"
    )
    assert "content_packs=pack_scan" in source, (
        "the scan is discarded instead of reaching the context"
    )


def test_the_settings_page_renders_the_packs() -> None:
    page = (REPO / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    assert "diag-packs" in page
    assert "packsLine(diag.packs)" in page


def test_a_refusal_reason_is_written_in_words_a_person_can_read() -> None:
    """Core reports a closed code; the page owns the phrasing.

    A page that printed the raw code would be honest and useless. The map must
    cover every code the loader can produce -- so this compares the two sets
    rather than spot-checking a few.
    """

    import re as _re

    loader = (REPO / "core" / "src" / "sora" / "capability" / "content_pack.py").read_text(
        encoding="utf-8"
    )
    codes = set(_re.findall(r'PackRefusal\("([a-z_]+)"', loader))
    # Codes raised through _Refused(...) count too -- they reach the same surface.
    codes |= set(_re.findall(r'_Refused\("([a-z_]+)"', loader))
    assert codes, "no refusal codes found; the regex rotted"

    page = (REPO / "shell" / "src" / "components" / "SettingsPanel.vue").read_text(
        encoding="utf-8"
    )
    mapping = page.split("PACK_REFUSAL_TEXT", 1)[1].split("};", 1)[0]
    translated = set(_re.findall(r"^\s{2}([a-z_]+):", mapping, _re.M))
    missing = sorted(codes - translated)
    assert not missing, (
        f"these refusal codes would be shown to the person as raw codes: {missing}"
    )

    # field_{key}_missing / field_{key}_empty / field_{key}_not_strings 由验证器
    # 按字段名动态生成，字面量正则取不到；页面必须按后缀翻译这一族。
    templates = set(_re.findall(r'_Refused\(f"(field_\{key\}_[a-z_]+)"', loader))
    assert templates, "no dynamic field codes found; the regex rotted"
    field_mapping = page.split("FIELD_REFUSAL_TEXT", 1)[1].split("};", 1)[0]
    field_translated = set(_re.findall(r"^\s{2}([a-z_]+):", field_mapping, _re.M))
    assert "FIELD_REFUSAL_TEXT[" in page, "the field map exists but refusalText never reads it"
    for template in sorted(templates):
        suffix = template.removeprefix("field_{key}_")
        assert suffix in field_translated, (
            f"{template} would be shown to the person as a raw code"
        )

    # 后缀覆盖不够：键名里的数字（sha256）会从页面正则的字符类下漏过去。
    # 用验证器真实使用的每个键实例化动态码，逐个过页面的正则。
    keys = set(
        _re.findall(r'_require_str(?:_list)?\(\s*(?:raw|entry),\s*"([a-z0-9_]+)"', loader)
    )
    assert "sha256" in keys, "key extraction rotted"
    page_pattern = _re.search(r"const field = /(\^field_.*?)/\.exec", page)
    assert page_pattern, "the page's field regex is gone"
    matcher = _re.compile(page_pattern.group(1))
    for key in sorted(keys):
        for suffix in ("missing", "empty", "not_strings"):
            code = f"field_{key}_{suffix}"
            assert matcher.match(code), f"{code} would be shown to the person as a raw code"


@pytest.mark.parametrize(
    "path",
    [
        "C:/outside.json",
        "C:outside.json",
        "\\\\server\\share\\f.json",
        "a\\..\\..\\outside.md",
        "\\absolute.md",
        "/absolute.md",
        "../outside.md",
    ],
)
def test_every_absolute_or_traversal_form_is_refused_by_the_parser(
    tmp_path: Path, path: str
) -> None:
    """文本规则必须在所有平台上拦住绝对路径与回溯。

    Windows 的盘符（含盘符相对路径）与 UNC 根也是绝对路径；反斜杠在
    应用运行的平台上是分隔符。解析阶段就地拒绝，轮不到 resolve() 兜底。
    """

    pack_dir = _write_pack(tmp_path)
    body = json.loads((pack_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    body["resources"] = [{"path": path, "sha256": "0" * 64, "bytes": 0}]
    (pack_dir / MANIFEST_NAME).write_text(json.dumps(body), encoding="utf-8")
    loaded = load_manifest(pack_dir)
    assert getattr(loaded, "code", None) == "resource_path_escapes", path


def test_a_pack_linked_out_of_the_root_is_refused_before_its_bytes_are_read(
    tmp_path: Path,
) -> None:
    """越界的包目录先判包含再读内容。

    外面的资源被篡改过：若扫描先读内容，报出来的会是哈希不符；
    只有先判包含，才会报 pack_escapes_packs_root——包外的文件一个字节
    都不应该被读进来哈希一遍。
    """

    from sora.capability.content_pack import scan_packs

    outside = _write_pack(tmp_path / "elsewhere", pack_id="linked-pack")
    (outside / "prompt.md").write_bytes(b"tampered")
    packs_root = tmp_path / "packs"
    packs_root.mkdir()
    link = packs_root / "linked-pack"
    try:
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
        else:
            os.symlink(outside, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"this platform will not create a directory link here: {exc}")
    scan = scan_packs(packs_root)
    assert scan.installed == ()
    assert [name for name, _ in scan.refused] == ["linked-pack"]
    assert scan.refused[0][1][0].code == "pack_escapes_packs_root"
