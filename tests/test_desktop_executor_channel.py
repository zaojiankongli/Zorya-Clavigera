# G1：原生执行器通道。
#
# 这一层是 Core 与壳之间的桌面动作通道：执行器主动连到 /desktop/ws，Core 发请求、
# 执行器回结果。测试用一条内存里的双向通道驱动真实适配器（生产路径用同一条代码），
# 目的是把「有没有人接」与「这次动作做成了没有」两件事分开验证。

from __future__ import annotations

import asyncio
import json

from sora.gateway.adapters.desktop_executor import (
    DesktopExecutorAdapter,
    DesktopExecutorConfig,
)
from sora.ports.desktop import ChannelDesktopPort, DesktopAction


class _FakeWebSocket:
    """脚本化的对端：记录 Core 发出去的帧，按脚本回答。"""

    def __init__(
        self,
        *,
        authorization: str = "Bearer test-token",
        answer: dict | None = None,
    ) -> None:
        self.headers = {"authorization": authorization}
        self.sent: list[str] = []
        self.closed_code: int | None = None
        self._answer = answer
        self._inbox: asyncio.Queue[str | None] = asyncio.Queue()

    async def accept(self) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        self.closed_code = code
        self._inbox.put_nowait(None)

    async def send_text(self, data: str) -> None:
        self.sent.append(data)
        if self._answer is not None:
            request = json.loads(data)
            reply = {**self._answer, "request_id": request["request_id"]}
            self._inbox.put_nowait(json.dumps(reply))

    async def iter_text(self):
        while True:
            item = await self._inbox.get()
            if item is None:
                return
            yield item


def _config() -> DesktopExecutorConfig:
    return DesktopExecutorConfig(enabled=True, token="test-token")


async def _connected(**kwargs) -> tuple[DesktopExecutorAdapter, _FakeWebSocket, asyncio.Task]:
    adapter = DesktopExecutorAdapter(_config())
    ws = _FakeWebSocket(**kwargs)
    task = asyncio.create_task(adapter.handle(ws))
    for _ in range(200):
        if adapter.connected:
            break
        await asyncio.sleep(0.005)
    return adapter, ws, task


def test_the_channel_is_off_by_default() -> None:
    config = DesktopExecutorConfig.from_env(environ={})
    assert config.enabled is False
    assert config.listening is False


def test_enabling_without_a_token_is_a_visible_error() -> None:
    config = DesktopExecutorConfig.from_env(
        environ={"SORA_DESKTOP_EXECUTOR_ENABLED": "1"}
    )
    assert config.error is not None
    assert config.listening is False, "没有凭据不能监听"


def test_a_complete_configuration_listens() -> None:
    config = DesktopExecutorConfig.from_env(
        environ={
            "SORA_DESKTOP_EXECUTOR_ENABLED": "1",
            "SORA_DESKTOP_EXECUTOR_TOKEN": "t",
        }
    )
    assert config.listening is True


async def test_a_bad_token_is_refused_without_an_explanation() -> None:
    adapter = DesktopExecutorAdapter(_config())
    ws = _FakeWebSocket(authorization="Bearer wrong")
    await adapter.handle(ws)
    assert ws.closed_code == 1008
    assert adapter.connected is False


async def test_a_connected_executor_makes_the_port_available() -> None:
    adapter, _ws, task = await _connected()
    port = ChannelDesktopPort(adapter)
    assert port.available is True
    task.cancel()


async def test_the_port_is_unavailable_with_nobody_connected() -> None:
    adapter = DesktopExecutorAdapter(_config())
    port = ChannelDesktopPort(adapter)
    assert port.available is False
    result = await port.apply(DesktopAction(action_id="a1", kind="screenshot"))
    assert result.ok is False
    assert result.detail == "unavailable"


