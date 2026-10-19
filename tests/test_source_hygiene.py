r"""Source hygiene fences for the two defect shapes a mutation probe leaves behind.

WHY THIS EXISTS
---------------
2026-10-19, the sealed-window/webview verification round mutated
`shell/src-tauri/src/lib.rs` on purpose (remove the single wiring call), ran the
suite, and then failed to restore it: the working tree shipped

    let root = data_root();
    // MUTATION: call removed
    let core = core_dir();

with the call `apply_webview_data_dir_override(&root)` gone. Unit tests for the
pure planner stayed green (they never look at `run()`), and only the source
assertion added for exactly this gap went red -- `cargo test`: 52 passed,
1 failed (`run_actually_calls_the_webview_data_dir_override`).

The same round left a literal NUL byte inside the Rust string
`"SoraVaultWatch<NUL>"`. Rust accepts it, but every text tool that sniffs the
file then treats `lib.rs` as binary (the repository editor refused to edit it),
so the next agent cannot use the normal tooling on the file.

Both are process defects, not product logic, and both are cheap to fence:

1. **No mutation marker survives** in product source. A probe is allowed to
   write one; the restore must remove it before the tree is trusted. The check
   is exact-token `MUTATION:` so ordinary prose about mutations in tests/docs
   is unaffected (docs are not scanned).
2. **No NUL byte in text source.** A text file that contains NUL is almost
   always a botched byte-level restore or an escape that a tool interpreted;
   the fix is the explicit escape spelling (`\u{0}` in Rust), never the raw byte.

Scope is product code only: `core/src/sora`, `shell/src`, `shell/src-tauri/src`.
Docs and dist/ are deliberately out of scope (they describe mutations).

These tests read bytes, so they cost milliseconds and add no runtime edge.
"""

from __future__ import annotations

from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO = TESTS_DIR.parent

TEXT_SUFFIXES = {".py", ".rs", ".ts", ".vue", ".mjs", ".js", ".json", ".html", ".css"}

SOURCE_ROOTS = (
    REPO / "core" / "src" / "sora",
    REPO / "shell" / "src",
    REPO / "shell" / "src-tauri" / "src",
)

MUTATION_TOKEN = b"MUTATION:"


def _text_files() -> list[Path]:
    files: list[Path] = []
    for root in SOURCE_ROOTS:
        assert root.is_dir(), f"source root disappeared: {root}"
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix in TEXT_SUFFIXES:
                files.append(path)
    return files


def _display(path: Path) -> str:
    """Repo-relative when possible; probes live in tmp_path, which is not under REPO."""
    return str(path.relative_to(REPO)) if path.is_relative_to(REPO) else str(path)


def _mutation_marker_hits(files: list[Path]) -> list[str]:
    hits: list[str] = []
    for path in files:
        for number, line in enumerate(path.read_bytes().splitlines(), start=1):
            if MUTATION_TOKEN in line:
                text = line.strip().decode("utf-8", "replace")[:100]
                hits.append(f"{_display(path)}:{number}: {text}")
    return hits


def _nul_byte_hits(files: list[Path]) -> list[str]:
    hits: list[str] = []
    for path in files:
        if b"\x00" in path.read_bytes():
            hits.append(_display(path))
    return hits


# The fence must be seen to work on a tree that really contains both shapes --
# a scanner that silently matched zero files would pass this file forever.
def test_the_scanner_sees_a_marker_and_a_nul_byte(tmp_path: Path) -> None:
    probe = tmp_path / "probe.rs"
    probe.write_bytes(b'fn run() {\n    // MUTATION: call removed\n    let x = "a\x00b";\n}\n')
    assert _mutation_marker_hits([probe]), "the marker scanner matched nothing on a known marker"
    assert _nul_byte_hits([probe]), "the NUL scanner matched nothing on a known NUL byte"


def test_no_mutation_marker_survives_in_product_source() -> None:
    files = _text_files()
    # Guard against a path typo silently turning the fence into a no-op: the
    # product tree is far larger than this, so a handful would mean a wrong root.
    assert len(files) > 50, f"only {len(files)} source files scanned -- wrong roots?"
    hits = _mutation_marker_hits(files)
    assert not hits, (
        "a mutation probe was left behind in product source; restore the line "
        "instead of trusting the suite (a removed wiring call can stay invisible "
        "to every unit test):\n" + "\n".join(hits)
    )


def test_no_nul_byte_in_product_text_source() -> None:
    files = _text_files()
    assert len(files) > 50, f"only {len(files)} source files scanned -- wrong roots?"
    hits = _nul_byte_hits(files)
    assert not hits, (
        "a text source file contains a NUL byte (almost always a botched "
        "byte-level restore); write the escape spelling instead:\n" + "\n".join(hits)
    )
