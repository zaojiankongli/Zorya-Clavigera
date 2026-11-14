---
feature: m0-avatar-port
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: e7a9d4eaf149b8c824a197973bd78e092a39a47a..4abc4b868d9ebaa02ef8e95a6e1e136b09498af3
---

# M0：AI 可驱动的表情/动作端口（AvatarRenderer）

## Report

**What was built** — 语义表现层：Core 持有 `PresentationState`（emotion / expression / motion / gaze / lip_sync / listen）。WS 命令 `presentation.set` / `presentation.get` / `presentation.reset`。壳侧定义 `AvatarRenderer` 端口，并实现 `StubAvatarRenderer`（canvas 占位，语义参数可见驱动画面）。后续可替换为 CubismAvatarRenderer 或 CustomMeshAvatarRenderer，**不必改 Core 协议**。这是为「AI 控制表情/动作」预留的正式通路。

**Verification** — `uv run pytest -q` PASS **40**；`pnpm build` PASS；`uv run ruff check` PASS。

**Journey log**
1. 不先实现 Cubism 兼容或自研变形网格；先固定住语义契约与可替换渲染端口。
2. ADR-08 默认 Cubism SDK；自研网格/物理是同一端口下的合法替代实现，选用时需记架构 amendment。

## [S1] Problem

产品目标是让角色核心（含后续 AI）决定表情、动作与口型，而不是让语音/UI 各自乱画。M0 还不能完整实现自研网格/物理，也不能假定已接入 Cubism 资产，但必须先把语义表现契约和壳侧端口定死，避免以后接 Live2D 或自研运行时再改协议。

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

本片不实现 Cubism 兼容或自研变形网格；只保证语义层可驱动、渲染可替换。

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

### 协议

| type | 方向 | payload |
|---|---|---|
| `presentation.set` | 命令 | 上表字段的增量 |
| `presentation.get` | 命令 | `{}` |
| `presentation.state` | 事件 | 完整当前状态 + `renderer` |
| `presentation.reset` | 命令 | `{}` → neutral/idle |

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

### 与 ADR-08 的关系

ADR-08 默认 Cubism Web SDK。本片先 stub；不禁止以后 CustomMeshRenderer。若最终选自研，需在架构文档记 amendment，并仍实现同一端口。

## [S3] Out of Scope

- .moc3 加载、Cubism Framework 绑定
- 自研骨骼蒙皮 / Verlet 物理求解
- 多窗口同一 GPU 实例
- 浮窗点击穿透

## Tasks

- [x] T1: Protocol + Core PresentationState — acceptance: WS presentation.set/get/reset 可用 (covers: S2)
- [x] T2: 壳 AvatarRenderer + Stub 可视化 — acceptance: 改 emotion/口型 canvas 有可见变化 (covers: S2; depends: T1)
- [x] T3: 测试与文档 — acceptance: pytest 覆盖增量合并与非法字段；规格 delivered (covers: S2; depends: T1)
