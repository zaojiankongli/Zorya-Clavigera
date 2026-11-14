from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any

from sora.capability.tools import ToolSpec
from sora.ports.clock import Clock, SystemClock
from sora.ports.desktop import ACTION_KINDS, DesktopAction, DesktopPort

#: 审计保留多少条。审计是给「刚才她到底动了什么」用的，不是长期账本：
#: 一个动作没留下痕迹，用户就没有办法回答这个问题。
AUDIT_SIZE = 200


@dataclass(frozen=True, slots=True)
class ActionSpec:
    kind: str
    #: True 的动作必须有人批准才执行。看屏幕是只读，但仍然要有代价上限。
    requires_approval: bool
    description: str


DESKTOP_ACTIONS: dict[str, ActionSpec] = {
    "focus_window": ActionSpec(
        kind="focus_window",
        requires_approval=True,
        description="把某个窗口切到前面",
    ),
    "press_keys": ActionSpec(
        kind="press_keys",
        requires_approval=True,
        description="按一组按键",
    ),
    "type_text": ActionSpec(
        kind="type_text",
        requires_approval=True,
        description="在当前焦点里输入一段文字",
    ),
    "screenshot": ActionSpec(
        kind="screenshot",
        requires_approval=True,
        description="截一张屏幕图",
    ),
}


# 动作种类只在端口里声明一次。这里在导入时对齐一次：漏掉一条 spec 是启动期的
# 编程错误，不能等到某个动作被调用时才变成 KeyError。
_missing_specs = [kind for kind in ACTION_KINDS if kind not in DESKTOP_ACTIONS]
if _missing_specs:
    raise RuntimeError(f"desktop action kinds without a spec: {_missing_specs}")


class DesktopActionGate:
    """桌面动作的唯一入口：校验、批准、幂等、审计。

    执行本身在 DesktopPort 里（原生层）。这一层不碰窗口、不碰屏幕，只决定
    「这一次请求该不该真的送到执行器」：

    * 参数越界的请求当场拒绝，不送到执行器；
    * 需要批准的动作没有批准就停在 needs_approval，执行器根本收不到；
    * 同一个 action_id 只执行一次，重放返回第一次的结果；
    * 每一次尝试（包括被拒的）都进审计。
    """

    def __init__(
        self,
        port: DesktopPort,
        *,
        clock: Clock | None = None,
        audit_size: int = AUDIT_SIZE,
    ) -> None:
        self._port = port
        self._clock = clock or SystemClock()
        self._audit: deque[dict[str, Any]] = deque(maxlen=audit_size)
        self._done_size = audit_size
        # 幂等表也要有上限：action_id 由调用方给，一个一直换 id 的调用方
        # 会让这张表无限长。超出上限时丢最旧的一条，旧 id 因此可以重放一次——
        # 对桌面动作来说这比内存泄漏好接受。
        self._done: OrderedDict[str, dict[str, Any]] = OrderedDict()
        #: 正在执行中的 action_id。查表与执行之间隔着 await；没有这一层，
        #: 同一个 id 的两次并发调用会都通过判空，把同一段文字输入两遍。
        self._inflight: set[str] = set()
        self.counters = {
            "applied": 0,
            "needs_approval": 0,
            "duplicate": 0,
            "refused_invalid": 0,
            "unavailable": 0,
            "failed": 0,
        }

    @property
    def port_available(self) -> bool:
        return bool(self._port.available)

    def audit_entries(self) -> list[dict[str, Any]]:
        return list(self._audit)

    def stats(self) -> dict[str, Any]:
        return {
            "available": self.port_available,
            "counters": dict(self.counters),
            "audit": len(self._audit),
            "last": self._audit[-1] if self._audit else None,
        }

    async def apply(
        self, action: DesktopAction, *, approved: bool = False
    ) -> dict[str, Any]:
        """返回 {outcome, detail, data}。outcome 是封闭取值。"""

        recorded = self._done.get(action.action_id)
        if recorded is not None:
            self.counters["duplicate"] += 1
            self._record(action, "duplicate", "已执行过同一 action_id")
            return {**recorded, "outcome": "duplicate", "duplicate": True}
        if action.action_id in self._inflight:
            self.counters["duplicate"] += 1
            self._record(action, "duplicate", "同一 action_id 正在执行")
            return {
                "outcome": "duplicate",
                "detail": "同一 action_id 正在执行",
                "data": {},
                "duplicate": True,
            }
        # DesktopAction 构造时已经拒绝未声明的种类，这里不再判一次：
        # 一条永远不可达的分支比没有更难读。两边是否一致由测试对齐。
        spec = DESKTOP_ACTIONS[action.kind]
        invalid = action.payload_problem
        if invalid is not None:
            self.counters["refused_invalid"] += 1
            self._record(action, "refused_invalid", invalid)
            return {"outcome": "refused_invalid", "detail": invalid, "data": {}}
        if spec.requires_approval and not approved:
            self.counters["needs_approval"] += 1
            self._record(action, "needs_approval", spec.description)
            return {"outcome": "needs_approval", "detail": spec.description, "data": {}}
        if not self._port.available:
            self.counters["unavailable"] += 1
            self._record(action, "unavailable", "没有桌面执行器")
            return {"outcome": "unavailable", "detail": "没有桌面执行器", "data": {}}
        self._inflight.add(action.action_id)
        try:
            result = await self._port.apply(action)
        finally:
            self._inflight.discard(action.action_id)
        if not result.ok:
            self.counters["failed"] += 1
            self._record(action, "failed", result.detail)
            payload = {"outcome": "failed", "detail": result.detail, "data": dict(result.data)}
            self._remember(action.action_id, payload)
            return payload
        self.counters["applied"] += 1
        self._record(action, "applied", result.detail)
        payload = {"outcome": "applied", "detail": result.detail, "data": dict(result.data)}
        self._remember(action.action_id, payload)
        return payload

    def refuse_invalid(self, *, action_id: str, kind: str, detail: str) -> dict[str, Any]:
        """记一条连 DesktopAction 都没构造出来的请求。

        模型漏传 action_id 或把 kind 拼错时，异常会冒到工具运行时的兜底分支，
        审计里什么都不留——而「每一次尝试都留痕」是这个门存在的理由。
        """

        self.counters["refused_invalid"] += 1
        self._audit.append(
            {
                "action_id": action_id or "(missing)",
                "kind": kind or "(missing)",
                "outcome": "refused_invalid",
                "detail": detail,
                "at": self._clock.now().isoformat(),
            }
        )
        return {"outcome": "refused_invalid", "detail": detail, "data": {}}

    def _remember(self, action_id: str, payload: dict[str, Any]) -> None:
        self._done[action_id] = payload
        self._done.move_to_end(action_id)
        while len(self._done) > self._done_size:
            self._done.popitem(last=False)

    def _record(self, action: DesktopAction, outcome: str, detail: str) -> None:
        self._audit.append(
            {
                "action_id": action.action_id,
                "kind": action.kind,
                "outcome": outcome,
                "detail": detail,
                "at": self._clock.now().isoformat(),
            }
        )


