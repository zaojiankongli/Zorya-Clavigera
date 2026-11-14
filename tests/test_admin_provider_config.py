# 浏览器管理端读写本机 Provider 配置的门禁。
#
# 两端（Tauri 壳与浏览器管理端）共用 %LOCALAPPDATA%\Sora\config\provider-env.json。
# 这里验证 Core 侧三个端点写入的形状与 shell/src-tauri/src/core_process.rs 一致，
# 并且校验条件真的挡住跨源与非本机请求。

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from sora.config import provider_env_file_settings
from sora.gateway.admin import register_admin_routes
from sora.provider_env import allowlisted_keys

TOKEN = "local-admin-token"
AUTH = {"X-Sora-Admin-Token": TOKEN}


@pytest.fixture()
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SORA_DATA_ROOT", str(tmp_path))
    (tmp_path / "config").mkdir()
    return tmp_path


def make_app(root: Path, restart_fn: object = None) -> FastAPI:
    holder = SimpleNamespace(current=SimpleNamespace(token=TOKEN))
    app = FastAPI()
    register_admin_routes(app, holder, root, restart_fn)
    return app


def client_for(app: FastAPI) -> TestClient:
    return TestClient(app, client=("127.0.0.1", 34567), base_url="http://127.0.0.1")


def config_path(root: Path) -> Path:
    return root / "config" / "provider-env.json"


def test_get_requires_the_session_token(root: Path) -> None:
    client = client_for(make_app(root))
    missing = client.get("/admin/provider-config")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "unauthorized"
    # 拒绝的响应也不许被缓存：里面可能紧跟着成功读到的密钥。
    assert missing.headers["cache-control"] == "no-store"
    wrong = client.get("/admin/provider-config", headers={"X-Sora-Admin-Token": "wrong"})
    assert wrong.status_code == 401
    assert client.get("/admin/provider-config", headers=AUTH).status_code == 200


def test_write_requires_the_session_token(root: Path) -> None:
    client = client_for(make_app(root))
    for headers in ({}, {"X-Sora-Admin-Token": "wrong"}):
        response = client.post(
            "/admin/provider-config",
            json={"values": {"SORA_OPENAI_MODEL": "m"}},
            headers=headers,
        )
        assert response.status_code == 401
    assert not config_path(root).exists(), "被拒绝的写请求不许留下文件"


def test_restart_requires_the_session_token(root: Path) -> None:
    called: list[str] = []
    client = client_for(make_app(root, restart_fn=lambda: called.append("stop")))
    for headers in ({}, {"X-Sora-Admin-Token": "wrong"}):
        response = client.post("/admin/restart", headers=headers)
        assert response.status_code == 401
    assert called == [], "未鉴权的重启请求不许触发重启"


def test_cross_origin_is_rejected_before_the_token(root: Path) -> None:
    # 两道守卫的先后顺序要固定：跨源请求先被本机校验挡住，不泄漏「令牌是否正确」。
    client = client_for(make_app(root))
    response = client.get(
        "/admin/provider-config", headers={"Origin": "http://evil.example"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_bridge_only"


def test_cross_origin_post_is_rejected(root: Path) -> None:
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        json={"values": {}},
        headers={**AUTH, "Origin": "http://evil.example"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "local_bridge_only"


def test_same_origin_post_is_accepted(root: Path) -> None:
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        json={"values": {}},
        headers={**AUTH, "Origin": "http://127.0.0.1"},
    )
    assert response.status_code == 200


def test_plain_key_is_written_and_read_back(root: Path) -> None:
    client = client_for(make_app(root))
    key = "SORA_OPENAI_BASE_URL"
    assert key in allowlisted_keys()
    response = client.post(
        "/admin/provider-config",
        json={"values": {key: "http://example.invalid/v1"}},
        headers=AUTH,
    )
    assert response.status_code == 200
    assert key in response.json()["keys"]
    on_disk = json.loads(config_path(root).read_text(encoding="utf-8"))
    assert on_disk[key] == "http://example.invalid/v1"
    values = client.get("/admin/provider-config", headers=AUTH).json()["values"]
    assert values[key] == "http://example.invalid/v1"
    assert provider_env_file_settings()[key] == "http://example.invalid/v1"


def test_secret_key_is_dpapi_encrypted_on_disk(root: Path) -> None:
    client = client_for(make_app(root))
    key = "SORA_OPENAI_API_KEY"
    assert key in allowlisted_keys()
    response = client.post(
        "/admin/provider-config", json={"values": {key: "sk-test-123"}}, headers=AUTH
    )
    assert response.status_code == 200
    on_disk = json.loads(config_path(root).read_text(encoding="utf-8"))
    blob = on_disk[key]
    # 与 Rust write_provider_env 的落盘形状逐字一致。
    assert isinstance(blob, dict) and set(blob) == {"dpapi"}
    assert isinstance(blob["dpapi"], str) and blob["dpapi"]
    assert "sk-test-123" not in config_path(root).read_text(encoding="utf-8")
    assert provider_env_file_settings()[key] == "sk-test-123"
    values = client.get("/admin/provider-config", headers=AUTH).json()["values"]
    assert values[key] == "sk-test-123"


def test_empty_string_deletes_and_unmentioned_keys_survive(root: Path) -> None:
    path = config_path(root)
    path.write_text(
        json.dumps({
            "SORA_OPENAI_BASE_URL": "http://keep.invalid/v1",
            "SORA_OPENAI_MODEL": "keep-model",
            "SORA_HAND_EDITED_KEY": "keep-me-too",
        }),
        encoding="utf-8",
    )
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        json={"values": {"SORA_OPENAI_MODEL": ""}},
        headers=AUTH,
    )
    assert response.status_code == 200
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert "SORA_OPENAI_MODEL" not in on_disk
    assert on_disk["SORA_OPENAI_BASE_URL"] == "http://keep.invalid/v1"
    assert on_disk["SORA_HAND_EDITED_KEY"] == "keep-me-too"


def test_payload_keys_outside_the_allowlist_are_ignored(root: Path) -> None:
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        json={"values": {"SORA_NOT_DECLARED": "injected", "SORA_OPENAI_MODEL": "m"}},
        headers=AUTH,
    )
    assert response.status_code == 200
    # 响应里列出的键就是实际写入的键：非白名单键不许出现在这里。
    assert "SORA_NOT_DECLARED" not in response.json()["keys"]
    assert "SORA_OPENAI_MODEL" in response.json()["keys"]
    on_disk = json.loads(config_path(root).read_text(encoding="utf-8"))
    assert "SORA_NOT_DECLARED" not in on_disk
    assert on_disk["SORA_OPENAI_MODEL"] == "m"


