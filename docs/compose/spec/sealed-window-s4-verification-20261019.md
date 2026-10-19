---
feature: sealed-window-s4-verification
status: S4 独立复验 —— V1-V9 全部 PASS（含 3 条变异自检 + raw WS 帧）；AFTER 两次运行读数逐键一致
updated: 2026-10-19
verifier: sealed-verifier（独立验证者，非实现者）
baseline: docs/compose/spec/sealed-window-u1-measured-20261019.md（U1，引用，非本人复现）
frozen: App.vue 36665a3e…、VaultPanel.vue f28a8fc8…、useCompanion.ts 90655524…、sealed-window.probe.mjs 92eaeac7…、
  vault-privacy.e2e.mjs 15c8f26d…、continuity.py 4677da35…、config.py e33d56bb…、app.py 7b964747…、
  ipc/server.py 33b8980e…、probe_sealed_window.py bb0c953d…、verify_sealed_boot.py 10ece79f…、
  verify_vault_boot_matrix.py 401f3c95…（SHA-256 全值见 §2）
---

# S4 独立复验：sealed 窗口的解锁屏与 W1-W4

本文件由**独立验证者**写出：结论全部来自本人运行的读数，不采信实现者/Lead 的自述。
每个判据给出 PASS/FAIL + 原始读数；**没观测到的一律写“未测到”**。

## 1. 结论摘要

| 判据 | 结果 | 关键读数（本人跑出） |
|---|---|---|
| V1 落地页出现独占解锁屏 | **PASS** | `unlock_screen_present = true`（两次运行均如此） |
| V2 W1：屏存在期间无应用级红条 | **PASS** | `app_banner_present = false` / `app_banner_text = ""` |
| V3 W2：解锁后屏消失且红条仍为 0 | **PASS** | `unlock_screen_dismissed = true`、`banner_after_screen_unlock = ""`、`banner_after_unlock = ""` |
| V4 W3：解锁后显示“数据库 已加密”，不需手动刷新 | **PASS** | 面板两行均为 `数据库 已加密`；**另加本人 raw WS 帧**：unlock 应答 `db_encrypted=true, startup_blocked=false, conversion_pending=false` |
| V5 W4：假话消失、改为“先请你解锁” | **PASS** | `staged_conversion_needs_unlock = true`、文本=「已记录：下次启动会先请你解锁保险库，然后在启动时完成转换。」 |
| V6 解锁后真聊天来回 | **PASS** | `chat_round_trip_after_unlock = true`（离线模型回复） |
| V7 `pnpm build` 退出码 0 | **PASS** | 冻结哈希上 `BUILD_EXIT=0`（10:30:36.17 → 10:30:42.16） |
| V8 变异自检 ≥1 条 | **PASS** | M1 打红 V5、M3 打红 V1/V2/V3；M2 未打红（如实报告），三条均字节还原 |
| V9（加测）`e2e_vault_privacy.py` 13/13 | **PASS** | 我本人跑：`VAULT_PRIVACY_E2E_OK`，含「刷新后解锁屏不回来、数据库仍已加密」 |
| V4 加测 raw WS 帧 | **PASS** | 本人脚本：unlock 帧 `db_encrypted=true / startup_blocked=false / conversion_pending=false` |

V9 是加测：它是实现者名下的门，我引用的是我这次跑出来的输出（§6b）。

探针判决：两次 AFTER 运行均 `VERDICT: USABLE`（U1 的 BEFORE 是 `USABLE-BUT-CONFUSING`）。
文件读数：两次都是 `db PLAINTEXT -> ENCRYPTED, marker_left=False`。

## 2. 冻结输入与前置自证

测量前、以及全部变异还原后，各做了一次 12 项 SHA-256 逐字节核对，两次都 **12/12 OK**，
文件长度也与 Lead 给的一致。测量过程中冻结哈希**从未漂移**（若漂移我会立刻停止并上报）。

