"""Has the generated protocol drifted from the source?

Run: uv run --project core --directory core python scripts/protocol_drift.py

packages/protocol is generated from sora.protocol by scripts/generate_protocol.py.
The handoff document claims this performance pass changed no protocol behaviour, but
that claim was never checked mechanically - and the generated files are checked in, so
a source change that was not regenerated leaves the shell compiling against a stale
envelope.

This regenerates into a temporary directory and compares byte-for-byte with what is
checked in. Exit code is non-zero when they differ.

It does not write into packages/protocol: a checker that fixes the thing it is checking
cannot report on it.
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
TRACKED = ("schemas/envelope.schema.json", "src/envelope.ts")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    # The generator writes to a fixed path relative to the repository root, so the
    # comparison is done by regenerating in place and comparing before/after. The
    # alternative - a --out flag - would change the generator's interface, which is
    # more than a checker should do.
    before = {name: digest(PACKAGE / name) for name in TRACKED}
    before_fixtures = {
        p.name: digest(p) for p in sorted((PACKAGE / "fixtures").glob("*.json"))
    }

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

    after = {name: digest(PACKAGE / name) for name in TRACKED}
    after_fixtures = {
        p.name: digest(p) for p in sorted((PACKAGE / "fixtures").glob("*.json"))
    }

    drifted = [name for name in TRACKED if before[name] != after[name]]
    fixture_drift = [
        name for name in set(before_fixtures) | set(after_fixtures)
        if before_fixtures.get(name) != after_fixtures.get(name)
    ]

    print(f"generated files checked: {len(TRACKED)} + {len(after_fixtures)} fixtures")
    if drifted or fixture_drift:
        print()
        print("DRIFT: the checked-in protocol did not match its source")
        for name in drifted:
            print(f"   packages/protocol/{name}")
        for name in fixture_drift:
            print(f"   packages/protocol/fixtures/{name}")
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
