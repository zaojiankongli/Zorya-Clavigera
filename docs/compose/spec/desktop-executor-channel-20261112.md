# 原生执行器通道（2026-11-12）

- 状态：**实现完成，验证见 §4 与 §7**。对应差距文档 G1 的三半：Core 侧的通道、
  壳侧的原生执行器（窗口聚焦、按键注入、文字输入、整屏抓取），以及画面感知循环。
  游戏代理端口（`ports/game.py`）尚未做。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G1）、
  `docs/compose/spec/desktop-actions-20261112.md`（R5a 的端口与门）、
  `docs/compose/spec/desktop-tools-20261112.md`（R5b 的工具面）、
  `docs/spec/companion-architecture-v2.md` ADR-06（token 不进 URL/日志）。

## 1. 为什么先做通道

R5a 把端口、批准、幂等与审计做完了，而生产路径上每一次桌面动作都停在
`unavailable`：没有执行器。执行器住在壳进程里，Core 与它之间缺一条通道——
这一片补的就是这条通道，以及「通道在不在」如何驱动工具面。

## 2. 形状

与 OneBot 通道同一种形态：**Core 监听，执行器作为客户端连进来**，带 Bearer token。

```
壳进程（原生执行器）  --ws /desktop/ws-->  Core
      <- {"request_id","kind","payload","action_id"}  动作请求
      -> {"request_id","ok","detail","data"}          动作结果
```

| 文件 | 职责 |
|---|---|
| `gateway/adapters/desktop_executor.py` | 接受连接、鉴权、请求/结果配对、超时、断线收尾、计数 |
| `ports/desktop.py` 的 `ChannelDesktopPort` | 把「有没有人接」与「这次动作做成了没有」分开回答 |
| `gateway/http.py` | 挂 `/desktop/ws`；未启用或没有配好凭据时以 1008 拒绝 |
| `app.py` | 建适配器与端口，再把适配器交给网关挂路由 |

## 3. 四条判定

**默认关。** `SORA_DESKTOP_EXECUTOR_ENABLED` 打开且 `SORA_DESKTOP_EXECUTOR_TOKEN`
齐全才监听。打开却缺少 token 时记一条可见错误（`config.error`），通道不进入监听。

**可用性读当下的连接。** `ChannelDesktopPort.available` 读 `adapter.connected`，
所以两个桌面工具在第一次可见性刷新时随执行器连接出现、随断开消失。启动时的快照
说明不了这件事：执行器晚于 Core 启动，也可能在中途退出。

**一次动作只等有限时间。** 普通动作 10 秒、截屏 20 秒（抓整屏并编码要时间）。
超时返回失败结果，不抛异常；迟到的结果按 request_id 找不到等待者，直接丢弃——
把超时之后才回来的结果补给下一次请求，等于让两次动作的结果错位。