前置自证（防止“测的不是 sealed 形态”）：若机器上恰有 `SORA_DB_KEY`，探针的库不会进 sealed 窗口，
V1 会“红得莫名其妙”。两次运行的自证读数都在：`vault_state_before_unlock = "已锁定"`；
python 侧 before/after 文件头读数 `PLAINTEXT -> ENCRYPTED`；raw WS 帧里 `pre_state="sealed"`、
`pre_startup_blocked=true`。**另注**：`shell/e2e/sealed-window.probe.mjs:68` 仍显式写着
`SORA_SEALED_BOOT=1` —— 默认翻转后这是冗余的同一路径，所以本片读数**不区分**“默认开”与“显式开”。

## 3. BEFORE：引用，非本人复现（声明）

BEFORE 形态我**无法**复现：`sealed_boot_enabled()`（config.py:125-128）此时默认已是开，
用 `SORA_SEALED_BOOT=0` 跑出来的是**旧的 Core 路径**，不是旧的壳。
所以下表 BEFORE 列是**引用** `docs/compose/spec/sealed-window-u1-measured-20261019.md` 的 12 项观测，
**不是我本人跑出来的**：

| 观测 | U1（BEFORE，引用他人） | 本次 AFTER（本人） |
|---|---|---|
| `app_banner_present` / `text` | true / `Error: 该能力当前不可用（技术原因：conversation not initialized）` | **false / ""** |
| `banner_after_unlock` | 仍是那条过期错误 | **""** |
| `vault_db_row_after_unlock` | `数据库 未加密（明文文件）` | **`数据库 已加密`** |
| 落地页是否提示解锁 / 独占解锁屏 | 无（U1 记 W1） | **`unlock_screen_present = true`** |
| 面板“已记录：将在下次启动时把数据库转为加密文件” | 存在（U1 记 W4） | **改为“下次启动会先请你解锁…”，旧句在渲染文本中不存在** |

唯一由我本人核验的 BEFORE 物证：U1 的 5 张 PNG 在 `dist/sealed-window/` 里仍在
（mtime 2026-10-19 03:35:23–26），因为我每跑一次都会覆盖它们，所以先做了副本。
副本在 `dist/_s4_verify/before-u1/`，SHA-256 前 16 位：
`3D29BF3B86945FBF`(01-landing)、`99C9C9705FA4C260`(02-settings-vault)、
`FAB26A2729AA17E8`(03-after-unlock)、`2C5B8A4C83515559`(04-chat-after-unlock)、
`D16CB90DD24782D2`(05-chat-reply)。

## 4. AFTER 运行 1（cd core; uv run python scripts/probe_sealed_window.py）

```text
OBS  shell_renders = true
OBS  app_banner_present = false
OBS  app_banner_text = ""
OBS  unlock_screen_present = true
OBS  unlock_screen_blocks_banner = true
OBS  vault_state_before_unlock = "已锁定"
OBS  staged_conversion_needs_unlock = true
OBS  staged_conversion_text = "已记录：下次启动会先请你解锁保险库，然后在启动时完成转换。"
OBS  unlock_screen_dismissed = true
OBS  banner_after_screen_unlock = ""
OBS  vault_panel_reachable = true
OBS  vault_state = "已解锁"
OBS  vault_state_attr = "unlocked"
OBS  unlock_control_present = true
OBS  panel_text = "保险库 状态 已解锁 模式 隐私锁定 数据库 已加密 锁定"
OBS  unlocked_from_the_ui = true
OBS  banner_after_unlock = ""
OBS  vault_panel_after_unlock = "保险库 状态 已解锁 模式 隐私锁定 数据库 已加密 锁定"
OBS  vault_db_row_after_unlock = "数据库 已加密"
OBS  vault_db_row_after_unlock_core = "数据库 已加密"
OBS  chat_composer_after_unlock = true
OBS  chat_round_trip_after_unlock = true
OBS  banner_after_chat = ""
OBS  page_errors = []
files: db PLAINTEXT -> ENCRYPTED, marker_left=False
VERDICT: USABLE
```

