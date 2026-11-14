# 代码审查记录（2026-11-12）

这一轮实时在场改造里每一片都跑过 `ocr scan`。这里把会话与发现汇总在一处，方便回查。

| 文件 | 会话 | 发现 | 处理 |
|---|---|---:|---|
| `core/scripts/first_audio.py` | `548b812f` | 3 | 全部修复 |
| `core/src/sora/ports/omni_realtime.py` | `a3402fde` | 4 | 全部修复 |
| `shell/src/audio/vad.ts` | `29f0c3d1` | 4 | 全部修复 |
| `core/src/sora/application/cadence.py` | `1baf1cbf` | 0 | — |
| `core/src/sora/application/pulse.py` | `36700f14` | 1 | 修复 |
| `core/src/sora/gateway/audience.py` | `66dd5e52` | 1 | 修复 |
| `core/src/sora/application/audience_speaker.py` | `dd3f3cd4` | 3 | 全部修复 |
| `core/src/sora/ports/desktop.py` | `9cde0e26` | 2 | 全部修复 |
| `core/src/sora/capability/desktop_actions.py` | `d41b74f6` | 3 | 全部修复 |
| `core/src/sora/presence/presentation.py` | `e4803060` | 2 | 全部修复 |
| `core/src/sora/presence/voice_style.py` | `0d9d3c85` | 3 | 全部修复 |
| `core/src/sora/runtime/speech.py` | `73477820` | 5 | 全部修复 |
| `core/src/sora/ports/voice.py` | `2afcea54` | 5 | 四条修复，一条记录 |
| `core/src/sora/application/programme.py` | `c51530fc` | 3 | 全部修复 |
| `core/src/sora/application/soak.py` | `a3562b8e` | 3 | 全部修复 |
| `core/scripts/soak.py` | `fb3c4a2e` | 1 | 修复 |
| `shell/src/stream/overlayWindow.ts` | `a3f9d06c` | 5 | 全部修复 |
| `core/src/sora/ipc/handlers/autonomy.py` | `b9a2eaa7` | 5 | 全部修复 |

合计 18 个文件、53 条发现：52 条修复，1 条记录在案（`ports/voice.py` 的 httpx 客户端
复用需要先确定生命周期归属，留到接真实 Provider 时一起做）。

审查用 `ocr scan --model auto/deepseek-v4.1-flash`：默认的 `group/review` 路由在
这一轮多次返回被截断的 JSON，换到具体模型之后稳定完成。

全部修复之后跑全量测试：`cd core && uv run pytest -q` →
**4737 passed, 10 skipped**（21 分 50 秒）。