async def test_an_action_goes_out_and_the_result_comes_back() -> None:
    adapter, ws, task = await _connected(
        answer={"ok": True, "detail": "applied", "data": {"width": 100}}
    )
    result = await adapter.request(
        DesktopAction(action_id="a1", kind="focus_window", payload={"title": "记事本"})
    )
    assert result.ok is True
    assert result.detail == "applied"
    assert result.data == {"width": 100}
    frame = json.loads(ws.sent[0])
    assert frame["kind"] == "focus_window"
    assert frame["payload"] == {"title": "记事本"}
    assert frame["action_id"] == "a1"
    task.cancel()


async def test_a_failed_action_is_reported_not_raised() -> None:
    adapter, _ws, task = await _connected(
        answer={"ok": False, "detail": "window_not_found"}
    )
    result = await adapter.request(
        DesktopAction(action_id="a1", kind="focus_window", payload={"title": "x"})
    )
    assert result.ok is False
    assert result.detail == "window_not_found"
    task.cancel()


async def test_a_silent_executor_times_out(monkeypatch) -> None:
    from sora.gateway.adapters import desktop_executor as module

    # 等待上限在真实运行里是 10/20 秒；这里换成一瞬，读数不变而套件不白等。
    monkeypatch.setattr(module, "SCREENSHOT_TIMEOUT_S", 0.05)
    monkeypatch.setattr(module, "DEFAULT_REQUEST_TIMEOUT_S", 0.05)
    adapter, _ws, task = await _connected()
    result = await asyncio.wait_for(
        adapter.request(DesktopAction(action_id="a1", kind="screenshot")), timeout=5
    )
    assert result.ok is False
    assert result.detail == "executor_timeout"
    assert adapter.counters["timed_out"] == 1
    task.cancel()


async def test_a_timed_out_request_leaves_no_pending_entry(monkeypatch) -> None:
    """超时之后才回来的结果属于已经结束的那一次，不能补给下一次请求。"""

    from sora.gateway.adapters import desktop_executor as module

    monkeypatch.setattr(module, "DEFAULT_REQUEST_TIMEOUT_S", 0.05)
    adapter, _ws, task = await _connected()
    first = await adapter.request(
        DesktopAction(action_id="a1", kind="focus_window", payload={"title": "x"})
    )
    assert first.detail == "executor_timeout"
    assert adapter._pending == {}
    task.cancel()


async def test_a_dropped_connection_fails_every_waiting_request() -> None:
    adapter, ws, task = await _connected()
    waiting = asyncio.create_task(
        adapter.request(DesktopAction(action_id="a1", kind="screenshot"))
    )
    await asyncio.sleep(0.01)
    await ws.close()
    result = await asyncio.wait_for(waiting, timeout=5)
    assert result.ok is False
    assert result.detail == "executor_disconnected"
    await asyncio.wait_for(task, timeout=5)
    assert adapter.connected is False

async def test_a_late_result_cannot_answer_a_later_request(monkeypatch) -> None:
    """超时那一次迟到的回包不能补给下一个请求：request_id 对不上就丢掉。"""

    from sora.gateway.adapters import desktop_executor as module

    monkeypatch.setattr(module, "DEFAULT_REQUEST_TIMEOUT_S", 0.05)
    adapter, ws, task = await _connected()
    first = await adapter.request(
        DesktopAction(action_id="a1", kind="focus_window", payload={"title": "x"})
    )
    assert first.detail == "executor_timeout"
    stale_id = json.loads(ws.sent[-1])["request_id"]

    waiting = asyncio.create_task(
        adapter.request(DesktopAction(action_id="a2", kind="screenshot"))
    )
    await asyncio.sleep(0.01)
    adapter._on_message(
        json.dumps({"request_id": stale_id, "ok": True, "detail": "stale", "data": {}})
    )
    await asyncio.sleep(0.01)
    assert not waiting.done(), "迟到的结果替下一个请求答了"

    live_id = json.loads(ws.sent[-1])["request_id"]
    adapter._on_message(
        json.dumps({"request_id": live_id, "ok": True, "detail": "done", "data": {}})
    )
    result = await asyncio.wait_for(waiting, timeout=5)
    assert result.ok is True and result.detail == "done"
    task.cancel()
