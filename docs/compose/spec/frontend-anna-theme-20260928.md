# 前端：八奈见正式素材主题与功能分层（2026-09-28）

本切片是现有前端体验完善，不改变产品/架构契约，不新增交付阶段，也不代表整体应用验收通过。

## 设计与实现

- 复用 WeKnora 正式 `materials/` 套件，不使用旧 `anna-theme` 草案、校服汽水图或旧背景。六款 SVG 直接使用；两款复杂人物沿用原项目正式加载的同素材集精细 PNG 渲染。来源、尺寸及 SHA-256 见 `shell/public/themes/anna/manifest.json`。
- 色板：文字 `#233d62`、品牌蓝 `#476faa`、雾蓝底 `#f6f8fc`、淡紫/樱花点缀 `#c9a4bd`、白色阅读区。中文展示标题用本机楷体回退，正文使用系统 UI 字体，无外部字体请求。
- 导航按日常相伴（相伴/共处/记忆）、一起做点事（项目/提议）、连接与管理（渠道/设置）分层。窄屏保留三个主入口，更多面板收纳其余功能，Esc 可关闭。
- 独立场景与阅读区；“专心聊天”隐藏场景、释放阅读宽度，不改变 Core 的共处状态。两张快捷卡进入已有共处和记忆功能，不自动开启会话或编造统计。
- 设置按外观与主题、模型与声音、隐私与保险库、数据与工具分类。待批准数量仍可见，有待批准项时经设置入口直接进入数据与工具。
- 外观支持八奈见/早空原色、虹彩日常/樱花小憩、主题插画/原有 Live2D。偏好存储于本机 `sora.appearance.v1`，异常/非法值安全降级，同源窗口通过 storage 事件同步；存储受限时当次仍可使用，但不声称已持久保存。
- 八奈见插画明确标记为静态主题画面，不冒充八奈见 Live2D；浮窗保留已有模型，颜色跟随主题。Core 仍是人格/记忆/情绪/关系的唯一状态所有者。
- 聊天空态三条开场建议只填入并聚焦，不自动发送、不覆盖草稿。保留现有输入法、发送、取消、历史和录音行为，补充点击录音及键盘提示。compact 不显示大型空态。
- 保留稳定 e2e 选择器、鉴权消息、成功流式回合终结规则；不修改协议或 Provider 默认关闭行为。

## 组件边界

`App.vue` 负责页面组合；`AppNavigation.vue` 负责入口分组；`PresenceScene.vue` 展示素材/动态形象及入口；`ChatPane.vue` 负责聊天交互；`AppearanceSettings.vue` 提供外观表单；`useAppearance.ts` 仅拥有视觉偏好。全局主题 token 在 `theme.css`，主窗与浮窗共享。

## Verification

本机最终结果（2026-09-28）：

| 检查 | 结果 |
| --- | --- |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `uv run pytest -q` | 1266 passed / 9 skipped / 3 xfailed；2 个上游弃用警告 |
| `uv run python scripts/shell_build.py` | SHELL_BUILD_OK；含 Cubism TS、vue-tsc、Vite 主窗/浮窗构建 |
| `uv run python scripts/e2e_memory.py` | 11 项通过；真实离线 Core/WS + 浏览器，覆盖聊天、记忆查看/遗忘/重学、项目与提议 |
| `node e2e/appearance.e2e.mjs`（在 shell 下） | 8 项通过；建议不发送且保护草稿、场景刷新、皮肤/设置分类、跨页同步/损坏存储降级、390px 导航、Live2D 挂载/重挂、reduced-motion，无运行时错误 |
| 素材来源与完整性 | 8 份源文件/目标文件与 manifest SHA-256 全部一致；6 份 SVG 未发现脚本、foreignObject 或外部 href/src |
| `git diff --check -- shell/src` | 通过 |

主题 e2e 使用独立临时数据、真实离线 Core/WS 与浏览器；原生 Tauri 桥被替代。390px 另外断言发送按钮位于底栏上方、首个开场建议未被输入区裁切。截图已人工检查：桌面主窗、樱花场景、设置和窄屏。产物在 `output/playwright/appearance/`，测试汇总为 `report.json`。初次共享工作区的记忆 e2e 未通过；该脚本既有断言后续更新后，最终复跑 11 项通过。本片未修改 Core 或 memory.e2e.mjs。

验收发现并修复已有 Live2D 加载错误：CubismMotion 的眨眼/口型 effect ID 数组未初始化，首次 idle 更新读取 null.length。每个 motion 加载后调用 `setEffectIds([], [])`；现有 CompanionModel 保持原来的眨眼和 Core 驱动口型，不改 vendor、协议或模型。独立诊断与最终主题 e2e 均验证加载及重挂成功；诊断记录位于 `output/playwright/live2d-diagnostic/`。

未验收：原生 Tauri 双窗 storage 同步与桌面切换、干净机、签名、真模型/语音。浏览器同源跨页验证不能代替原生双窗验收。

## 后续：晨光与纸面颗粒（2026-11-14）

- `shell/src/theme.css` 新增 `--aurora-a/b/c`（三层晨光的色阶）与 `--grain-opacity`
  （纸面颗粒的不透明度），并在同一文件补了 `--amber-*` 一整套暖色 token。
- `shell/src/App.vue` 的 `::before` / `::after` 用它们铺三层晨光与一层颗粒；两层都是
  纯装饰、`pointer-events: none`，不改变阅读区宽度。
- 这一片在提交时没有单独的切片规格：token 名与两层装饰的取值就是唯一声明，改它们
  只需要跑 `shell_lint.py` 与 `shell_build.py`。

## 后续验收快照（2026-09-28）
本片前述测试数字属于主题实现时的快照。后续原生窗口/隔离冻结/真实网关尝试，以及
Provider 失败恢复修复后的最新全量回归，统一见
`living-companion-design-review-20260928.md` 的 Verification。
原生窗口被创建不等于双窗交互通过，本机隔离不等于干净 Windows，远端四次超时不等于真模型通过。
