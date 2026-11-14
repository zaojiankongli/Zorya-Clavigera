# 模型面选用与防冲突设计（face routing，2026-10-11）

状态：**已实现（2026-10-11）**——槽位选用单一事实源、profile 纳入
availability、壳配置 read-modify-write + allowlist 补全、发言权双向闸门、
Realtime/Omni 入账、ASR 收编；验证见 §7。
本文回答两个问题：六个模型面哪些能互相替换、哪些能单独使用；以及全部
配置齐之后怎么保证不互相踩。

## 0. 问题

六个模型面已在 `sora.capability.faces` 声明式注册（0041 切片），但
**选用逻辑没有走注册表**——四个装配点各自读环境变量构造适配器，注册表的
available 判定与运行时真实选用是两套事实。全部配置齐之后会出现四类问题：

1. **配置了不生效**：壳的 `PROVIDER_ENV_ALLOWLIST`（22 项）缺
   Realtime/ASR/预算三组键，`provider-env.json` 里手编的
   `SORA_OMNI_REALTIME_*`、`SORA_ASR_*`、`SORA_CHAT_BUDGET_*` 不会被
   注入 Core（§3 D3）。
2. **生效的被抹掉**：设置页保存是**整文件替换**语义，Vue 表单只回传
   10 个字段，手编键（含 allowlist 内的
   `SORA_OPENAI_DISABLE_THINKING`、`SORA_MIMO_BASE_URL`）保存即静默
   丢失（§3 D2）。
3. **互相抢话**：「会话为唯一发言权」目前是 pump 里的注释约定，
   `conversation.send` 与 `voice.omni.start` 互相不设闸（§3 D4/D5）。
4. **账本漏记**：chat 预算只覆盖 `runs.py` 的模型流；Realtime 会话的
   usage 只广播不记账；Omni chat 适配器不声明
   `supports_usage_request`，预留额永不结算（§3 D6）。

## 1. 现状盘点：六个模型面的真实接线

| face_id | family | 运行时选用点 | 选中开关 | 必需键（缺→退化） | 上下文投影 | 账本 |
|---|---|---|---|---|---|---|
| `chat-openai` | openai_chat | `build_model()` ← `ctx.runs._model` | `SORA_MODEL_PROFILE=openai-compatible-default` | `SORA_OPENAI_API_KEY`（缺→OfflineModel） | full | text |
| `omni-chat` | omni_chat | 同上（同一槽位） | `SORA_MODEL_PROFILE=omni-compatible` | `SORA_OMNI_API_KEY/BASE_URL/MODEL`（缺→OfflineModel） | full | voice |
| `omni-realtime` | realtime | `ctx._realtime_factory()`（独立槽位） | 无 profile 开关，键齐即活 | `SORA_OMNI_REALTIME_API_KEY/BASE_URL/MODEL`（缺→工厂返回 None） | instructions_snapshot | call |
| `tts-mimo` | mimo_tts | `build_synthesizer(SORA_VOICE_PROFILE)` | `SORA_VOICE_PROFILE=mimo-tts-template` | `SORA_MIMO_API_KEY`（缺→Disabled） | style_line | voice |
| `decision-clef` | clef | `build_decision()` | `SORA_DECISION_PROFILE≠disabled` | `SORA_CLEF_ACCOUNT_ID/API_TOKEN`（缺→Disabled，规则顶上） | none | text |
| `chat-offline` | offline | `build_model()` 兜底分支 | 恒可用 | 无 | full | text |

ASR（`OpenAICompatibleRecognizer`，`SORA_ASR_*` 三键）**不是注册
face**，由 `build_recognizer()` 直读 env——注册声明「统一六面」，感知
面缺席（§3 D7）。

关键结构事实：**`chat-openai` 与 `omni-chat` 共用同一个运行时槽位**
（`ctx.runs._model`），由 `SORA_MODEL_PROFILE` 一个开关二选一，这是全
系统唯一的「互斥替换」；其余面各有独立槽位，靠发言权优先序协调。

## 2. 可替换性与独立性矩阵

### 2.1 同槽互斥（换一个必须关另一个）

| 槽位 | 成员 | 选择机制 |
|---|---|---|
| 发言权（模型回合） | `chat-openai` ↔ `omni-chat` ↔ `chat-offline` | `SORA_MODEL_PROFILE` 一挑一；键缺失自动落 `chat-offline`（零 Provider 约定） |

