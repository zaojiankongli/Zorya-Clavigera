"""ADR-09：用户数据在每用户目录下，不写安装目录；冻结包与源码跑同一套解析。"""

from __future__ import annotations

import os
from pathlib import Path

from sora.config import resolve_paths

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "core" / "src" / "sora" / "config.py"


def test_the_default_root_is_the_per_user_directory() -> None:
    """默认根来自 system 的每用户目录，不来自安装目录。"""

    source = CONFIG.read_text(encoding="utf-8")
    assert "from platformdirs import user_data_dir" in source
    assert "Path(user_data_dir(APP_NAME, appauthor=False))" in source
    assert 'APP_NAME = "Sora"' in source


def test_the_installation_directory_is_never_a_data_root() -> None:
    """源码里没有把数据放到可执行文件旁边的写法。"""

    source = CONFIG.read_text(encoding="utf-8")
    for word in ("sys.executable", "sys.argv[0]", "os.getcwd", "__file__"):
        assert word not in source, f"数据根解析读了安装位置或当前目录：{word}"


def test_the_leafs_are_named_exactly_as_the_architecture_says() -> None:
    """七个叶子目录与架构约定列的一致。"""

    source = CONFIG.read_text(encoding="utf-8")
    for leaf in ("data", "objects", "resources", "cache", "staging", "backups", "logs"):
        assert f'"{leaf}"' in source, f"少了叶子目录 {leaf}"


def test_an_explicit_root_wins_over_the_default(tmp_path: Path) -> None:
    """显式给的根压过默认值：测试与多副本都靠这一条。"""

    previous = os.environ.get("SORA_DATA_ROOT")
    os.environ["SORA_DATA_ROOT"] = str(tmp_path)
    try:
        paths = resolve_paths()
        assert str(paths.root).startswith(str(tmp_path))
    finally:
        if previous is None:
            os.environ.pop("SORA_DATA_ROOT", None)
        else:
            os.environ["SORA_DATA_ROOT"] = previous
