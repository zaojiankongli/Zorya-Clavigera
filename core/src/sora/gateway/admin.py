from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, Response

from sora.config import (
    encode_provider_secret,
    is_provider_secret_name,
    provider_env_file,
    provider_env_file_settings,
)
from sora.provider_env import allowlisted_keys

_ALLOWED_HOSTNAMES = frozenset({"127.0.0.1", "localhost"})
# Vite 把 public/ 下的目录原样复制到 dist/；管理端页面会引用主题装饰与模型资源。
_STATIC_DIRS = frozenset({"themes", "live2d", "vendor"})


def is_loopback_host(host: str | None) -> bool:
    # 回环判定只认 IP 字面量；无法解析成 IP 的主机名一律视为不合法。
    if host is None:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def origin_allowed(origin: str | None, expected_origin: str) -> bool:
    # 浏览器对同源 POST 也会附 Origin；跨源请求带的是对端的源，一律拒绝。
    # 因此这里放行「没有 Origin」与「Origin 等于本服务自身」两种情形。
    if origin is None:
        return True
    return secrets.compare_digest(origin, expected_origin)


def hostname_is_allowed(hostname: str | None) -> bool:
    return hostname in _ALLOWED_HOSTNAMES


def expected_origin_of(url: Any) -> str:
    return f"{url.scheme}://{url.netloc}"


def session_request_allowed(
    client_host: str | None,
    origin: str | None,
    hostname: str | None,
    expected_origin: str,
) -> bool:
    return (
        is_loopback_host(client_host)
        and origin_allowed(origin, expected_origin)
        and hostname_is_allowed(hostname)
    )


def resolve_asset(assets_dir: Path, relative: str) -> Path | None:
    # 解析后的绝对路径仍须位于 assets 目录内；越界返回 None。
    base = assets_dir.resolve()
    target = (base / relative).resolve()
    if not target.is_relative_to(base):
        return None
    return target


def _admin_dist_candidates() -> tuple[Path, ...]:
    """管理端产物的候选目录，按优先级排列。

    冻结成 onedir 之后 `__file__` 落在 `_internal` 里，仓库内的 `shell/dist`
    并不存在；打包脚本把管理端产物复制到 exe 旁边的 `admin-dist`。少了这一条，
    安装版点「管理」只会拿到 404。
    """

    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "admin-dist")
    core_dir = Path(__file__).resolve().parents[3]
    candidates.append((core_dir / ".." / "shell" / "dist").resolve())
    return tuple(candidates)


def admin_dist_dir() -> Path:
    override = os.environ.get("SORA_ADMIN_DIST", "")
    if override:
        return Path(override)
    candidates = _admin_dist_candidates()
    for candidate in candidates:
        if (candidate / "admin.html").is_file():
            return candidate
    return candidates[0]


def admin_token_allowed(provided: str | None, expected: str) -> bool:
    """写操作与配置读取都要带 /admin/session 发下的令牌。"""

    if provided is None or not expected:
        return False
    return secrets.compare_digest(provided, expected)


def read_config_values() -> dict[str, str]:
    """读本机配置：解密后只返回白名单里的键。"""

    allowed = set(allowlisted_keys())
    return {key: value for key, value in provider_env_file_settings().items() if key in allowed}


def write_config_values(payload: dict[str, str]) -> list[str]:
    """按 Rust merge_provider_config 的语义写入本机配置。

    只接受白名单键；空字符串删除该键；未提及的键原样保留。密钥名在写入前
    用当前用户 DPAPI 加密，磁盘格式与 shell/src-tauri/src/core_process.rs 的
    write_provider_env 一致。整份文件用同目录临时文件原子替换。
    """

    path = provider_env_file()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    allowed = set(allowlisted_keys())
    for key, value in payload.items():
        if key not in allowed:
            continue
        text = value.strip()
        if not text:
            raw.pop(key, None)
        elif is_provider_secret_name(key):
            raw[key] = encode_provider_secret(text)
        else:
            raw[key] = text
    path.parent.mkdir(parents=True, exist_ok=True)
    # 临时文件名每次唯一：管理端与壳可能同时写这份配置，固定名字会互相覆盖，
    # 而 os.replace 拿到的是对方写了一半的内容。
    handle, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=path.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(raw, ensure_ascii=False, indent=2) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, path)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise
    return sorted(key for key in raw if key in allowed)


def _rejected(code: str, status: int) -> JSONResponse:
    return JSONResponse(
        {"status": "rejected", "error": {"code": code}},
        status_code=status,
        headers={"Cache-Control": "no-store"},
    )


