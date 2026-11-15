from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from sora.gateway.admin import (
    admin_dist_dir,
    hostname_is_allowed,
    is_loopback_host,
    origin_allowed,
    register_admin_routes,
    resolve_asset,
    session_request_allowed,
)

TOKEN = "local-admin-token"
REJECTED_LOCAL = {"status": "rejected", "error": {"code": "local_bridge_only"}}


def _holder() -> SimpleNamespace:
    # 简单数据对象承载 holder.current.token，不使用 mock 库。
    return SimpleNamespace(current=SimpleNamespace(token=TOKEN))


def _app(dist_dir: Path) -> FastAPI:
    app = FastAPI()
    register_admin_routes(app, _holder(), dist_dir)
    return app


def _client(
    app: FastAPI,
    *,
    client_host: str = "127.0.0.1",
    base_url: str = "http://127.0.0.1",
) -> TestClient:
    return TestClient(app, client=(client_host, 34567), base_url=base_url)


def test_loopback_session_returns_token_only_with_no_store(tmp_path: Path) -> None:
    client = _client(_app(tmp_path))
    response = client.get("/admin/session")
    assert response.status_code == 200
    # 响应只有 token，不返回 host 与 port。
    assert response.json() == {"token": TOKEN}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    "client_host,base_url,headers",
    [
        ("127.0.0.1", "http://127.0.0.1", {"Origin": "http://evil.example"}),
        ("127.0.0.1", "http://untrusted.example", {}),
        ("192.0.2.10", "http://127.0.0.1", {}),
    ],
)
def test_session_rejects_non_local_requests(
    tmp_path: Path, client_host: str, base_url: str, headers: dict[str, str]
) -> None:
    client = _client(_app(tmp_path), client_host=client_host, base_url=base_url)
    response = client.get("/admin/session", headers=headers)
    assert response.status_code == 403
    assert response.json() == REJECTED_LOCAL
    assert "token" not in response.json()


def test_same_origin_header_is_accepted(tmp_path: Path) -> None:
    # 浏览器对同源 POST 也附 Origin；端点要放行同源、挡住跨源。
    client = _client(_app(tmp_path))
    response = client.get("/admin/session", headers={"Origin": "http://127.0.0.1"})
    assert response.status_code == 200
    assert response.json() == {"token": TOKEN}


