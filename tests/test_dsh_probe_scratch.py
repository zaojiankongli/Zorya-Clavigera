import importlib.util as _ilu
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(r"C:\Users\饶策\Desktop\me\ai计划_new")
CORE = REPO / "core"


def line(label: str, value: object) -> None:
    print(f"{label}: {value!r}", flush=True)


line("cwd", os.getcwd())
for name in ("TEMP", "TMP", "TMPDIR", "SORA_TEST_TMP", "SORA_TEST_SCRATCH_GUARD"):
    line(f"env {name}", os.environ.get(name))
line("tempfile.tempdir (before)", tempfile.tempdir)
line("tempfile.gettempdir() (before)", tempfile.gettempdir())
line("conftest imported", "conftest" in sys.modules)

_spec = _ilu.spec_from_file_location("conftest", REPO / "tests" / "conftest.py")
conftest = _ilu.module_from_spec(_spec)
sys.modules["conftest"] = conftest
_spec.loader.exec_module(conftest)


line("PINNED_SCRATCH_ROOT", conftest.PINNED_SCRATCH_ROOT)
line("tempfile.tempdir (after conftest import)", tempfile.tempdir)
line("tempfile.gettempdir() (after conftest import)", tempfile.gettempdir())
line("env TEMP (after)", os.environ.get("TEMP"))

inside = Path(tempfile.gettempdir()).resolve()
line("tempdir inside worktree?", inside == REPO or REPO in inside.parents)
line("would pytest tmp root be", inside / "pytest-of-dshprobe")
