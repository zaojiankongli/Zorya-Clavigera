---
feature: voice-omni-lifecycle
status: 已实现并复测（P-161：Core 层用脚本化会话把语音生命周期测起来，且发现一个空帧缺陷）
updated: 2026-10-24
---

# P-161：语音生命周期在 Core 层可测了——不需要 provider

## 1. 缺的是什么

P-159 / P-160 说「要测 active/interrupt/close，需要一个 stub realtime 服务」——这句话当时是**没读完代码**
的推断：**Core 层早有脚本化会话**（tests/test_omni_ipc_pump.py 里的 _ScriptedSession），它驱动**真实的
handle_command**，覆盖 start → 快照 → 泵 → 成对提交 → 失效通知。

缺的是**生命周期其余部分**：三道拒门、六种下行形状、上行与拒绝、interrupt 两态、close 的清理与幂等
——以及**一个真正的缺陷**（见 §3）。

## 2. 这一片做了什么

在同一个 rig 上补齐（不新建服务器，也不需要 provider）：

| 测试 | 覆盖 |
|---|---|
| test_start_refuses_without_a_configured_provider | 零 Provider 基线 → unavailable |
| test_start_refuses_while_a_text_turn_is_running | 发言权互斥 → voice_error，且**句子指向 conversation.cancel** |
| test_start_refuses_a_second_session | 单会话 |
| test_the_pump_broadcasts_the_documented_downlink_shape | **六种下行形状**：音频（encoding / sample_rate 逐字段断言）、她的转录、VAD 两个、用量、错误、结束 |
| test_send_audio_forwards_the_bytes_and_rejects_bad_base64 | 上行真的到会话；坏 base64；**空帧** |
| test_send_audio_without_a_session_says_so | 没有会话时说清 |
| test_interrupt_is_a_no_op_when_idle_and_calls_the_session_when_active | 空闲无害 / 活动真的打断 |
| test_close_clears_the_context_and_is_idempotent | 清 ctx._realtime、关会话一次、重复 close 不重复关 |

## 3. 顺带发现并修掉的缺陷

voice_omni_audio 原先是 b64decode(payload)（**没有 validate=True**）：

- 「!!!」里没有合法字符 → 标准库**丢掉全部非法字符** → 解出空字节 → **不报错**；
- 于是「!!!」会被当成一帧音频**发出去**（一次空的上行往返）；
- 空串更是直接解出空字节并发送。

修法：validate=True + **显式拒绝空帧**。两条都写在测试里。**空帧那条是负对照逼出来的**：第一次删掉空帧
守卫时测试**还是绿的**（因为 validate=True 已经挡住了「!!!」），补了「空串」这一条之后，删守卫才会红。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_omni_ipc_pump.py -q
    11 passed          # 原有的 3 条 + 这一片新增的 8 条

    $ cd core && uv run pytest -c pytest.ini ../tests/test_voice_omni_contract.py ../tests/test_command_surface_inventory.py -q
    6 passed           # 文档与泵一致 / 账本仍然点名四条命令

**两条负对照**：① 删掉空帧守卫 → test_send_audio_forwards_the_bytes_and_rejects_bad_base64 红
（**补上空串用例之后才红**）；还原后 11 passed。② 把下行字段在泵内改名 → 文档与泵一致性门红（见 P-160）。

## 5. 设计文档同步

§5 里那句「在 stub 存在之前，这条线不进 e2e 门」按事实改了：**Core 层的 stub 已经在**，剩下的是
**浏览器那一半**——所以现在说的是「在**浏览器** stub 存在之前不进 e2e 门；Core 侧的门在 pytest 里」。

## 6. 边界（这一片**没有**证明的）

- **没有真 provider**：这测的是**生命周期与载荷形状**，不是「语音能不能通话」；
- **没有浏览器侧**：没有麦克风采集、没有 PCM 编码、没有回放接线——那是界面实现的事；
- **close 取消 pump 的时序**只间接验证（close_calls 与 ctx._realtime is None），没有断言「pump 真的停下」
  （脚本化会话的 events() 本来就是有限流）；
- **没有量延迟/带宽**；**没有真机目视**。