def test_admin_page_serves_html_when_built(tmp_path: Path) -> None:
    (tmp_path / "admin.html").write_text("<!doctype html><title>admin</title>", encoding="utf-8")
    client = _client(_app(tmp_path))
    for path in ("/admin", "/admin/"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/html")
        assert "<title>admin</title>" in response.text


def test_admin_page_not_built_returns_404(tmp_path: Path) -> None:
    client = _client(_app(tmp_path))
    for path in ("/admin", "/admin/"):
        response = client.get(path)
        assert response.status_code == 404
        assert response.json() == {"status": "rejected", "error": {"code": "admin_not_built"}}


def test_assets_path_traversal_rejected(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    client = _client(_app(tmp_path))
    # 百分号编码的 .. 会原样到达路由并被 resolve_asset 判为越界。
    response = client.get("/admin/assets/%2e%2e/%2e%2e/secret.txt")
    assert response.status_code == 403
    assert response.json() == {"status": "rejected", "error": {"code": "asset_out_of_scope"}}


def test_assets_in_scope_served(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    client = _client(_app(tmp_path))
    # admin.html 引用的是根路径 /assets/...，两条路径都要能取到。
    for path in ("/admin/assets/app.js", "/assets/app.js"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.text == "console.log(1)"


def test_root_assets_path_traversal_rejected(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    client = _client(_app(tmp_path))
    response = client.get("/assets/%2e%2e/%2e%2e/secret.txt")
    assert response.status_code == 403
    assert response.json() == {"status": "rejected", "error": {"code": "asset_out_of_scope"}}


def test_static_directories_are_served(tmp_path: Path) -> None:
    for name in ("themes", "live2d", "vendor"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "item.svg").write_text("<svg/>", encoding="utf-8")
    client = _client(_app(tmp_path))
    for name in ("themes", "live2d", "vendor"):
        response = client.get(f"/{name}/item.svg")
        assert response.status_code == 200
        assert response.text == "<svg/>"


@pytest.mark.parametrize("name", ["themes", "live2d", "vendor"])
def test_static_path_traversal_rejected(tmp_path: Path, name: str) -> None:
    # 三个目录共用一个处理函数，逐个都要被验证：某个路径段拼错时这里会变红。
    (tmp_path / name).mkdir()
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")
    client = _client(_app(tmp_path))
    response = client.get(f"/{name}/%2e%2e/%2e%2e/secret.txt")
    assert response.status_code == 403
    assert response.json() == {"status": "rejected", "error": {"code": "asset_out_of_scope"}}


def test_missing_asset_reports_not_found(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    client = _client(_app(tmp_path))
    response = client.get("/assets/absent.js")
    assert response.status_code == 404
    assert response.json() == {"status": "rejected", "error": {"code": "asset_not_found"}}


def test_admin_page_forbids_framing(tmp_path: Path) -> None:
    # 页面在同源下自己拿得到令牌，被别人的页面嵌进 iframe 就能诱导用户点保存与重启。
    (tmp_path / "admin.html").write_text("<!doctype html><title>admin</title>", encoding="utf-8")
    client = _client(_app(tmp_path))
    response = client.get("/admin")
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["content-security-policy"] == "frame-ancestors 'none'"
    assert response.headers["referrer-policy"] == "no-referrer"


WRITE_ENDPOINTS = (
    ("get", "/admin/provider-config"),
    ("post", "/admin/provider-config"),
    ("post", "/admin/restart"),
)


@pytest.mark.parametrize("method,path", WRITE_ENDPOINTS)
def test_write_endpoints_require_the_session_token(
    tmp_path: Path, method: str, path: str
) -> None:
    """三个写入端点都要带 /admin/session 发下的令牌。

    缺这道门，本机任何进程都能改 Provider 配置、重启 Core：回环地址只说明来源在
    本机，不说明请求来自那一页。缺令牌与错令牌都要被拦住。
    """

    client = _client(_app(tmp_path))
    missing = getattr(client, method)(path)
    assert missing.status_code == 401
    assert missing.json() == {"status": "rejected", "error": {"code": "unauthorized"}}

    wrong = getattr(client, method)(path, headers={"X-Sora-Admin-Token": "not-the-token"})
    assert wrong.status_code == 401
    assert wrong.json() == {"status": "rejected", "error": {"code": "unauthorized"}}


def test_restart_reports_unavailable_without_a_callback(tmp_path: Path) -> None:
    # register_admin_routes(app, holder, dist_dir) 不带 restart_fn：命令到达了，没人接。
    client = _client(_app(tmp_path))
    response = client.post("/admin/restart", headers={"X-Sora-Admin-Token": TOKEN})
    assert response.status_code == 503
    assert response.json() == {"status": "rejected", "error": {"code": "restart_unavailable"}}


def test_provider_config_read_returns_values_with_a_valid_token(tmp_path: Path) -> None:
    client = _client(_app(tmp_path))
    response = client.get("/admin/provider-config", headers={"X-Sora-Admin-Token": TOKEN})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert isinstance(response.json()["values"], dict)


def test_pure_guards() -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("192.0.2.10") is False
    assert is_loopback_host("testclient") is False
    assert is_loopback_host(None) is False
    own = "http://127.0.0.1"
    assert origin_allowed(None, own) is True
    assert origin_allowed(own, own) is True
    assert origin_allowed("http://evil.example", own) is False
    assert hostname_is_allowed("127.0.0.1") is True
    assert hostname_is_allowed("localhost") is True
    assert hostname_is_allowed("untrusted.example") is False
    assert hostname_is_allowed(None) is False
    assert session_request_allowed("127.0.0.1", None, "localhost", own) is True
    assert session_request_allowed("127.0.0.1", own, "localhost", own) is True
    assert session_request_allowed("127.0.0.1", "http://evil", "localhost", own) is False
    assert session_request_allowed("192.0.2.10", None, "localhost", own) is False
    assert session_request_allowed("127.0.0.1", None, "untrusted.example", own) is False


def test_resolve_asset_stays_within_directory(tmp_path: Path) -> None:
    base = tmp_path / "assets"
    base.mkdir()
    (base / "app.js").write_text("ok", encoding="utf-8")
    assert resolve_asset(base, "app.js") == (base / "app.js").resolve()
    assert resolve_asset(base, "sub/../app.js") == (base / "app.js").resolve()
    assert resolve_asset(base, "../secret.txt") is None
    assert resolve_asset(base, "sub/../../secret.txt") is None
    assert resolve_asset(base, "/etc/passwd") is None


def test_admin_dist_dir_reads_override_and_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SORA_ADMIN_DIST", raising=False)
    expected_default = Path(__file__).resolve().parents[1] / "shell" / "dist"
    assert admin_dist_dir() == expected_default
    custom = tmp_path / "custom-dist"
    monkeypatch.setenv("SORA_ADMIN_DIST", str(custom))
    assert admin_dist_dir() == custom


def test_frozen_core_finds_the_packaged_admin_page(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 冻结成 onedir 之后 __file__ 落在 _internal 里，仓库内的 shell/dist 并不存在；
    # 打包脚本把产物复制到 exe 旁边的 admin-dist，缺这一条安装版点「管理」就是 404。
    monkeypatch.delenv("SORA_ADMIN_DIST", raising=False)
    exe = tmp_path / "sora-core" / "sora-core.exe"
    bundled = tmp_path / "sora-core" / "admin-dist"
    bundled.mkdir(parents=True)
    (bundled / "admin.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert admin_dist_dir() == bundled
