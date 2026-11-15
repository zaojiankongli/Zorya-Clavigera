# 「先重读、再报错」：重读函数会把错误清空，先报错就会被它抹掉。
#
# 这条纪律在管理端被踩过一次（采纳提议、回答工具请求）：失败后先写错误、再重读，
# 而重读开头会清空错误，于是面板上什么都不显示——用户点了按钮、Core 拒绝了，界面
# 毫无反应。这里把它变成一条结构门禁：catch 块里调用「开头会清空错误」的重读函数
# 时，那次调用必须排在错误赋值之前。
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADMIN = ROOT / "shell" / "src" / "admin"
COMPOSABLES = ROOT / "shell" / "src" / "composables"


def _blocks(source: str, opener: str) -> list[tuple[int, str]]:
    """按花括号配对切出每个 opener 起始的块。"""

    out: list[tuple[int, str]] = []
    starts = [i for i in range(len(source)) if source.startswith(opener, i)]
    for at in starts:
        brace = source.find("{", at)
        if brace < 0:
            continue
        depth = 0
        for index in range(brace, len(source)):
            character = source[index]
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    out.append((at, source[at : index + 1]))
                    break
    return out


def _clearing_refreshers(source: str) -> set[str]:
    names: set[str] = set()
    for at, body in _blocks(source, "function "):
        head = source[at : at + 200]
        if "function " not in head:
            continue
        tail = head.split("function ", 1)[1]
        name = tail.split("(", 1)[0].strip()
        if not name or " " in name:
            continue
        success_path = body.split("catch", 1)[0]
        if 'rror.value = ""' in success_path:
            names.add(name)
    return names


def _violations(source: str, clearing: set[str]) -> list[str]:
    problems: list[str] = []
    for _at, block in _blocks(source, "catch"):
        hits = [name for name in clearing if block.find(name + "(") >= 0]
        if not hits:
            continue
        marker = block.find("rror.value =")
        if marker < 0:
            continue
        first_call = min(block.find(name + "(") for name in hits)
        if first_call > marker:
            problems.append(block.strip().splitlines()[0])
    return problems


def _sources() -> list[Path]:
    """管理端数据层与全部 composable；生成物按约定跳过。"""

    return [
        path
        for path in sorted(ADMIN.glob("*.ts")) + sorted(COMPOSABLES.glob("*.ts"))
        if not path.name.endswith(".generated.ts")
    ]


def test_a_clearing_reread_happens_before_the_error_is_reported() -> None:
    files = _sources()
    problems: list[str] = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        clearing = _clearing_refreshers(source)
        for problem in _violations(source, clearing):
            problems.append(f"{path.name}: {problem}")
    assert not problems, (
        "这些 catch 先写错误、再调用会清空错误的重读函数，失败会被抹掉: "
        f"{problems}"
    )


def test_the_scan_recognises_the_two_rereads_it_was_written_for() -> None:
    """扫描器本身要有读数：两个已知的重读函数必须被判成「开头清空错误」。"""

    settings = (ADMIN / "useAdminSettings.ts").read_text(encoding="utf-8")
    initiatives = (ADMIN / "useAdminInitiatives.ts").read_text(encoding="utf-8")
    assert "refreshApprovals" in _clearing_refreshers(settings)
    assert "refresh" in _clearing_refreshers(initiatives)