三者下游完全同构：同一认知管线入库、同一预算闸、同一上下文投影约定。
这就是「可以替换另一个模型」的严格含义——**只有这一组是替换关系**。

### 2.2 每回合一个发言权（语音出口的优先序）

| 优先 | 语音来源 | 条件 |
|---|---|---|
| 1 | `omni-realtime` 会话音频 | 会话存活期间独占全部发言 |
| 2 | `omni-chat` 终端 chunk 音频 | 当回合 profile=omni-compatible；壳侧跳过链式 TTS（voice-architecture §2.2） |
| 3 | `tts-mimo` 链式合成 | 文本模型的回复；`voice.speak` 手动朗读也走此面 |
| 4 | 静音 | 上面全部不可用；文本照常展示 |

优先序已由壳侧 `spoken.add` 实现一、二两级；Core 侧无闸（§3 D4/D5）。

### 2.3 完全正交（任何组合都合法）

- `decision-clef`：只被 System One 分类读，不碰发言权。
- ASR：只服务按键说话（链式语音）的用户侧转写。
- `chat-openai` + `omni-realtime`（文字闲聊 + 语音通话并存）是合法且
  预期的组合。

### 2.4 单独可用性（每个面的最小配置）

| 想要 | 最小组合 | 说明 |
|---|---|---|
| 纯文本聊天 | `chat-openai` 单面 | 无 TTS/ASR 也可用 |
| 文字进、语音出 | `omni-chat` 单面 | 自带音频输出，无需 TTS |
| 语音进、语音出（回合制） | `omni-chat` + **ASR** | Omni 收文本（转写结果），用户侧转写依赖 ASR——隐藏依赖 |
| 语音通话（全双工） | `omni-realtime` 单面 | 自含转写与音频，不需要 ASR/TTS/chat 面 |
| 文本聊天 + 朗读 | `chat-openai` + `tts-mimo`（+ ASR 即链式语音） | 11.7 形态 |
| 决策分类 | `decision-clef` 单面 | 与其余全部无关 |
| 零 Provider | `chat-offline` | 恒可用兜底 |

### 2.5 冗余配置（配了也用不上，要显式提示而不是静默）

| 冗余 | 原因 |
|---|---|
| `tts-mimo` + profile=omni-compatible | 每回合自带音频，TTS 只剩手动 `voice.speak` 有用 |
| `chat-openai` 键 + profile=omni-compatible | 发言权槽被 Omni 占用，OpenAI 键闲置 |
| `tts-mimo` + `omni-realtime` 通话期间 | 会话独占发言权 |

## 3. 已核实的缺陷（全配置场景逐条过）

- **D1 catalog 可用性 ≠ 运行时选用**。`registry._settings_present` 只看
  非 PROFILE 键在不在，不看 `SORA_MODEL_PROFILE` 指到谁：profile=
  omni-compatible 时 `chat-openai` 依旧报 available（configured=True），
  但运行时永远不会路由到它。诊断面会说谎。
- **D2 设置页保存抹键**。`write_provider_env` 用传入 payload 重建整个
  文件（core_process.rs:185，不读旧文件），`provider_config_set` 直接
  写入；Vue 表单只回传 10 个字段。手编的
  `SORA_OPENAI_DISABLE_THINKING`（allowlist 注释声称「hand-edited
  config file survives settings-page saves」，与现实不符）、
  `SORA_MIMO_BASE_URL`、`SORA_MIMO_TTS_MODEL`、Realtime/ASR 全部键，
  一次保存全部静默丢失。
- **D3 allowlist 缺口**。缺 `SORA_OMNI_REALTIME_{API_KEY,BASE_URL,
  MODEL,VOICE,INSTRUCTIONS}`、`SORA_ASR_{API_KEY,BASE_URL,MODEL,
  LANGUAGE}`、`SORA_CHAT_BUDGET_{REQUESTS,INPUT_TOKENS,OUTPUT_TOKENS}`、
  `SORA_OMNI_FORMAT`。后果分两层：壳 spawn 注入丢弃它们；而 Python 侧
  `provider_env_file_settings()` 直读文件又能看到——同一份配置「直接
  跑 Core 生效、从壳启动失效」，取决于启动方式，最难排查。
- **D4 Realtime 期间 `conversation.send` 无闸**。pump 注释写明
  「Core must not start a second model turn via conversation.send」，
  但 IPC 的 `CONVERSATION_SEND` 分支不查 `ctx._realtime`——注释约定，
  不是闸门。
