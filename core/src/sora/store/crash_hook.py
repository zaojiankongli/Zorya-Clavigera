"""Test-only crash injection for the staged plaintext -> encrypted conversion.

WHY THIS EXISTS
---------------
The conversion's crash windows have only ever been reasoned about by reading code
(`docs/compose/spec/privacy-vault-conversion-design-20261019.md` §4.4 and U4):
"before the swap", "after the swap but before the marker is consumed", and "after the
swap but before the stale sidecars are dropped". §4.4 claims the first two recover and
U4 says the third cannot even be detected reliably, because a SQLite WAL header is
identical for a plaintext and an encrypted database (measured 2026-10-19: both start
`377f0682...` -- only the page frames are encrypted).

A claim about a crash cannot be tested from the inside: the process must die without
running `finally`, cleanup, or buffered writes. So this module offers exactly one
primitive -- `maybe_crash(point)` -- that hard-exits when the environment names the
current point. It is inert unless `SORA_CONVERSION_CRASH_AT` is set to that point.

SAFETY
------
* The variable is NOT in the shell's `PROVIDER_ENV_ALLOWLIST`, so it cannot be set
  through the user-facing provider configuration file; it only exists for a test
  process that sets it itself. `tests/test_conversion_crash_hooks.py` pins both facts.
* Production code cannot accidentally crash: with the variable unset every call is one
  `os.environ.get` and a comparison.
* `os._exit` (not `raise`) is deliberate: raising would be caught by the
  conversion's own `except Exception` handler (backup.py) and turned into a recorded
  failure -- that is not a crash, and testing it would prove the wrong thing.
"""

from __future__ import annotations

import os

#: Environment variable naming the crash point to abort at. Test-only; see module docs.
CRASH_AT_ENV = "SORA_CONVERSION_CRASH_AT"

#: Exit code used by the injected crash, distinguishable from ordinary failures.
CRASH_EXIT_CODE = 89

#: Points understood by the conversion path, in execution order.
POINTS: tuple[str, ...] = (
    "before-swap",  # candidate written, live database untouched
    "after-swap",  # live file replaced, stale sidecars not yet dropped
    "after-adopt",  # adoption returned success, marker not yet consumed
)


def maybe_crash(point: str) -> None:
    """Hard-exit the process if the environment asks this point to crash."""
    if point not in POINTS:
        raise ValueError(f"unknown conversion crash point: {point}")
    if os.environ.get(CRASH_AT_ENV, "").strip() == point:
        os._exit(CRASH_EXIT_CODE)
