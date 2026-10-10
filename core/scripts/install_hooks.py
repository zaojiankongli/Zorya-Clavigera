"""Install the local pre-push perf gate hook (E12, opt-in, not CI).

Run: uv run --project core --directory core python scripts/install_hooks.py

Copies ``scripts/hooks/pre-push`` into ``.git/hooks/pre-push``. Idempotent:
re-running with unchanged source leaves the destination alone. Nothing is
installed automatically — running this script is each developer's explicit
action, which is the honest ceiling for "automation" in a repo with no
remote and no CI (design: perf-trigger-local-20261010.md).
"""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "scripts" / "hooks" / "pre-push"
DEST = ROOT / ".git" / "hooks" / "pre-push"


def main() -> int:
    if not SOURCE.is_file():
        print(f"hook source missing: {SOURCE}")
        return 1
    if not (ROOT / ".git").is_dir():
        print("not a git worktree — nothing to install")
        return 1
    (ROOT / ".git" / "hooks").mkdir(parents=True, exist_ok=True)
    if DEST.is_file():
        if DEST.read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8"):
            print("pre-push hook already up to date")
            return 0
        backup = DEST.with_suffix(".pre-push.bak")
        shutil.copy2(DEST, backup)
        print(f"existing hook backed up to {backup.name}")
    shutil.copy2(SOURCE, DEST)
    DEST.chmod(0o755)
    print(f"installed {DEST}")
    print("quick gate runs on push; skip with SORA_SKIP_PERF=1 (announced)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