# ---------------------------------------------------------------------------
# 工具面：模型能看见、能调用的两个动作
# ---------------------------------------------------------------------------


def _approved(runtime: dict[str, Any]) -> bool:
    # 批准状态由工具运行时注入。直接 dispatch（或直接调 handler）的调用方拿不到
    # 这个键，需要批准的动作因此停在 needs_approval，不会被一个常量放行。
    return runtime.get("tool_approval") in {"granted", "not_required"}


def desktop_tool_specs(gate: DesktopActionGate) -> tuple[ToolSpec, ...]:
    """动作的工具声明。

    两个工具而不是一个：看屏幕与动窗口的风险不同，批准界面要能分开显示。
    两者的 check_fn 都读端口的可用性——没有执行器时它们整体隐藏，模型看不到
    一组永远失败的工具。
    """

    async def _act(args: dict[str, Any], **runtime: Any) -> Any:
        action_id = str(args.get("action_id") or "").strip()
        kind = str(args.get("kind") or "").strip()
        if not action_id or kind not in DESKTOP_ACTIONS:
            return gate.refuse_invalid(
                action_id=action_id,
                kind=kind,
                detail="缺少 action_id 或动作种类未声明",
            )
        action = DesktopAction(
            action_id=action_id,
            kind=kind,
            payload={key: args[key] for key in ("title", "keys", "text") if key in args},
        )
        return await gate.apply(action, approved=_approved(runtime))

    async def _look(args: dict[str, Any], **runtime: Any) -> Any:
        action_id = str(args.get("action_id") or "").strip()
        if not action_id:
            return gate.refuse_invalid(
                action_id="", kind="screenshot", detail="缺少 action_id"
            )
        action = DesktopAction(action_id=action_id, kind="screenshot", payload={})
        return await gate.apply(action, approved=_approved(runtime))

    def _available() -> bool:
        return gate.port_available

    return (
        ToolSpec(
            name="desktop_act",
            toolset="desktop",
            risk="high",
            requires_approval=True,
            description="操作桌面：切窗口、按键、输入文字（每次都需要批准）",
            parameters={
                "type": "object",
                "properties": {
                    "action_id": {
                        "type": "string",
                        "description": "这一次动作的幂等键；同一个 id 只执行一次",
                    },
                    "kind": {
                        "type": "string",
                        "enum": ["focus_window", "press_keys", "type_text"],
                        "description": "动作种类",
                    },
                    "title": {"type": "string", "description": "focus_window 的窗口标题"},
                    "keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "press_keys 的按键序列，最多 8 个",
                    },
                    "text": {"type": "string", "description": "type_text 要输入的文字"},
                },
                "required": ["action_id", "kind"],
            },
            handler=_act,
            check_fn=_available,
        ),
        ToolSpec(
            name="desktop_look",
            toolset="desktop",
            risk="medium",
            requires_approval=True,
            description="看她当前的屏幕（截图，需要批准）",
            parameters={
                "type": "object",
                "properties": {
                    "action_id": {
                        "type": "string",
                        "description": "这一次动作的幂等键；同一个 id 只截一次",
                    }
                },
                "required": ["action_id"],
            },
            handler=_look,
            check_fn=_available,
        ),
    )

