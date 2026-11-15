"""Has the generated protocol drifted from the source?

Run: uv run --project core --directory core python scripts/protocol_drift.py

packages/protocol is generated from sora.protocol by scripts/generate_protocol.py.
The handoff document claims this performance pass changed no protocol behaviour, but
that claim was never checked mechanically - and the generated files are checked in, so
a source change that was not regenerated leaves the shell compiling against a stale
envelope.

The generator writes to a fixed path relative to the repository root, so this
regenerates in place and compares the before/after digests; a --out flag would change
the generator's interface, which is more than a checker should do. Exit code is
non-zero when they differ. Nothing is repaired: the comparison happens after the run,
so a drifted file is reported rather than silently rewritten into agreement.

Every file under packages/protocol is tracked except package.json, which is written by
hand. A generated file nobody tracks is drift nobody can see.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from sora.subproc import run_bounded

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "core" / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

GENERATOR = ROOT / "core" / "scripts" / "generate_protocol.py"
PACKAGE = ROOT / "packages" / "protocol"
#: Hand-written, so it is not part of the regeneration comparison.
HAND_WRITTEN = frozenset({"package.json"})


def tracked_files() -> tuple[str, ...]:
    """Every generated file, as a path relative to the package.

    Discovered rather than listed: a generator change that adds an output used to be
    invisible to this checker unless somebody remembered to extend the tuple.
    """

    return tuple(
        sorted(
            path.relative_to(PACKAGE).as_posix()
            for path in PACKAGE.rglob("*")
            if path.is_file() and path.relative_to(PACKAGE).as_posix() not in HAND_WRITTEN
        )
    )


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    # The generator writes to a fixed path relative to the repository root, so the
    # comparison is done by regenerating in place and comparing before/after. The
    # alternative - a --out flag - would change the generator's interface, which is
    # more than a checker should do.
    before = {name: digest(PACKAGE / name) for name in tracked_files()}

    # Bounded: this ran the generator with no deadline at all, so a generator that
    # stalled would leave the whole gate waiting rather than reporting red.
    result = run_bounded(
        [str(PY), str(GENERATOR)], cwd=ROOT / "core", timeout_s=600
    )
    if result.timed_out:
        print("protocol generation hit its 600s deadline; the tree was stopped")
        print((result.stdout + result.stderr)[-400:])
        print("PROTOCOL_DRIFT_FAILED")
        return 1
    if result.returncode != 0:
        # The generator's stderr can contain characters this console cannot encode
        # (paths under a non-ASCII user name, for instance), which would kill the
        # checker while reporting a failure - the worst possible time to crash.
        print("generator failed:")
        detail = (result.stderr or result.stdout or "")[-2000:]
        print(detail.encode("ascii", "backslashreplace").decode("ascii"))
        print("PROTOCOL_DRIFT_FAILED")
        return 1

    after = {name: digest(PACKAGE / name) for name in tracked_files()}

    drifted = sorted(
        name
        for name in set(before) | set(after)
        if before.get(name) != after.get(name)
    )

    print(f"generated files checked: {len(after)}")
    if drifted:
        print()
        print("DRIFT: the checked-in protocol did not match its source")
        for name in drifted:
            print(f"   packages/protocol/{name}")
        print()
        print("This means either the source changed without regenerating, or the")
        print("generator is not deterministic. Both are worth knowing.")
        print("PROTOCOL_DRIFT_FAILED")
        return 1

    print("regeneration produced byte-identical output")
    print("PROTOCOL_DRIFT_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
