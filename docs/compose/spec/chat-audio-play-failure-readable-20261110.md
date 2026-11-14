# 聊天音频播放失败可读 — 2026-11-10

asset-get 切片的诚实清单留着一条：壳播放依赖 playEncodedAudio 的解码能力，
编码不在浏览器支持范围内的音频会静默失败。用户点播放后什么都不会发生。

## 取证与改动

- 播放失败有两条通知路径，此前只有一条可达：
  - play() 同步拒绝（无支持源）：调用方 catch 已有文案
    （"这条语音取回来了，但播放失败"）。
  - media 元素的异步 error 事件：audio.onerror 只调 cleanup → onSettled，
    playEncodedAudio 的 promise 已经 resolve，调用方的 catch 永远不会触发
    ——静默就发生在这里。
- shell/src/audio/speak.ts：commitSegment 给 audio.onerror 单独的处理器
  （cleanup + options.onError），options 增 onError 并沿
  playEncodedAudio / appendEncodedUtterance / appendUtterance 透传。
  stopSpeaking 与 generation fence 走 done，不触发 onError（不是错误）。
  play() 之前的加载失败让 play() 本身 reject，元素 error 事件随之异步
  派发——两条通知面都会到达，面板两处写同一幂等文案，无副作用。
- shell/src/components/ChatPane.vue：播放按钮调 playEncodedAudio 时传
  onError，写入与 catch 相同的按消息分维文案。
- shell/e2e/appearance.e2e.mjs 增 1 步：坏字节（非音频内容、audio/wav
  标注）必须 reject play promise 且到达 onError 通知——两条面都验证。

## Verification（真实跑过的命令与读数）

- 浏览器旅程 e2e_appearance.py → **24 步全 PASS**（原 23 步 + 新 1 步；
  APPEARANCE_UI_E2E_OK）。
- shell_lint.py → SHELL_LINT_OK；shell_build.py → SHELL_BUILD_OK。

## 诚实清单（未做项）

- omni 通话音频（useCompanion 的 best-effort 路径）不接 onError：通话音频
  失败不占聊天面板的错误位，其可读面由通话自身的状态承担。
