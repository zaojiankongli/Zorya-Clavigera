---
feature: 模型路线的实测——文本/向量按约定，音频在 agnes 上不存在
status: 读数已量；**音频需要你决定**；未改任何配置
updated: 2026-10-29
---

# P-364 按你给的路线核一遍（只读配置 + 最小请求量）

## 0. 前提：我没有改任何模型配置

```
$ git status --porcelain        # 只有本轮测试/文档改动，provider-env.json 不在其中
$ git --no-pager log --oneline -12 -- core/src/sora/config.py …   # 无 provider 配置改动
```

当前值（只打模型名与主机，不打印密钥）：

| 用途 | 模型 | 主机 |
|---|---|---|
| 文本 | `agnes-3.0-flash` | `apihub.agnes-ai.com` |
| Embedding | `BAAI/bge-m3` | `api.siliconflow.cn` |
| Rerank | `BAAI/bge-reranker-v2-m3` | `api.siliconflow.cn` |
| ASR | `XingChenAGI/XingChenGSR-V1.0` | `api.siliconflow.cn` |

## 1. 向量 / 重排（硅基流动）：通

**两个请求**：

```
$ uv run python ../dist/_route_probe.py
embedding: base=https://api.siliconflow.cn/v1 model=BAAI/bge-m3 key=set
rerank   : model=BAAI/bge-reranker-v2-m3
embedding: http=200 dim=1024 model_said=BAAI/bge-m3 0.24s
rerank: http=200 results=2 model_said=None 0.16s
EMBEDDING_RERANK_ROUTE_OK
```

## 2. 文本（agnes）：主机通，**生成接口两次超时**

```
$ uv run python ../dist/_text_probe.py            # max_tokens=32
text: base=https://apihub.agnes-ai.com/v1 model=agnes-3.0-flash key=set
TEXT_ROUTE_FAILED TimeoutError: The read operation timed out        # 90s

# 按项目自己的约定带上 enable_thinking=false 再试（SORA_OPENAI_DISABLE_THINKING=1）
TEXT_ROUTE_FAILED TimeoutError: The read operation timed out        # 120s
```

**但主机不是不通**——同一个 base、同一个 key，`GET /v1/models` **0.89s 返回 200**：

```
http=200 1.16s count=9
all: ["agnes-2.5-pro-alpha", "agnes-video-2.5-flash", "agnes-3.0-flash",
      "agnes-image-2.1-flash", "agnes-video-2.5", "agnes-image-2.0-flash",
      "agnes-2.5-flash", "agnes-2.5-pro-beta", "agnes-image-2.5-flash"]
```

**所以：认证通、目录通、`/chat/completions` 挂住（两次，32 token 的请求）。** 我**没有**换模型去绕过它
（你说了不要随便切换）；`agnes-2.5-flash` 在目录里存在，但换上去就是我在替你决定，**不做**。

## 3. 音频：**agnes 的目录里没有音频模型**

九项里 **audio-ish: []** —— 只有文本（4）、视频（2）、图像（3）。所以：

- **「音频也走 agnes」这条路用当前这把 key 走不通**（不是配置问题，是对面没有这类模型）；
- 现在 ASR 指向 `api.siliconflow.cn` 的 `XingChenGSR-V1.0`——**它在 agnes 没有音频模型的现实下是唯一
  已配好的音频路径**；
- **我没有把它改到别处，也没有跑那支 5 段真实音频的 ASR 演练**（`verify_asr_provider.py`）：在路线还没定的
  时候烧调用去「验收」一个可能要换掉的配置，只会浪费你的每分钟额度。

**视频/图像**：agnes 有 `agnes-video-2.5` / `agnes-video-2.5-flash` / `agnes-image-2.5-flash` 等，**可用但本片
没测**（生成类调用比一次文本贵得多，且你只点名了文本与音频）。

## 4. 离线部分（不花额度）

```
$ uv run python scripts/verify_tree.py
VERIFY_TREE_OK 15 gate(s)          4008 passed, 9 skipped (1247.66s)
```

## 5. 需要你的一句话（我停在这里）

**音频怎么办？** 三条我都不会自己选：

1. **ASR 留在硅基流动**（`XingChenGSR`），承认「音频不走 agnes」；
2. 换另一家音频供应商（给你有的 key 与模型名）；
3. 用 agnes 的**视频/图像**能力做「视听」那半边，语音另议。

**agnes 生成超时也需要一句**：是它今天慢，还是要我降到 `agnes-2.5-flash`？（我不自行切换。）

## 6. 边界

- **每分钟限额我没有压测**：本片只发了 **2 次向量/重排 + 2 次文本（都超时）+ 2 次 /models**，没有并发。
- **agnes 生成不可用是「两次 90/120 秒超时」**，不是错误码——**我读不到它的状态，只能读到「没回」**。
- **视频/图像未测**：目录里有，**不代表接口形状与计费可用**。
- 没有安装包/签名/干净机。