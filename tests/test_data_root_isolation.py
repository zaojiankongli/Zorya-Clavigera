"""`--data-dir` 必须把**配置通道**一起搬走（隔离回归）。

发现过程：把冻结包用 `--data-dir <临时目录>` 起起来做原生前提检查，`/health` 仍然报
`chat/embedding: configured`——数据库确实落在临时目录，但 Provider 配置（含 DPAPI 保护的
密钥文件）是按 `SORA_DATA_ROOT` 解析的，而 `ports/*`、`model_profiles`、`voice`、
`embedding` 那些读取点看不到 CLI 解析出来的 paths。于是「隔离目录启动 = 零 Provider」
这个前提是假的：在配置过的机器上，一次号称离线的启动照样拿着用户的真实网关配置。

这三条用例钉的是：旗标与变量等价、旗标确实发布出变量、没给旗标时不擅自动别人的环境。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from sora.app import open_store
from sora.config import provider_env_file, provider_env_file_settings
from sora.store import dispose_engine

pytestmark = pytest.mark.asyncio


async def test_data_dir_flag_moves_the_provider_config_channel(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("SORA_DATA_ROOT", raising=False)
    root = tmp_path / "sandbox"
    data = root / "data"
    (data / "config").mkdir(parents=True)
    # resolve_paths() treats a directory literally named "data" as the leaf under
    # its parent root, so the config file belongs next to it, not inside it.
    marker = {"SORA_MODEL_PROFILE": "offline-v1", "SORA_EMBEDDING_BASE_URL": "http://127.0.0.1:9/v1"}
    config = root / "config" / "provider-env.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(marker), encoding="utf-8")

    paths, engine, _applied = await open_store(data_dir=data)
    try:
        assert provider_env_file() == config, "config channel still points outside the sandbox"
        # 读到的就是沙箱里的值，而不是机器级那份。
        settings = provider_env_file_settings()
        assert settings.get("SORA_EMBEDDING_BASE_URL") == "http://127.0.0.1:9/v1"
        assert os.environ["SORA_DATA_ROOT"] == str(paths.root)
    finally:
        await dispose_engine(engine)


async def test_data_dir_flag_without_a_config_file_fails_closed(
    tmp_path: Path, monkeypatch
) -> None:
    """沙箱里没有配置文件就是没有：不得回落到机器级那份。"""

    monkeypatch.delenv("SORA_DATA_ROOT", raising=False)
    paths, engine, _applied = await open_store(data_dir=tmp_path / "data")
    try:
        assert provider_env_file().parent == paths.root / "config"
        assert provider_env_file_settings() == {}
    finally:
        await dispose_engine(engine)


async def test_default_launch_does_not_rewrite_the_environment(
    tmp_path: Path, monkeypatch
) -> None:
    """没有显式旗标时不碰别人的进程环境（嵌入式调用方与测试都在同一个进程里）。"""

    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path / "from-env"))
    paths, engine, _applied = await open_store()
    try:
        assert os.environ["SORA_DATA_ROOT"] == str(tmp_path / "from-env")
        assert paths.root == (tmp_path / "from-env").resolve()
    finally:
        await dispose_engine(engine)