截图副本 `dist/_s4_verify/after-run1/`（01-landing 8E5F75A7…、01b-unlock-screen 8E5F75A7…、
01c-after-screen-unlock 5BAC7768…、02-settings-vault AFCEB905…、03-after-unlock 4FAC393B…、
04-chat-after-unlock EC9838B9…、05-chat-reply 0424FA13…）。

我读了 `01b-unlock-screen.png`：整屏独占卡片「早空的数据还在 / 保险库已锁定。输入保险库密码即可解锁，
数据一直都在本机。/ 在解锁之前，对话与其他能力都会保持不可用。/ 保险库密码 [输入保险库密码] [解锁]」，
**没有任何红条**。`03-after-unlock.png` 上面板三行是「状态 已解锁 / 模式 隐私锁定 / 数据库 已加密」，
且**没有**“已记录：将在下次启动时…”那句（该行只在 db_encrypted===false 时渲染）。

## 5. AFTER 运行 2（同脚本、不同次）

OBS 24 项与运行 1 **逐键相同**（含 `staged_conversion_text` 的中文字符串、`panel_text`、
两行 `vault_db_row_*`），判决同为 `USABLE`，文件读数同为 `PLAINTEXT -> ENCRYPTED, marker_left=False`。
两次唯一的差异是**截图字节**：01-landing 与 01b 两次完全相同（8E5F75A7…），01c 第二次 `8AE7ACCD…`
（第一次 5BAC7768…）、02 `5EA69523…`（第一次 AFCEB905…）、03 两次相同（4FAC393B…）、
04 两次相同（EC9838B9…）、05 第二次 `56BD4C7B…`（第一次 0424FA13…）。
**读数层面没有运行间方差**；截图不同不改变任何 OBS 键。副本在 `dist/_s4_verify/after-run2/`。

测量口径提醒：`probe_sealed_window.py` 把子进程每一行 echo 前截到 220 字符并把 CJK 转成 ASCII 转义，
所以上面是我解码后的原文；被截断的只有 `landing_text`（我不依赖它），其余 OBS 值完整。

## 6. V4 的加测：raw WS 帧（本人脚本，证明“应答不再过期”）

裁决 1 批准我自写 WS 直连脚本。脚本在仓库外 `%TEMP%\s4-ws-verify\ws_unlock_frame.py`，
**壳完全不参与**：它自建隐私库+暂存转换的数据目录，起一个 sealed Core，走真实 `/ws` 协议发 `vault.status` → `vault.unlock` → `vault.status`，
只记录帧里的键。原始输出：

```text
PRE  db_header=PLAINTEXT
AUTH_FRAME_TYPE=hello.ack
PRE_VAULT_STATUS={"startup_blocked": true, "startup_block_reason": "vault-locked", "state": "sealed",
  "db_encrypted": false, "conversion_pending": true, "conversion_supported": true, "conversion_needs_unlock": true}
PRE_DB_HEADER=PLAINTEXT
UNLOCK_REPLY={"type": "vault.state", "state": "unlocked", "db_encrypted": true,
  "startup_blocked": false, "startup_block_reason": null, "conversion_pending": false,
  "last_conversion": {"at": "2026-10-19T02:32:51.703906+00:00", "converted": true, "error": null, "deferred": false},
  "extra_frames_before_reply": 1}
POST_DB_HEADER=ENCRYPTED
POST_VAULT_STATUS={"state": "unlocked", "db_encrypted": true, "startup_blocked": false}
HEALTH_AFTER_UNLOCK={"status": "ok", "db_ok": true, "providers": {"chat": "disabled", ...}, "model_profile": "offline-v1"}
```

（键按帧内容原样列出；`extra_frames_before_reply: 1` = 等 reply 期间先到了一帧事件，
我没有解析它，只能如实报“多了一帧”。）