def test_non_allowlisted_key_cannot_delete_an_existing_entry(root: Path) -> None:
    # 非白名单键在写入前就被跳过，即使值为空也不许删掉已有条目。
    path = config_path(root)
    path.write_text(
        json.dumps({"SORA_HAND_EDITED_KEY": "keep-me"}), encoding="utf-8"
    )
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        json={"values": {"SORA_HAND_EDITED_KEY": ""}},
        headers=AUTH,
    )
    assert response.status_code == 200
    assert json.loads(path.read_text(encoding="utf-8"))["SORA_HAND_EDITED_KEY"] == "keep-me"


def test_get_drops_keys_outside_the_allowlist(root: Path) -> None:
    # 手改文件可以塞进任意键；读取端点只回白名单，避免把无关内容送到浏览器。
    path = config_path(root)
    path.write_text(
        json.dumps({"SORA_OPENAI_MODEL": "m", "SORA_HAND_EDITED_KEY": "hidden"}),
        encoding="utf-8",
    )
    client = client_for(make_app(root))
    values = client.get("/admin/provider-config", headers=AUTH).json()["values"]
    assert values == {"SORA_OPENAI_MODEL": "m"}


def test_whitespace_only_value_deletes_the_key(root: Path) -> None:
    path = config_path(root)
    path.write_text(json.dumps({"SORA_OPENAI_MODEL": "m"}), encoding="utf-8")
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config", json={"values": {"SORA_OPENAI_MODEL": "   "}}, headers=AUTH
    )
    assert response.status_code == 200
    assert "SORA_OPENAI_MODEL" not in json.loads(path.read_text(encoding="utf-8"))


def test_invalid_json_body_is_rejected(root: Path) -> None:
    client = client_for(make_app(root))
    response = client.post(
        "/admin/provider-config",
        content=b"{not json",
        headers={**AUTH, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_json"


def test_malformed_values_are_rejected(root: Path) -> None:
    client = client_for(make_app(root))
    for payload in ({"values": {"A": 1}}, {"values": []}, {}, {"other": 1}):
        response = client.post("/admin/provider-config", json=payload, headers=AUTH)
        assert response.status_code == 400


def test_restart_needs_a_callback_and_invokes_it(root: Path) -> None:
    called: list[str] = []
    client = client_for(make_app(root))
    assert client.post("/admin/restart", headers=AUTH).status_code == 503
    # call_later(0.2) 让响应先回页面，回调要在事件循环继续跑的时候才发生；
    # 用 with 保住 TestClient 的门户线程，再等过这个延迟。
    with client_for(make_app(root, restart_fn=lambda: called.append("stop"))) as restarted:
        response = restarted.post("/admin/restart", headers=AUTH)
        assert response.status_code == 200
        assert response.json() == {"status": "restarting"}
        waited = 0.0
        while not called and waited < 5.0:
            time.sleep(0.05)
            waited += 0.05
    assert called == ["stop"], "端点在应答之后必须真的请求停止 Core"


def test_write_is_atomic_without_a_bom(root: Path) -> None:
    client = client_for(make_app(root))
    client.post("/admin/provider-config", json={"values": {"SORA_OPENAI_MODEL": "m"}}, headers=AUTH)
    raw = config_path(root).read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert json.loads(raw.decode("utf-8"))["SORA_OPENAI_MODEL"] == "m"
    # 原子替换不能留下临时文件；固定名字的临时文件还会与壳的写入互相覆盖。
    leftovers = sorted(p.name for p in config_path(root).parent.glob("provider-env.json.*.tmp"))
    assert leftovers == []
