# motion 清单从 profile 声明读取 — 2026-11-07

v3 §8.6 表现层剩余缝与 `native-motion-arbitration-20261111.md` 诚实清单
点名的一项：「motions 清单硬编码 `["idle", "login", "touch_head"]`，
模型配置声明 motions 列表的泛化属于 Profile 管理范畴」。

## 缺口

渲染器 `cubismRenderer.ts` 的 mount 硬编码三个 motion 名；语义映射
（`wave`→login、`nod`→touch_head）只活在 `apply()` 的 if 分支里；
常驻 motion 的判定（`play()` 的 `name === "idle"`）同样硬编码。
而 profile json 的 `nativeAnimations.motions` 早就声明了全部 14 个
motion 文件——声明与读取面是两套，换模型或增删 motion 要改渲染器代码。

## 改动

- 每个模型的 `<模型名>.profile.json`（当前的 `lafei.profile.json` 与
  `xuefeng.profile.json`）增 `motionMap` 段：语义名（Core 表现层
  词表 `MOTIONS = {idle, nod, shake, wave}` 的子集）→ `{file, loop}`。
  `idle` 标 `loop: true`；`wave`→`motions/login.motion3.json`；
  `nod`→`motions/touch_head.motion3.json`；`shake` 本模型没有可对应的
  手写 motion，不声明——渲染器对 map 缺失的语义名按无动作处理（与
  `play()` 的 `!motion return` 一致）。
- `soullinkProfile.ts` 增 `MotionMap` 类型与 `loadLive2DProfile()`：
  空/缺失映射按损坏 profile 抛错（静默空会让模型一张动作都没有且无从排查）。
- `cubismRenderer.ts`：mount 从 profile 读清单加载全部声明的 motion；
  常驻判定改为 CompanionModel 的 `idleMotionName`（由 `loop: true` 的
  声明设置）；`play()`/`update()` 的重播按该语义名。
- `tests/test_motion_lease.py`：
  - 旧 pin 更新（`name === "idle"` → `idleMotionName` 判定）；
  - 新增 profile 形状固定：motionMap 的键 ⊆ `MOTIONS`、恰好一个
    `loop: true` 且是 idle、声明的文件真实存在；
  - 新增渲染器同源固定：硬编码清单不许回来、`loadLive2DProfile()` 与
    `idleMotionName` 必须在。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_motion_lease.py`
  → 7 passed（含 node 行为检查 MOTION_LEASE_OK——真实 motion 文件上的
  冲突前提/租约剔除口型/空曲线三条不受影响）。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- 浏览器旅程 `e2e_appearance.py` → **23 步全 PASS**（真实 WebGL 挂载、
  motion 投影、ProjectionViolationError 行为门——渲染器在 profile 驱动
  的清单上完成全部加载与播放）。

## 诚实清单（未做项）

- `nativeAnimations.motions` 的其余 11 个 motion（complete/home/mail/
  main_*/mission*/touch_body/touch_special/wedding）仍只在 profile 里
  声明而未加载——它们没有语义映射，加载进来也没有调用方；等触发源
  （触摸部位、事件）接入时按需加进 motionMap。
- profile 的 `autoProfile.provider` 仍是 "manual"：自动生成（从
  model3.json 曲线派生映射）是 generator 的事，本片只收口「声明单源」。
- touch 触发仍指向 `nod`（touch_head）一个语义名；touch_body/
  touch_special 的分部位映射等交互面需要时再声明。
