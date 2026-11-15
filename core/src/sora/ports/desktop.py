from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

#: 她能对桌面做的动作，封闭集合。每加一种都要在这里声明：动作的种类是安全边界，
#: 不能从参数里长出来。
ACTION_KINDS: tuple[str, ...] = ("focus_window", "press_keys", "type_text", "screenshot")

#: 每一种动作的参数上限。上限在这里是硬约束：一个不设边界的按键序列或一段
#: 不限长的打字，等于把整台机器交给模型。
MAX_WINDOW_TITLE_CHARS = 200
MAX_KEYS = 8
MAX_KEY_CHARS = 32
MAX_TYPE_CHARS = 2000


def payload_problem(kind: str, payload: dict[str, Any]) -> str | None:
    """这一段参数有什么问题，或 None。

    上限与动作种类声明在同一处：任何拿到 DesktopAction 的调用方（门、原生端口、
    测试）都能问同一个问题，不必各自维护一份规则。
    """

    if kind == "focus_window":
        title = str(payload.get("title") or "").strip()
        if not title:
            return "缺少窗口标题"
        if len(title) > MAX_WINDOW_TITLE_CHARS:
            return f"窗口标题超过 {MAX_WINDOW_TITLE_CHARS} 字"
        return None
    if kind == "press_keys":
        keys = payload.get("keys")
        if not isinstance(keys, (list, tuple)) or not keys:
            return "缺少按键序列"
        if len(keys) > MAX_KEYS:
            return f"按键数量超过 {MAX_KEYS} 个"
        for key in keys:
            if not isinstance(key, str) or not key.strip():
                return "按键必须是非空字符串"
            if len(key) > MAX_KEY_CHARS:
                return f"单个按键名超过 {MAX_KEY_CHARS} 字符"
        return None
    if kind == "type_text":
        text = str(payload.get("text") or "")
        if not text:
            return "缺少要输入的文字"
        if len(text) > MAX_TYPE_CHARS:
            return f"输入文字超过 {MAX_TYPE_CHARS} 字"
        return None
    return None


@dataclass(frozen=True, slots=True)
class DesktopAction:
    """一次桌面动作的请求。action_id 是幂等键，由调用方提供。"""

    action_id: str
    kind: str
    payload: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.action_id.strip():
            raise ValueError("desktop action needs an action_id")
        if self.kind not in ACTION_KINDS:
            raise ValueError(f"unknown desktop action kind: {self.kind}")

    @property
    def payload_problem(self) -> str | None:
        """参数越界时的说明。数据载体自己回答，门只是照读。"""

        return payload_problem(self.kind, self.payload)


@dataclass(frozen=True, slots=True)
class DesktopResult:
    ok: bool
    detail: str
    data: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class DesktopPort(Protocol):
    """执行桌面动作的端口。

    真实实现住在原生层（窗口操作与屏幕抓取），Core 只通过这个端口说话。
    测试与未接原生层的构建用 DisabledDesktopPort。
    """

    @property
    def available(self) -> bool: ...

    async def apply(self, action: DesktopAction) -> DesktopResult:
        """执行一次动作。

        异步是硬要求：窗口切换与截屏都是阻塞调用，真实实现要把它们放进线程
        （asyncio.to_thread），否则一次截屏就把整个事件循环冻住。端口声明成
        异步，这个决定就不能被忘掉。
        """
        ...


class ChannelDesktopPort:
    """经网关通道把动作送到原生执行器的端口（G1）。

    原生执行器是另一个进程（Tauri 壳），它主动连到 Core 的反向 WebSocket，与
    OneBot 通道同一种形态。端口因此不持有进程，只持有一条通道：通道在时
    available 为真，工具面随它出现；通道断开时 available 变假，工具面又消失。
    这就是「没有执行器时模型看不见这些动作」在接上之后的同一条纪律——它读的是
    当下的连接状态，不是启动时的快照。

    ``channel`` 需要两个成员：``connected``（布尔属性）与 ``request(action)``
    （异步，返回 DesktopResult）。等待上限由通道自己按动作决定（截屏比普通动作
    宽），端口不传超时；端口只负责把「有没有人接」和「这次动作做成了没有」
    分开回答。
    """

    def __init__(self, channel: Any) -> None:
        self._channel = channel

    @property
    def available(self) -> bool:
        return bool(self._channel.connected)

    async def apply(self, action: DesktopAction) -> DesktopResult:
        if not self._channel.connected:
            return DesktopResult(ok=False, detail="unavailable")
        return await self._channel.request(action)


class DisabledDesktopPort:
    """没有原生执行器时的实现：一律拒绝，并说明原因。

    available 为 False 让工具在清单里整体隐藏（check_fn），于是模型根本看不见
    这些动作——一个「看得见但永远失败」的工具比没有更糟。
    """

    @property
    def available(self) -> bool:
        return False

    async def apply(self, action: DesktopAction) -> DesktopResult:
        return DesktopResult(ok=False, detail="unavailable")