读数含义：

* **W3 的 core 侧修复被独立证实**：`vault.unlock` 这一帧自己就带 `db_encrypted=true` 且 `conversion_pending=false`
  （`last_conversion.converted=true`），而 PRE 帧是 `db_encrypted=false`、`conversion_pending=true`。
  同一时刻磁盘文件头 PLAINTEXT→ENCRYPTED。也就是说“用户在解锁那一刻看到的数据库行”来自一个
  **在 complete() 之后取的状态**，不是旧应答。
* **解锁屏的解除有 Core 侧依据**：该帧 `startup_blocked=false`、`reason=null`，与壳侧解锁屏消失一致。
* **与 Lead 的 verifier 对照**：我另外跑了 `core/scripts/verify_sealed_boot.py`（他的脚本，只作对照、
  不作为我的证据），它 10/10 PASS；其中「`startup_blocked=True reason=vault-locked`」
  「`vault.state conversion_pending=False`」「`startup_blocked=False db_encrypted=True`」
  「the conversion LANDED」四条与我 raw 帧里的值是**一致的**。分歧：0 条。
* 壳侧的另一半（VaultPanel 的 `unlock()` 只吃应答、不做额外刷新）由 §4 的两行读数覆盖：
  面板在解锁前被切走卸载（probe 第 218-219 行），解锁后重新挂载时读的是新的 `vault.status`，两行都是「已加密」。
  两块证据合起来，“应答新鲜”与“壳不需要手动刷新”都有真实读数。

## 6b. 交叉核对：`e2e_vault_privacy.py`（我本人跑的门）

冻结哈希上我另外跑了 `cd core; uv run python scripts/e2e_vault_privacy.py`（真 Core + 真浏览器，
走的是 `shell/e2e/vault-privacy.e2e.mjs` 这一版）：**13/13 PASS，`VAULT_PRIVACY_E2E_OK`，退出码 0**。
与本案判据直接相关的几条：

```text
PASS  the sealed window opens on the exclusive unlock screen
PASS  the unlock screen replaces the app-level error banner
PASS  the staged line carries the stable needs-unlock hook
PASS  the plain 'next start' promise is not used for a privacy vault
PASS  no stale banner survives the unlock
PASS  the panel reports the database as encrypted after the unlock — 数据库 已加密
PASS  the unlock screen does not come back over a working session
PASS  the database stays encrypted after a reload — ... 数据库 已加密 锁定
PASS  no uncaught page errors — []
```

这是第三条独立证据线（探针 2 次 + raw WS 帧 + 本门），它额外覆盖了一件探针没测的事：
**刷新页面后解锁屏不会回来、数据库仍是已加密**。注意它是实现者/Lead 名下的门，我引用的是我这次跑出来的
输出，不是他们的汇报。

## 7. 变异自检（M1/M2/M3，全部字节还原）

方法：`Copy-Item` 做**字节级**备份 → 在同一编码（UTF-8 无 BOM、CRLF）下做唯一匹配替换 →
跑探针（走 `pnpm dev` 热更新，不需要重新 build）→ 存 OBS 与截图 → `Copy-Item` 还原 →
比对 SHA-256 与字节。**不用读写工具还原**（CRLF/LF 规范化会改字节，“哈希相等”就成假的），
也**没有** `git checkout/stash/revert`。

