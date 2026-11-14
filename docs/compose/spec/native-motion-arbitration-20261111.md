# 原生 motion 冲突仲裁 — 2026-11-11

v3 §8.6 表现层剩余缝收口：「Cubism 原生 motion 与程序化参数的冲突处理」。

## 冲突的实测形状

dujiaoshou_4 的三份 motion3.json（idle/login/touch_head）都是全曲线编排：
login 与 touch_head 的曲线覆盖 `ParamAngleX/Y/Z`、`ParamBreath`、
`ParamEyeLOpen/ROpen`、`ParamEyeBallX/Y`、`ParamMouthForm` 等**手写层每帧
绝对写入的参数**（`CompanionModel.update` 的 ambient 名单）。写入序是
motion 更新 → saveParameters → 常驻写入——常驻写入原样盖掉 motion 写的
同批参数，手势（wave 的挥手、摸头）完全不可见。用真实模型文件实测（
`tests/test_motion_lease.py` 的冲突前提断言）确认覆盖数 ≥ 4。

## 仲裁规则（motionLease.ts）

- **一次性 motion 播放期间，其曲线动画的参数获得临时租约**，常驻程序化
  写入（ambient）让位；motion 结束（isFinished → idle 重播）租约归还。
- **口型例外**：`ParamMouthOpenY` 不进租约——E8 的单一语音权威，说话时
  的口型是内容，手势不遮蔽它。
- **常驻 idle motion 不租借**：程序化层叠在 idle 之上是有意分层
  （ambient drift 的既有形态）。
- **engine 投影不参与仲裁**：speech/idle 投影是**增量**（读 motion 写完的
  底值再加 delta），与 motion 是组合关系，无冲突。

## 范围

- `shell/src/avatar/motionLease.ts`（新增，零依赖纯模块）：
  `curveParameterIds`（motion3.json 的 Parameter 曲线 id 集）、
  `leaseFrom`（剔除口型）、`LIP_SYNC_PARAM`。
- `shell/src/avatar/cubismRenderer.ts`
  - `CompanionModel` 增 `motionLeases`（mount 时从真实 motion3.json 的
    曲线构建）与 `leased`（当前租约）。
  - `play()`：一次性 motion 设置租约，idle 重播归还（null）。
  - 常驻写入改走 `ambient()`：租约期内的参数跳过——手势可见；motion
    结束后 ambient 恢复常态。engine 投影（overlay 增量）不参与仲裁。
  - mount 时从 motion3.json 缓冲解码构建租约（仲裁输入是模型自带文件的
    真实曲线，不是猜测）。
- `shell/e2e/motionLease.test.mjs`（新增）：真实 motion 文件上的行为检查
  ——冲突前提（login/touch_head 覆盖手写层 ≥4 参数）、租约剔除口型、
  空曲线不产生误让位、idle 曲线同样覆盖手写层（证明不租借 idle 是有意
  分层）。
- `tests/test_motion_lease.py`（新增 5 条）：冲突前提、剔除口型的源码
  固定、renderer 接线 pin（ambient 路由 + 租约状态 + idle 不租借）、
  node 检查真实运行。
- appearance 旅程补 overlay 接线 pin（投影被存下来但不写进模型时，自建
  adapter 实例的断言依然全绿——文本门把「投影到达渲染器」固定）。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_motion_lease.py`
  → 5 passed（含 node 行为检查 MOTION_LEASE_OK）。
- `uv run pytest -q -c pyproject.toml ../tests/test_memory_supersede_visibility.py`
  → 7 passed（含时间序后继补查的 runs 级回归固定）。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- 浏览器旅程：appearance 22、ui 32、float 6、memory 18、settings-form
  27 步，全部 PASS。
- 全量读数见 `output/suite-20261110.log`。

## 诚实清单（未做项 → 收口记录）

- ~~手势可见性没有像素断言~~：2026-11-11 补上 ProjectionViolationError 的
  行为级 e2e（appearance 旅程第 23 步）——入口直抛（所有权参数在
  setSpeechProjection 边界抛 ProjectionViolationError）+ 帧循环违约
  （替换挂载中 adapter 的采样为所有权参数，断言 data-ready=false 且
  粘性不复活）。行为门取代了部分源码 pin 的职责。
- 触摸（touch_head）与 idle 投影增量的叠加未做仲裁——idle 投影是环境
  漂移的小增量，叠在 motion 底值上与既有 drag 底值叠加行为一致。
- motions 清单硬编码 `["idle", "login", "touch_head"]`（既有代码，本片
  未动）；模型配置声明 motions 列表的泛化属于 Profile 管理范畴。
