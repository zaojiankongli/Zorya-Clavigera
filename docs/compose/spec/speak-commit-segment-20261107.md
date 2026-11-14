# speak.ts 段生命周期抽取 commitSegment — 2026-11-07

延后清单 #6（ocr-review-triage-20261105/07 两轮点名的发散风险）收口。

## 缺口

`appendEncodedUtterance` 与 `appendUtterance` 各自内联了同一套 ~25 行的段
生命周期：current/pending 注册、cleanup（pause + revoke + 自移除 + 结算）、
generation fence、envelope 启动。2026-11-05 与 11-06 的两个修复
（cleanup 补 pause、onSettled 结算）都是「两处同步改」——正是复审点名的
「后续修复必须改两处，只改一处另一条路径留残」。

## 范围

- `shell/src/audio/speak.ts`：新增私有 `commitSegment(audio, url, options)`
  承载全部生命周期；两个 append* 只保留各自的容器构造（编码 WAV 直通 vs
  PCM 包 WAV 头），构造完交给 commitSegment。行为逐位一致：返回的
  Promise 仍在 `play()` 启动时 resolve，播放结束靠 `options.onSettled`
  （四种结果各调用一次）；`appendUtterance` 补上缺失的契约注释。

## Verification（真实跑过的命令与读数）

- `shell_lint.py` → SHELL_LINT_OK；`shell_build.py` → SHELL_BUILD_OK。
- speak 重度旅程：appearance 22 步、ui 32 步、float 6 步、settings-form
  27 步、memory 18 步，全部 PASS（appearance 直接驱动 appendUtterance/
  播放按钮/onSettled 全路径）。
- 本轮 `ocr scan`（speak.ts + e2e_settings_form.py）11 条发现全部处置：
  串行队列（critical）、cleanup 幂等、resume 不再阻塞、媒体源断开、
  utteranceQueueLength 语义、play* 的 reject 结算、e2e_settings_form 的
  五条失败路径协议修复——见下方补充节。

## 补充：串行队列与失败路径（scan 11 条处置）

抽取后的定向 scan 揭出抽取前就存在的生命周期缺陷（复审第 11-05/07 轮
都点过名的「叠音」根因），本片一并收口：

- **串行队列**：`commitSegment` 等 `currentSettled`（上一段的结算
  Promise）之后才接管 current——play() 启动即 resolve 的契约不再让
  调用方叠出多段音频。等待期间被 stopSpeaking 停掉 → generation 变化 →
  本段整体作废。
- **幂等结算**：`settled` 标志让 pause/revoke/onSettled 在四条到达路径
  （onended/onerror/stopSpeaking/fence）间只发生一次。
- **resume 不阻塞**：自动播放策略下 `AudioContext.resume()` 可能长期
  pending——触发后立即降级为元素单独出声（口型先缺着），不再卡住
  commitSegment。
- **媒体源断开**：每段的 MediaElementSource 在 cleanup 时 disconnect
  （长通话音频图节点不随段数累积）。
- **play* 的 reject 结算**：append* 在注册 onSettled 之前 reject（atob
  失败等）时，playEncodedAudio/playPcmAudio 先 settle finished 再抛出，
  调用方的「播放中」状态不会悬空。
- **utteranceQueueLength 语义**：扣除正在播放的一段（此前「队列长度」
  永远 ≥ 1，无消费者，纯导出面修正）。
- `e2e_settings_form.py`：旅程文件缺失从 SKIPPED 改为 FAILED（被改名/
  删除是要修的缺陷）；node 不在 PATH 捕获 FileNotFoundError（三种结束
  标记契约不破）；超时分支先吐子进程输出；SHELL_E2E_OK 改整行精确匹配
  （子串会让诊断行假通过）；协议失败与进程失败分开措辞。

## 诚实清单（未做项）

- 串行等待期间被 stopSpeaking 停掉的分段作废路径依赖 generation fence；
  若上一段音频元素挂死（既不 ended 也不被 pause），等待无上限——与
  stopSpeaking 的 pause 即时生效一致，实际挂死需要浏览器音频栈自身
  失常，未设第二道期限。
- `24000` 的 PCM 默认采样率保留字面量：它是领域默认值，与 e2e 的
  TEST_SAMPLE_RATE（测试侧常量）不是同一件事。