**只允许一条执行器连接。** 两条会各自认为自己握着桌面，而幂等表只有一份，
重放保护说不清是谁在重放。第二条以 1008 拒绝。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_desktop_executor_channel.py` →
  **11 passed**（0.98 秒）。覆盖：默认关、开而无 token 是可见错误、凭据齐全才监听；
  错 token 以 1008 拒绝且不解释；连上之后端口可用、没人连时不可用且返回
  `unavailable`；动作送到对端并带回结果（帧里的 kind/payload/action_id 逐项核对）；
  执行器报失败时按结果返回而不抛；执行器不说话时超时并计数；超时后不残留等待者；
  连接断开时所有在等的请求以 `executor_disconnected` 结束。
- 与本片相关的全部文件合跑（执行器通道、动作门、桌面工具、网关、OneBot 通道、
  分层、CoreContext、自动化诊断、能力目录、能力门）→ **244 passed**。
- `uv run ruff check src ../tests scripts` → `All checks passed!`。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**（真实装配：
  通道未配置时桌面动作整体不可见，工具面无变化）。

## 5. 壳侧的原生执行器

`shell/src-tauri/src/desktop_executor.rs` 与 `desktop_native.rs`：

| 动作 | 实现 |
|---|---|
| `focus_window` | `EnumWindows` 按标题子串找可见窗口，最小化时先 `SW_RESTORE`，再 `SetForegroundWindow` |
| `press_keys` | 封闭键名表（控制键 + 字母数字 + F1–F12）映射到虚拟键码，`SendInput` 按顺序按下再逆序抬起 |
| `type_text` | `KEYEVENTF_UNICODE` 逐字符发送，不受输入法状态影响 |
| `screenshot` | `GetDC(NULL)` 取整个虚拟桌面，`BitBlt` 到内存位图，`GetDIBits` 取自上而下的 32 位像素，BGRA 转 RGBA 后按 PNG 编码，base64 随结果回传 |

四条判定：

**地址只认 loopback。** `channel_url` 把 `10.x` 之类的地址直接拒绝；端口未知时
返回错误，不用猜出来的地址连。token 走 `Authorization` 头，永不进 URL。

**断线退避重连。** 每次循环重新读 Core 的 READY 行——Core 会重启，端口与 token
都会换。退避从 1 秒翻倍到 32 秒封顶，执行器不跟着退出。

**动作在阻塞线程上跑。** 截屏与 `SendInput` 都不占异步运行时；结果编码后回同一
条连接。

**参数在这里再校验一次。** 四个上限与 Core 侧 `ports/desktop.py` 的声明一致
（窗口标题 200 字、按键 8 个且单个 32 字符、文字 2000 字），越界以具名理由拒绝，
不截断。执行器是真正动键鼠的那一端，它不能假设上游一定守规矩。

依赖变更写进 `companion-architecture-v2.md` §3.2.1（新增的 Rust 依赖表）：
`tokio-tungstenite`、`futures-util`、`tokio`（只开 `time` 与 `rt`），
以及屏幕抓取用的 `image`（只开 `png` 编码）。

Rust 侧单测：`cd shell/src-tauri && cargo test` → **69 passed**，其中新增 11 条
（地址只认 loopback、端口未知拒绝、URL 里没有凭据、退避增长与封顶、失败结果带
理由、请求帧解析、缺 payload 仍可解析、结果回显 `action_id`、未声明的种类按名字
拒绝）。


## 7. 画面感知循环

执行器能抓屏之后，「看见画面」与「决定做什么」之间还差一层：谁按什么频率去看、
看到的东西放在哪里、谁能读。`application/perception.py` 就是这一层。

| 项 | 值 |
|---|---|
| 开关 | `SORA_PERCEPTION`，默认关。连续截屏是这台机器上最侵入性的能力，打开它必须是一次声明 |
| 间隔 | 2 秒（`DEFAULT_INTERVAL_S`）。解说节奏不需要每帧 |
| 观察窗口 | 最近 5 条（`MAX_OBSERVATIONS`），超过 3 分钟的不再计入 |
| 去重 | 按帧内容摘要。静止画面不重复记，否则一段没变化的桌面会填满整个窗口 |
| 存储 | 只在内存。与观众池、在场读数同一条纪律：观察是当下的信号，属于此刻而不属于关于这个人的记录 |
| 描述 | 走已有的视觉端口；没配置时只记尺寸，不编内容 |

**抓屏走同一个动作门。** 感知用的 `action_id` 带 `perception-` 前缀，所以审计面
分得开「她自己去看了一眼」与「模型要求她看屏幕」。批准由感知自己给（它是用户
显式打开的功能），不经过模型那条批准链。

两个读取面：提示词项 `perception.screen`（序号 99，优先级 33——压在所有主观行
之下，屏幕内容是最容易被误当成事实的一类输入），以及 `latest_candidate()` 给主动
开口用。`autonomy.status` 增加 `perception` 一节：`None` 表示没打开，`available`
为假表示打开了但没有执行器可抓屏。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_perception.py` →
**15 passed**。覆盖：默认关且只认明确取值、非正间隔构造即拒、一次抓取记下尺寸、
抓屏走门的 `perception-` 前缀、没有执行器时记原因且不抓、同一帧不重复记、换帧会记、
窗口有界、过期观察不再计入、配好视觉时按「现在在发生什么」问、视觉坏掉不丢帧、
`render` 列出近期描述、没有描述时不占预算、候选是最新一条、status 的计数。


### 周期驱动

心跳密、抓取疏，所以节流放在生产者里：每 tick 先看距上次抓取是否已过一个间隔，
没到点就返回空报告。注册为 `ProducerSpec(producer_id="perception_capture",
requires=("perception",))`，与既有六个生产者走同一条解析路径——感知为 None 时在
解析阶段整条跳过，不进 handle。

验证：`uv run pytest -q -c pyproject.toml ../tests/test_perception_producer.py` →
**5 passed**。覆盖：心跳稀于抓取间隔时每次都抓、心跳密于间隔时只抓一次、没有感知
时解析阶段就跳过、没有执行器时一次都不抓且不编错误记录、抓取被门判失败时报告里
没有候选。合跑感知与生产者门禁 **98 passed**。

## 8. 诚实清单

- **没有真机读数**：没有任何一次真实动作经过这条通道。窗口聚焦会遇到前台的
  权限限制（`SetForegroundWindow` 被系统拒绝时以 `focus_refused_by_foreground_lock`
  如实返回），真实表现要在一台解锁的桌面上量。
- **屏幕抓到的东西还没有人看**：截屏回到 Core 是一个带 `image_base64` 的结果
  字典，「看见之后决定做什么」的感知循环没有做。图像不设解码上限的那一侧在 Core，
  原生侧只负责编码。
- **组合键没有表达方式**：`press_keys` 的语义是「按顺序按下再逆序抬起」，
  于是 `["ctrl", "s"]` 天然是按住 ctrl 再按 s。修饰键与普通键没有单独的语法，
  这套语义要写进工具描述，否则模型会把它当成两次独立按键。
- **多显示器只抓虚拟桌面整体**：`SM_CXVIRTUALSCREEN` 覆盖全部显示器，没有
  「只抓主屏」或「只抓某个窗口」的能力。
- **主动开口还没有用上感知**：`latest_candidate()` 目前只在测试里被读。把她看到的
  画面变成一次真正的主动开口，需要给语料加一个新触发并把它登记进 dispositions 与
  抑制链——那属于内容工作。这一条留在 G9 的剩余项里，不假装已经通了。
- **周期驱动已接上心跳**：`perception_capture` 是 `producers.py` 里的一个副作用型
  生产者，按 `perception.interval_s` 自己节流（心跳比抓取密得多）。它不产出候选，
  抓取失败只进感知自己的计数——抓不到画面是能力问题，与「她有事要说」是两件事。
- **没有画面感知的游戏代理**：`ports/game.py` 与回合制代理没有做，G1 的这一片仍在。