def register_admin_routes(
    app: Any, holder: Any, dist_dir: Any, restart_fn: Any = None
) -> None:
    # holder / dist_dir / restart_fn 属于更高层，这里用 Any 注解，
    # 避免 gateway 层向上依赖 ipc。
    def _guard_admin(request: Request) -> JSONResponse | None:
        if not session_request_allowed(
            request.client.host if request.client else None,
            request.headers.get("origin"),
            request.url.hostname,
            expected_origin_of(request.url),
        ):
            return _rejected("local_bridge_only", 403)
        if not admin_token_allowed(
            request.headers.get("x-sora-admin-token"), holder.current.token
        ):
            return _rejected("unauthorized", 401)
        return None

    @app.get("/admin/session")
    async def admin_session(request: Request) -> Response:
        client_host = request.client.host if request.client else None
        if not session_request_allowed(
            client_host,
            request.headers.get("origin"),
            request.url.hostname,
            expected_origin_of(request.url),
        ):
            return _rejected("local_bridge_only", 403)
        # 响应只含令牌；host 与 port 由管理端页面从 window.location 自行读取。
        return JSONResponse(
            {"token": holder.current.token},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/admin")
    @app.get("/admin/")
    async def admin_page() -> Response:
        page = dist_dir / "admin.html"
        if not page.is_file():
            return _rejected("admin_not_built", 404)
        # 页面自己会在同源下取到令牌，因此不能被别人的页面嵌进 iframe 里
        # 诱导用户点「保存」或「重启」。
        return FileResponse(
            page,
            media_type="text/html",
            headers={
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-cache",
            },
        )

    # Vite 构建出的 admin.html 里资源引用是根路径 /assets/...，页面托管在 /admin
    # 时浏览器仍会请求 /assets/...。两个路径指向同一目录，缺一个页面就是空白。
    @app.get("/assets/{path:path}")
    @app.get("/admin/assets/{path:path}")
    async def admin_asset(path: str) -> Response:
        target = resolve_asset(dist_dir / "assets", path)
        if target is None:
            return _rejected("asset_out_of_scope", 403)
        if not target.is_file():
            return _rejected("asset_not_found", 404)
        return FileResponse(target)

    @app.get("/admin/provider-config")
    async def admin_provider_config_get(request: Request) -> Response:
        denied = _guard_admin(request)
        if denied is not None:
            return denied
        return JSONResponse(
            {"values": read_config_values()},
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/admin/provider-config")
    async def admin_provider_config_set(request: Request) -> Response:
        denied = _guard_admin(request)
        if denied is not None:
            return denied
        try:
            body = json.loads(await request.body())
        except (ValueError, UnicodeError):
            return _rejected("invalid_json", 400)
        values = body.get("values") if isinstance(body, dict) else None
        if not isinstance(values, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in values.items()
        ):
            return _rejected("invalid_values", 400)
        try:
            keys = write_config_values(values)
        except OSError:
            return _rejected("config_write_failed", 500)
        return JSONResponse(
            {"keys": keys}, headers={"Cache-Control": "no-store"}
        )

    # 主题装饰、Live2D 资源与 vendored core 也来自构建产物。目录名限定在白名单，
    # 路径用 resolve_asset 锁在各自目录内，避免把整个 dist 暴露出去。
    @app.get("/themes/{path:path}")
    @app.get("/live2d/{path:path}")
    @app.get("/vendor/{path:path}")
    async def admin_static_resource(request: Request, path: str = "") -> Response:
        first = request.url.path.strip("/").split("/", 1)[0]
        if first not in _STATIC_DIRS:
            return _rejected("asset_out_of_scope", 403)
        target = resolve_asset(dist_dir / first, path)
        if target is None:
            return _rejected("asset_out_of_scope", 403)
        if not target.is_file():
            return _rejected("asset_not_found", 404)
        return FileResponse(target)

    @app.post("/admin/restart")
    async def admin_restart(request: Request) -> Response:
        denied = _guard_admin(request)
        if denied is not None:
            return denied
        if restart_fn is None:
            return _rejected("restart_unavailable", 503)
        # 先让响应回到页面，再让 uvicorn 优雅退出；壳的 maybe_restart()
        # 会重新拉起 Core，新进程按白名单重读配置文件。
        asyncio.get_running_loop().call_later(0.2, restart_fn)
        return JSONResponse(
            {"status": "restarting"}, headers={"Cache-Control": "no-store"}
        )
