# P-388 延后清单收口：conftest 探针、视觉端口错误族、壳侧互斥锁 — 2026-11-07

`ocr-review-triage-20261107b.md` 延后清单的 #3、#5、#6 三项的落地半；
#5 的「`build_vision` 无消费者」一条经核对**证伪**。

## 一、conftest 探针竞态（#3，可诊断性回退）

并发 pytest 会话共享同一 TEMP 时，探针路径 `root/probe` 跨进程共享：
A 先 `unlink`，B 的 `unlink` 撞 `FileNotFoundError`（OSError 子类）——
B 的「守卫失效」被静默伪装成「目标不可写」，放弃重定向后 `tmp_path`
与 SQLite spill 全部落回仓库，表现为 CANTOPEN 且没有任何信息指向这里。

- 探针名按进程唯一：`probe-{os.getpid()}`；
- `OSError` 分支打一行诊断（`SCRATCH_REDIRECT_SKIPPED: <root>: <exc>`），
  后续失败时守卫为何没有生效是可读的。

## 二、视觉端口的错误族与聚合上限（#5 的可落地半）

- 参数校验从 `ValueError` 改 `RuntimeError` 具名码（`vision_empty_images` /
  `vision_image_too_large`）——与其余端口错误（`vision_gateway_error` 等）
  同一个错误语言，调用方的失败日志不再混着两族异常。
- 聚合上限 `MAX_CALL_BYTES = 12 MiB`：单图 4 MiB × 4 张 base64 后约
  20 MiB 的请求体，单图上限不约束总和。聚合超限拒绝整次调用，不静默
  截断——丢掉第 N 张之后的图会让「她看到的」与「对方发的」无从对账。
- 行为固定：空图 / 单图超限 / 聚合超限三条各自有码。

## 三、壳侧主动面板的互斥锁（#6）

`useCompanion` 的一把 `initiativeBusy` 把两条互不冲突的写路径绑在一起：
切模式（`mode.set` + 重读）与采纳候选（`shareThought` + `decide` + 重读）。
分成 `modeBusy` 与 `decideBusy` 两把小锁，`initiativeBusy` 变成二者的
computed 并集（面板按钮置灰语义不变）；`refreshInitiatives` 由两条路径
各自 await，它自己的 `initiativeRefreshing` 门防并发重读，不再替锁背书。
采纳路径同时补上缺失的重入门（同一条候选连点会并发 `decide`）。

## 四、证伪（附证据）

「`build_vision` 在模块内没有任何调用点，tests 里同样没有引用，是死代码」
——`tests/test_vision_attachment.py:210/219/236` 三条测试真实引用它
（disabled 默认、配置后构造、无 key 保持 disabled），docstring 也写明
「留给离线脚本与测试，与 `build_synthesizer` 同一套用法」。发现不成立，
函数保留。

## Verification（真实跑过的命令与读数）

- `test_temp_root` / `test_scratch_outside` / `test_env_mutation_is_restored`
  → 36 passed（探针改动后栅栏三套件全绿）。
- `test_vision_attachment` → **19 passed**（含新增错误族与聚合上限固定）。
- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK；
  `test_shell_testid_inventory` → 4 passed。
- 浏览器旅程 `e2e_ui.py` → **32 步 PASS**（分锁后的 useCompanion 在真实
  Core + 真实 WS 上驱动聊天与主动面板）。
- ruff 全范围 → All checks passed。

## 诚实清单（未做项）

- 探针诊断只在失效时可见（print 到会话输出）；把它接进结构化日志面
  需要动 pytest 插件层，收益不成比例。
- 聚合上限 12 MiB 是一次拍板（4 张 4 MiB 图 + prompt 的余量）；真实
  网关的请求体上限各不相同，等真实 provider 校准时回看。
- 模式选择的本地 pending 视觉（等待期间的高亮反馈）仍留档——纯 UX，
  等交互面排期。