- **D5 通话启动不查活跃回合**。`VOICE_OMNI_START` 不看是否有 chat run
  在流式，可以出现 TTS/Omni 音频与通话音频同时出声。
- **D6 语音面不入账**。chat 预算 scope 只挂 `runs.py` 模型流；
  Realtime `usage` 事件只广播；`OmniChatModel` 无
  `supports_usage_request`，profile=omni-compatible 时预留额只存不结。
- **D7 ASR 不在注册表**。`builtin_faces.py` 六面无感知面，与 faces
  模块「她以什么形态发言与感知」的自述不符；诊断面看不到 ASR。

## 4. 设计

### 4.1 单一选用事实源：`resolve_face(slot)`

注册表成为唯一选用入口，四个装配点改为查询：

```python
# sora/capability/faces/registry.py 新增
SLOTS: dict[str, tuple[str, ...]] = {
    # 发言权槽：profile 开关决定候选序，键缺失自动落 offline
    "speaker":  ("chat-openai", "omni-chat", "chat-offline"),
    "voice_out": ("tts-mimo",),          # 语音出口（回合级优先序另见 §4.4）
    "call":     ("omni-realtime",),      # 通话槽（会话级独占）
    "perceive": ("asr-openai",),         # §4.7 收编后
    "decide":   ("decision-clef",),
}

def resolve_face(slot: str) -> Any | None:
    """按槽位候选序返回第一个可用 face 的适配器；全不可用→None。"""
```

- `build_model` / `build_synthesizer` / `build_recognizer` /
  `_realtime_factory` 保留为 family builder 的薄壳（向后兼容测试注入），
  选用判据全部收进 `resolve_face`。
- `CoreContext` 新增 `selected_faces: dict[str, str]`（槽位→face_id），
  装配时定格；`autonomy.status` 与 `capabilities.list` 直接引用，
  杜绝「status 自己再读一遍 env 推一遍」的第二事实源。

### 4.2 available 判定纳入 profile 开关（修 D1）

`FaceSpec` 增加 `active_when` 谓词（纯数据，如
`profile_eq("openai-compatible-default")`）；`_settings_present` 与
`available()` 把它并入判定。效果：

| 场景 | 现 catalog | 改后 |
|---|---|---|
| profile=omni-compatible，OPENAI 键齐 | chat-openai available | `configured=True, available=False, reason="profile_not_active"` |
| profile=openai-compatible-default，OMNI 键齐 | omni-chat available | 同上 |
| profile=任意，MIMO 键齐、VOICE_PROFILE=disabled | tts-mimo available | 同上（与 status 的 `needs_profile` 语义对齐） |

诊断行从 `{face_id, family, available, configured}` 扩为
`{..., selected: bool, inactive_reason: "unconfigured" | "profile_not_active" | "probe_failed"}`
——「配了但没被选中」从猜测变成可操作字段。

### 4.3 壳配置管道修复（修 D2/D3）

1. **保存改 read-modify-write**：`provider_config_set` 先
   `read_provider_env` 取旧键集合，payload 覆盖同名键、保留未提及键，
   整体走既有 sanitize/DPAPI 通道后写入。清空某键需要显式空串语义
  （payload 里的空串=删除该键；未提及=保留）。
2. **allowlist 补全**（22→约 31 项）：上列 D3 全部键名；`_API_KEY`/
   `_TOKEN` 后缀自动进 DPAPI 通道（`is_provider_secret_name` 已覆盖）。
3. **设置页分组扩到六面**：按 §2.4 的最小组合分区展示，每面标注
   `selected / configured / needs_profile / unconfigured`（数据来自
   `capabilities.list` 的 §4.2 诊断行），profile 开关与各面键联动显示
  （选 omni-compatible 时灰掉 OpenAI 区块并写明「当前档位不使用」）。

### 4.4 发言权闸门（修 D4/D5）

把「会话为唯一发言权」从注释升级为 Core 侧代码：

- `CONVERSATION_SEND`：`ctx._realtime is not None` → 返回
  `voice_error "realtime_session_active"`（文案引导先挂断）。不静默
  改道 `commit_external_exchange`——用户打字意图与语音回合语义不同，
  明确拒绝好过含混吞掉。
- `VOICE_OMNI_START`：存在流式中的 chat run → `voice_error
  "turn_in_progress"`（或等 run 终态再启动，取拒绝——与 cancel 语义
  一致、实现最薄）。
- 壳侧已有一、二级优先序不动；Core 闸门兜住 IPC 直连与未来第三客户端。
- 各配一条测试固定（服务器级，仿 `test_active_run_protocol.py`）。

