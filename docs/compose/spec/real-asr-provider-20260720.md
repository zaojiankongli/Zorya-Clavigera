---
feature: real-asr-provider
status: 已验——真实 ASR 通路跑通（5 个请求真的出去），TTS 干净音频上逐字相似度 0.833；真人麦克风音频仍未测
updated: 2026-07-20
baseline: HEAD f001453 + 本片改动
sources: core/scripts/verify_asr_provider.py（新）；core/src/sora/ports/voice.py；core/scripts/mimo_tts_eval.py（语料原文）
---

# 真实 ASR：第一次有真读数（11.7）

## 1. 为什么之前验不了

§11.7 一直挂着「真实 ASR 听写/试听九步人工清单（H5）」。原因是：所有 ASR 测试都用**假 transport**——
所以没有任何读数回答过真接口才会回答的问题：

1. 请求到底有没有发出去（鉴权、端点、multipart 形状）；
2. 返回结构是不是适配器以为的那个样子；
3. 它**到底听见了什么**。

## 2. 今天能跑的原因

用户本机配了 ASR（`SORA_ASR_*` = api.siliconflow.cn / XingChenAGI-XingChenGSR-V1.0），而
`asr_settings()` 与产品口径一致：环境变量 → 本地 `provider-env.json`。**不需要把密钥放进命令行**。

语料也是现成的真实语音：TTS 评测在 `dist/mimo-tts-eval/` 留下五段中文 WAV，原文在
`mimo_tts_eval.CASES` 里——所以能**逐字比**，而不是只测「没抛异常」。

## 3. 读数（2026-07-20）

| 用例 | 原文 | 转写 | 逐字相似度 |
| --- | --- | --- | --- |
| 短句 | 你好呀。 | 你好。 | 0.8 |
| 长句 | 今天和你一起把故事写到了第三章，虽然只前进了两百个字，但我很喜欢这种慢慢来的感觉。 | 今天和你一起把故事写到了第三章，虽然只写了两百字，但我很喜欢这种循序渐进的感觉。 | 0.8533 |
| 数字 | 现在是 2026 年 9 月 19 日 21 点 30 分，记得喝水。 | 现在是2026年9月19日21点30分，记得喝水。 | **1.0（逐字命中）** |
| 人名 | 阿策，冰糖是你给我选的声音。 | 他选的冰糖，是你给我挑的。 | 0.6087 |
| 停顿 | 第一句说完了……我们停一下……好，再来一句。 | 第一句说完了，我们停一下，再讲一句。 | 0.9032 |

- 5 个用例全部拿到非空转写；`requests=5`（**真的发出去了**——计数 transport 转发到真网络并数数）；
- 合计逐字相似度 **0.833**，exact 1/5，时延 1.2–2.8 s，provider `api.siliconflow.cn`；
- 标记：`ASR_PROVIDER_OK`。

## 4. 这证明了什么、没证明什么

**证明了**：真实通路是通的——鉴权、multipart、响应解析都对；这台机器上的 provider 能把中文听成中文。

**没证明**：

- **真人麦克风音频**（噪声、距离、房间）完全未测——语料是 **TTS 合成**的，干净且无气口；
- **九步人工清单**（H5）仍然开放：它要人在真机上按住说话、听回放、看口型，那部分自动化不了；
- 相似度是**字符级**（difflib），不是 WER；0.83 这个数只说明「大致听对」，不构成质量声明。

## 5. 复现

```text
cd core
uv run python scripts/verify_asr_provider.py --json-out dist/asr-provider-20260720.json
```

语料缺失（`dist/` 不入库）时脚本**诚实跳过**（`ASR_PROVIDER_SKIPPED`），不伪装成通过；
provider 没配时同样跳过。

## 6. 过程中修掉的一个自己的错

第一版用一个**包装** httpx transport 的类来数请求，而 httpx 会把 transport 当上下文管理器进入——
于是请求**根本没出去**就报了 `__aenter__` 缺失。改成**继承** `httpx.AsyncHTTPTransport`
再覆盖 `handle_async_request` 计数才对。这条记在这里是因为：它差点让「通路已通」这句话
建立在一次根本没触网的读数上——而计数 transport 的意义正是把「没发出去」和「发出去了但答案是空的」
分开。
