# SnowLuma / OneBot 通道的真 Core 进程门禁。
#
# 运行: uv run python scripts/verify_onebot_channel.py
#
# 这个门驱动的是 pytest 进程内装配看不到的那条链：环境变量 → GatewayConfig
# → uvicorn 的 WS 监听 → /onebot/ws → OneBotAdapter → gateway.submit →
# RunController → OneBot 动作。客户端与 SnowLuma 同形，不需要 QQ 账号，
# 也不需要运行中的 SnowLuma 实例。
#
# 四段旅程：文本私聊、按需查询登录账号后群 @ 命中、不带 @ 的群消息被过滤、
# 语音段入站仍有回复。逐段打印读数，全部通过才打印 ONEBOT_CHANNEL_E2E_OK。

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

REPO = pathlib.Path(__file__).resolve().parents[2]
ROOT = REPO / "dist" / "_onebot_channel_drill"
GATEWAY_TOKEN = "drill-gateway-token-0123456789-abcdefgh"
ONEBOT_TOKEN = "drill-onebot-token-0123456789-abcdefgh"
USER_ID = 12345
GROUP_ID = 999
SELF_ID = 88888
CONNECT_TIMEOUT_S = 60.0
REPLY_TIMEOUT_S = 60.0
MEDIA_BYTES = b"\x89PNG-onebot-real-bytes"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _env(port: int) -> dict[str, str]:
    # 剥掉继承的 Provider 配置，只给离线模型与这条通道需要的开关。
    env = {k: v for k, v in os.environ.items() if not k.startswith("SORA_")}
    env.update(
        {
            "SORA_MODEL_PROFILE": "offline-v1",
            "SORA_VOICE_PROFILE": "disabled",
            "SORA_PACING": "off",
            "SORA_GATEWAY_ENABLED": "1",
            "SORA_GATEWAY_TOKEN": GATEWAY_TOKEN,
            "SORA_GATEWAY_ALLOWLIST": json.dumps(
                [{"channel": "onebot", "account_id": "onebot", "sender_id": str(USER_ID)}]
            ),
            "SORA_GATEWAY_PORT": str(port),
            "SORA_ONEBOT_ENABLED": "1",
            "SORA_ONEBOT_TOKEN": ONEBOT_TOKEN,
            "SORA_DATA_ROOT": str(ROOT),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
    )
    return env


async def _wait_for_port(port: int) -> None:
    # 网关端口可连是 Core 启动完成的可见事实。
    loop = asyncio.get_running_loop()
    deadline = loop.time() + CONNECT_TIMEOUT_S
    while loop.time() < deadline:
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
        except OSError:
            await asyncio.sleep(0.1)
            continue
        writer.close()
        await writer.wait_closed()
        return
    raise TimeoutError(f"gateway port {port} never opened")


def _media_service() -> tuple[str, ThreadingHTTPServer, Thread]:
    # 真本机 HTTP 服务：语音段的字节来源，与入站图片同一道下载门。

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/a.png":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(MEDIA_BYTES)
            else:
                self.send_response(403)
                self.end_headers()

        def log_message(self, *_args) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{server.server_port}", server, thread


def _text(value: str) -> dict:
    return {"type": "text", "data": {"text": value}}


def _event(
    message_id: int,
    message: list[dict],
    *,
    kind: str = "private",
    self_id: int | None = None,
) -> dict:
    event = {
        "post_type": "message",
        "message_type": kind,
        "user_id": USER_ID,
        "message_id": message_id,
        "message": message,
    }
    if kind == "group":
        event["group_id"] = GROUP_ID
    if self_id is not None:
        event["self_id"] = self_id
    return event


async def _recv(ws) -> dict:
    return json.loads(await asyncio.wait_for(ws.recv(), REPLY_TIMEOUT_S))


async def _journeys(ws, media_url: str) -> list[str]:
    # 返回问题列表；每段都打印实测到的动作名。
    problems: list[str] = []

    await ws.send(json.dumps(_event(9001, [_text("在吗")]), ensure_ascii=False))
    first = await _recv(ws)
    print(f"[drill] private reply action={first.get('action')}")
    if first.get("action") != "send_private_msg":
        problems.append(f"private reply went to {first.get('action')}")
    if first.get("params", {}).get("user_id") != USER_ID:
        problems.append("private reply went to the wrong user_id")
    if not str(first.get("params", {}).get("message") or "").strip():
        problems.append("private reply had no content")
    if not first.get("echo"):
        problems.append("private reply had no echo")

    # 连接上还没有 self_id：适配器查询登录账号，本条群事件仍按未命中处理。
    await ws.send(
        json.dumps(_event(9002, [_text("早")], kind="group", self_id=None), ensure_ascii=False)
    )
    probe = await _recv(ws)
    print(f"[drill] login probe action={probe.get('action')}")
    if probe.get("action") != "get_login_info":
        problems.append(f"missing login query: {probe.get('action')}")
    else:
        await ws.send(
            json.dumps(
                {
                    "retcode": 0,
                    "echo": probe.get("echo"),
                    "data": {"user_id": SELF_ID, "nickname": "早空"},
                },
                ensure_ascii=False,
            )
        )
        await ws.send(
            json.dumps(
                _event(
                    9003,
                    [{"type": "at", "data": {"qq": str(SELF_ID)}}, _text("在吗")],
                    kind="group",
                    self_id=None,
                ),
                ensure_ascii=False,
            )
        )
        group = await _recv(ws)
        print(f"[drill] mentioned group reply action={group.get('action')}")
        if group.get("action") != "send_group_msg":
            problems.append(f"mentioned group message was dropped: {group.get('action')}")
        elif group.get("params", {}).get("group_id") != GROUP_ID:
            problems.append("group reply went to the wrong group_id")

    # 不带 @ 的群消息被过滤：下一条帧必须是随后那条私聊的回复。
    await ws.send(
        json.dumps(_event(9004, [_text("没人叫我")], kind="group"), ensure_ascii=False)
    )
    await ws.send(json.dumps(_event(9005, [_text("私聊")]), ensure_ascii=False))
    quiet = await _recv(ws)
    print(f"[drill] after unmentioned group action={quiet.get('action')}")
    if quiet.get("action") != "send_private_msg":
        problems.append("unmentioned group message reached Core")

    await ws.send(
        json.dumps(
            _event(
                9006,
                [_text("听这段"), {"type": "record", "data": {"url": f"{media_url}/a.png"}}],
            ),
            ensure_ascii=False,
        )
    )
    media = await _recv(ws)
    print(f"[drill] record segment reply action={media.get('action')}")
    if media.get("action") != "send_private_msg":
        problems.append(f"record segment broke the turn: {media.get('action')}")
    elif not str(media.get("params", {}).get("message") or "").strip():
        problems.append("record segment reply had no content")
    return problems


async def main() -> int:
    # P-378: 子进程继承 TEMP/TMP，先钉临时根。
    from websockets.asyncio.client import connect

    from sora.scratch import pin_scratch_root_or_force
    from sora.subproc import kill_tree

    pin_scratch_root_or_force()
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "cache").mkdir(parents=True, exist_ok=True)
    port = _free_port()
    media_url, media_server, media_thread = _media_service()
    # 输出写文件而不是管道：管道读端会被 uvicorn 的后代继承，收尾时
    # communicate() 能被拖到孙进程的寿命那么久。
    log_path = ROOT / "core.log"
    log_handle = log_path.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "sora",
            "--data-dir",
            str(ROOT / "data"),
            "--cache-dir",
            str(ROOT / "cache"),
            "--host",
            "127.0.0.1",
            "--port",
            "0",
        ],
        cwd=str(REPO / "core"),
        env=_env(port),
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    try:
        await _wait_for_port(port)
        print(f"[drill] core gateway listening on 127.0.0.1:{port}")
        url = f"ws://127.0.0.1:{port}/onebot/ws"
        async with connect(
            url, additional_headers={"Authorization": f"Bearer {ONEBOT_TOKEN}"}
        ) as ws:
            problems = await _journeys(ws, media_url)
        if problems:
            for problem in problems:
                print(f"[drill] PROBLEM {problem}")
            return 1
    except Exception as exc:  # noqa: BLE001 - a drill reports, it does not raise
        print(f"[drill] FAILED: {type(exc).__name__}: {exc}")
        return 1
    finally:
        # 只停父进程会在 Windows 上留下 uvicorn 的子进程占着端口，整棵进程树一起停。
        if proc.poll() is None:
            kill_tree(proc.pid)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            pass
        log_handle.close()
        tail = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
        media_server.shutdown()
        media_server.server_close()
        media_thread.join(timeout=2)
        for line in tail:
            print("   " + line[:200])
    print("ONEBOT_CHANNEL_E2E_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