### 4.5 语音面入账（修 D6）

- Realtime：pump 的 `usage` 事件改为经 `ActivityBudgetStore` 记账
  （scope=chat，attempt_id=`call:{session_id}:{seq}`；会话级总闸沿用
  同一 chat 预算，超限→`voice.omni.stop` + 事件说明，不静默掐断音频）。
- `OmniChatModel`：声明 `supports_usage_request`（网关支持
  `stream_options.include_usage` 时），让既有 reserve/settle 闭环；
  不支持则维持「预留不退」现状并写进诊断 reason。

### 4.6 ASR 收编注册表（修 D7）

`builtin_faces.py` 增注册 `asr-openai`（family=`openai_asr`，
`modalities_out=("text",)` 输入方向记 `perceives=True` 或以
ledger_modality=`text` + 新字段 `direction="in"` 表达，实现时二选一，
倾向后者避免新概念），assembly 挂 `_build_openai_asr`；
`resolve_face("perceive")` 替换 `build_recognizer` 直读 env。

## 5. 验收口径

1. 全配置矩阵冒烟：六面键全配 + profile 三个取值各一遍，
   `capabilities.list` 的 selected/available 与 `ctx.selected_faces`
   三方一致（D1 反例全部转为正向断言）。
2. 设置页保存后 `provider-env.json` 的手编键保留（D2 反例→回归测试，
   Rust 侧 cargo test）。
3. Realtime 会话中 `conversation.send` 被拒、活跃回合中
   `voice.omni.start` 被拒（D4/D5 各一条服务器测试）。
4. Realtime 会话 usage 进入 `autonomy.status` 的 chat_budget 快照
  （D6）。
5. 既有全量 pytest / lint / `acceptance_smoke` 绿；壳改动过
   `pnpm build` + 相关 e2e。

## 6. 不做什么

- 不做多 face 并存的路由策略引擎（发言权优先序四条已覆盖全部现实组合）。
- 不把 profile 开关做成每槽位独立开关（一个开关二选一是有意收窄，
  先修「配置面说谎」再谈放开）。
- 不在本片实现任何 Provider 新协议；ASR 收编只是登记既有适配器。
- Realtime 预算超限的优雅续费/提醒 UI 不在本片（先闸后话）。

## 7. 实现与验证（2026-10-11）

### 7.1 落地范围（按缺陷号）

- **D1** `FaceSpec` 增 `slot / profile_key / profile_values /
  optional_settings_keys`；`available()` 纳入 `_profile_selects`；
  `diagnostics()` 行扩 `slot / selected / inactive_reason`
  （`unconfigured` | `profile_not_active`）。槽位候选序以 `SLOTS`
  声明序为准（`chat-offline` 无 profile 闸、居末位兜底——排序 id 恰好
  把 offline 排最前，是实现期抓到的真坑）。新增
  `selected_face()/selected_face_ids()/resolve_face()` 单一选用事实；
  `app.py` 装配后定格 `ctx.selected_faces`，`autonomy.status` 与
  `capabilities.list` 直接引用。
- **D2** 壳 `provider_config_set` 改 read-modify-write：新
  `merge_provider_config()`（payload 覆盖同名、空串删除、未提及保留），
  lib.rs 调用收敛到该助手；cargo test 固定合并语义。
- **D3** `PROVIDER_ENV_ALLOWLIST` 22→36 项：Realtime 五键、ASR 四键、
  chat 预算三键、`SORA_OMNI_FORMAT`、`SORA_MIMO_TTS_FORMAT`；缺键
  有专项断言测试。
- **D4** `conversation.send` 在 `ctx._realtime` 存活时拒绝
  （`voice_error`，文案指向 `voice.omni.stop`）；闸门置于初始化检查
  之前。
- **D5** `voice.omni.start` 在 `runs.has_active_run()` 时拒绝
  （`voice_error`，文案指向 `conversation.cancel`）；对无该方法的
  最小 ctx（测试替身）getattr 降级不炸。
- **D6** pump 的 `usage` 事件经 `_account_realtime_usage` 入
  chat-scope 账本（`call:{seq}:{n}` attempt，realtime 的
  `input_tokens/output_tokens` 字段名归一成
  `prompt/completion_tokens` 再解析；入账失败只告警不断音频）；
  `OmniChatModel` 声明 `supports_usage_request` 并在 `want_usage`
  时发 `stream_options.include_usage`、终端 chunk 带 `usage`。
