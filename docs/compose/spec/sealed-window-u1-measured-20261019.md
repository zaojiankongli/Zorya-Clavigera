---
feature: sealed-window-u1-measured
status: U1 量到了：sealed 窗口 USABLE-BUT-CONFUSING（12 项观测 + 5 张截图）；S4 工作清单落地
updated: 2026-10-19
baseline: HEAD af9f2f0（S2b，开关默认关）
---

# U1：sealed 窗口里壳到底渲染成什么？（实测）

## 1. 为什么先量这一步

S2b 让"隐私库的暂存转换"真的落盘了（`verify_sealed_boot.py` 8/8），但**开关默认关**，
理由是设计 §3.D 自己写的**证伪条件**：

> 若真实渲染证明壳无法在"Core READY 但无 engine"状态下给出可用的解锁屏（§7 U3），
> 本方案的 UX 代价评估失效，应退回 §3.A。

在没量之前翻默认，就是用"已知限制（转换永不落）"换"未知的看起来坏了"。所以本轮**只量不改**：
真隐私库 + 真暂存标记 + `SORA_SEALED_BOOT=1` 的真 Core + 真浏览器，把用户看到的东西逐条记下来。

工具：`core/scripts/probe_sealed_window.py`（准备安装、算判决）+ `shell/e2e/sealed-window.probe.mjs`
（真浏览器）。**这是测量，不是门禁**：判决不好不会让它变红，它只不许"报告没观测到的东西"。

## 2. 观测（12 项，全部机器读数）

| 观测 | 值 |
|---|---|
| `shell_renders` | **true**（导航栏、头像、聊天面板都渲染） |
| `app_banner_present` / `text` | **true** / `Error: 该能力当前不可用（技术原因：conversation not initialized）` |
| `vault_panel_reachable` | **true**（设置 → 隐私与保险库） |
| `vault_state` | 已锁定（`data-state="sealed"`） |
| `unlock_control_present` | **true**（"输入密码解锁" + 解锁按钮） |
| `unlocked_from_the_ui` | **true** |
| `chat_composer_after_unlock` | true |
| `chat_round_trip_after_unlock` | **true**（离线模型回了"（离线模式）我听到了"） |
| `banner_after_unlock` | **仍是那条过期错误** |
| `banner_after_chat` | **""**（一次成功发送后清掉了） |
| `vault_db_row_after_unlock` | `数据库 未加密（明文文件）`（**过期**，来自解锁那一刻的应答） |
| `page_errors` | `[]` |
| 文件 | 库 **PLAINTEXT → ENCRYPTED**，`marker_left=False` |

截图：`dist/sealed-window/01-landing.png`（落地页 + 红条）、`02-settings-vault.png`（解锁入口）、
`03-after-unlock.png`、`04-chat-after-unlock.png`、`05-chat-reply.png`。

**判决（脚本算出来的）**：`USABLE-BUT-CONFUSING`。

## 3. 结论：不用退回 §3.A；要补的是"呈现"

**正面结论（这是本轮最重要的读数）**：sealed 启动**不是**死路——
用户走 **设置 → 隐私与保险库 → 输入密码 → 解锁**，同一个 socket 随后被装配好的运行时接管，
聊天能真的来回，**并且暂存的转换在这次启动里就落盘了**（`PLAINTEXT → ENCRYPTED`）。
也就是说：设计的 §3.A 备选（解锁后停 engine → 转换 → 重建 engine）**不需要**，
"Core 已 READY 但没有 store"这个窗口是可用的，缺的只是**告诉用户该怎么走**。

**四个已量到的呈现缺陷（S4 的工作清单）**：

| # | 缺陷 | 证据 |
|---|---|---|
| W1 | **sealed 窗口被渲染成应用级错误**（红条），落地页也不提示"保险库需要解锁" | `app_banner_text` |
| W2 | **这条错误条是过期的**：解锁成功了它还在，直到下一次成功命令才消失 | `banner_after_unlock` ≠ ""、`banner_after_chat` == "" |
| W3 | **保险库面板的"数据库"行是过期的**：解锁应答里的状态是在完成之前取的 | `vault_db_row_after_unlock` |
| W4 | 面板那句"**已记录：将在下次启动时把数据库转为加密文件**"在 S2b 打开后就是假的（本次会话就会落） | `02-settings-vault.png` |

另外与 S3 相邻的一条：`conversion_supported`（`continuity.py`）目前只看
`SORA_DB_KEY`/便利库，S2b 打开后隐私库这条路径也该算"支持"。

## 4. 边界（必须写清）

- 本片**零产品行为改动**：probe 显式设 `SORA_SEALED_BOOT=1`；默认路径、矩阵七例、既有旅程全部不变。
- 判决 `USABLE-BUT-CONFUSING` 是**脚本按预先写好的规则**算的，不是我读图之后的印象；
  规则在 `probe_sealed_window.py::verdict`，观测在输出里逐条可核。
- 探针**不进任何门禁**（要起 Core + vite + 浏览器，与 `verify_vault_boot_matrix.py`、
  `e2e_vault_privacy.py` 同类），**按需运行**——已知代价是"没人跑就等于没人验"，
  所以判决与工作清单写进了本文与路线图。
- 一次运行的一条读数（`banner_after_chat`）说明"过期条会被下一次成功命令清掉"，
  但我**没有**测"用户不操作时它会不会自己清"。

## 5. 复现

```powershell
cd core
uv run python scripts/probe_sealed_window.py     # 真 Core(sealed) + 真浏览器，约 90 秒
# 截图落在 dist/sealed-window/
```
