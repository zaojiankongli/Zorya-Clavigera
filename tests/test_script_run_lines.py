# 门禁点名的脚本必须在文件头写清怎么运行。
#
# 仓库的约定是「命令写在脚本自己的文件头里」。这条门只对 verify_tree.py 点名的那批
# 脚本较真：它们是读者从门列表能直接找到的入口，一份没有运行方式的入口等于让人猜。
# 记号接受中文与英文：运行 / 用法 / Usage / Run。
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "core" / "scripts"
VERIFY_TREE = SCRIPTS / "verify_tree.py"

RUN_LINE = re.compile(r"(运行|用法|Usage|Run with|Run)\s*[:：]")
REFERENCED = re.compile(r"scripts/([A-Za-z0-9_./-]+\.py)")


def _named_scripts() -> list[str]:
    source = VERIFY_TREE.read_text(encoding="utf-8")
    names = sorted({Path(m.group(1)).name for m in REFERENCED.finditer(source)})
    assert names, "门禁列表没被解析出来，这条门就是空的"
    return names


def test_every_gate_script_states_how_it_is_run() -> None:
    missing = []
    for name in _named_scripts():
        path = SCRIPTS / name
        if not path.is_file():
            continue
        if not RUN_LINE.search(path.read_text(encoding="utf-8")[:2000]):
            missing.append(name)
    assert not missing, (
        "这些被 verify_tree 点名的脚本没写运行方式（读者只能从文件头知道怎么跑）:"
        f" {missing}"
    )


def test_every_named_script_still_exists() -> None:
    """点名一个已经删掉的脚本，读者会去找一个不存在的入口。"""

    gone = [name for name in _named_scripts() if not (SCRIPTS / name).is_file()]
    assert not gone, f"门禁列表点名的脚本已经不在：{gone}"


def test_the_run_line_is_a_command_not_just_a_word() -> None:
    """文件头的运行方式里要有能照着敲的命令，不能只有「运行：」三个字。"""

    thin: list[str] = []
    for name in _named_scripts():
        path = SCRIPTS / name
        if not path.is_file():
            continue
        head = path.read_text(encoding="utf-8")[:2000]
        line = next(
            (ln for ln in head.splitlines() if RUN_LINE.search(ln)),
            "",
        )
        if not any(marker in line for marker in ("uv run", "python", "pwsh", "node", "pnpm")):
            thin.append(f"{name}: {line.strip()}")
    assert not thin, f"这些运行方式里没有可以照着敲的命令：{thin}"
