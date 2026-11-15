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


def test_every_gate_script_states_how_it_is_run() -> None:
    source = VERIFY_TREE.read_text(encoding="utf-8")
    names = sorted({Path(m.group(1)).name for m in REFERENCED.finditer(source)})
    assert names, "门禁列表没被解析出来，这条门就是空的"
    missing = []
    for name in names:
        path = SCRIPTS / name
        if not path.is_file():
            continue
        if not RUN_LINE.search(path.read_text(encoding="utf-8")[:2000]):
            missing.append(name)
    assert not missing, (
        "这些被 verify_tree 点名的脚本没写运行方式（读者只能从文件头知道怎么跑）:"
        f" {missing}"
    )
