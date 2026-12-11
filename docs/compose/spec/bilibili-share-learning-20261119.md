# B站分享链接自动学习（2026-11-19）

## 1. 目标

私聊或群聊里有人发来 B 站视频链接时，她自动登记学习任务：取标题、简介与字幕，
没有字幕就取音频用现有 ASR 端口转写，再用对话模型按视频长度与内容整理成与具体人无关的知识
陈述，先写成知识候选，通过后进入世界知识。整个取数与总结是后台任务，当前
回合的回复不等待它，学习完成也不在会话里宣告。

## 2. 触发与去重

- 识别形态：bilibili.com 的 BV 链接、av 链接、bangumi 的 ep 链接，b23.tv 短链，
  以及正文里单独出现的 BV 号、av 号、ep 号。不带 https:// 的主机名同样识别。
- 触发点：RunController 的回合准备阶段（application 层旁路登记），私聊与群聊
  都覆盖，水群回合也覆盖。登记只写一行任务，不取网络、不调模型。
- 去重：share_learning_tasks.video_key 上有 UNIQUE 约束，同一链接只登记一次；
  b23 短链解析出的 video_id 与已完成的直链任务相同时，第二条按 already_learned
  跳过，因此短链与直链不会把同一视频学两遍。

## 3. 取数

- 视频：GET https://api.bilibili.com/x/web-interface/view（BV 或 aid），取 title、
  desc、cid、pages；多 P 链接按查询参数 p 选择对应 cid。
- 剧集：GET https://api.bilibili.com/x/pgc/view/web/season?ep_id=...，取
  season_title 与该集的 cid、aid、bvid。
- 字幕：GET https://api.bilibili.com/x/player/wbi/v2（带 wbi 签名的 w_rid），取
  subtitles 里中文条目并下载 subtitle_url；没有字幕时进入 ASR 路径。未签名的
  /x/player/v2 对部分视频会返回别的视频的字幕（同一条视频每次取到不同内容），
  签名接口才稳定返回本条视频的字幕。
- 音频：GET https://api.bilibili.com/x/player/playurl（fnval=16），取 DASH 音频
  流中码率最低的一条，带视频页 Referer 下载；上限 25 MB，超过按 audio_too_large
  跳过。
- ASR：使用 core/src/sora/ports/voice.py 的 SpeechRecognizer 端口，mime_type 为
  audio/mp4；未配置时按 asr_unavailable 跳过，不假装转写过。
- 会员/登录视频：playurl 返回 -404/-10403/-403/-401 时按 login_required 跳过并
  写入记录；配置 SORA_BILIBILI_COOKIE 后请求会带登录 Cookie，没有 Cookie 时
  这类视频不会被下载。
- 没有配置对话模型（offline-v1）时在取数之前按 model_unavailable 跳过，不为了
  取数去连 B 站。

## 4. 学习与可见度

- 模型只收到标题、简介和截断到 8000 字的字幕/转写；要求输出 JSON 数组形式的
  若干条陈述。条数由内容决定，短内容可以只有一条；空数组或不是 JSON 数组时按 model_output_invalid 失败。
- 每条陈述调用 WorldLearningStore.add_candidate 写入 knowledge_candidates，证据
  取字幕或转写的开头一段，source_ref 写原链接，confidence 为 0.5。
- 分享内容属于可信来源，候选直接审批通过：review_candidate 写入 world_claims，
  再用 sync_world_claims 镜像进当前记忆 provider。
- 私聊分享 source_kind=private_share，群聊分享 source_kind=group；既有 world_sync
  规则把 private_share 收窄为私聊可见，group 作为公开知识在私聊和群聊都可见。

## 5. 持久化

迁移 0071_share_learning 新建 share_learning_tasks：

| 列 | 含义 |
|---|---|
| task_id | 任务主键 |
| video_key | 链接的稳定标识，UNIQUE |
| source_url | 用户发来的原链接 |
| page | 多 P 视频的页码，0 表示第一页 |
| conversation_id | 来源会话 |
| scope / source_kind | private/private_share 或 group/group |
| video_id / title | 解析后的视频标识与标题 |
| status | pending / running / completed / skipped / failed |
| error | 闭词汇原因，不存上游原文 |
| claims_written | 写入的世界知识条数 |
| created_at / started_at / finished_at | 时间 |

DDL 只写在 core/src/sora/store/db.py 的 ensure_share_learning_tables，由迁移与
ShareLearningService.ensure_schema 共用。

迁移 0073_knowledge_candidates 新建 knowledge_candidates：

| 列 | 含义 |
|---|---|
| candidate_id | 候选主键 |
| claim / evidence | 陈述与原文证据 |
| source_kind / source_ref | 来源类型与原链接 |
| conversation_id | 来源会话 |
| speaker_id / speaker_name | 说话人；分享链接时为空 |
| visibility | private / public |
| confidence | 置信度 |
| status | candidate / approved / rejected / retracted |
| reason | 抽取或审核理由 |
| created_at / reviewed_at | 时间 |

## 6. 静默

学习完成后不在来源会话插入消息，也不广播 conversation.message。成功、跳过与
失败只写 share_learning_tasks 和 knowledge_candidates；用户下一次聊到相关内容时
自然使用学到的知识。用户明确问起这个视频时，按内容回答，不报告记忆操作。

## 7. Verification

- uv run pytest ../tests/test_share_learning.py -q -o asyncio_mode=auto：22 passed
  （新增字幕走 wbi 签名接口的验证）。
- uv run pytest ../tests/test_memory_world.py ../tests/test_memory_group_injection.py
  ../tests/test_assemble_runtime_ctx_completeness.py -q -o asyncio_mode=auto：全过。
- uv run pytest ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py
  ../tests/test_architecture_layers.py ../tests/test_core_context_contract.py
  ../tests/test_documented_switches.py ../tests/test_goal_types.py -q
  -o asyncio_mode=auto：全过。
- uv run ruff check src/sora/application/share_learning.py src/sora/store/db.py
  src/sora/runtime/runs.py src/sora/app.py ../tests/test_share_learning.py
  ../tests/test_goal_types.py：All checks passed。
- uv run --project core --directory core python scripts/doc_claims.py：DOC_CLAIMS_OK。

## 8. 回合内读取

用户发来链接并当场问起时，读内容由工具 `read_link` 在本轮完成，不等待后台学习：
标题、简介与字幕直接进入本轮模型输入。两者共用同一个 `BilibiliVideoSource`。
详见 `link-reader-20261119.md`。

## 9. 未完成与限制

- 群里没叫她、也没被水群选中的消息不会形成回合，因此不经过本切片的登记点；
  登记点在 RunController 的回合准备阶段。
- 对话闲聊的延迟抽取尚未接入 knowledge_candidates，当前候选主要来自分享内容。
- 学习过程不向 QQ 或桌面端补消息，因此不存在迟到摘要。
- Cookie 是否有效、真实登录态下的字幕接口、真实 ASR 网关与真实对话模型未在本机
  验证；测试用本机 MockTransport 与模型桩覆盖协议形状与状态机。
- 进程重启时 running 行按 interrupted_by_restart 记失败，不自动重试，避免同一
  视频的世界知识写两遍；pending 行会在启动时接上。
