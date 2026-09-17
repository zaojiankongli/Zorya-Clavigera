---
feature: m0-avatar-port
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: e7a9d4e..HEAD
---

# M0：AI 可驱动的表情/动作端口（AvatarRenderer）

## Report

**What was built** — 语义表现层：Core 持有 `PresentationState`（emotion/expression/motion/gaze/lip_sync/listen）；WS `presentation.set|get|reset`。壳侧 `AvatarRenderer` 端口 + `StubAvatarRenderer`（canvas 占位，参数可驱动可见变化）。以后可换 Cubism 或自研网格运行时，**不必改 Core 协议**。这是给「AI 控 Live2D 表情动作」留的通路。

**Verification** — `uv run pytest -q` PASS **40**；`pnpm build` PASS；ruff PASS。

**Journey log**
1. 不先写 Cubism/自研变形；先把语义契约与可替换端口钉死。
2. ADR-08 默认 Cubism；自研网格仍是合法的另一 `AvatarRenderer` 实现，需后续 amendment。

## [S1] Problem

产品目标是让角色核心（含后续 AI）决定表情、动作与口型，而不是让语音/UI 各自乱画。M0 还不能完整实现自研网格/物理，也不能假定已接入 Cubism 资产，但必须先把**语义表现契约**和壳侧端口定死，避免以后接 Live2D 或自研运行时再改协议。

## [S2] Design

### 分层

```text
角色核心 / AI
    |  语义 Presentation（表情名、动作、口型、注视、情绪标签）
    v
协议  presentation.set / presentation.state
    v
壳  AvatarRenderer 端口
    |-- StubRenderer（M0 占位：可视化参数 + 简单 canvas）
    |-- 以后：CubismRenderer（官方 SDK）
    |-- 以后：CustomMeshRenderer（自研网格/物理/表情）
```

**本片不实现** Cubism 兼容或自研变形网格；只保证语义层可驱动、渲染可替换。

### 语义模型（最小）

```json
{
  "emotion": "neutral | happy | sad | surprised | thinking | listening",
  "expression": "neutral | smile | blink | frown | wide_eyes",
  "motion": "idle | nod | shake | wave",
  "gaze": { "x": 0, "y": 0 },
  "lip_sync": { "active": false, "level": 0.0 },
  "listen": { "active": false }
}
```

范围：`emotion` 与 `expression/motion` 并存时，渲染层可映射；Core 只发语义，不发骨骼矩阵。

### 协议

| type | 方向 | payload |
|---|---|---|
| `presentation.set` | 命令 | 上表字段的增量（至少一项） |
| `presentation.state` | 事件 | 完整当前状态 + `renderer: stub\|…` |
| `presentation.reset` | 命令 | `{}` → neutral/idle |

Core 持有单一 `PresentationState`（进程内；M0 不落库）。壳轮询或收事件后调用 `AvatarRenderer.apply(state)`。

### 壳端口

```ts
export interface AvatarRenderer {
  readonly id: string;
  mount(canvas: HTMLCanvasElement): Promise<void>;
  apply(state: PresentationState): void;
  setLipLevel(level: number): void;
  dispose(): void;
}
```

Stub 画布：用简单几何示意（脸、眼、嘴开合），便于验收「AI 参数 → 画面变化」。  
自研网格/物理或 Cubism 作为后续 `AvatarRenderer` 实现，不改协议。

### 与 ADR-08 的关系

ADR-08 默认 **Cubism SDK**。本片允许先 stub；**不禁止**以后 `CustomMeshRenderer`。若最终选自研，需在架构文档记 amendment，并仍实现同一端口。

## [S3] Out of Scope

- .moc3 加载、Cubism Framework 绑定
- 自研骨骼蒙皮 / Verlet 物理求解
- 多窗口同一 GPU 实例
- 浮窗点击穿透

## Tasks

- [x] T1: Protocol + Core PresentationState — acceptance: WS `presentation.set/state/reset` 可用 (covers: S2)
- [x] T2: 壳 AvatarRenderer + Stub 可视化 — acceptance: 改 emotion/口型 canvas 有可见变化 (covers: S2; depends: T1)
- [x] T3: 测试与文档 — acceptance: pytest 覆盖增量合并与非法字段；规格 delivered (covers: S2; depends: T1)
