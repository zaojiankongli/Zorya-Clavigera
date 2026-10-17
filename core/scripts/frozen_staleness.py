"""Report whether the frozen Core is older than the source it packages.

Run: uv run --project core --directory core python scripts/frozen_staleness.py

Cheap on purpose: one directory walk, no build, no process start. That is what
lets it live in the fast part of the gate.

**Why this exists as its own member.** The full `frozen-smoke` starts the frozen
Core and checks it serves, which takes long enough that it is a `long_running`
member -- and `perf_all --quick` skips those. The consequence was recorded in
`frozen_smoke.py`'s own docstring: a freeze 14 rounds old went unnoticed because
no automated path looked at it. A stale artifact is not a bug in the code, but
any measurement taken from the packaged Core is then a measurement of different
code than the one in the tree, which is worse than not measuring.

**Exit code is always 0.** Staleness is a local condition: the artifact is
gitignored, the shell falls back to source, and most developers have not
re-frozen. A non-zero exit would redden every one of them, and they would learn
to ignore the member -- the failure mode this member exists to prevent. The
signal is the printed marker:

    FROZEN_CURRENT     the artifact contains the current source
    FROZEN_STALE       it does not; rebuild before trusting packaged behaviour
    FROZEN_ABSENT      no artifact at all (nothing to be stale)
    FROZEN_INCOMPLETE  exe present, `_internal/` missing: a partial build

A caller that wants to be strict can grep for `FROZEN_STALE`; a caller that just
wants the gate green gets it, with the answer printed where a reader will see it.
"""

from __future__ import annotations

import sys

import frozen_smoke


def main() -> int:
    exe = frozen_smoke.EXE
    internal = frozen_smoke.INTERNAL

    if not exe.exists():
        print(f"frozen exe not found: {exe}")
        print("FROZEN_ABSENT")
        return 0
    if not internal.is_dir():
        print(f"frozen exe exists but {internal.name}/ is missing: {exe.parent}")
        print("FROZEN_INCOMPLETE")
        return 0

    stale = frozen_smoke._report_staleness()  # noqa: SLF001 - the one shared check
    print("FROZEN_STALE" if stale else "FROZEN_CURRENT")
    return 0


if __name__ == "__main__":
    sys.exit(main())
