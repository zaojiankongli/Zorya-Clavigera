---
feature: omni-call-surface
status: 已实现并复测（P-162：语音通话的浏览器那一半；负路径真浏览器证明，正路径需真 provider）
updated: 2026-10-25
---

# P-162：语音通话的浏览器那一半

## 1. 缺的是什么

Core 侧已经齐了：命令与会话（P-161 的生命周期测试）、下行字段（P-160 的契约门）。壳侧是空的——
`voice.omni.*` 四条没有调用者，人点不到通话。

## 2. 这一片做了什么

- **采集**（新 `shell/src/composables/useOmniCall.ts`）：`getUserMedia` → AudioContext(24000) →
  ScriptProcessor 每 2048 帧（约 85 ms）转 PCM16 → base64 → `voice.omni.send_audio`；
- **回放**：下行 `audio_base64`（PCM16LE @ sample_rate）→ AudioBuffer 排队播放，不逐块咔哒；
- **状态机**：idle → starting → active → closing → idle；`session_ended` 广播回 idle；
- **打断 / 结束**：active 时两个动作；结束会先 `voice.omni.close` 再释放麦克风与播放上下文；
- **入口**：`ChatPane` 里对话页的一行（自己的行，不挤 send 按钮）；
- **零 Provider**：按钮 **disabled** + 一句「还没有配置语音模型（Omni）……」——**不发命令**；
- **麦克风被拒**：`getUserMedia` 的 DOMException 没有中文句子，照原样显示它（说人话优先于好看）；
- **事件通道**：`useCompanion` 增加一个极小的广播监听表 `onOmniEvent`（`voice.state` 且 `omni: true`），
  因为下行是**广播**、没有 reply 可以等。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_omni_call_surface.py ../tests/test_shell_command_names.py ../tests/test_command_surface_inventory.py -q
    12 passed          # 四条命令 / 采样率一致 / 诚实置灰 / 通话中三个 testid / App 接线 / 旅程负路径 / 命令门 / 账本

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the voice-call entrance refuses honestly with no voice model
    shell ui e2e passed 24 step(s) / SHELL_UI_E2E_OK      (23 -> 24)

    $ cd shell && pnpm lint && pnpm build
    exit=0

**负对照**：把诚实的提示 testid 改掉（等于删掉「缺什么」那句话）→
`test_the_entrance_is_honest_when_nothing_is_configured` 红；还原后 12 passed。

（第一次的负对照把 `:disabled` 改成只看状态，**测试没红**——那条断言写的是「属性里含 `!omniConfigured`」，
而改后仍含（只是位置变了）。换成「删掉提示」这种无歧义的改动才咬住。）

## 4. 账本同步

四条 `voice.omni.*` 现在**有界面**（未配置时置灰），所以 `BLOCKED_ON_DESIGN` 桶**折掉**，`USER_FACING_GAP` 保持空，
壳里引用 122 → **126**，故意没有界面仍 42。**账本记「有没有入口」，不记「通不通」**——设计文档仍在，
两条产品待决（通话中来消息、打断是否截断入库）与 7 条验收判据一条未做。

## 5. 边界（这一片**没有**证明的）

- **没有真 provider**：active 路径（真的建立会话、真的听到回应）**没有验过**；负路径是真浏览器证明的；
- **没有在真机上调过麦克风**：采样率、回声、回声消除、系统权限弹窗都没量；
- **`ScriptProcessorNode` 已废弃**：选它是为了少一层 AudioWorklet 模块加载，代价是主线程开销；
- **回放没有做抖动缓冲**：只按播放头排队，网络抖动时会有空隙；
- **没有把通话内容落成聊天记录之外的任何东西**：写入数据库由 Core 的成对提交负责（P-161 测过），界面不另存。