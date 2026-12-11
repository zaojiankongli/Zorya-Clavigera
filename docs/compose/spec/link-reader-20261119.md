# 回合内读取分享链接（2026-11-19）

## 1. 目标

私聊或群聊里有人发来 B 站视频链接并问她时，她在同一条回复里读完这个视频：
标题、简介、字幕、画面描述与抽帧时间点都进入本轮模型输入，回答依据读到的
内容。读不到时如实说明读不到什么，不猜视频内容。

## 2. 两条读取路径

| | bili CLI（优先） | 公开接口（后备） |
|---|---|---|
| 前提 | 本机装有 `bili` 可执行文件 | 总是可用 |
| 一次拿到 | 标题、简介、B 站官方 AI 摘要、字幕或转写、评论、高清抽帧 | 标题、简介、字幕 |
| 画面 | 高清抽帧按四张一组交给视觉模型描述 | 无 |
| 期限 | 子命令 30 秒，整体 26 秒 | 整体 26 秒 |

bili CLI 是用户机器上已有的 `bili-cli`（`bili`）。`bili video watch` 返回
视频元信息与官方摘要，`bili video frames --quality hd` 从视频本体抽取真实帧；
抽帧按四张一组交给 `ports/vision` 的视觉模型，她因此能说出画面里在发生
什么。没有这个可执行文件时，`read_link` 退回 `BilibiliVideoSource` 的公开
接口，只读标题、简介与字幕。

## 3. 工具面

`read_link` 声明在 `sora.capability.link_reader`，工具集 `link`，
risk=low、requires_approval=False。装配期由 app.py 挂到运行时自己的注册表上；
`ToolRuntime` 在装配时拿到一份 `build_default_registry()` 的新注册表，模块级的
`DEFAULT_TOOL_REGISTRY` 保持引导清单原样，同进程里第二次装配不会看见上一次
装配的工具面。`tool.manifest` IPC 读运行时注册表，所以设置页看到的仍是完整的
工具面。

自动执行的理由：它只读取数，与打开浏览器、操作桌面不是一回事；QQ 版面从
收到消息到必须发出回复只有三十秒，需要批准的工具在那里会让回合停在半句话上
（`open_link` 就是这样停在「我发起了需要你批准的工具操作」）。

参数只有一个 `url`。识别复用 `extract_shared_links`：bilibili.com 的 BV/av/ep
地址、b23.tv 短链，以及正文里单独出现的 BV/av/ep 号都认。不认其它主机的链接，
返回 `reason=unsupported_link`，不发出任何请求。短链与 ep 链接先经公开接口解析
成 BV 号，再交给 bili CLI。

## 4. 回合准备阶段先读一遍

模型是否愿意调用工具不可控：同一个链接，有的回合会调，有的回合会随口说
「没有视频工具」。因此链接读取在 `RunController._tool_context` 里先做一次：

- 消息正文含 B 站链接、且工具面里确实有 `read_link` 时，直接调用
  `ToolRuntime.propose(name="read_link")` 执行一次读取；
- 读到的结果由 `format_link_result` 排成标题、UP 主、时长、官方摘要、字幕、
  画面描述、抽帧时间点与热评，作为一个 `external_content` 上下文项
  （`tools.shared_link_content`，required=True）进入本轮提示词；
- 同时追加一条系统规则说明「已经读好，直接按内容回答，不要说自己没有视频工具」；
- 预读失败时退回 `shared_link_hint`，让模型自己调用 `read_link` 再试一次。

读取只取数据、不涉及批准。工具本身保留，供同一回合里读取别的链接或追问时
重新取数；同一地址在 120 秒内复用结果，避免重复抽帧与重复视觉调用。

## 5. bili CLI 的读取口

`sora.application.bili_cli.BiliCliVideoSource`：

- 可执行文件按 `shutil.which("bili")` 查找，找不到时回退到 `~/.local/Bin/bili.exe`；
  两者都没有时 `available` 为 false，工具走公开接口。
- 命令形状：`bili --compact video watch <BV> --frames 0 --comments 3` 与
  `bili --compact video frames <BV> -n 8 --quality hd --out <目录>` 并发执行。
  watch 只取元信息、摘要、字幕与热评；frames 用 ffmpeg 从视频本体抽取八帧，
  覆盖开头到结尾，正常八秒。预览档缩略图只有 480x270，视觉模型会把漫画
  分镜看成卡牌，画面描述必须用高清档。
- 输出是 JSON：`{"ok": true, "data": {...}}` 或 `{"ok": false, "error": {...}}`。
  失败按闭词汇 `bili_cli_missing` / `bili_cli_timeout` / `bili_cli_failed` /
  `bili_cli_invalid_response` 报告，不拼接上游原文。
- 子进程的 PATH 会补上 WinGet 的 Links 目录与常见 ffmpeg 安装目录：Core 由
  启动脚本拉起，PATH 里未必有这些位置，找不到 ffmpeg 时高清抽帧会只回空帧。