| 变异 | 改了什么 | SHA-256 变化 | 探针读数变化 | 结论 |
|---|---|---|---|---|
| M1（壳，W4 分支） | VaultPanel.vue：`v-if="status.conversion_needs_unlock"` → `v-if="false"` | f28a8fc8… → c157b229… | `staged_conversion_needs_unlock: true → false`；文本变回「已记录：将在下次启动时把数据库转为加密文件。」；判决 `USABLE → USABLE-BUT-CONFUSING` | **打红了 V5** |
| M2（壳，W1 纵深） | App.vue:122：去掉 `!startupBlocked &&` | 36665a3e… → 9f7b5173… | `app_banner_present` 仍 false、`banner_after_*` 仍 ""——**无变化** | **未打红 V2/V3，如实报告** |
| M3（core，V1 的来源） | continuity.py:113：`payload["startup_blocked"] = bool(ctx.startup_blocked)` → `= False` | 4677da35… → e436423c… | `unlock_screen_present: true → false`；`app_banner_present: false → true`，文本="Error: 该能力当前不可用（技术原因：conversation not initialized）"；`banner_after_unlock` 同句；判决 `USABLE → NOT-USABLE` | **打红了 V1/V2/V3** |

**M2 未被观测到变红**——我不把它说成“证明了防御生效”，也不说成“防御是多余的”：
在本次运行里 `error` 本来就是空串（没有被置入任何错误），所以即使去掉 v-if 上的 `!startupBlocked`，
也没有可渲染的红条。这是**本次不可独立观测**，记录为“该层与 `useCompanion.noteError` 的早退一起构成纵深防御，
但没有抓到一个能区分它们的场景”。（对比：M3 一旦让 Core 上报 `startup_blocked=false`，红条立刻出现——
说明“红条”这条路径本身是活的。）

还原证据（三条都是字节相等）：

| 变异 | 变异中 SHA-256 | 还原后 SHA-256 | 与冻结值 | 字节相等 |
|---|---|---|---|---|
| M1 VaultPanel.vue | c157b2296db1e3e8c799738e5914200eafed0d92b1acef65906a9c6820a8c940 | f28a8fc8374682c98a356d9a16e7495c7b3786aca6ac1852056fe5ea06b19972 | 一致 | True |
| M2 App.vue | 9f7b51738700d0dd0540a7da3c1ef1fce05e8a36eb41feb7d47993ace956671f | 36665a3effb7033f303f01403ea2ac9866c645eedf2fcb194e116d1a9782e1fb | 一致 | True |
| M3 continuity.py | e436423c1b1d10b0f24533d87f2678ae8f61295b39cb1a11ebddc988d367315b | 4677da35253f9432b64cebcad6fef1bf04589e9fea6895de5f0030ace2b69679 | 一致 | True |

全部还原后重跑的 12 项冻结哈希：**12/12 OK**（§2 的同一张清单）。变异 OBS 与截图分别在
`dist/_s4_verify/mutation-m1/`、`dist/_s4_verify/mutation-m2/`（M3 那轮没有解锁屏可截，读数本身即证据）。
**M1 那轮的 JSON 行我做了复核**：第一次收 M1 作业输出时我读到的文本里没有 `SEALED_WINDOW_PROBE_JSON`，
但重跑一次（同一变异、同一哈希 c157b229…）后该行**确实打印了**，于是判定第一次是读取作业输出时的截断，
不是探针少读。M1 的结论只用它打印出来的 OBS/判决行，没有引用任何没看到的键。

## 8. V7：冻结哈希上的壳构建

```text
BUILD_START=2026-10-19T10:30:36.1730473+08:00
BUILD_END  =2026-10-19T10:30:42.1648865+08:00
BUILD_EXIT =0
chain      = pnpm cubism:build && vue-tsc --noEmit && vite build
```
（测量前我也跑过一次基线：10:01:59.5 → 10:02:06.3，退出码 0，1996 modules。V7 记的是冻结哈希上这次。）

## 9. 陷阱、边界与“我没测到的东西”

* **每跑一次都会覆盖 `dist/sealed-window/*.png`**：每轮之后先把副本放进 `dist/_s4_verify/{before-u1,after-run1,after-run2,mutation-m1,mutation-m2}/` 再跑下一轮。
* **探针 exit code 0 ≠ 判据通过**（measurement，不是 gate）：M1 那轮 exit 0 但判决 `USABLE-BUT-CONFUSING`，
  M3 那轮 exit 0 但判决 `NOT-USABLE`。结论只从 OBS 键读。