- **D7** `asr-openai` face 注册进 `perceive` 槽（必需三键 +
  `SORA_ASR_LANGUAGE` 可选），assembly 挂 `_build_openai_asr`。

设置页（§4.3.3）落了分组 + 槽位说明 + speaker/TTS 冗余提示；Realtime/
ASR/预算键本页只展示说明不编辑（合并语义保证手编键存活）。

### 7.2 与设计的偏差

- ~~§4.1 运行时接线未做~~ **第二批（同日）已补**：四个装配点全部走
  `resolve_face`，且比原计划更进一步——`FaceSpec.settings_resolver`
  （dotted path 指向 adapter 模块自己的 `*_settings_from_env`）成为
  「configured 判定」与「构造入参」的共同事实源。消灭了三类静态键表
  必然漏掉的漂移：legacy 环境名（`OPENAI_API_KEY`/`MIMO_API_KEY` 使
  runtime 构造而 catalog 报 unconfigured——D1 的第二张脸）、默认值
  （base_url/voice/format）、以及**形状错配**（第一批的 `_build_openai_asr`
  把 `SORA_*` 环境名直传给要 `base_url/api_key` 的 recognizer——
  `resolve_face("perceive")` 一旦被调用会在首次转写时 KeyError；
  resolver 形状 payload 从构造上关死这类错配）。speaker 槽对未注册
  profile（`pydantic-ai-test`）委托回 `build_model`，不静默落 offline；
  `_realtime_factory` 每次调用重新 resolve（会话独占 websocket，不能
  复用冻结适配器）。decision face 去掉 `profile_values=("clef",)` 闸
  （runtime 接受任意非 disabled 值，如文档的 `clef-flash`，双闸只会
  打架），resolver 自带开关判定。
- §4.3.1 的「空串=删除」已闭环到 UI：设置页 owned 字段显式发空串
  （清空即删），未提及键保留；文案同步。

### 7.4 第三批：残余审查（同日）

对前两批做了一次系统复查，修掉三个残余（都是「两个事实源」的复发
或漏网）：

- **A voice 开关只读 env**：`app.py`/`status.py` 两处
  `os.environ.get("SORA_VOICE_PROFILE")`。直接启动 Core（不经壳注入）
  且开关只写在 provider-env.json 时：resolver 构造的 synthesizer 真连
  MiMo，`ctx.voice_profile`/`voice.profiles` 却报 `disabled`。修：
  `voice_profile_from_env()`（env > file > disabled）统一两处。
- **B 委托路径快照说谎**：profile=`pydantic-ai-test` 走委托时
  `selected_faces["speaker"]` 仍报注册表兜底 `chat-offline`，而运行时
  跑的是 Pydantic 双打。修：装配定格前以 `legacy:<profile>` 覆写
  speaker 槽；顺带删除 `model_profile == ""` 死分支
  （`active_profile_id()` 恒非空）。
- **C total_tokens-only 不入账**：realtime `response.done` 只报
  `{"total_tokens": N}`（现存 `test_omni_voice.py` 正是此形状）时
  `_usage_from_payload` 返回 None → 整笔跳过，连 request_count 都丢。
  修：该形状降级记 `ModelUsage(request_count=1)`，token 维度留预留额
  （unmeasured ≠ zero）。

Verification：pytest **1984 passed**（+3：file-arm 开关一致、委托快照
诚实、total-only 入账）；ruff 绿；相邻套件（voice/ipc/budget/pump）绿。

### 7.3 Verification

- 第一批（14 条 routing 测试 + D1–D7 修复）：pytest 1975 绿、cargo 20
  绿、shell build / e2e_ui / doc_claims / acceptance_smoke 绿。
- 第二批（resolver 事实源 + 运行时接线 + UI 删除语义）：
  `uv run pytest -q`：**1981 passed, 10 skipped, 3 xfailed**（新增 6 条
  parity/形状测试：legacy OPENAI_API_KEY 与 runtime 同判定、legacy
  MIMO 键、resolver payload 逐面 adapter 形状、ASR transcribe-ready
  （形状错配的正向断言）、decision 任意非 disabled 档位、未注册 profile
  委托不落 offline）；`ruff` 绿；`shell_build` + `e2e_ui`（9 步）+
  `doc_claims` + `acceptance_smoke` 绿。cargo 无改动（Rust 侧第一批
  已定，20 条仍绿）。
- 未做：真实网关下的通话/聊天并发手动冒烟（本机无 Realtime 端点，
  属 S7 真端点冒烟范围）。