- `bili video watch` 输出里的 `danmaku` 字段不读；评论最多三条，只作背景参考。
- 调用缝 `runner(argv, timeout_s)` 供测试注入；真实实现用
  `asyncio.create_subprocess_exec` 起子进程，超时杀进程。

返回形状：

| 键 | 含义 |
|---|---|
| ok | 是否读到 |
| kind | `video` |
| source | `bili-cli` 或 `bilibili-api` |
| url | 解析后的规范视频地址 |
| title / owner / duration_s | 标题、UP 主、时长（秒） |
| description | 截断到 500 字的简介 |
| ai_summary | B 站官方 AI 摘要，截断到 800 字 |
| transcript | 截断到 3000 字的字幕或转写；没有时为 null |
| visual | 视觉模型对高清抽帧的描述，按四张一组并发，截断到 2000 字；没有时为 null |
| frames | 抽帧时间点列表，每项 `{time_s, time}` |
| visual_note / transcript_note | 没有画面描述或字幕时的说明 |
| hot_comments | 最多三条评论，只作背景参考 |
| description_truncated 等 | 对应字段是否被截断 |
| reason / note | 读不到时的闭词汇原因码与中文说明 |

原因码沿用 `share_learning.REASON_TEXT` 的闭词汇，另加 `timeout`（取数超过
二十六秒）、`unsupported_link` 与 `bili_cli_*` 四项。

## 6. 提示词

预读成功时模型拿到的是实际内容，不需要自己判断该不该读；预读失败时走
`shared_link_hint`，点明链接地址并说明「你确实有 read_link 工具，回答之前
必须先调用它」，避免模型回答「没有视频工具」。预读规则要求先讲画面和台词，
评论只作背景，弹幕不读。

加进上下文的唯一入口是 `RunController._tool_context`，条件是工具面里确实有
`read_link`：工具不可见时预读与提示都不会出现，因此不存在指向不可用入口的
内容。

## 7. 期限

QQ 版面一次回合的预算是三十秒（`OneBotAdapter.DEFAULT_REPLY_TIMEOUT_S`），
回合内还要留两轮模型。预读整体带 `asyncio.timeout(26)`，超时按 `timeout`
返回而不是抛出去。视觉描述另有 10 秒单独期限，超时只是没有画面描述，标题与
字幕照常返回。

工具声明 `ToolSpec.timeout_s=30`：`ToolRuntime` 默认的统一期限是十秒，对
本地写入够用，对本机命令行加网络取数不够。超时在预读这一层是一次可读的失败，
带原因码与说明回到模型；在运行时那层超时只是一个没有结果的 `unknown`。

## 8. Verification

- `uv run pytest ../tests/test_link_reader.py ../tests/test_bili_cli.py -q`：
  19 passed（标题简介字幕、短链解析、无字幕、视频不存在、非 B 站链接不发请求、
  取数超时、字幕截断、CLI 路径的摘要与画面描述、无视觉时的说明、CLI 失败的
  原因码、没有 CLI 时退回公开接口、命令行超时与坏输出）。
- `uv run pytest ../tests/test_link_reader_wiring.py -q`：1 passed（真实装配后的
  工具面里有 `read_link`，且不需要批准）。
- `uv run pytest ../tests/test_tool_registry.py ../tests/test_capability_gating.py
  ../tests/test_realmodel_tools.py -q`：30 passed。
- `uv run pytest ../tests/test_architecture_layers.py ../tests/test_ddl_single_source.py
  ../tests/test_adr_tables.py ../tests/test_adr_packages.py
  ../tests/test_documented_switches.py ../tests/test_core_context_contract.py
  ../tests/test_ipc_dispatch.py -q`：20 passed。
- `uv run pytest ../tests/test_share_learning.py -q`：22 passed（含签名播放接口
  与字幕内容）。
- `uv run --project . python -m pytest -c pyproject.toml -q ../tests`：5406 passed，
  9 skipped（全量，2026-11-19）。
- `uv run ruff check src ../tests`：All checks passed。
- 真实视频 `b23.tv/JuhiV4D`：bili CLI 取到标题「情侣肯定要这么涂唇膏啊！」、
  官方 AI 摘要、歌词字幕、八帧高清画面（0:02 到 0:36）与热评；视觉模型描述出
  「黑发戴眼镜的男性与银发绿眼的女性，女性拿唇膏涂抹，随后俯身靠近男性」。
  真实对话模型收到链接后按预读的内容作答，提到画面动作、歌词与评论区玩梗，
  没有出现「没有视频工具」的说法。

## 9. 未完成与限制

- bili CLI 未登录时可能只返回部分内容，失败按 `bili_cli_failed` 报告。
- 只覆盖 B 站视频。普通网页要 HTML 解析，仓库没有解析库，本切片不提供。
- 抽帧由 bili CLI 用 ffmpeg 生成，画面描述依赖视觉模型；没有配置视觉模型时
  只有官方 AI 摘要与字幕。
- 八帧覆盖开头到结尾，画面是采样而不是逐帧观看，相邻帧之间可能漏掉短暂动作。
- 群聊里没叫她、也没被水群选中的消息不形成回合，因此不经过这个工具。