* **合成键**：`unlock_screen_blocks_banner` 与 `unlock_control_present` 是探针用同一个 `bannerCount` 快照算出来的复合键；
  V2/V3 我用原始键重推，不把复合键当独立证据。
* **遮罩下的面板读数是合成点击**：探针 2d 段用 `dispatchEvent("click")` 绕过全屏解锁屏读面板，不是真点击旅程。
  我按“真实渲染读数”采用，但明确它不是用户旅程；用户旅程由解锁按钮那条覆盖。
* **V5 没有锁态截图**：解锁屏占满视口，探针读完锁态面板就把它卸载了。我的证据是 DOM `innerText` 读数 + M1 证明该分支是活的；
  没为此另写截图工具——列为呈现层的已知证据缺口。
* **环境限制（本人实测）**：本会话的进程**被拒绝在 `%TEMP%` 下新建目录**（`pathlib.Path(TEMP).mkdir` → `PermissionError [WinError 5]`；
  同一句在仓库内成功）。所以 WS 脚本的数据目录落在 `dist/_s4_verify/ws-run`（`dist/` 已被 gitignore），脚本本体仍在 `%TEMP%\s4-ws-verify\`。
  这不影响读数，但写下来免得别人按文档去 `%TEMP%` 找数据目录。
* **未测到 / 不声称**：
  1. “用户不操作时那条过期红条会不会自己消失”（U1 §4 的同一条限制）——本片没测；我能说的是解锁那一下之后
     它是空的（`banner_after_screen_unlock=""`、`banner_after_unlock=""`）。
  2. M2 那层纵深防御的独立可观测性——本次不可观测，未声称。
  3. 默认开与显式 `SORA_SEALED_BOOT=1` 的区别——probe.mjs 仍显式设 1，两者同路径，未分开测。
  4. 其他平台 / 干净机 / 真模型：都没做。
  5. W2 的“自主清空”机制（useCompanion 的 `watch(startupBlocked)`）没有被单独变异验证——
     M3 覆盖的是“红条会不会出现”，不是“会不会被自动清掉”。
* 工作树里仍有别人的未提交改动（含一个早于我全部操作就存在的未跟踪文件 `$null`）；我**没有**动它们。
  我的写入只有本文件与 `dist/_s4_verify/`（gitignore）；`git status` 的已跟踪改动集合在测量前后一致。
* 本次复验新增的非源码产物（全部在 gitignore 的 `dist/` 下或仓库外）：`dist/_s4_verify/`（AFTER/MUTATION 截图与
  `ws-run` 数据目录）、`%TEMP%\s4-ws-verify\ws_unlock_frame.py`（WS 脚本本体）。没有向 `shell/src`、`core/src`、
  `tests/`、任何脚本写入过任何字节——三个变异靶文件的最终 SHA-256 与冻结值逐字节相等即其证明。

## 10. 复现

```text
# AFTER（真 Core sealed + 真 vite + 真 headless chromium，约 40 秒）
cd core
uv run python scripts/probe_sealed_window.py     # 截图落 dist/sealed-window/
# 冻结哈希核对
Get-FileHash shell/src/App.vue -Algorithm SHA256
# V4 的 raw WS 帧（本人脚本，仓库外），两条命令写在一行以免续行符被吞：
& core\.venv\Scripts\python.exe -X utf8 "%TEMP%\s4-ws-verify\ws_unlock_frame.py" "core\.venv\Scripts\python.exe" "."
# 交叉门（真 Core + 真浏览器，13 步）
uv run python scripts/e2e_vault_privacy.py
```

**验证者签名声明**：V1-V9 的每一条 PASS 都对应本文件里一条我本人跑出来的读数；
BEFORE 的对照值明确标注为引用他人；未观测到的一律列入 §9，不作为结论。
