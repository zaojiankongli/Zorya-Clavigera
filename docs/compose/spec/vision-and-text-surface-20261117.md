# 看图与文字版面：图片能被认出来，文字渠道不再合成语音（2026-11-17）

- 状态：**实现完成，验证见 §4**。
- 上游：`docs/spec/companion-architecture-v2.md`（Vision 端口与零 Provider 默认）、
  `docs/compose/spec/streaming-voice-20261112.md`（`SpeechPipeline` 与 `voice.audio`）、
  `docs/compose/spec/inbound-message-chain-20261103.md`（附件引用）。

## 1. 改了什么

### 1.1 本机配置：看图档位真正指向一个能看图的模型

QQ 里发来的图片此前只会走到一句实话：「当前没有配置能看图的模型，你看不到图片内容。」
原因是 `SORA_VISION_PROFILE` 一直是默认值 `disabled`：`resolve_face("see")` 返回
`DisabledVision`，字节从入口到对象仓都正常，只是没有任何一个模型读过它们。

对话网关 `agnes-3.0-flash` 本身接受图像消息（同一把密钥、同一个地址）。本机两份
provider 配置（真实安装的 `%LOCALAPPDATA%\Sora\config\provider-env.json` 与本仓库
`.scratch/sora-live/config/provider-env.json`）补上：

| 键 | 值 |
|---|---|
| `SORA_VISION_PROFILE` | `openai-compatible` |
| `SORA_VISION_BASE_URL` | 与 `SORA_OPENAI_BASE_URL` 相同 |
| `SORA_VISION_MODEL` | `agnes-3.0-flash` |
| `SORA_VISION_API_KEY` | 与对话网关同一把密钥，DPAPI 当前用户加密后写入 |

密钥以 `sora.config.encode_provider_secret` 写盘（`{"dpapi": ...}`），明文不经过命令行、
不进日志。改前两份文件都留了 `.bak-vision-20261117` 备份。

代码侧没有改动：配置面、Vision 端口、图片注记、描述缓存（`messages.media_assets` 的
`seen` 字段）本来就在，缺的是「有人把档位打开」。

### 1.2 语音：只有放得出声音的版面才合成

`RunController.send` 新增 `speak: bool = True`。默认值给桌面壳：它订阅
`voice.audio` 并播放。桥接通道只送文字，开回合时传 `False`：

| 调用方 | 传入 | 理由 |
|---|---|---|
| `gateway/service.py` `_execute` | `speak=False` | QQ / Twitch / OneBot 的出口只有文字 |
| `app.py` 观众回答 `_answer_audience` | `speak=False` | 直播与群聊的版面同样是文字 |
| IPC `conversation.send`、启动问候、延迟投递 | 默认 | 桌面壳能播放 |

停放消息（`status=deferred`）在写行时把版面记进 `messages.produced_by`：文字版面的行
写 `text-surface`（常量 `TEXT_SURFACE_MARKER`）。`flush_deferred` 按批读这个标记，
迟到投递的回合与它进来时的版面一致。桌面版面的停放行仍写 `None`，行为不变。

## 2. 为什么分成两层

`SORA_VOICE_PROFILE` 仍是**总开关**：`disabled` 时 Core 构造出来的合成器是
`DisabledSynthesizer`，`RunController` 收 `None`，一句都不合成。`speak` 是**版面**
这一层：总开关打开之后，仍然只有能播放的出口付合成费用。两层各管一件事，谁都不能
替代另一层：

- 只看总开关：开着 TTS 的机器上，每一条 QQ 文字回复都会多一次付费合成，帧发到
  一个没有播放器的广播上。
- 只看版面：桌面壳也拿不到声音，除非用户另外选过朗读档位。

## 3. 读数

同一台机器、同一份配置，真 Core（`python -m sora`，网关 18791，视觉与 MiMo TTS 均已配置）：

| 路径 | 操作 | 结果 |
|---|---|---|
| HTTP `POST /v1/assets` + `POST /v1/messages` | 96×96 纯红 PNG，正文「这张图片是什么颜色？」 | 回复「红色的。」 |
| OneBot WS 私聊内联 `base64://` 图片 | 96×96 纯蓝 PNG，同一句问话 | `send_private_msg`「蓝色的」 |

数据库与对象仓对同一条消息的读数：

- `messages` 行：`role=user`、`modality=image`、`media_assets` 带
  `object_key=sha256e:7022…` 与缓存描述 `seen="图片中只显示了纯红色的画面…"`。
- `assets` 行：`media_type=image/png`、`byte_size=221`。
- 对象仓：`objects/enc/sha256/70/7022…`，加密字节。

语音：这两个回合的 Core 日志里只有两次 `apihub.agnes-ai.com/v1/chat/completions`
（一次看图、一次对话），没有 `api.xiaomimimo.com` 的调用。改动前同类 QQ 回合同一
日志位置每次都有一次 `api.xiaomimimo.com/v1/chat/completions`。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_speech_stream.py` → **15 passed**。
  新增 `test_a_text_only_surface_never_synthesizes`：同一个真回合，`speak=False` 时
  `voice.audio` 为零、合成器零调用；负对照是它上面那条默认版面的测试，那里
  `voice.audio` 确实出现。
- `uv run pytest -q -c pyproject.toml ../tests/test_deferred_reply.py` → **17 passed**。
  新增两条：文字版面的停放消息投递后保持安静（行上 `produced_by=text-surface`）；
  负对照是桌面版面的同一条流程，投递时确实出声。
- `uv run pytest -q -c pyproject.toml ../tests/test_onebot_channel.py` → 见下一条合跑。
  新增 `test_a_bridge_turn_asks_for_no_speech`：真 OneBot 私聊走完真 Core 回合，
  网关交给 `runs.send` 的 `speak` 是 `False`。
- 相邻面合跑（gateway / onebot / qq adapter / vision attachment / inbound chain /
  speech stream / deferred / architecture layers）→ **291 passed**。
- `uv run ruff check` 改动文件 → `All checks passed!`。
- `uv run python scripts/verify_tree.py --fast` → **VERIFY_TREE_GATES_OK 11 gate(s)**，
  全量 pytest **5478 passed / 9 skipped**（22:07），doc_claims、shell_lint、shell_build、
  acceptance_smoke、QQ/OneBot 渠道、sealed_boot、vault 转换、eval_all 全过。这一档不跑
  15 条旅程，本片没有改壳与协议，旅程未运行。

## 5. 诚实清单

- 语音输出仍是「文字气泡 + 朗读」。本片只决定一个回合响不响，没有做「纯语音隐藏文字」
  的界面形态；要那样做是聊天区的显示规则，与合成费用是两件事。
- 视觉档位仍然要人配置：`SORA_VISION_PROFILE` 是零 Provider 默认的一部分，
  未配置时她照旧说「看不到」，不会猜图。
- 真 QQ 客户端发图这一条没有机器读数：需要真人从手机发一张图。已经实测的是同一份
  适配器代码的两条入口——OneBot WS 内联图片、HTTP 附加上传；远端下载（`multimedia.nt.qq.com.cn`）
  在改动前就已经返回 200，只是当时实验目录没有 vault，写不进对象仓。
- 本机实验目录此前没有 `vault.json`：`_UtteranceAssetSink._put` 在对象仓报
  `vault sealed` 时返回 `None`，附件以 `dropped_attachments` 计数后这条消息变成空消息
  被拒。已为实验目录建 convenience vault（733 字节，与真实安装同形）。真实安装在
  onboarding 就建库，不走这条路径。
- 看图描述缓存写在消息行的 `media_assets.seen`，同一张图再次出现时复用，不再付费调用。
