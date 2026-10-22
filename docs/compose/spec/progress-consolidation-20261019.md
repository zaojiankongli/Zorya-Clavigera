---
feature: progress-consolidation-20261019
status: 汇总 + Lead 复核 + 已合并（本树绿：pytest **3257 passed / 9 skipped / 0 failed**（883.04s，P-51 好奇心成清单之后）；ruff/pnpm build/cargo test 55/doc_claims/协议零漂移/三条 e2e/perf_all 全过；工作树合并为 **32 个提交**（5 个原始分组 + 各片独立测试提交 + 文档回填），P-00/P-02/P-03/P-04/P-05/P-06（已打包）/P-07/P-08/P-16（U9 工程半）已修，P-01、P-16 决策半、P-06 原生实测仍待真人/产品决策；P-17（模型失败可读 + 超时可配）已修 2026-10-19）
updated: 2026-10-19
baseline: 分支 refactor/arch-alignment，HEAD af9f2f0 + 未提交工作树
sources: AGENTS.md；docs/spec/sora-overall-plan.md §0.3/§11；docs/compose/spec/handoff-20260922-perf-polish.md §6.178–§6.183；docs/compose/spec 的 2026-10-15–19 切片；git status/log/diff；dist/lead-*.log 与 dist/lead_ruff.txt
---

# 进度与问题汇总（2026-10-19）

> **想先看结论**：新的「现状快照」在 @B@status-20260720.md@B@（一页读完：已解决什么、已验证什么、还欠什么、你怎么自己测）。本文是它的底稿与索引。

## 0. 一览表（P-00…P-39，2026-07-20 汇总）

**已闭（46 项）**——每一条的证据在下面各自的条目里：

| 项 | 一句话 | 闭于 |
| --- | --- | --- |
| P-00 | 工作树里留着一条未还原的变异（WebView2 回退整行被删） | 已修 |
| P-01 | 桌面 GUI 起不来——根因是本 agent 沙箱，不是代码 | 2026-07-20 |
| P-02 | 转换后磁盘留下明文整库回滚归档 | 2026-10-19 |
| P-03 | sealed boot 默认已翻为 ON，曾只由「按需探针」守着 | 2026-10-19 |
| P-04 | 「deferred 渲染」在 S4 重写后曾没有替代者 | 2026-10-19 |
| P-05 | 「最终工作树」的绿状态（那一轮的读数） | 2026-10-19 |
| P-07 | WebView2 回退会换档案：现在会明确告知 | 2026-10-19 |
| P-08 | 错误文案：直接边界统一出口 + code 词表闭集 | 2026-10-19（两半） |
| P-16 | 两个数据库钥匙来源：哪把**能打开这个文件**哪把赢 | 2026-07-20 |
| P-17 | 模型超时被渲染成空气泡（用户看到「发消息没反应」） | 2026-10-19 |
| P-18 | 聊天气泡：不要「加载气泡」，改成 QQ 那种 | 2026-10-19（按用户要求） |
| P-19 | 目标面：Core 早有目标生命周期，壳一次都没用过 | 2026-10-19 |
| P-20 | QQ 渠道：链路从未被一个真 Core 走过 | 2026-07-20 |
| P-21 | 目标面补上「用户自己设定目标」+ 修掉词表错与读竞态 | 2026-07-20 |
| P-22 | 目标卡片把三个归属混在一栏 | 2026-07-20 |
| P-23 | 「做完了」把目标吞掉了（我上一轮自己引入的） | 2026-07-20 |
| P-24 | 真人聊天还差一层：消息时间与日期分隔 | 2026-07-20 |
| P-25 | 每条消息旁该有头像 | 2026-07-20 |
| P-26 | 浮窗：发送按钮原本在窗口底下 19px——根本点不到 | 2026-07-20 |
| P-27 | 采纳/忽略一个提议之后，那条提议凭空消失 | 2026-07-20 |
| P-28 | 采纳之后「她做了什么」看不到 | 2026-07-20 |
| P-29 | §11.4 的「真实 Provider 的 36/36 未复跑」今天复跑了，全过 | 2026-07-20 |
| P-30 | §11.7「真实 ASR 听写」：第一次有真读数 | 2026-07-20（机器半） |
| P-31 | 「我们之间的约定」Core 早有、壳上全无 | 2026-07-20 |
| P-32 | 「把她当成一个真实的人来设计」：界面不再替她说话 | 2026-07-20 |
| P-33 | 「她的心里话」：有表、有决定，**没有人** | 2026-07-20 |
| P-34 | 「她记着的那句，现在说给你听」——卡里的名字得是真的 | 2026-07-20 |
| P-35 | P-06 的原生那一半：第一次有真机读数（并量出一个真缺陷） | 2026-07-20 |
| P-36 | 浮窗剩下两项原生行为：穿透与拖动，一次量完 | 2026-07-20 |
| P-37 | 把探针固化成「原生自检」：一条命令复测原生层 | 2026-07-20 |
| P-38 | 她的半截稿也进她的抽屉——她的内心生活不再稀薄 | 2026-07-20 |
| P-39 | 私密空间会广播——两个窗口对同一件事的答案必须一样 | 2026-07-20 |
| P-40 | 「她有一句想跟你说」：规格 §6 的「自我分享」那一半 | 2026-07-20 |
| P-42 | 她的半截稿也要能被忘掉——抄本与来源之间缺一条链接 | 2026-07-20 |
| P-43 | 让遮蔽看得见——读不出来的那句，不能是一行空白 | 2026-07-20 |
| P-44 | 她提的那句，不能是一段没写完的稿子 | 2026-07-20 |
| P-45 | 把这条链放到真浏览器里：先量到「哪一步够不着」 | 2026-07-20 |
| P-46 | 那条链接，在「她自己的一个真步骤」上被验到了 | 2026-07-20 |
| P-47 | 那条链在真浏览器里跑通了 | 2026-07-20 |
| P-48 | 最后一段也跑通了：她主动开口 → 你接受 → 她说出口 | 2026-07-20 |
| P-49 | 「她的世界」能长出来的那一半：她现在在忙这些 | 2026-07-20 |
| P-50 | 她的好奇心终于有了真的来源 | 2026-07-20 |
| P-51 | 「她想知道的事」成了真的清单 | 2026-07-20 |
| P-52 | 「她想知道的事」在真浏览器里被看见了 | 2026-07-20 |
| P-53 | 把原生自检挂进打包流程——**没挂成**，如实记一笔（**它的原因写错了**，见 P-54） | 2026-07-21 |
| P-54 | 原生自检**真的跑起来了**：探针换成 Python+ctypes（不需要编译器），16 项全过，**挂进打包流程** | 2026-07-21 |
| P-55 | 应用把 **Windows 组件**（输入法）写进了**安装目录**——工作目录定到数据根之后，安装目录干净了 | 2026-07-21 |
| P-56 | 「她还没写完的」：**创作冲动**只从她自己的半截稿里长出来；顺带修掉一条**从来没有跑完过**的浏览器旅程 | 2026-07-21 |
| P-57 | 一条消息的时间**只能有一个来源**：Core 把它自己那一行的 created_at 带出来，壳不再自己盖到达时刻的章 | 2026-07-21 |
| P-58 | 共同项目的**一条时间线**：取舍／未决问题／分歧按行自己的时间排成一条线，「为什么在做这件事」终于有顺序了 | 2026-07-21 |
| P-59 | 「窗口跟不跟手」：**把那句猜测换成读数**——光标是动的、平台是接受的，连平台自己那条消息也不跟，所以机器量不到它 | 2026-07-21 |
| P-60 | **她可以不保留**：用户能关掉她的私密空间（§11 的验收一直没人做）——关掉之后她不再记新的，也没有任何东西再用它 | 2026-07-21 |
| P-61 | **被打断的那一步可以再跑一次**：Core 的 retry 早就有了，壳上却没有入口（§17 的验收是半截的：机器能、人不能） | 2026-07-21 |
| P-62 | **放弃一条目标要写原因**：Core 的 abandoned 早就有了（原因必需、终态冻结、读面带原因），壳上却没有入口 | 2026-07-21 |
| P-63 | **她的抽屉可以被清空**：首版要的「查看/**删除**入口」缺了删除那一半——现在能删掉她的一件心事（说出口的删不掉） | 2026-07-21 |
| P-64 | **她哪一步在等你回话**：那张「她在忙这些」的卡上，等用户的那一步现在写着「等你回话」 | 2026-07-21 |
| P-65 | **「记住这个梗」记下来了却谁也看不见**：共同文化的第一半——现在看得见、收得起（她还没用过，所以不写「我们的」） | 2026-07-21 |
| P-66 | **梗真的进到对话里**：提示带着它、她用了就算「我们的」——共同文化的第一半补完 | 2026-07-21 |
| P-67 | **共同项目里你也能提一条取舍／问一个问题**：「双方轮流贡献」以前只有一轮——现在有你那一轮 | 2026-07-21 |
| P-68 | **你记下的里程碑，她接得到**：landmark 早就存得下、IPC 也有，但没人把它接进提示——记下来的那件事只是一行没人读的表 | 2026-07-21 |
| P-69 | **「你们一起经历过的事」在壳上了**：那张卡能列、也能记一条——空的时候它不消失（那正是记第一条的地方） | 2026-07-21 |
| P-70 | **你拿回来的那件事，她也不能再提**：那张卡只进不出——记错的一行没有路可以拿回来；现在能收起来了，行没了提示里也就没了 | 2026-07-21 |
| P-71 | **你们定过的那件事，她会问**（问，不是怪）：仪式一直没有人排班、也没有人问过——现在它有时刻、会被问到、而那一行不责备 | 2026-07-21 |
| P-72 | **跳过、放下、继续**：壳上的仪式那一半——「这次跳过」不是失败、「先不做了」她就不问了；顺带修掉壳里三个自己喂自己的读循环 | 2026-07-21 |
| P-73 | **手机上先说话**：对话区上面那列卡把聊天挤没了（输入区掉出窗口）——现在那列卡有上限、自己滚，聊天拿走剩下的；移动端那道红着的门**变绿了** | 2026-07-21 |
| P-74 | **她知道你不在的那几天**：缺席从来没有被记下来（那张表在、没人调）——现在跑一段就是一段，两段之间的空隙就是缺席，重逢时她只说一句 | 2026-07-21 |
| P-75 | **定错了可以改**：仪式的名字、周期、时刻都能改（§8 的第三样），壳上也有那个「改」——而且定的时候就能说几点 | 2026-07-21 |
| P-76 | **重逢那一句按长短变**：§6 的第三档（很长 → 不倾倒积压，先恢复共同语境）之前没有做——缺席两周时她照样把积压推给你 | 2026-07-21 |
| P-77 | **另一种缺席**：你走了但 app 一直在（桌面端那个常开的 app 恰好就是这样）——现在量的是你们多久没说话 | 2026-07-21 |
| P-78 | **验数**：P-77 那条每轮的查询用整套 perf 门量过了——36/36 通过、零 gating failure | 2026-07-21 |
| P-79 | **让冻结门验的是当前的 Core**：那个 exe 比源码旧了 15.3 小时——重冻之后 FROZEN_CURRENT、FROZEN_SMOKE_OK（真的起得来、带着自己的库、鉴权第一） | 2026-07-21 |
| P-80 | **崩溃时还在跑的那一步，不该永远卡着**：死在一个 step 中间的 attempt 永远停在 running，那一步再也重试不了——现在开机就把它收成 interrupted（不是 succeeded，不补造进度） | 2026-07-21 |
| P-81 | **手机上，那些卡不再挤着聊天**：它们退出布局、聊天整块是自己的；要的时候一个手势叫出来，浮在上面而不是把聊天挤小 | 2026-07-21 |
| P-82 | **仪式的时刻要看得见**：卡上只写日期，所以没人看得出「每天九点」还准不准——现在写的是当地的时间 | 2026-07-21 |
| P-83 | **两个仪式要分得清**：卡上没写多久来一次，于是「每天早安」和「每周复盘」长得一模一样 | 2026-07-21 |
| P-84 | **周期不许被悄悄改成「每天」**：不认识的周期现在被 Core 拒绝（而不是按每天算），卡上也照实写它自己 | 2026-07-21 |
| P-85 | **「每天九点」保住当地那个钟点**：那条链以前是按 UTC 加一天的，夏令时／换时区就漂了——现在下一个时刻是同一个当地钟点 | 2026-07-21 |
| P-86 | **「每天九点」要跟着人走**：那条链以前锚在**机器当时的时区**上——人换了时区，九点的承诺就落到当地二十点；现在**承诺写在 stamp 里**、**按承诺排下一次**，另有一个**公开的重新锚定** | 2026-10-21 |
| P-87 | **机器换了时区或钟，人不能被算成离开**：恢复流程第 2/3 步以前**是空的**——现在**开机认得出换过时区**（**跨重启也认得** ✓）、**重新锚定那条链** ✓、**把日历重新归档** ✓、**旧 stamp 归一** ✓，而**缺席按 UTC 量** ✓，所以**换时区不拉长缺席** ✓ | 2026-10-21 |
| P-88 | **机器到底存了多少，增长多快**：retention §4 的那套读数**以前一个都没有**——现在**占用是真实的字节** ✓、**增长是量出来的** ✓（**预测是区间** ✓）、**哪些能安全清** ✓（**预览与动作同一个数字** ✓），而且**量不到的格子写明为什么** ✓ | 2026-10-21 |
| P-89 | **设置页把真实的那几个数摆出来**：占用按类别 ✓、每天多少行 ✓、**一年／五年的区间** ✓、**哪些能安全清** ✓，**量不到的那几格照样摆出来并写明为什么** ✓ | 2026-10-21 |
| P-90 | **派生节点的比例有没有漂**：§15 那条「**不会指数级增长**」以前**没有一件能验**——现在增长读数里多了一块**形状** ✓（**派生节点／事件**这个比值 ✓，**窗口前一半对后一半** ✓），**没变／在涨／看不出来** ✓ | 2026-10-21 |
| P-91 | **保存的语音占多少分钟**：§4 那格 `saved_audio_minutes` 以前**是空的** ✓——现在**从 WAV 头里读出来** ✓（**量出来的** ✓），**读不回来的报成读不到几件** ✓，**不当成零分钟** ✓ | 2026-10-21 |
| P-92 | **磁盘满了也不能留下悬空的引用**：§15 最后一条验收以前**没有一件能验** ✓——现在**写失败没有 assets 行** ✓、**不留半个文件** ✓、**磁盘还剩多少也摆出来** ✓（**会不会满** ✓），而**那句话照样送到** ✓ | 2026-10-22 |
| P-93 | **保留策略可以自己设，而且预览不许说谎**：策略以前**只有改代码能改** ✓——现在**读得到** ✓、**改得了** ✓（**写的就是清理下一次要读的那一行** ✓）；顺带修掉**预览在说谎** ✓（**只看不清的那一条** ✓ 以前**报了一个假的「会清掉几行」** ✓） | 2026-10-22 |
| P-94 | **五年的形状到底平不平**：§15 第一条「**不会指数级增长**」以前**没有一件能验** ✓——现在有一条**真实写路径**跑满五年 ✓（**1,826 天** ✓、**10,956 件事** ✓、**派生行 34,924** ✓），**每事件派生行数**逐 epoch 报出来 ✓（**3.117 → 3.267** ✓，**没有抬升** ✓，**max/min 1.059** ✓）；顺带把**归纳路径**的读数摆出来 ✓（**它没有冷却、没有幂等键** ✓——**同一条洞见会被反复重写** ✓——而**这条命令今天没有人自动调** ✓） | 2026-10-22 |
| P-97 | **同一条洞见不该被一遍遍重写**：归纳路径以前**没有幂等键** ✓（**每次调用都新写一行** ✓）——P-94 量到的是 **23,631 行** ✓（**就二十来条洞见** ✓，**占派生层 67%** ✓）；现在**uuid5 键** ✓（**predicate + 来源集哈希** ✓），**洞见少 12 倍** ✓，**形状的结论没变** ✓ | 2026-10-22 |
| P-95 | **容量读数不许写，也不许说错**：**真数据一上来就露了三个洞** ✓——**读数会写** ✗（**只读的数据库上直接报错** ✗）、**保留清理会把启动搞挂** ✗、**那个区间是破的** ✗（**平均比高分位还大** ✗）；现在**读数只读** ✓、**清理有护栏** ✓、**区间是一个量的三个分位** ✓ | 2026-10-22 |

**仍开（8 项）**——谁来做、卡在哪：

| 项 | 一句话 | 卡在哪 | 谁 |
| --- | --- | --- | --- |
| P-06 | 前端只验了 web 路径：真机窗口、浮窗、打包产物 | 原生那半已有真机读数（P-35/P-36/P-37），**「拖动跟手」那一格要人用手拖一次**（P-59 把「为什么机器量不到」换成了读数） | **你** |
| P-09 | 共享工作树里存在第二个写入者 | 提交边界靠人工避让 | 协作约定 |
| P-10 | 干净机 / 签名 / 真模型 / 30–90 天仿真（§11.10） | 需要一台干净的机器与签名证书 | **你/机器** |
| P-11 | D4 原生实测 N1–N9 / A1–A5 | 清单已写好，执行要真机 | **你** |
| P-12 | 本机沙箱的「按进程写入拒绝」机制未定位 | 根因已定为沙箱，但机制本身没查 | 工具链 |
| P-13 | 真实 ASR/TTS、真 viseme、真机目视 | ASR 机器半已闭（P-30），**真人麦克风音频与口型**仍未测 | **你** |
| P-14 | 跨 Windows 用户/跨机的 DPAPI 不可用情形从未真实构造 | 需要另一台机器或另一个账号 | **你** |
| P-15 | M2 那层纵深防御独立不可观测 | 不声称已验证、也不声称多余 | 工具链 |
| P-98 | **那个 provider A/B 其实从来没真的跑过**：注册表**没带 `--provider`** ✓ → 脚本走**离线那条臂** ✓ → **报红但看着像指标问题** ✓；而且它**量的是一个人不会看到的提示词** ✓（**没有她自己的生活** ✓）——现在**真的连了网关** ✓、**走真实回合** ✓、**预算与节奏都到位** ✓ | 2026-10-22 |
| P-99 | **输出约束放到最后，反面教材写进风格，标记不许漏给人看**：**输出约束** ✓（人格标尺写着**放在最后** ✓）**引擎里根本没有** ✓；**反面教材** ✓（README 的「**太像客服**」修法 ✓）**也没有** ✓；而**她没有屏幕外头的生活**这条**只在数据里** ✓——于是**模型自己编了一个** ✓（「刚刷完手机」 ✓）。现在**都进了提示词** ✓，**围栏的词表也跟着长** ✓ | 2026-10-22 |
| P-93 | **她先开口**：人格标尺里那份**主动消息库** ✓（**24 条** ✓、**15 种触发** ✓）**此前没有任何地方读它** ✓——于是**用户不问她就不说** ✓，**那就是个助手** ✓；现在语料**进了引擎** ✓（**声明的表** ✓，**测试盯着它不许和标尺走偏** ✓）、**挑法** ✓（**阶段** ✓、**钟点** ✓、**一天 5 条** ✓、**冷却 45 分钟** ✓，**都是标尺写的** ✓），**第一次见面她自我介绍** ✓ | 2026-10-22 |
| P-94 | **人格标尺的那十条硬规矩，要能量**：标尺说「**违反任意一条，人设就塌**」 ✓，而引擎里**只有一张黑名单** ✓——**抓不住**「**避开所有禁句但读着还是客服**」 ✓ 的回复 ✓；现在**每一条规矩变成一个回复里不许有的词** ✓、**表情符号也拦** ✓，而「**自己那条日常**」 ✓ **不再解释自己的机制** ✓（**真的跑里她答过「我又没身体」** ✓） | 2026-10-22 |
| P-95（人格那一列） | **她注意到时间**：主动消息库写着 **WHEN** ✓（`when` 窗口 ✓、`time_of_day` 档 ✓），P-93 只搬了 **WHAT** ✓——于是 **15 种触发只有 2 种能响** ✓，**开机之后她再不主动开口** ✗。现在 **clock.late** ✓ / **idle.long** ✓ / **relationship.neglect** ✓ 三条接上常开的存在泵 ✓（**自主开关默认关也照样说** ✓）、**一次情节一句** ✓（**跨午夜同一晚** ✓、**一次缺席一句** ✓）、**额度与冷却跨两个入口共用** ✓ | 2026-10-22 |
| P-96（人格那一列） | **十条硬规矩，每一条都要有生成侧的落点**：标尺说「违反任意一条，人设就塌」 ✓，引擎只覆盖**四条半** ✓——规矩 3/4/9/10 **只有事后黑名单** ✓、规矩 5（**允许留白**）**连黑名单也没有** ✓；而 P-94 自己写着「**词表抓不住形状**」 ✓。现在六条形状规矩进了**可丢的那一半** ✓（**不进静态人格** ✓）、**输出约束挪到那一段的最后** ✓（标尺那句从文档变成事实 ✓）、**四条件契约可证伪** ✓（**拆掉任意一条 marker 就红** ✓） | 2026-10-22 |
| P-97（人格那一列） | **她的情绪要进到话里**：标尺的「你现在的状态」要**情绪** ✓，引擎里只有**精力** ✓ 与**她自己的生活** ✓——`mood_state` 的 valence/arousal **早就在** ✓（**喂了 TTS 与 IPC** ✓），**就是没进话** ✗；而 `committer.snapshot` 的框还写着「下方…**情绪**…」✓——**它点名的那份情绪不在提示词里** ✗。现在有了一行**倾向词** ✓（**中性不加** ✓、**过期 12 小时不加** ✓、**坏行不加** ✓）、**排在用户事实之下** ✓（priority 44 ✓），**离线 seeded case 量到它真的进了真回合的提示词** ✓ | 2026-10-22 |
| P-100（人格那一列） | **A/B 的读数要诚实**：provider 臂此前只有**一张禁句子串表** ✓——**表情** ✓、**身体围栏** ✓、**形状** ✓ 一项都没量 ✗，于是「**0 个表情**」 ✓ **不可复现** ✗（盲评产物里有一个 👏 ✓）；`manual_review_required` **写死 cases×profiles** ✗；**一个失败轮次** ✓ 就在请求花完之后 **KeyError** ✗。现在 provider 臂**复用离线同一套 reply-dependent 检查** ✓（**契约型两项不进读数** ✓）、**表情单独计数** ✓、**人工复核是数出来的** ✓、**缺回复跳过** ✓，`evaluator_version` 1→2 ✓ | 2026-10-22 |
| P-101（人格那一列） | **短回复的上限要跟风格契约一致**：P-100 的新读数抓到**形状 0.5** ✓，回看产物——那 **4 条恰好都是 3 段** ✓（**PERS-01 / PERS-09 × 两臂** ✓）；而**一段就是一条消息** ✓、风格写着「**1~3 条短消息**」 ✓——**旧检查器比它量的内容更严（≤2 段）** ✗。现在**归一到 ≤3** ✓（**依据是已发货的内容契约** ✓，**不是为了好看放水** ✓），并加一条**从风格文本读出上限**的防漂移测试 ✓（**改句子不改检查器 → 红** ✓） | 2026-10-22 |
| P-102（人格那一列） | **盲评表要收得回来**：表**已经生成** ✓ 但**每张都空着** ✓、揭盲区**全是占位** ✗——composer**打乱顺序却从不落盘** ✗，评审人**无法把变体对回 profile** ✗；而两臂**静态人格逐字相同** ✓，差别只在**可丢的** output_rules ✓，**紧窗口下两臂提示词一样** ✓——「没差别」会是**窗口的结论** ✗。现在**揭盲落盘** ✓（mapping 在表旁边 ✓、表里不印答案 ✓）、**同种子重放** ✓、**表头从注册表算两臂差量** ✓、**provider 臂记录每回合 system prompt 的在场布尔** ✓（**正文不出进程** ✓） | 2026-10-22 |
| P-103（人格那一列） | **她得知道现在几点**：标尺的「时间上下文」写着**每轮**要有时钟 + 星期几 ✓，引擎里**两样都没有** ✗（审计 G-10 ✓）——她分不清 23:40 和 09:00 ✓，而**主动消息语料反而知道钟点** ✓。现在 `time.context` 贡献者每轮给**当地钟点 + 星期几** ✓（**机器本地时区** ✓、**没有钟就安静** ✓、**不声称身体/诊状态** ✓）、**priority 43** ✓（**事实之下、情绪线之上** ✓）、**紧窗口可丢** ✓ | 2026-10-22 |
| P-104（人格那一列） | **她记得你们认识多久、一起做成过什么**：标尺的三个可数指标 ✓（有效互动轮次 + 相处天数 + 共同完成事项数 ✓）引擎里**两个半没有实现** ✗（审计 G-03 ✓）——阶段只看 trust/familiarity ✓，普通聊一千轮不动 ✓。现在三个数从**已有行**读 ✓（完成用户消息 ✓ / 第一条消息以来的整天数 ✓ / **status=done** 的共同项目 ✓，parked 与 paused 都不算 ✓）、一句话进提示词 ✓（**新装安静** ✓、零项省略 ✓、priority 60 **在事实之下** ✓）；**阶段阈值没动** ✓（§92 ✓），**反向与称呼仍开** ✓ | 2026-10-22 |
| P-105（人格那一列） | **关系会往回走**：标尺说「**反向也要能发生**」 ✓，引擎只有显式信号 ✓——**一个人只是不再回来，信任与熟悉度一直冻着** ✗（审计 G-03 另一半 ✓）。现在**沉默也是一条信号** ✓：宽限 3 天 ✓、按天扣信任 -0.01 / 熟悉 -0.005 ✓、**一次缺席上限 0.15 / 0.10** ✓、记 `kind='absence'` 事件 ✓；**回来的第一句扣一次、第二句不再扣** ✓；**阶段真的会降**（挚友 → 朋友 ✓）；「说出来」仍归语料 `rel.cold_shoulder` ✓ | 2026-10-22 |
| P-106（人格那一列） | **称呼会随关系阶段变**：标尺阶段表有**称呼**列 ✓（陌生 → 你 / 熟悉 → 昵称 / 好友 → 偶尔尾音 / 亲密 → 自定义 ✓），引擎只有**一句与阶段无关**的称呼说明 ✗（审计 G-03 ✓）。现在四个阶段各一句**分寸** ✓（`STAGE_ADDRESS_MANNER` ✓，**同一个 relationship_stage** ✓）、**可丢** ✓（priority 46 在事实之下 ✓）、**名字仍是静态事实不重复** ✓；**自定义称呼与主动性按阶段仍未做** ✓ | 2026-10-22 |
| P-107（人格那一列） | **主动性的上限会随关系阶段变**：标尺的主动性列 ✓（陌生 极少 / 熟悉 1–2 / 好友 3–5 / 亲密 更高 ✓）vs 引擎**全阶段同一个日上限 5** ✗。两份声明打架（预算 vs 关系）——**预算当硬上限赢** ✓，阶段只往下压 ✓：**新识 1 / 朋友 2 / 挚友 4 / 默契 5** ✓、未知退回 5 ✓、两个入口都接上 ✓；**冷却与钟点窗口照旧在它下面** ✓ | 2026-10-22 |
| P-108（人格那一列） | **两个名字骗人的指标**：`coverage_accuracy` 查的是**数据集自己的 user_text** ✓（回复不参与 ✓、**恒 1.0** ✗）；`emotion_acknowledgement` 读的是**全局风格契约** ✓（**每条回复都 pass** ✓，空回复也 pass ✗）——**两个常数冒充判词** ✓（审计 G-08 ✓）。现在 **coverage 指标整个删掉** ✓（检查留着当自查 ✓）、**情绪降级为一次性契约** ✓（`persona.style_contract` + 布尔 `style_contract_ok` ✓），注册表 / 解析器 / 诊断 / 数据集 / 测试一起改 ✓，**spec v2→v3、evaluator 1→2** ✓ | 2026-10-22 |
| P-109（人格那一列） | **慢的时候，她会说一句「等一下」**：标尺说「**回得慢会说明原因**」 ✓，作息/忙时那一半在 human-pacing 里 ✓——**回合内慢首 token 没有任何语义** ✗（审计 G-02 ✓）：界面只有同一行「正在输入…」 ✓。现在**首 token 超过 10 秒**（可配 ✓）就发一条 **`conversation.typing` 状态行** ✓（**语料 `self.busy` 那句** ✓、**首字节到即撤销** ✓、**不建消息行** ✓、**历史/装配/增长都不受影响** ✓），协议 + 壳那行灰字都接上 ✓，**e2e ui 16 步 / memory 13 步全过** ✓ | 2026-10-22 |
| P-110（人格那一列） | **日记的 Core 半边**：标尺有整份日记样例 ✓（**三条硬要求** ✓、格式 day/stage/mood/activity/anchors ✓）、预算「一天一篇」 ✓，引擎**零实现** ✗（审计 G-09 ✓）。现在有 **`diary_entries`** ✓（**UNIQUE(day) 就是预算** ✓，迁移 0055 ✓、单一 DDL 源 ✓、ADR §5 同步 ✓）、`DiaryStore`/`DiaryWriter` ✓（**只从已有行取材** ✓、**离线/空日/已有当天都不写** ✓、**失败不抛** ✓、一次请求无工具 60s/800token ✓）、**`diary.today`/`diary.recent` IPC** ✓ 与 `diary.state` 事件 ✓，挂在自主心跳上 ✓；**壳面板与真模型成稿仍未做** ✓ | 2026-10-22 |
| P-111（人格那一列） | **日记的主窗口那一面**：产品规格说主窗口包含日记 ✓，P-110 把 Core 半边做完 ✓，壳里**一个字节都没有** ✗（审计 G-09 剩下的那半 ✓）。现在是聊天列里一张**默认折着**的「她的日记」卡片 ✓：**今天一篇 + 以前的列表** ✓（照存储渲染 ✓，头部四标签与锚点 ✓）、**空日如实说「她还没写过」** ✓（不是 spinner、不编页 ✓）、**连上读一次 + 只认 `diary.state` 广播** ✓；**e2e 第 17 步**在真 Core 上验证两条命令为空、卡片说真话 ✓ | 2026-10-22 |
| P-112（人格那一列） | **真模型日记的第一批读数**：P-110 只有假模型 ✓，标尺说味道只能人看 ✓。新脚本 `diary_preview.py`（**临时库、不碰用户数据** ✓）用真网关 **`agnes-3.0-flash`** 写了 **6 篇**（改前/改后各 3 ✓）。**读数一**：上限 800 被**思考链全吃**（`reasoning_tokens 800` ✓、正文 0 ✓、**两篇写不出来** ✗）→ 上限 **2000** ✓、锚点改 **14 字+省略号** ✓；**读数二**：三篇都**断在半个词** ✗（模型把「写到一半就停」字面执行 ✓）→ prompt 加「**大多数句子要写完，不要停在半个词上**」 ✓；**读数三**：三篇全文都像人写的 ✓（具体细节/主观偏见/没说完 ✓，其中一篇收完整 ✓）——**「像不像她」仍然归人看** ✓ | 2026-10-23 |
| P-113（人格那一列） | **关系会随相处长大**：标尺说阶段由**三个可数指标**推进 ✓；P-104 只让数可读 ✓，推导仍只看两个浮点数 ✗——**普通聊天一千轮 familiarity 停在 0.1，永远「朋友」** ✗（审计 G-03 ✓）。现在**每个普通回合 +0.0005** ✓、**天数/轮次/共同完成抬熟悉度天花板** ✓（底 0.10 + 三维各封顶 0.20、总 0.90 ✓），**trust 一个字不动** ✓（1000 轮也到不了「挚友」✓）；没有新表/迁移 ✓；**「自定义称呼」仍开** ✗ | 2026-10-23 |
| P-114（人格那一列） | **她先开口时，说得出来为什么**：审计 G-11 说「她为什么说这句」是**像人和推送的分界** ✓，可 trigger **只活在选择器里** ✗——用户看到凭空一句、刷新后连 trigger 都没了 ✗。现在有**15 条声明的理由** ✓（**双向契约**：语料 trigger ↔ 理由表 ✓）、**理由进消息行** ✓（迁移 0056，刷新后仍在 ✓、广播/载荷都带 ✓）、**壳在气泡下显示「她先开口：…」** ✓（只有主动消息 ✓）；**四要素的另外三个与 `llm_rewrite` 仍未做** ✗ | 2026-10-23 |
| P-115（人格那一列） | **三处"说的和做的不一样"**：**G-12 死槽** ✓（`working` 永不渲染、`extra_state` 零调用者 → **删掉** ✓ + 表驱动测试 ✓）；**G-11 的 80%** ✓（零调用者、且产品规格说「不强制 80% 原样抽句」→ **常数删除** ✓）；**idle.poke 报「四十分钟」** ✓（窗口 45 分钟–12 小时 → 句子改成不报数 ✓、标尺同步 ✓、测试禁止 idle 报数 ✓）；**日记堵心跳** ✓（实测 20 秒 → 挪成**单飞后台 task** ✓，仍由心跳启动、仍一天一篇 ✓） | 2026-10-23 |
| P-116（人格那一列） | **她先开口的理由，可以是一件真事**：P-115 量到 **10/15 个 trigger 没有候选来源** ✗，产品规格:128 要求候选来自真实来源 ✓。现在接上两个：**纪念日** ✓（人记下的 landmark、月日相同、**一年一次** ✓）与**到期的约定** ✓（agenda 的 open intention，**3 天宽限** ✓，更老交给 sweep ✓）；候选**只在沉默 ≥ 30 分钟后**考虑 ✓，走**同一套阶段/日上限/冷却** ✓，**优先于钟点/冷落** ✓；消息自带 P-114 的理由行 ✓；**其余 8 个来源仍没有输入** ✗、**llm_rewrite 仍无消费者** ✗ | 2026-10-23 |
| P-117（人格那一列） | **她先开口的那句话，现在会按此刻改一改**：`llm_rewrite` 8 条 True ✓ 但**零消费者** ✗，且全在不可达 trigger 上 ✗（G-11 ✓）；P-116 让其中 2 条可达 ✓。现在**只改语气、保持原意**（**40 字上限** ✓、原句+理由+时间 ✓、一次请求无工具 300 token/20s ✓），**失败（无模型/离线/异常/空/换行/超长）一律回退原文** ✓ 且 **`initiative_rewritten` 标记不静默** ✓；**开机那条仍是原文**（全是 False ✓，不拖启动 ✓）；成本就在原日上限里 ✓。**改写像不像她还没人读过** ✗ | 2026-10-23 |
| P-118（人格那一列） | **她自己的念头也能让她先开口**（候选来源 3/10）：`life.reflection` 的语料是**通用三句** ✓（不宣称内容 ✓），此前**无来源** ✗。现在来源是**她自己记下的 reflection** ✓（active、**非 provisional**、**3 天内** ✓，**一条只提一次** ✓）；**不把私下原文倒进聊天** ✓——只示意"我在想一件事" ✓，你问了她才在下一轮说 ✓；**排序**：纪念日 > 约定 > 念头 ✓；`list_active` 补了 `created_at` ✓；**仍剩 7 个来源没有输入** ✗ | 2026-10-23 |
| P-119（人格那一列） | **称呼可以由人自己设定**（G-03 的最后一块）：标尺说「亲密 → 自定义」 ✓，可**设置里没有入口** ✗——自定义只在某次聊天恰好说过时存在 ✗。现在有 **`relationship.call_name.get/set`** ✓（写**和聊天同一种 name 事实** ✓、带 `user_setting` 证据 ✓，**不是第二份状态** ✓；读到的是**和提示词同一个解析器** ✓，因此**聊天里的纠正仍会覆盖** ✓）+ 壳的「她怎么叫你」卡片 ✓ + **e2e 第 18 步**（真浏览器填入→Core 解析器读回 ✓）。**G-03 全部落地** ✓ | 2026-10-23 |
| P-120（人格那一列） | **你回来了，她先认一句**（来源 4/10）：`presence.return` 有两条语料 ✓（15–60 分钟 / 120+ ✓），**没有任何入口** ✗。现在**回合触发** ✓——沉默 **15 分钟到 24 小时**后的第一条消息，她**在回复之前**认一句 ✓（顺序「你回来了」→「她：你走了好几个小时」→「她：答话」 ✓），**一天一次** ✓、**同一本日预算/冷却** ✓、**带理由行** ✓；≥24 小时不问候（那句话会假 ✓，交降温 ✓）；**剩 6 个来源没有输入** ✗ | 2026-10-23 |
| P-121（人格那一列） | **她记着的问题，能在聊天里说出来**：P-51 让她把「我还想知道：…」写进自己的阅读笔记 ✓，可**聊天提示词里没有这一行** ✗——问「你上次想知道什么」她答不出来 ✗。现在有 **`inner.questions`** 贡献者 ✓（**最多两条** ✓、**没有就完全安静** ✓、**带"不要编答案"** ✓），注册成 **droppable、priority 39（用户事实之下）** ✓、接进 controller ✓；**没有新的主动来源** ✗（`memory.recall_pending` 仍未做 ✓，用户向的那句语料**仍然不会被说** ✓） | 2026-10-23 |
| P-122（人格那一列） | **真模型闲聊读数（8 轮 × 2 次）**：结构与规则已齐 ✓，但"像人"只能人看 ✓。真网关（`agnes-3.0-flash`）跑同一段日常闲聊 ✓，**改前**抓到三种已被标尺禁止的形状：**报时** ✓、**声称身体**（"刚睡醒" ✓）、**解释机制**（"我又不是摄像头" ✓）、**编造看见对方**（"顶着黑眼圈" ✓）；**只改一条**——把三种形状写进**反面教材** ✓（**133/200 tokens** ✓）。**改后**干净了一点 ✓（开场不评判 ✓、"刚睡醒"变"刚翻完前几轮的话" ✓、摄像头没了 ✓），**但没解决** ✓：时间仍被念/推 ✓、编造对方位置与叮嘱 ✓、机制解释仍在（"我看不见你" ✓）、第 3 轮答得薄 ✓。**建议**：换更强网关判别 ✓、时间只给时间段 ✓、运行时软过滤**不推荐先做** ✓ | 2026-10-23 |

## 0.1 取证边界

- 本文只做**汇总**：读 git、读文档、读 Lead 留在 `dist/` 的后台日志。**没有**运行 pytest / ruff / `pnpm build` / `cargo test` / 任何 e2e。
- 每条结论都能回到来源；看不到的写「未确认」。数值读数分三类来源：① 切片文档（作者自报）② 独立验证者文档（明确不采信实现者）③ `dist/` 日志（Lead 的后台 job 输出）。
- 本轮唯一写入是本文件。没有 `git add`/`commit`/`checkout`，没有删除任何文件。

## 0.1 本轮 Lead 的复核更新（2026-10-19 13:2x–13:5x）

本节由 Lead 在汇总稿之后补写：只记录**本轮真实跑过**的读数与**本轮改动**，不改动 §1–§3 的转引结论。

- **P-00（P0，已修并经真启动复核，本轮最重要）**：`shell/src-tauri/src/lib.rs` 的 `run()` 里，`apply_webview_data_dir_override(&root)` 被一条**未还原的变异**替换成了 `// MUTATION: call removed`。`cargo test` 当时是 **52 passed / 1 failed**，唯一红的是
  `webview_data_dir_wiring_tests::run_actually_calls_the_webview_data_dir_override`——即 S4 复核时为「接线没人看」补的那条源码断言，这次真的替产品挡住了。恢复调用后 **53 passed / 0 failed**。
  同一文件还有一个**字面量 NUL 字节**（`"SoraVaultWatch<NUL>"`），导致编辑工具把 `lib.rs` 当二进制拒绝改写；已改为等价转义 `\u{0}`，文件 NUL 计数为 0。
  修复后真启动探针 `verify_shell_visibility.py` **SHELL_VISIBILITY_OK**：33/40 采样可见、0 个 `#32770`、1 个 webview 子进程、回退目录 254 个文件、override 行存在。
  详见 `source-mutation-left-in-worktree-20261019.md`；新增栅栏 `tests/test_source_hygiene.py`（3 项，含正对照）。
- **本轮真实读数**（同一棵工作树）：
  - `pnpm build`：**exit 0**，1996 modules，1.22s（`dist/lead-pnpm-build-20261019b.log`）；
  - `cargo test`（`shell/src-tauri`）：修复变异前 52/1，修复后 **53 passed / 0 failed**；
  - `uv run ruff check src ../tests scripts ../scripts`：**All checks passed**（先修掉 `verify_shell_visibility.py:159` 的 E501：把长行拆成 `fallback_file_count`）；
  - `uv run python scripts/doc_claims.py`：**DOC_CLAIMS_OK**；
  - `uv run python scripts/generate_protocol.py`：重生成后 `git status` 对 `packages/protocol` 无改动（**零漂移**）；
  - 全量 `pytest`：本轮后台重跑，读数见 §1.6（跑完回填；跑完之前不得称为绿）。
- **更正 §1.4 / P-09 的现场判断**：13:40 出现的 `source-mutation-left-in-worktree-20261019.md`、`tests/test_source_hygiene.py`，以及 `$null` / `core/uv-*.lock` 的消失，**都是本轮 Lead 自己做的**（清理垃圾 + 修复变异）。从 13:20 起**没有观察到第二个写入者的活动**；提交仍坚持显式路径，但理由是"历史上有过多会话共享树"，不是"此刻有人在并发写"。
- **提交分组据此收敛为 4 个提交**（A 独立；D、E 并入 B；C 独立；F 文档），见 §5。

## 1. 基线

### 1.1 分支与 HEAD

- 分支 `refactor/arch-alignment`，HEAD `af9f2f0`（feat(core): 隐私库转换 S2b —— 引擎在解锁之后才建，暂存转换首次真的落盘（开关默认关））。
- `git log --oneline -15` 覆盖 2026-10-17–19；与本轮主题相关的**已提交**节点：
  - `af9f2f0` S2b；`2ced4c4` S2a（`assemble_runtime` + `CoreContextHolder`）；`b6d8e09` S1（`preflight_store`/`finish_store`）；
  - `887c4da` 桌面窗口什么都不显示的**文档**切片（WebView2 从未启动，壳把失败藏起来）；
  - `da59cdb` 网关/适配器错误值的 33 码 + 7 状态中文映射（壳侧文件仍在树上，见 1.2）；
  - `6f2bd46` 路线图与交接刷新 + 未提交工作树的提交计划（`commit-plan-20261019.md` 已入库）。
- 结论：**S1/S2a/S2b 与网关文案主体已提交；U1 实测、S3/S4、GUI 失败可见性、WebView2 回退、前端两片、red-suite 修复全部还在工作树**。

### 1.2 未提交（工作树）

`git diff --stat`：**30 files changed, 2783 insertions(+), 286 deletions(-)**。按主题分：

| 主题 | 文件（工作树） | 规模（行） |
| --- | --- | --- |
| sealed boot S3/S4（Core） | `core/src/sora/app.py`、`config.py`、`ipc/handlers/continuity.py`、`ipc/server.py` | 31 / 42 / 90 / 12 |
| sealed boot S3/S4（验证脚本） | `core/scripts/verify_sealed_boot.py`、`verify_vault_boot_matrix.py` | +19 / 35 |
| sealed boot S4（壳） | `shell/src/App.vue`、`components/VaultPanel.vue`、`composables/useCompanion.ts` | 138 / 33 / 115 |
| GUI 失败可见性 + WebView2 回退 | `shell/src-tauri/src/lib.rs`、`Cargo.toml` | **1696** / 1 |
| 前端性能/运行时 | `shell/src/avatar/cubismRenderer.ts`、`components/AvatarStage.vue`、`ChatPane.vue`、`InitiativesPanel.vue`、`PresenceScene.vue`、`ProviderConfig.vue`、`RecentActivityCard.vue`、`shell/index.html`、`shell/float.html`、`shell/vite.config.ts` | 81/35/15/48/9/23/9/11/11/8 |
| e2e | `shell/e2e/vault-privacy.e2e.mjs`（S4 重写 11→14 步）、`appearance.e2e.mjs` | 223 / 7 |
| 测试 | `tests/test_sealed_boot_s2b.py`、`test_vault_stage_conversion_ipc.py`、`test_vault_matrix_verifier_bookkeeping.py`、`test_reply_hold.py`、`test_core_context_contract.py` | 124/110/57/14/5 |
| 文档 | `docs/spec/sora-overall-plan.md`（+40）、`docs/compose/spec/handoff-20260922-perf-polish.md`（+27） | |

**两个「stat-dirty」文件**（`git status` 显示 modified，`git diff` 为空，无内容可提交）：
`core/src/sora/application/shared_project.py`、`core/src/sora/presence/agenda.py`。同一现象已记在 `docs/compose/spec/commit-plan-20261019.md` §3。

### 1.3 未跟踪（20 项，截至 13:35）

- 脚本 3：`core/scripts/probe_sealed_window.py`（U1 探针）、`core/scripts/verify_shell_visibility.py`（真启动可见性，184 行，**零引用**）、`shell/e2e/sealed-window.probe.mjs`；
- 启动辅助 2：`run-app-sandbox-safe.ps1`（把 `LOCALAPPDATA` 指到仓库内可写副本）、`run-app-current-core.ps1`（用当前源码的 Core 覆盖陈旧冻结包）；
- 壳源码 2：`shell/src/avatar/cubismCore.ts`（Live2D 全局脚本的唯一加载点）、`shell/src/lib/coreErrorText.ts`（26 码 → 中文）；
- 测试 1：`tests/test_core_error_text_covers_codes.py`；
- 文档 12：`docs/compose/spec/` 下的 `core-error-text-at-the-shell-boundary-20261018.md`、`frontend-perf-slice-20261019.md`、`frontend-runtime-slice-20261019.md`、`gui-failure-baseline-20261019.md`、`gui-failure-not-silent-20261019.md`、`gui-failure-verification-20261019.md`、`privacy-vault-conversion-design-20261019.md`、`red-suite-repair-after-sealed-window-20261019.md`、`sealed-window-s4-verification-20261019.md`、`sealed-window-u1-measured-20261019.md`、`webview-data-dir-fallback-20261019.md`、`webview-data-dir-verification-20261019.md`；
- 13:40 再复查时列表多出 2 项，**不是我创建的**：`docs/compose/spec/source-mutation-left-in-worktree-20261019.md`、`tests/test_source_hygiene.py`（见 1.4）；本文件自身也是未跟踪项。

### 1.4 并发写入者与垃圾文件（读到的现场）

- 13:22 第一次 `git status --short` 里有 `?? $null` 与 `?? core/uv-b2179e51a6f233ae.lock`；13:35 复查两者**已不在列表**（不是我删的——本轮只读）。
- `commit-plan-20261019.md` §0 记录过「HEAD 在核对过程中自己前进」「`shell/src` 下 8 个文件 15 分钟内被改」，结论是**工作树里有第二个写入者**，所以提交只能 `git add -- <显式路径>`。
- 本轮同样观察到文档在持续追加：`docs/spec/sora-overall-plan.md` 与 handoff 的最新增量（§6.188 / 11.6 U1 段）比 `commit-plan-20261019.md` 记录的版本多。
- **最直接的证据**：13:40 复查时未跟踪列表多出 `docs/compose/spec/source-mutation-left-in-worktree-20261019.md` 与 `tests/test_source_hygiene.py` —— 它们的主题（源码变异残留、源码卫生）与本文无关，是另一个写入者在核对窗口内新建的。

### 1.5 现有的验证读数（都是别人跑的，不是本轮）

| 门 | 最近读数 | 来源 | 备注 |
| --- | --- | --- | --- |
| 全量 pytest（修复前） | 2 failed / 3085 passed / 9 skipped，1031s | `dist/lead-pytest-1.log`（12:27） | 两条红见 P-05；与 `red-suite-repair-…` §0 的 3104 项 2 red 一致 |
| 全量 pytest（修复后） | **3087 passed / 9 skipped / 0 failed**，961s | `dist/lead-pytest-2.log`（12:47） | 与 `red-suite-repair-…` §4 自报一致 |
| 全量 pytest（当前重跑） | **未知**：日志只到 9% | `dist/lead-pytest-20261019b.log`（13:22 起） | 后台仍在跑；**不得当成绿** |
| ruff | 1 条 E501：`core/scripts/verify_shell_visibility.py:159`（102>100） | `dist/lead_ruff.txt`（13:11） | 该文件现在第 160 行是 `fallback_dir_files` 变量（58 字符），**修复在树上但没有修复后的 ruff 读数** |
| `pnpm build` | ✓ built（1.22s） | `dist/lead-pnpm-build-20261019b.log`（13:22:59） | 12:10 另有一次同样成功 |
| `e2e_ui` | 12 步 `UI_E2E_OK` | `dist/lead-e2e-ui.log`（12:53） | |
| `e2e_vault_privacy` | **14 步** `VAULT_PRIVACY_E2E_OK` | `dist/lead-e2e-vault-2.log`（12:49） | S4 重写后从 11 步升到 14 步 |
| `cargo test` | 44 passed（GUI 片）→ 52 → **53 passed** | `gui-failure-not-silent-…` §5、`webview-data-dir-fallback-…` §4/§5.1 | 仓库门禁 `shell_cargo_test.py` 报 `CARGO_TEST_OK` |
| 真 Core 端到端（sealed） | 8/8（S2b 片）→ S4 复验时同一脚本 **10/10** | `sealed-boot-s2b-conversion-lands-…` §4.1、`sealed-window-s4-verification-…` §6 | 含 `PLAINTEXT → ENCRYPTED`、`marker_left=False` |

### 1.6 本轮 Lead 补跑的读数（回填）

| 门 | 本轮读数 | 产物 |
| --- | --- | --- |
| ruff | **All checks passed**（ruff 0.16.8；修掉 E501 后） | 本轮终端输出 |
| pnpm build | **exit 0**，1996 modules，1.22s | `dist/lead-pnpm-build-20261019b.log` |
| cargo test | **53 passed / 0 failed**（恢复 `apply_webview_data_dir_override` 后） | `dist/lead-cargo-test-20261019c.log` |
| 真启动可见性 | **SHELL_VISIBILITY_OK**：两次 33/40、35/40 可见，0 弹窗、254 个回退文件 | `verify_shell_visibility.py` 本轮终端输出 |
| 转换崩溃窗口 | **CONVERSION_CRASH_WINDOWS_OK**：三窗口崩溃形状 + 恢复 + 可读；`perf_all --component vault` 3 成员全过，quick 11 步 | `conversion-crash-windows-measured-20261019.md` |
| 转换后服务（U5） | **CONVERTED_DB_SERVES_OK**：env-key 与 vault-key（便利库派生钥匙）两 case 各跑「转换 → 一轮 → 重启再一轮」；vault 组件 4 成员全过 | `converted-db-serves-vault-key-20261019.md` |
| WebView2 档案通知（P-07） | **真渲染**：appearance e2e 14 步（通知可见 + 可关闭）；ui 12 / vault 16+6 全过；cargo 55 passed | `webview-profile-notice-20261019.md` |
| e2e_vault_privacy | sealed **14 步** + legacy-deferred **6 步**，两个 OK 标记 | `dist/lead-e2e-vault-both-20261019d.log` |
| e2e_ui | **12 步 PASS**，`UI_E2E_OK` | `dist/lead-e2e-ui-20261019c.log` |
| e2e_appearance | **11 步 PASS**，`APPEARANCE_UI_E2E_OK` | `dist/lead-e2e-appearance-20261019c.log` |
| QQ 渠道（P-20） | **端到端打通（本地替身）**：真 Core + 适配器 + 网关 + 认领 + 对话轮 + REST 回复，ident intents=33554432、回复 61 字回到同一 openid；`perf_all --only qq-channel` **ok 2.8s / PERF_ALL_OK**。真实 QQ 收发仍需真人凭据 | `qq-channel-20261020.md` |
| 聊天气泡（P-18） | **按用户要求改成 QQ 真人聊天那种**：流式中的助手行不渲染（`visibleMessages` 过滤）、正文只在有内容时渲染、等待提示在**名称下面一行灰字**（`conversation-typing`）；失败原因现在也能带过刷新（`snapshot()` 带 run 错误）。e2e：model-failure 7 / ui 12 / memory 13 / appearance 14 全过 | `qq-style-chat-bubble-20261019.md` |
| 真机「没反应」（P-17） | **定位到根因**：库内 `runs.error=model_provider_timeout`、耗时 30.87 s、助手消息 0 字节；直接测量冷调用首块 13.28 s（30 s 超时）→ 30 s 太紧，且失败在 UI 上只剩空气泡 | 用户实测数据（`dist/sora-portable-2/test-data`）＋真实适配器调用复现 |
| 明文回滚归档（P-02） | **决定后实测**：`archive_exists: false`、`archive_header: MISSING`、目录 0 文件，同时 `converted_db: ENCRYPTED`、`recovery_boot_ready: true`、`marker_consumed: true`；VERDICT `NOT_A_PLAINTEXT_WHOLE_DB`（决定前同一探针：PLAINTEXT、1,015,808 B、237 表） | `probe_conversion_rollback_archive.py` 现场输出 |
| 钥匙来源冲突（U9） | **KEY_SOURCE_CONFLICT_MEASURED**：修前单把错钥匙 = 36 帧 `DatabaseError`、真启动 **112 行**无句子；修后 = `DatabaseKeyRejectedError`、启动 **4 行**、**末行即拒绝句子**、无 traceback；代价 = 一次 SQLCipher KDF（idle median 148.76 ms / 带负载 median 206.72 ms） | `probe_key_source_conflict.py` 现场输出 |
| pytest 全量 | 第一次重跑：**1 failed / 3086 passed / 9 skipped**，唯一红是 `test_temp_root.py::test_no_scratch_directory_is_already_sitting_in_the_worktree`——起因是本轮可见性探针在 pin 失败时把 `core/tmpqho9rlmw` 留在工作树（已删；脚本改为 `mkdtemp`+`remove_leftover`，单跑 19 passed）；合并后重跑 **3090 / 3091 passed**、**3121 passed / 9 skipped**（615s）、**最终树 3123 passed**（580.95s）、**U9 之后 3133 passed**（743.48s）、**P-02/P-06 之后 3142 passed**（716.11s）、**P-17 之后 3157 passed**（792.24s）、**P-18 之后 3165 passed**（697.17s）、**P-19 之后 3174 passed**（951.27s）、**P-20 之后 3175 passed**（1059.06s）、**P-21 之后 3178 passed**（1429.35s）、**P-16 闭合 + 目标可完成之后 3180 passed**（1772.70s）、**P-16 尾巴进界面之后 3186 passed**（1159.97s）、**D2 归属分段之后 3187 passed**（912.69s）、**P-23 之后 3188 passed**（1611.61s）、**P-24 之后 3189 passed**（1094.15s）、**P-25 之后 3190 passed**（1093.77s）、**P-26 之后 3190 passed**（962.23s）、**P-27 之后 3196 passed**（1050.38s）、**P-28 之后 3199 passed**（1011.11s）、**P-31 之后 3203 passed / 10 skipped / 0 failed（990.95s，exit 0）**、**P-32 之后 3211 passed / 9 skipped / 0 failed（1020.37s，exit 0）**、**P-33 之后 3223 passed / 9 skipped / 0 failed（815.25s，exit 0）**、**P-34 之后 3225 passed / 9 skipped / 0 failed（641.94s，exit 0）**、**P-38 之后 3232 passed / 9 skipped / 0 failed（768.99s，exit 0）**、**P-39 之后 3235 passed / 9 skipped / 0 failed（907.17s，exit 0）**、**P-40 之后 3240 passed / 9 skipped / 0 failed（712.08s，exit 0）**、**接线守卫之后 3242 passed / 9 skipped / 0 failed（902.24s，exit 0）**、**P-44 之后 3245 passed / 9 skipped / 0 failed（1320.15s，exit 0）**、**P-47 之后 3250 passed / 9 skipped / 0 failed（848.37s，exit 0）**、**P-48 之后 3250 passed / 9 skipped / 0 failed（1110.50s，exit 0）**、**P-49 之后 3254 passed / 9 skipped / 0 failed（954.41s，exit 0）**、**P-50 之后 3256 passed / 9 skipped / 0 failed（1066.89s，exit 0）** | `dist/lead-pytest-20261019b.log` / `-c.log` / `-d.log` / `-e.log` / `-s.log`（3123）/ `-u.log`（3133）/ `-v.log`（3142）/ `-x.log`（3157）/ `-y.log` 与 `-z.log`（3165） |


## 2. 已交付能力（按路线图 §11.1–§11.9）

判定口径：**已验证** = 有真实入口 + 机器读数；**部分验证** = 本地/替身路径已验、真实条件未验；**未验证** = 只有设计或只有静态读码。

### §11.1 C1 记忆可靠性与用户控制 —— 本地切片已验证（部分）

显式事实编码、多值偏好、字面中文检索、来源查看、遗忘事务与 revision 边界已落地；`KNOWN_UNCOVERED_PROPAGATION` 已清零。
**未验证**：类人深度记忆、语义改写召回、整条消息粒度之外的逐项派生重算。证据：`docs/spec/sora-overall-plan.md` §11.1「当前限制」段。

### §11.2 统一认知提交 —— 本地切片已验证（首版纵向）

`CognitiveCommitter.commit_many` 单事务 CAS、带类型来源校验、失败整体回滚已落地；模型上下文读同一已提交状态。**未验证**：cycle 生命周期、跨模块 proposal 依赖图、用户可见解释链 UI。证据：§11.2 交付进展末句。

### §11.3 Episode 与多视角评价 —— 本地切片已验证

Episode 建/续、多视角追加重评、遗忘关闭经历、故事不写成用户事实均有定向测试。**未验证**：用户可见修正历史、真实跨日重启证据。证据：§11.3 交付进展末句。

### §11.4 深度检索/未来意图/可重建索引 —— 带限制验收

Provider 质量门槛达标、salience 与 vector 面多轮收口、E1–E4 已闭。**未验证**：开放域语义检索与真实 Provider 复跑。证据：§11.4 节标题 + 2026-10-10 收口段「仍未做：真实 Provider 复跑、干净 Windows 机、签名」。

### §11.5 共同项目/关系约定/跨日生活 —— 进行中（首个 Core 纵向已验证）

D2 的 Core/壳/评测面已闭合（近况卡、`project.step.state` 消费、生活轴三片、活动结果分类、step checkpoint）。**未验证**：D4 原生实测（需真人）、真模型下「生活状态影响语气」、真实跨日使用。证据：§11.5 状态快照（2026-10-10）。

### §11.6 Vault 锁定/加密存储/恢复 —— 进行中，本轮变化最大

- **已验证**：便利库/隐私库 × 明文/加密 × 转换标记的**七例启动矩阵**（`VAULT_BOOT_MATRIX_OK`）；顺序修复后「便利库 + 标记 → 转换真的落盘」；`SORA_DB_KEY` 配明文库的**可读拒绝**。证据：`vault-before-engine-ordering-20261018.md`、`vault-boot-matrix-verifier-20261018.md`、`db-key-on-plaintext-refusal-20261017.md`。
- **已验证（新，未提交）**：S2b sealed boot 下**解锁后同进程完成转换**（真 Core 8/8，S4 复验 10/10）；U1 真渲染 12 项观测，判决 `USABLE-BUT-CONFUSING`；S4 实现 + 独立复验 V1–V9 全 PASS、AFTER 两次运行 24 项 OBS 逐键相同、判决升为 `USABLE`。证据：`sealed-boot-s2b-20261019.md`、`sealed-window-u1-measured-20261019.md`、`sealed-window-s4-verification-20261019.md`。
- **已在树上但未提交**：`sealed_boot_enabled()` 默认翻到 **ON**（`core/src/sora/config.py` 未提交差异，docstring 明写「ON by default since S4」），`SORA_SEALED_BOOT=0` 保留旧路径；`conversion_supported` 改成区分 `SORA_DB_KEY` / 便利库 / **隐私库需解锁**（`continuity.py`）。
- **已验证（本轮，U9 工程半）**：「钥匙有 + 库加密 + 钥匙打不开」这条从 `DatabaseError`（36 帧、真启动 112 行）变成 `DatabaseKeyRejectedError`（启动 4 行、末行即拒绝句子）；两来源并存且不同时每进程告警一次；**优先级本身未改**（仍是产品决策）。证据：`key-source-conflict-20261019.md`。
- **未验证**：S5 崩溃注入；转换后**明文回滚归档**的产品语义（P-02）；`startup_unlock()` 提前是否依赖 engine；两个 `VaultService` 实例的一致性。证据：`privacy-vault-conversion-design-20261019.md` §5 R5/R8、§7 U4/U6/U7。

### §11.7 实际音频 —— 进行中（链式纵向已验证）

链式语音、打断、E8 口型与 speaking 生命周期已闭（appearance e2e 11 步）。**未验证**：真实 ASR 听写/试听九步人工清单、真机目视、真 viseme。证据：§11.7 状态快照。

### §11.8 实际形象/窗口迁移/安静共处 —— 进行中

共同注意/共处/SharedActivity 事实层与壳面（E9）已闭；原生双窗此前可用。**未验证**：真实资产口型、干净机多窗、指涉链解析（未立项）。证据：§11.8 状态快照 + 2026-10-10 增量。

### §11.9 有证据的成长与长期保留 —— 进行中

身份版本化、反思候选确认/驳回、保留与归档恢复、引用注入（E6）已闭。**未验证**：真实模型是否善用引用（F1）、30/90 天仿真。证据：§11.9 与 §11.10 验收段。

### §11.10 发布验收 —— 开放

干净 Windows、旧版真实数据迁移、双机加密恢复、正式签名渠道、跨日真实试用**全部未做**；`release-readiness-20260927.md` 是本地可准备项盘点。证据：§11.10。

## 3. 最近切片索引（2026-10-15 – 10-19，按主题）

状态一句话取自各文件自己的 `status:` 行（或首段结论）；路径相对于 `docs/compose/spec/`。

### 3.1 vault 转换链（11.6 主线，10-17 – 10-18）

| 切片 | 状态一句话 |
| --- | --- |
| `plaintext-to-encrypted-conversion-20261017.md` | 新原语（库层）；**未接启动** |
| `converted-database-adoption-20261018.md` | 受控采纳（7 测试）；**未接启动** |
| `staged-conversion-wiring-20261018.md` | 接进 boot 路径，能力首次可达（8 测试） |
| `vault-stage-conversion-ipc-20261018.md` | IPC 入口接通，真 WS 端到端（3 测试） |
| `vault-before-engine-ordering-20261018.md` | **修复**：原本「上锁 + 死功能」，矩阵 5/5 |
| `vault-boot-matrix-verifier-20261018.md` | 启动矩阵**固化**（7/7），隐私两例由推断变实测 |
| `conversion-supported-after-order-fix-20261018.md` | 修回「功能可用而 UI 说不可用」的反向缺陷（4 测试） |
| `conversion-failure-visible-20261018.md`、`conversion-failure-notice-readable-20261018.md` | 转换结果落 `last_conversion`；英文诊断移出主句（真渲染 PHASE B） |
| `privacy-vault-render-verified-20261018.md` | 真渲染两条断言成立，并抓出「失败/延后」自相矛盾并修 |
| `privacy-vault-does-not-encrypt-20261017.md` | 缺陷确认未修；天真修法实测会砸坏安装 |
| `privacy-vault-conversion-limitation-20261018.md` | 只量限制、只做诚实呈现（4 测试） |
| `conversion-crash-windows-20261018.md` | 修掉「转换成功却报失败」的断电窗口（3 测试） |
| `rollback-archive-completeness-20261018.md` | 回滚归档漏 WAL 行的静默丢数据，已修（2 测试） |
| `vault-rekey-entrance-20261017.md` | rekey 入口，真 Core 8 项全过 |
| `vault-status-reports-db-encryption-20261017.md` | 状态上报 `db_encrypted`，顺带堵一个泄漏 |

### 3.2 sealed boot（10-19，S1 → S4）

| 切片 | 状态一句话 |
| --- | --- |
| `privacy-vault-conversion-design-20261019.md` | **仅设计**：不建 engine、推迟装配；未实现未运行 |
| `sealed-boot-s1-store-preflight-20261019.md` | S1 落地：拆分判定/完成 + 单实例 VaultService（8 测试，矩阵七例不变） |
| `sealed-boot-s2a-assembly-and-holder-20261019.md` | S2a 落地：抽出 `assemble_runtime` + `CoreContextHolder`（3+1 测试，全量 3081） |
| `sealed-boot-s2b-conversion-lands-20261019.md` | S2b 落地：解锁后同进程装配，**转换首次真落盘**（8/8；全量 3085） |
| `sealed-window-u1-measured-20261019.md` | U1 实测：12 项观测 + 5 图，判决 `USABLE-BUT-CONFUSING`，列出 W1–W4 |
| `sealed-window-s4-verification-20261019.md` | S4 独立复验：V1–V9 全 PASS、判决 `USABLE`、3 条变异自检 |

### 3.3 GUI 失败可见性（10-19，四段递进）

| 切片 | 状态一句话 |
| --- | --- |
| `silent-gui-failure-webview-never-starts-20261019.md` | **发现，未修**：0 个 `msedgewebview2` 进程、主窗 `visible=False`、失败全静默 |
| `gui-failure-baseline-20261019.md` | 修复前原始读数（BEFORE）：约 2.8–6.3 s 进入「无可见主窗、进程仍活着、磁盘无报告」 |
| `gui-failure-not-silent-20261019.md` | 已实现：看门狗 + 诊断报告 + 原生兜底；`cargo test` 44、11 变异全杀 |
| `gui-failure-verification-20261019.md` | 独立验证（T3）：5/5 次可见 `#32770`、6 份报告真落盘、旧判据假阴性被复现 |
| `webview-data-dir-fallback-20261019.md` | 修根因：默认档案目录对壳进程不可写 → 回退 `<data_root>/webview`（真启动可见 29–36/40、0 弹窗） |
| `webview-data-dir-verification-20261019.md` | 独立复核（t6）：形状复现；**36/40 未复现**（29–33/40）；单行变异在 unit 层不可见 |

### 3.4 前端性能与运行时（10-19，两份 verifier 报告）

| 切片 | 状态一句话 |
| --- | --- |
| `frontend-perf-slice-20261019.md` | 通过：首屏 gzip **191,201 → 59,420 B（−68.9%）**，Live2D 按需加载；V1–V7 全过（唯一不成立的是「console warning 全空」） |
| `frontend-runtime-slice-20261019.md` | 通过：同窗单实例（WS 1→1）、头像常驻（模型 7→7、shader 13→13）、面板惰性挂载；**无失败项** |

### 3.5 错误文案（10-18 – 10-19）

| 切片 | 状态一句话 |
| --- | --- |
| `core-error-text-at-the-shell-boundary-20261018.md` | 量出 203 处 `make_error` 中 167 处纯英文；改在**边界**（26 码 → 中文 + 保留诊断），5 测试 / 6 变异 |
| `gateway-error-text-at-the-shell-boundary-20261019.md` | 33 码 + 8 状态全中文；10 测试；真渲染 12 步；变异 18 杀 / 1 无操作 |

### 3.6 测试维护与门禁（10-17 – 10-19）

| 切片 | 状态一句话 |
| --- | --- |
| `red-suite-repair-after-sealed-window-20261019.md` | 两条红都修：e2e 重写丢了「deferral≠failure」覆盖、静态词表栅栏被 `startup_block_reason` 误报；修复后 **3087 passed** |
| `unreproducible-failure-and-a-wrong-probe-20261018.md` | 未复现的失败 + 一次写错的探针，老实记账 |
| `all-skipped-gates-actually-run-20261018.md` | 被跳过的门真正跑了一遍 |
| `perf-full-gate-actually-ran-20261018.md` | 完整 `perf_all` 首次真跑 |
| `rust-gate-was-red-20261018.md` | Rust 门曾经是红的（0 测试也算过的形态） |
| `frozen-staleness-in-quick-gate-20261018.md` | 冻结产物陈旧被快速门抓到 |
| `acceptance-smoke-leaked-every-run-20261018.md`、`sora-run-leak-fixed-at-source-20261018.md`、`pin-itself-landed-in-the-worktree-20261018.md` | 临时根/仓库泄漏一族，逐个从源头修 |
| `machine-proxy-breaks-loopback-tests-20261018.md` | 机器代理导致 loopback 测试失败的**环境**结论（无代码改动） |
| `ipc-payload-int-was-unvalidated-20261018.md`、`payload-int-debt-cleared-20261018.md` | IPC payload int 未校验 → 债务清零 |
| `timing-bound-audit-20261018.md` | 时间界审计（禁止绝对毫秒断言的纪律落地） |

### 3.8 钥匙来源冲突（10-19，U9 工程半）

| 切片 | 内容 |
| --- | --- |
| `key-source-conflict-20261019.md` | **实测 + 修复**：两把页钥匙（vault 派生 vs `SORA_DB_KEY`）并存且不同时静默取 vault 的；「钥匙有、库加密、打不开」由 36 帧 codec traceback（真启动 112 行）变为 `DatabaseKeyRejectedError`（启动 4 行、末行即句子），并每进程告警一次谁被忽略。优先级本身未改（产品决策）。 |

### 3.7 10-15 – 10-17 的其余批次（一句话带过，均有 `status:` 行）

生活轴与迁移：`deferred-reply`、`her-day`、`human-pacing`、`life-schedule`、`migration-backfill-edges`、`restore-tmp-cleanup`、`schema-generation-guard`（均 implemented）；
能力/技能：`capability-*` 六片 + `skill-explain-*`、`skill-name-uniqueness-invariant`（后者 negative result，无产品改动）；
QQ 官方适配器：`qq-official-adapter-20261016`（in-progress）+ 三片心跳/背压修复（implemented）；
备份/保留/拒绝可见：`backup-*-20261017`、`retention-keep-days-enforced`、`stranded-holds-*`、`viewer-can-read-the-core-startup-error`、`shell-surfaces-core-startup-refusal`、`stderr-only-refusal-still-reports-exit`（均 implemented / fixed）；
平局键与防御性代码：`order-by-tiebreak-sweep`、`assertion-tiebreak-is-defensive`（negative result：加门禁，不改产品代码）。

## 4. 开发中遇到的问题

分级：**P0 阻断**（挡住验收/上线）· **P1 应修**（有真实影响，工程可做）· **P2 条件受限**（需真人/外部条件）。

### P-00【P0，已修】工作树里留着一条未还原的变异：WebView2 回退整行被删

- **现象/证据**：`run()` 里 `apply_webview_data_dir_override(&root)` 只剩 `// MUTATION: call removed`；`cargo test` 52 passed / 1 failed，`known_local_app_data` 报 never used（整条调用链变死码）。若按原计划直接提交，这一片修好的回退会被提交成死代码。
- **来源**：本轮 `cargo test` 真实读数；`source-mutation-left-in-worktree-20261019.md`。
- **修复**：恢复调用（写明必须在任何 webview 创建之前）；同文件字面量 NUL 改为 `\u{0}` 转义；新增 `tests/test_source_hygiene.py` 扫 `MUTATION:` token 与 NUL 字节。
- **验证**：`cargo test` **53 passed / 0 failed**；新栅栏 **3 passed**。
- **剩余（已缓解）**：真启动判据现已进 perf_all（`shell-visibility`，见 P-01 更新），且脚本自建数据根；剩余是「需先构建 debug 壳」的前置 + 真人无沙箱复跑。

### P-01【P0，**已闭 2026-07-20**】桌面 GUI 起不来 —— 根因确证是**本 agent 沙箱**，不是代码

- **结论（有真机证据）**：用户在**沙箱之外**双击免安装包（`dist/sora-portable-6/7/8`）运行，
  报「**现在对话没问题了**」——窗口出现、能发消息、早空回了话。也就是说：此前在本 agent 沙箱里
  测到的「GUI 起不来」（`msedgewebview2.exe` 0 个、主窗 `visible=False`、`EBWebView` 不被写）
  是**沙箱的写入范围**造成的，**不是产品回归**。
- **因此**：本条从「根因未确证」变成「已确证为沙箱产物」；代码侧该做的三件都做了——看门狗+诊断报告+
  原生兜底（`gui-failure-not-silent`）、WebView2 档案目录回退（`webview-data-dir-fallback`）、
  回退时明确告知用户（P-07）。
- **仍然开着的一条**：真启动可见性的**自动判据**（`shell-visibility` 成员）在本 agent 沙箱里是
  「诚实跳过」或按沙箱形状判红——它量的是「本机能不能起窗口」，而本机正好是沙箱。它作为门禁保留，
  但它的绿灯在沙箱里**不代表**用户机器上的可见性；真机可见性已由上面这条真人证据覆盖。

- **现象/证据**：属本应用的 `msedgewebview2.exe` **0 个**、主窗 `visible=False`、`EBWebView` 自 2026-10-16 15:53 起未被写；壳只有一行 `body lease revoked`。三格对照把根因缩小到**壳进程的写入范围**（工作区外的全新目录也不被创建；工作区内目录可见 19/24）。
- **来源**：`silent-gui-failure-webview-never-starts-20261019.md` §2–§4；`webview-data-dir-fallback-20261019.md` §2、§5.1、§6；`gui-failure-not-silent-20261019.md` §7（根因未确证）。
- **影响**：任何原生/GUI/打包验收都不能开始；而把修复那行删掉时 `cargo test` 仍 53 passed、仓库门禁仍绿（t6 复核）。
- **已做（门禁半）**：`shell-visibility` 注册为 perf_all 成员（component shell、gates、long_running、timeout 300s）；前置缺失时诚实跳过；脚本自建最小数据根（不再依赖 `output/appdata` 副本）。判据保持二值。真跑 `--only shell-visibility` **PERF_ALL_OK（22.1s）**，直跑 **SHELL_VISIBILITY_OK（33/40 可见、0 弹窗）**。见 `real-launch-visibility-gate-member-20261019.md`。
- **建议动作（剩余）**：① 真人**关掉本 agent 沙箱**后跑一次壳，做「沙箱 vs 代码」的唯一分隔实验。
- **验收方式**：连续 3 次启动「可见 streak > 0 且 `#32770` 采样 = 0」；且该判据作为门禁成员能无人值守地红/绿。

### P-02【P0，已修 2026-10-19】转换后磁盘留下**明文整库**回滚归档 —— 已拍板选「短生命周期」并落地

- **现象/证据（2026-10-19 已实测，不再只是读码）**：真转换后 `backups/conversion-rollback/state.db` = **1,015,808 B 明文整库**（无钥匙可读 237 张表）、单文件固定名、shell 全仓 **0 处提及**。探针 `probe_conversion_rollback_archive.py`，读数见 `conversion-rollback-archive-decision-20261019.md`。
- **来源**：`privacy-vault-conversion-design-20261019.md` §5 R5、§7 U11（「只描述、不擅自选」）。
- **影响**：用户以为「已加密」，而磁盘上有一份未加密副本；与 §11.6 的隐私语义直接冲突。
- **建议动作**：**已写决策草案**（`conversion-rollback-archive-decision-20261019.md`，A/B1/B2/C 四路的影响、风险、工作量、验收）；工程建议先做 A（UI 告知，成本最低、不阻塞后续）。**未改行为**，等拍板。
- **已做（选定 A 的最小子集）**：`vault.status` 始终带 `conversion_rollback`（exists/bytes/relative_path，不含绝对路径），VaultPanel 渲染 `vault-conversion-rollback-notice` 提示；sealed 旅程 16 步真渲染，含「转换前通知不在」负对照；**没有删除/加密/迁移任何归档**。见 `conversion-rollback-notice-20261019.md`。
- **已拍板并落地（2026-10-19，用户授权工程侧决定）**：选 **B1 短生命周期变体** —— 副本只在 swap 期间存在：swap+清 sidecar 成功后**同进程删除**；进程被杀留下的残留下次启动清扫（仅当 live 库加密**且**钥匙可读才删）；`keep_rollback_archive=True` 是唯一保留开关（诊断/测试）。A 的提示保留为「残留未清」兜底。B2（加密归档）/C（纳入保险库）未做——收益是副本受保护，但需要新密钥来源与恢复路径，属新切片。
- **实测（同一探针，决定后）**：`archive_exists: false`、`archive_header: MISSING`、`archive_file_count_in_dir: 0`，同时 `converted_db: ENCRYPTED`、`recovery_boot_ready: true`、`marker_consumed: true`；VERDICT 从 `PLAINTEXT_WHOLE_DB_ARCHIVE` 变为 `NOT_A_PLAINTEXT_WHOLE_DB`。
- **验收方式**：~~决策记录 + 一条真启动读数~~ **已满足**：决策记录见 `conversion-rollback-archive-decision-20261019.md` §8，实现记录见 `conversion-rollback-archive-removal-20261019.md`，读数即上一条。新增 9 项测试；既有 3 项归档完整性测试改为显式保留后仍绿。

### P-03【P1，已修 2026-10-19】sealed boot 默认已在树上翻为 ON，曾只由「按需探针」守着

- **现象/证据**：`config.py` 未提交差异把 `sealed_boot_enabled()` 默认改成 `True`（docstring：ON by default since S4）；U1/S4 的读数来自 `probe_sealed_window.py` + `shell/e2e/sealed-window.probe.mjs`，两者**都不进任何门禁**（「没人跑就等于没人验」）。
- **来源**：`sealed-window-u1-measured-20261019.md` §4；`sealed-window-s4-verification-20261019.md` §9；`sealed-boot-s2b-conversion-lands-20261019.md` §6。
- **已修**：`performance.py` 新增 `vault` 组件：`sealed-boot`（进 --quick，5.8s）与 `vault-boot-matrix`（long_running，86.5s）；两脚本在 sqlcipher3 缺失时诚实跳过。真跑 `perf_all --component vault` 两成员全过、`PERF_ALL_OK`。见 `vault-boot-gate-members-20261019.md`。
- **影响**：默认路径改了，回归只能靠人记得跑；矩阵脚本也不含 sealed 行（它的模型表达不了「先等、解锁后才落」）。
- **建议动作**：S5（崩溃注入）+ 一条 sealed 形状的 e2e 进常规门禁；把 `verify_sealed_boot.py` 加进 `perf_all` 的按需/长任务成员（分工已写进两个脚本的 docstring）。
- **验收方式**：把开关写成回归（`SORA_SEALED_BOOT=0/1` 两侧各红/绿一次），并在门禁输出里留标记。

### P-04【P1，已修 2026-10-19】「deferred 渲染」这条覆盖在 S4 重写后曾没有替代者

- **已修**：新增 `PRIVACY_DEFERRED_LEGACY=1` 的 dedicated 分支（Core 以 `SORA_SEALED_BOOT=0` 启动），真跑 legacy 6 步 + sealed 14 步，读数 `deferred=1 / failed=0`，两个机器标记都出现；runner 现在一次跑两个模式。新增静态栅栏防它被再次删掉。见 `privacy-deferred-legacy-journey-20261019.md`。
- **原现象/证据**：S4 把 `vault-privacy.e2e.mjs` 从 11 步重写成 14 步时删掉 Phase B，旧断言 `deferred === 1` 在该形状里不可达；现在只断言「failed 与 deferred 两个 testid 的 count 都为 0」。
- **来源**：`red-suite-repair-after-sealed-window-20261019.md` §1、§5.1。
- **影响**：在仍封印的库上渲染 deferred 通知这条路径**无人断言**；下次改文案不会被抓。
- **建议动作**：写一条**显式走旧路径**（`SORA_SEALED_BOOT=0`）的 dedicated journey，或把「deferred 提示」补进组件级测试。
- **验收方式**：该 journey 在旧路径上跑出 `deferred === 1`，在 sealed 路径上跑出两计数为 0。

### P-05【P1，已闭 2026-10-19】「最终工作树」的绿状态：最终 pytest 3091 passed / 0 failed，ruff/build/cargo/e2e/perf_all 全有本轮读数

- **现象/证据**：`dist/lead-pytest-20261019b.log` 只到 9%（13:22 起，后台仍在跑）；完整绿的最新记录是 12:47 的 3087 passed。`dist/lead_ruff.txt` 记的是**修复前**的 1 条 E501（`verify_shell_visibility.py:159`），该处现已是 `fallback_dir_files` 变量（第 160 行 58 字符），但**没有修复后的 ruff 输出**。
- **来源**：`dist/lead-pytest-1.log`、`dist/lead-pytest-2.log`、`dist/lead-pytest-20261019b.log`、`dist/lead_ruff.txt`；本文 1.5 节。
- **影响**：提交计划（§5）的前置条件不是「曾经绿过」，而是「当前这棵树绿」；现在缺这一条。
- **建议动作**：等后台跑完，再跑一次 `uv run ruff check src ../tests scripts ../scripts`，两者都记进切片；`perf_all --quick` 也要一次。
- **验收方式**：同一棵工作树上 `pytest 0 failed`、`ruff All checks passed`、`pnpm build` 退出 0、`shell_cargo_test.py` 报 `CARGO_TEST_OK`，四条读数带时间戳。

### P-06【P1，已打包待实测】前端两片只验了 web 路径：真机窗口、浮窗、打包产物未验

- **现象/证据**：运行时读数全部来自 `vite preview`/`vite dev` + 无头 Chromium + Tauri 桥 mock；`float.html` 只做静态体积解析，没在浏览器里真正加载浮窗；没有 1080p/移动端视觉对比。
- **来源**：`frontend-perf-slice-20261019.md` §8（第 1/2/8 条）；`frontend-runtime-slice-20261019.md` §9（第 2/3/4 条）。
- **影响**：「首屏瘦身」「同窗单实例」在 DOM/网络层已被证明，但**用户真的能用**（原生窗口、双窗）仍无读数。
- **建议动作**：把两片并入 D4 原生实测清单；浮窗单独跑一次运行时探针。
- **已做（2026-10-19）**：`scripts/package_portable.py` 生成免安装测试包 `dist/sora-portable/`（63,561,492 B）：`Sora.exe`（release 壳，7,930,880 B）+ `core/dist/sora-core`（当天重编的冻结 Core）+ 两个启动器（真实数据根 / 干净测试数据根）+ 中文 README。布局按 `core_dir()` 的「安装后」查找顺序摆放，双击即按真实安装的方式起 Core（不再依赖 `uv`）。**自检（两次，修正了先前「壳在沙箱里起不来」的猜测）**：① 包内冻结 Core 独立启动成功（53 条迁移全部应用、providers 全 disabled、uvicorn 监听 loopback、`Application startup complete`）；② **整包**在 agent 沙箱内直接启动也成功——壳进程存活、stdout 打出 `[shell] core ready`、由包内**冻结** Core 服务（不是 uv），数据根自动建出 data/logs/objects/webview 等目录，且 WebView2 档案回退按设计生效（默认目录不可写 → `<数据根>/webview`，日志里有那句说明）。**未**在此环境断言「窗口可见」：那正是要真人双击看的 P-01/P-06 剩余部分。**真人实测已开始**：反馈①「未配置模型」是干净档案的正常状态（已加启动器）；反馈②「发消息没反应」已定位为模型超时 + 失败不可见，见 **P-17**（已修）。
- **验收方式**：原生窗口下首屏请求数/WS 数/帧率各一份读数，与 §3.4 的 web 读数并列；**当前的真人实测**：双击 `dist/sora-portable-2/1-推荐-干净数据+真实模型.cmd`（包内 test-data\\ 数据根 + 复制本机 provider 配置），按包内 README 的 6 条逐项记录。**实测反馈①（2026-10-19）**：用旧包的「干净数据」启动器时界面显示「未配置模型」——查证为**新档案没有 `config/provider-env.json`**（本机零个持久 SORA_* 环境变量；真实数据根那份配置有 15 个键），不是读取失败；新包因此提供 3 个启动器（带模型 / 不带模型 / 真实数据），并实测验证：把真实配置复制进干净数据根后，冻结 Core 启动为 `chat/asr/embedding=configured`（对照：不复制时为全 disabled）。

### P-07【P1，已修 2026-10-19】WebView2 回退会**换档案**：现在会明确告知（偏好影响仍未度量）

- **现象/证据**：切到 `<data_root>/webview` 后旧档案仍在原地但不再被使用；文档自己承认「刻意取舍，但没有度量用户可见影响」。
- **来源**：`webview-data-dir-fallback-20261019.md` §6。
- **影响**：受限环境里用户会丢偏好/本地状态，且没有任何告知。
- **已做**：`CoreStatus` 增加可选 `webview_data_dir`（Rust 只给结构：kind/fallback/default），`core_status`/`core_restart` 回包附带；shell `useCompanion` 映射成中文，App 渲染 `data-testid="webview-data-dir-notice"`（`role="status"`，可「知道了」关闭）。**没有新增 invoke 命令**，既有 e2e 桥 mock 不用改。真渲染：appearance e2e **14 步**（新增「报告」与「可关闭」两步），ui 12 步、vault 16+6 步全过。见 `webview-profile-notice-20261019.md`。
- **建议动作**：回退发生时在 UI 或报告里明说「档案已切换」；若能读旧档案，做一次可选迁移。
- **验收方式**：~~用户可见提示存在~~ 已达成（注入形状真渲染）；**仍未做**：真实受限机器上对比切换前后 `localStorage` 键集合（本机无法构造「切换发生」的现场）。

### P-08【P1，2026-10-19 已修两半】错误文案：直接边界统一出口 + code 词表闭集

- **已修（同日）**：新增 `shell/src/lib/userFacingError.ts`（`中文句子（技术原因：raw）`），接入 9 处直接边界：ProviderConfig 读/存、body_*、core_status/core_restart、getUserMedia、voice.transcribe payload、migration payload、AvatarStage 加载/挂载、ChannelsPanel 采纳。**真渲染**：appearance e2e 12 步，注入生产同形英文拒绝并断言屏幕上读到「Provider 配置读取失败（技术原因：read provider env failed…）」；静态栅栏 3 项。见 `shell-technical-error-boundary-20261019.md`。
- **已修第二半（同日）**：AST 重扫 `core/src/sora` 得 **209 个 `make_error`、209 个字面量 code、0 个动态 code**——「34 个动态 code」是**统计口径错误**（那是 message 参数）。真正的缺口是扫描范围：只扫 `ipc/handlers` 漏了 `ipc/server.py` 的 3 个 code（`bad_request` / `unauthorized` / `unsupported_protocol`），已补齐中文；覆盖扫描扩到全包；新增 `tests/test_core_error_codes_are_closed.py`（code 必须字面量，带正对照）。见 `core-error-code-vocabulary-closed-20261019.md`。
- **仍未修**：`audio/probe.ts` 的事件错误无 UI 消费者，未造面；不是所有路径都有注入式真渲染；3 个传输层 code 无浏览器旅程（auth 失败不可达）。
- **来源**：`core-error-text-at-the-shell-boundary-20261018.md` §6；`gateway-error-text-at-the-shell-boundary-20261019.md` §8；`shell-technical-error-boundary-20261019.md`。
- **影响**：中文用户仍可能在产物里读到裸码或未映射分支。
- **建议动作（已完成）**：~~给动态 code 建闭集检查~~ —— code 本来就是字面量，改为**守住这一点**（闭集栅栏）并扩大覆盖扫描范围。
- **验收方式**：新增 code 未映射时覆盖测试红。

### P-09【P1】共享工作树里存在第二个写入者，提交边界靠人工避让

- **现象/证据**：`commit-plan-20261019.md` §0 记录 HEAD 自行前进、8 个 shell 文件 15 分钟内被改；本轮 13:22 见到的 `?? $null` 与 `?? core/uv-*.lock` 在 13:35 已消失；文档被持续追加（plan/handoff 出现 commit-plan 未列的新段）。
- **来源**：`commit-plan-20261019.md` §0/§2；本文 1.4。
- **影响**：`git add -A` 会把他人的半成品与垃圾一并提交；按文件粒度的 `git diff` 也可能混合多个主题（`frontend-perf-slice` §4 已踩）。
- **建议动作**：沿用「只 `git add -- <显式路径>`」+ 提交前用 `git diff --cached --stat` 复核；进程层面约定同一时刻只有一个写入者动 `shell/src`。
- **验收方式**：每次提交的 `--cached` 清单与 §5 分组完全一致，无跨主题文件。

### P-10【P2】干净机 / 签名 / 真模型 / 30–90 天仿真（§11.10）

- 来源：`docs/spec/sora-overall-plan.md` §11.10 验收四条；§0.3 开放项表（F1/F2 标「需授权与外部条件」）。**需要真人点头与第二台机器/证书**。

### P-11【P2】D4 原生实测 N1–N9 / A1–A5

- 来源：§0.3 开放项表 P0 行（「只有真人 + 这台机器」；托盘、鼠标穿透、休眠唤醒、真实出声无法自动化）；清单见 `docs/compose/spec/native-desktop-acceptance.md`。

### P-12【P2】本机沙箱的「按进程写入拒绝」机制未定位

- 证据：同一条 `create_dir_all` 在壳进程里 `os error 5`，外部 pwsh 可写；服务 `CodexSandboxService.OpenAI` 与过滤驱动 `ClawFlt` 被处理过但拒绝依旧。来源：`gui-failure-not-silent-20261019.md` §6、`webview-data-dir-fallback-20261019.md` §6、`run-app-sandbox-safe.ps1` 文件头。**这不是产品代码问题，但它决定了本机所有验收的口径**。

### P-13【P2】真实 ASR/TTS、真 viseme、真机目视

- 来源：§11.7 状态快照（H5 九步人工清单、真 viseme 未立项）；零 Provider 约束下没有可用 TTS，`frontend-runtime-slice-20261019.md` §9 第 1 条因此只能给代理证据。

### P-14【P2】跨 Windows 用户/跨机的 DPAPI 不可用情形从未真实构造

- 来源：`privacy-vault-conversion-design-20261019.md` §5 R6、§7 U12（结论来自读码，没有第二台机器/第二个用户实测）；连带 `conversion_supported` 的乐观偏差仍在（同文 §5 R6 缓解条）。

### P-15【P2】M2 那层纵深防御独立不可观测（不声称已验证、也不声称多余）

- 证据：S4 复验里 M2（去掉 `App.vue` 的 `!startupBlocked &&`）**未打红任何判据**，因为该轮 `error` 本来就是空串。来源：`sealed-window-s4-verification-20261019.md` §7、§9。

### P-16【P1，**已闭 2026-07-20**】两个数据库钥匙来源：哪把**能打开这个文件**哪把赢

- 问题（实测，不再是读码）：`_db_key()` 先 vault resolver 后 `SORA_DB_KEY`，两者并存且不同时 vault 赢、env 被**静默忽略**（零日志行）；而「钥匙有、库加密、钥匙打不开」既不是「明文库 + 钥匙」也不是「加密库 + 没钥匙」，修前是 `DatabaseError: file is not a database`、**36 帧**、真 Core 启动 **112 行**、末尾 traceback、无一句可照做。
- 已修（不改数据、不改优先级）：`verify_page_key()` + `DatabaseKeyRejectedError` + `create_engine` 造引擎前拒绝 + `app.py` 无 traceback 退出 + 每进程一次「谁被忽略」告警；REFUSALS 门禁 3→4。修后启动 **4 行**、末行即拒绝句子，仍拒绝启动。
- 代价（实测）：正确钥匙一次验证 **median 148.76 ms**（140.30–181.32，20 次）＝与每条新加密连接同源的 SQLCipher PBKDF2；明文安装 0。
- **决策半已闭（2026-07-20）**：不再问「两把钥匙谁优先」，改问「**哪一把能打开这个文件**」——因为偏好不是关于文件的事实，文件才是。现在 `create_engine` 在候选钥匙里逐一把关：能打开的那把**赢**，并**点名输的那把**与后果（「这个库是用另一把钥匙加密的，所以保险库并不保护它；要让保险库接管就再转换一次」）。两把都打不开时仍是**有名有姓的拒绝**，且拒绝句列出**所有已配置的来源**。
- **为什么值得这么定**：用户按文档走就会踩到「先用 `SORA_DB_KEY` 转换、后来建了便利保险库、重启」这条常见序列——旧规则（保险库赢）把它变成**拒绝启动**，而原因离原因有两层远。现在它照常启动，并说清用的是哪一把、以及保险库因此**没有**握着这个库。
- **代价**：多一次页读（只在两把钥匙冲突且第一把打不开时才发生）；其余路径不变。测试：`tests/test_database_key_rejected.py`（13 项，含「能打开的那把赢」「两把都打不开仍拒绝」「db_key_source 三种状态」）。
- **尾巴也已补上**：Core 把「这次是哪一把钥匙打开的库」报进 `vault.status`（新增 `db_key_source`：`vault`/`env`/null），壳在 设置 → 隐私与保险库 显示「这个库是用 SORA_DB_KEY 那把钥匙加密的，**保险库并没有握着它**」。条件是三个都要（有保险库 + 库已加密 + 环境变量那把钥匙打开）；**没有**浏览器旅程渲染它（要构造「用环境变量加密的库 + 另一把保险库钥匙」），目前是静态断言。
- 来源：`key-source-conflict-20261019.md`、`provider-run-error-visible-20261019.md`、`privacy-vault-conversion-design-20261019.md` U9。

### P-53【P2，**未完成** 2026-07-21】把原生自检挂进打包流程——**没挂成**，如实记一笔

- **想做什么**：让每次打包都自动跑一遍原生自检（scripts/native_selfcheck.ps1 ✓：启动打包后的 exe ✓，量它的无边框/置顶/不占任务栏/穿透 ✓，逐项 PASS/FAIL ✓，失败非零退出 ✓），这样原生层坏掉就不会以「ready」出货 ✓。
- **实际发生了什么**：这一轮**没有挂成** ✓。自检被打包流程第一次调用时**没能加载 Win32 类型**（SELFCHECK_SKIPPED ✓）——也就是说**这个自检从来没有真正跑通过** ✓（P-37 写完它之后没跑过 ✗）——所以我把打包里的调用**撤回**了 ✓：**不拿一个没跑通的东西当门禁** ✓。
- **顺带留下的**：自检现在区分「跑不了」（退出码 2 ✓，跳过 ✓）与「检查没过」（退出码 1 ✓）✓——这正是它当初该有的样子 ✓。
- **下一轮**：先把自检**跑通**（它自己的类型加载 ✗ + 它把数据目录建在包里 ✓，两个都得修 ✓），再挂进打包 ✓。
- **文档**：native-float-measured-20260720.md §10。

### P-52【P1，已真机跑通 2026-07-20】「她想知道的事」在**真浏览器里**被看见了

- **补的是哪一格**：P-51 把清单做出来了 ✓，但**浏览器里没验过** ✓。这一轮收掉它 ✓：旅程改跑**调模型**的那一步（故事类 ✓——本地整理那步不调模型 ✓，产物里不会有她写下的那句 ✓），历史的措辞断言跟着对齐 ✓（那一步的断言本来就是「是词不是枚举」✓，所以改成与种类无关 ✓），最后断言卡上出现「还想知道」 ✓✓。
- **门禁**：inner-space 旅程 **17 步** ✓（含「她在忙什么与她还想知道什么在同一张卡上，都是她自己的字」 ✓）。
- **顺带记一笔**：前几轮这条旅程**跑不完** ✗ —— 原因不是它自己慢 ✓，而是**我同时开了好几个后台旅程在抢机器** ✓；把输出写到文件里逐段看 ✓，一眼就看出它其实四分钟不到 ✓。**教训**：「跑不完」先怀疑自己开了几个进程 ✓。
- **文档**：her-world-20260720.md §7；路线图 §11.5 增量。

### P-51【P1，已实现 2026-07-20】「她想知道的事」成了真的清单——从**她自己写的字**里读出来

- **补的是什么**：P-50 装上了**来源** ✓（读完材料问出还没弄明白的那一句 ✓），但那个来源还没有**读面** ✓。这一片把它接上：Core 从**她自己写的阅读笔记**里把那些行读出来 ✓（activity.open_questions ✓），生命载荷与生活快照各带一份 ✓，卡上多一段「还想知道」 ✓。
- **不造**：那一句必须是**她写的** ✓——我们只读，不拼 ✓（拼出来的问题就是编的 ✓）。
- **过程中撞到的两件**：① 卡片读的是**生活快照**（心跳每 90 秒推一次 ✓）→ 她刚写完时快照是**旧的** ✓ → 改成**当场重读** life.status ✓；② TS 报「不能给只读的 computed 赋值」✓ → 改成 ref ✓。
- **门禁**：tests/test_her_focus_card.py（+1 项 ✓）。**浏览器那一半**：本轮收掉了 ✓（P-52 ✓）。
- **文档**：her-world-20260720.md §6；路线图 §11.5 增量。

### P-50【P1，已实现 2026-07-20】她的好奇心终于有了**真的来源**

- **补的是什么**：规格 §2 的 curiosity_queue（想了解的东西）今天**没有来源** ✓——她的「世界」里少了一块 ✓。这一片把来源装上：**读完一份被授权的材料之后，她若还剩一个问题没弄明白，就把那一句问出来** ✓——它挂在**这份材料**上 ✓（不是凭空想起的 ✓）。
- **提示词里的两行纪律**：**不知道就说不知道** ✓（没有就不写那一行 ✓，不许补一个像样的问题 ✓）；**不许补充材料之外的事实** ✓（既有纪律 ✓）。故事类的提示**不**问这个问题 ✓（续写不是阅读 ✓）。
- **门禁**：tests/test_her_curiosity_source.py（2 项 ✓）。
- **没做的**：那个**清单**（读面）还没建 ✓——它要从她的阅读产物里**派生** ✓（Core 侧 ✓，界面不拥有状态 ✓），下一片 ✓。

### P-49【P1，已实现 2026-07-20】「她的世界」能长出来的那一半：**她现在在忙这些**

- **为什么先做能长出来的那一半**：规格 §2 的六样内在状态里，**一半不需要模型** ✓——「未完成的想法」（她的半截稿 ✓，P-38 ✓）与「当前关注」✓（她自己的目标 + 她自己项目的下一步 ✓）。另一半（好奇心队列／创作冲动／未分享的偏好）**需要模型，也需要材料登记表**（还不存在 ✗）——所以本片只做能长出来的那一半 ✓，并把另一半的**边界**写下来 ✓（her-world-20260720.md §4 ✓）。
- **做了什么**：聊天栏里一张卡「她现在在忙这些」✓——她的目标（owner=companion、active ✓，**她自己写的标题** ✓）与她自己项目的下一步（**她自己写的步骤文字** ✓）；她没在忙时卡**不出现** ✓；换回对话视图会**重读** ✓（她在别处做完一步，回来看到的不能是过时的 ✓）。
- **为什么不另造一个面板**：这三样事实**已经分别在**目标卡／项目面板／生命卡里 ✓——**没有新事实** ✓，只是把「她在忙什么」从「找三个地方」变成「看一眼」✓。
- **门禁**：tests/test_her_focus_card.py（4 项 ✓）+ inner-space 旅程 +1 步 ✓。
- **另一半的边界**（先写下来，免得下一片发明）：她的想法只能来自**她自己做过的事、她读过的东西、和你说过的** ✓；好奇心队列的来源必须是**材料自带的问题**（材料登记表还不存在 ✗）；创作冲动必须来自**她自己的半成品** ✓；每条想法都要能指回来源 ✓；**「我不知道」是合法答案** ✓。

### P-48【P1，已真机跑通 2026-07-20】最后一段也跑通了：她**主动开口** → 你接受 → **她在对话里说出口**

- **补的是哪一段**：P-40 的「她有一句想跟你说」✓ 与 P-34 的「说出来」✓ 之前各自都有 Core 层的证据 ✓，但**没有在真浏览器里连起来跑过** ✓。这一轮在 inner-space 旅程里接上了：她的回话里带一句「我先记一下」✓ → 变成**她的一件心事** ✓（捕捉读的是**她说的** ✓，不是用户说的 ✓）→ 心跳把它提成一句「我有一句想跟你说」（**不带正文** ✓）→ 你点「接受」✓ → **她在对话里说出口** ✓✓。
- **为什么这一段值得单独跑**：它是「把她当人」这条线的**闭环**——她的东西、她的时机、她开口、你回答、她真的说 ✓。前面每一段都只有一半的证据 ✓。
- **门禁**：inner-space 旅程 **16 步** ✓（+1 ✓）。
- **文档**：inner-voice-20261020.md §9；路线图 §11.5 增量。

### P-47【P1，已真机跑通 2026-07-20】那条链**在真浏览器里**跑通了：她写到一半被抢断 → 她的抽屉 → 卡片上写着「还没写完」

- **补的是最后那块证据**：P-45 量到「在浏览器里够不着」✓ —— 离线模型秒回 ✓，用户开口赶不上她写完 ✓。这一轮给旅程配了一个**本地模型替身**（core/scripts/e2e_inner_space.py + shell/e2e/inner-space.e2e.mjs ✓）：它把**她那个步骤的调用**拖慢 ✓，让用户的消息能落在她写到一半的时候 ✓ → 产品让出交互优先级 ✓ → 她的稿子进了抽屉 ✓ → 卡片上标着「还没写完」 ✓✓。
- **为什么必须用替身**：这不是绕过什么，而是**赛跑需要时间** ✓（真实模型也是慢的 ✓）；替身只在本地 ✓，不连任何真服务 ✓。
- **旅程也钉住了别的**：没有来源的步骤被 Core 拒绝 ✓（真边界 ✓）→ 她的抽屉仍然空 ✓（那一步够不着 ✓）；她的抽屉**默认收起** ✓（点开才看 ✓）。
- **门禁**：新旅程 **15 步** ✓，并**登记进 perf_all** ✓（component=shell ✓）——不登记的旅程会烂掉 ✓（life-project 那条就是这么烂过的 ✓）。
- **文档**：inner-voice-20261020.md §8；路线图 §11.5 增量。

### P-46【P1，已补测 2026-07-20】那条链接，在**她自己的一个真步骤**上被验到了

- **补的是什么**：P-38 声称「她没成的步骤 → 她的半截稿进她的抽屉」✓，但当时只有**源码形状**的断言 ✓（单元测试证明不了接线 ✓——这句话是我自己写下的 ✓）。而上一轮那条链测试用的夹具步骤是**用户**的（actor="user" ✓）→ 它的稿子**本来就不该**进她的抽屉 ✓（规格 §9 的后门规则 ✓）→ 所以**她的那一半从没被真的验过** ✗。
- **这一轮补上**：一个**她自己的**步骤（actor="companion" ✓ + 一个真实的来源 ✓），写着写着她**被抢断**（用户开口 ✓ → 产品让出交互优先级 ✓，desktop-companion §7 ✓）→ 稿子进了**她的**抽屉 ✓，而且**带着它来自哪一步** ✓（所以来源被忘掉时它能被遮蔽 ✓，P-42 ✓）。
- **门禁**：tests/test_activity_step_checkpoint.py（+1 ✓）。
- **浏览器那一半还欠着**：真浏览器里要让她的抽屉有东西，需要**一个会延迟的模型替身**（离线模型秒回 ✓，赛跑赢不了 ✓）——P-45 已把这条记成已知的活 ✓。

### P-45【P1，已修并真机跑通 2026-07-20】把这条链**放到真浏览器里**：先量到「哪一步够不着」

- **做了什么**：① 壳在**一个步骤走到终态**时重读她的私密空间（之前只有连上与回信后重读 → 她的抽屉会显示过时状态 ✗）；② 浏览器旅程（life-project）加一步：走 **WS 直发** `project.step.execute`（壳的客户端本来就在发之前拦住了没有来源的步骤 ✓，所以只能走协议 ✓）——**一个没有来源的她自己的步骤被 Core 拒绝** ✓，而且**她的抽屉仍然是空的** ✓。
- **量到的边界**（这一轮最有用的一条）：那种「被拒的稿子」进她抽屉的路径，**在浏览器里够不着**——拒绝发生在**派发之前**（没有来源就不生成 ✗ → 没有草稿可留 ✓）；真正会留下草稿的是**另一种拒绝**（文本回来时授权已经没了 ✓），而那需要**一个慢到授权能在它下面失效的模型**——离线模型秒回 ✓，这个赛跑赢不了 ✓。所以「在浏览器里让她的抽屉有东西」需要**一个会延迟的模型替身**（model-failure 那条旅程已经有这个套路 ✓）——**这是一件已知的、还没做的活**。
- **门禁**：life-project 旅程 **15 步**（+1 ✓）+ 全量 3245 ✓。
- **文档**：inner-voice-20261020.md §10；路线图 §11.5 增量。

### P-44【P1，已修 2026-07-20】她提的那句，不能是一段没写完的稿子

- **问题**：P-40 的 producer 会提**任何**私密条目，包括 kind="draft" 的半截稿——但半截稿**不能被当成她说出口的话**（P-38 的规矩：规格 §4.2 说截断的草稿不当作成品喂回模型）。于是那条提议是个**永远兑现不了的空头**（你按了「现在说」，她不会说）。
- **已做**：producer **跳过草稿**（只提她真正能说出口的那些）✓。
- **顺带做了一件早该做的**：把整条链**在 Core 层跑通**（tests/test_activity_step_checkpoint.py 新增一测）：① 一次没成的步骤留下的草稿 → ② 那是**她**的东西（进她的私密空间、带着它来自哪一步；**用户自己的**稿子不进——规格 §9 的后门规则）→ ③ 草稿**不被提成一句话** → ④ 她能说出口的那些才被提 → ⑤ 你接受 → **她在对话里说出口**。
- **过程中撞到的一件事**：那个测试夹具里的步骤是**用户**的步骤（actor="user"），所以它的草稿**本来就不该**进她的抽屉——测试第一版就红了 ✓，而这正是 P-38 修的那个方向错误在起作用。
- **门禁**：tests/test_activity_step_checkpoint.py（+1 链测试）、tests/test_inner_share_proposal.py（+1）。
- **文档**：inner-voice-20261020.md §9；路线图 §11.5 增量。

### P-43【P1，已修 2026-07-20】让遮蔽看得见——读不出来的那句，不能是一行空白

- **问题**：P-42 的遮蔽让内容变成空字符串 → 卡片会渲染成**一行空白**。空白读起来是「她没什么可说」，而真相是「那一句已经读不出来了」（来源没了）——**两件完全不同的事**。而且**共享的那一半没有遮蔽**：她已经放出来的那份，成了绕过规则的路子。
- **已做**：① 卡片对被遮蔽的那条显示「**那句已经不能看了**」（两个列表都改 ✓）；② **共享的一半也遮蔽**（list_shared 走同一套 ✓）；③ 壳的类型里补上 redacted 字段 ✓。
- **门禁**：tests/test_inner_draft_forgotten.py（+1：共享那半也遮蔽 ✓）、tests/test_inner_surface.py（+1：卡片说出真相 ✓）。
- **文档**：her-unfinished-drafts-20260720.md §5；路线图 §11.5 增量。

### P-42【P1，已修 2026-07-20】她的半截稿也要能被忘掉——抄本与来源之间缺一条链接

- **问题**：P-38 把她的半截稿**抄**进了私密空间，但那份抄本与步骤的 checkpoint **没有链接** → 「来源被忘掉」这条规则对它无效：**用户忘掉一件事，她抽屉里那份由它而来的稿子还在**。
- **已做**：迁移 0051（inner_thoughts.source_step_id ✓）补上链接；**读面遮蔽**——那个步骤的来源没了 → 内容读不出来（内容空 + redacted 标记），与 checkpoint 的读面同一条规则（F-4 延伸到部分结果）；步骤读不到 → **fail-closed**（读不到来源就不能说它还在）；没有来源链接的普通心事不受影响。
- **门禁**：tests/test_inner_draft_forgotten.py（3 项）+ 迁移相关用例（11 项）全过。**全量读数**：中途先跑到 **3244 passed / 1 failed**，唯一红是那条**迁移尾针**断言（它的存在意义就是每次加迁移都要动它 ✓——已改 ✓）；**最终树的全量读数已补上：3245 passed / 9 skipped / 0 failed（1320.15s）** ✓（那台机器当时同时有另一个项目在跑，全量跑了两遍才拿到这一格）。
- **文档**：her-unfinished-drafts-20260720.md §5；路线图 §11.5 增量。

### P-40【P1，已实现 2026-07-20】「她有一句想跟你说」：规格 §6 的「自我分享」那一半

- **补的是哪一半**：到 P-40 为止，她的私密空间有东西（P-38）、也有读者（P-33/P-34），但**发起的那一下**没有——只有你能翻她的抽屉，她从不自己开口。
- **六道检查拆给各处已有的闸**：privacy（只提**她自己的**私密空间）、truthfulness（提议**不带正文**，只说「我有一句想跟你说」；正文仍只从那道闸出来）、timing/user_burden（走**同一道**提议闸：安静时段/冷却/每日额度）、relevance（她确实有还没说出口的话）、share_policy（分享是你按下才发生）、user_burden（每日额度）。
- **怎么做的**：新增一个 **producer**（心跳的**登记表**里加一条，不点名任何 producer）；它读她的私密空间、挑**她压得最久**的那条、提一条 inner_share 提议（载荷只有 thought_id ✓，一次只提一件，提过的不再提）。壳侧点「接受」时**先分享、再落定**——分享才是让那句话离开抽屉的那一步，于是**她在对话里说出口**。
- **门禁**：tests/test_inner_share_proposal.py（5 项）。
- **边界**：提议不带正文；没有「她压了多久」的时间闸；**被拒的那件事不会再提**（「过阵子再提」是产品决定，不发明）；这条提议是**给你的**——她的私密内容仍进不了她的提示。
- **文档**：she-wants-to-say-20260720.md；路线图 §11.5 增量。

### P-39【P1，已修 2026-07-20】私密空间会广播——两个窗口对同一件事的答案必须一样

- **问题**：她在 A 窗口点「现在说」，B 窗口的那张卡**还显示着「她还没说的」**——私密空间只有发起操作的那个窗口看得见，两个窗口对同一件事的答案不一样（与「原生两窗一致性」是同一族问题）。
- **已做**：Core 在分享/收回之后**广播** inner.state（两份名单）；壳在收到这个广播时**重读**她的私密空间。广播里带的是名单（正文仍只从那道闸出来）。
- **门禁**：tests/test_inner_broadcast.py（3 项：分享/收回都广播、名单的两半对、壳侧接线断言）。
- **过程中我自己测错了一次**：第一版测试断言「广播里不该有正文」——其实**共享那半本来就带正文**（它过了闸），真正要断言的是**它从哪一半挪到了哪一半**。测试写错≠产品错，改的是测试。
- **文档**：并入本文件 P-32–P-38 那一组；路线图 §11.5 增量。

### P-38【P1，已实现 2026-07-20】她的半截稿也进她的抽屉——她的内心生活不再稀薄

- **上一片自己承认的缺口**：P-33/P-34 把「她心里的话」做成了界面，但那条路**几乎没有内容**（捕捉靠四个话术词），她的内心生活仍然稀薄。
- **这片补的是什么（不靠模型）**：**一次没成的尝试也是她的东西**。Core 早把「被拒的稿子」「超时截断的半截」留在 checkpoint 里（那是**排查用的列**，不进她的私密空间）——同一段文字工程上看得见、她身上看不见。规格 §3 说她的私密空间放「她对自己活动的草稿」，所以接上：她的步骤以 checkpoint 收场 → **同一事务**里写进她的私密空间一条（kind="draft"），正文是**她的原文**，前面只加一句事实说明（partial_output →「我写到一半：」、rejected_draft →「这版没写成，先收着：」），整行 ≤ 200 字。
- **三条纪律**：① **必须是她写的**（actor=companion——用户自己的东西不是她的心事，规格 §9 的后门规则）；② **不替她多说**（只加事实说明，不写心情不评价稿子）；③ **没写完的稿子不进对话**（规格 §4.2：截断的半截不当作成品喂回模型）→ 分享动作对 kind="draft" 拒绝，卡片上那行显示「还没写完」、没有「读给我听」按钮（用户仍能在卡片里读到它）。
- **门禁**：tests/test_unfinished_draft_thought.py（6 项，含接线断言与「没写完的不变成她的发言」）。
- **边界**：这只是一个来源；规格 §2 那一整套仍未建；**这些字进不了她的提示**（提示要发去云端），所以目前只对用户可见。
- **文档**：her-unfinished-drafts-20260720.md；路线图 §11.5 增量。

### P-37【P1，已建并真机跑通 2026-07-20】把探针固化成「原生自检」：一条命令复测原生层

- **做了什么**：新脚本 scripts/native_selfcheck.ps1 —— 启动**打包后**的 exe，逐项给出 PASS/FAIL，**任何一项失败就非零退出**，所以它能当门禁用（14 项全过：SELFCHECK_OK）。检查项覆盖：探针自身可信（DPI 感知/窗口找到）、外框尺寸==配置尺寸（无边框的代理）、常驻置顶、不占任务栏、body 切换、命中测试（**打在拖动柄上**，浮窗中心可能是透明空洞）、指针事件到达页面＋平台接受拖动、穿透位＋**点击真的落到浮窗后面**。
- **让自检可信的两条纪律**：① **先验探针自己**（DPI 没设上、窗口没找到 → 直接 FAIL，不许「什么都没量到」还报 PASS）；② **命中测试打在有内容的地方**，两次用同一个点，可比。
- **过程中修掉的自己的错**：自检脚本第一版有个少一个右括号的数组字面量 → 整个脚本解析失败、**一个检查都没跑**（这类「静默什么都没做」最该被门禁抓到）；另外第一版的命中测试打在浮窗中心，量到的是**透明区域后面的东西**，把「浮窗在不在指针下」判成 FAIL——改用拖动柄。
- **仍然不能自动测的一格**：窗口跟不跟手（Win32 模态拖动只跟随物理鼠标）——脚本在日志里写明，**要人用手拖一次**。
- **文档**：native-float-measured-20260720.md §9；路线图 §11.8 增量。

### P-36【P1，已修并真机复测 2026-07-20】浮窗剩下两项原生行为：穿透与拖动，一次量完

- **穿透（click-through）两个读数**：EXSTYLE 出现 WS_EX_TRANSPARENT ✓；**后果**更关键——在浮窗正中做命中测试，开穿透前返回浮窗（is_float=True），开穿透后返回它后面的窗口（is_float=False）→ **点击真的落到浮窗后面** ✓。
- **顺带量出第二个真缺陷**：开穿透会把扩展样式整个换掉（0x198 → 0xC0138），**WS_EX_TOOLWINDOW 没了、WS_EX_APPWINDOW 又回来** → 浮窗又出现在任务栏上。修法与上一段同源：穿透与「不占任务栏」是两个独立特征，都要成立 → 开穿透后把任务栏那两位再按一次（只动那两位）。修后 0x801B8 = TOPMOST + CLICK_THROUGH + TOOLWINDOW + LAYERED ✓。
- **拖动测到最后一格**：合成输入**确实落在拖动柄上**（命中测试 ✓）、指针事件**确实到达页面**（页面记录到 pointerdown，坐标正是拖动柄，isTrusted=true ✓）、平台**接受**了这次拖动（直接调 start_dragging 返回 ok ✓）——**但窗口没有跟着走**。原因是**测量方法**：Tauri 的拖动走 Win32 模态拖动循环，而模态循环只跟随**物理鼠标**，程序化移动光标在循环期间会被系统忽略。所以「跟手」那一格**合成输入测不了，要人用手拖一次**。
- **顺手修掉两个探针自己的错**：按尺寸找浮窗（DPI 感知后是物理像素 570×900 → 匹配不到，测量被静默跳过）→ 改成按标题找；用 SendInput 的归一化绝对坐标移鼠标（落到离目标 175px 处）→ 改用 SetCursorPos。
- **门禁**：cargo test 57（+1 源码形状断言）。
- **文档**：native-float-measured-20260720.md §8；路线图 §11.8 增量。

### P-35【P1，已修并真机复测 2026-07-20】P-06 的原生那一半：第一次有真机读数（并量出一个真缺陷）

- **为什么现在能做**：P-06 的原生层一直挂着「需要真机」——而这台机器**就是**真机（Windows 11 + 打包后的 exe + 真桌面）。「需要真机」不是外部条件，是**没人去量**。
- **怎么量的**：新脚本 scripts/native_selfcheck.ps1（启动打包后的 exe，**自己的数据根**，用 Win32 读它自己窗口的 WS_STYLE/WS_EXSTYLE/尺寸/可见性，**只截浮窗那块矩形**）+ scripts/native_float_drive.mjs（用 WebView2 的 DevTools 协议在**应用自己的网页里**调 toggle_float_window 把浮窗叫出来，不用鼠标/向导）。
- **量到的（修之前）**：浮窗 380×600、TOPMOST ✓、无标题栏 ✓（像素）、透明 ✓（像素）、body 切换 ✓；但 EXSTYLE 是 0x40118 —— **WS_EX_APPWINDOW（占任务栏位置）**，而配置写着 skipTaskbar: true。**桌面伴侣在任务栏上留了一个按钮，此前没有任何读数发现它。**
- **修法的两处真相**：① 调 Tauri 的 set_skip_taskbar(true) **一点用都没有**（读回发现 ex 仍是 0x40118；Tauri 没有 getter，唯一的诚实核对就是直接读扩展样式）→ 改成自己动那两位并读回核对；② 浮窗**显示之后**平台会把那两位按默认算回来（0x198 → 0x40118），所以「不进任务栏」必须在**显示之后**与**置顶之后**各按一次——常驻置顶与不占任务栏必须**一起**成立。
- **修之后的真机读数**：浮窗隐藏时与显示时都是 EXSTYLE 0x198 = TOPMOST + TOOLWINDOW ✓；主窗仍是 0x40110 = APPWINDOW ✓。
- **门禁**：cargo test 57（+2 项源码形状断言）；真机复测脚本本身。
- **没证明的**：拖动、点击穿透开启后的那一档、干净机/其它缩放/多屏；画面只做了像素级检查（没做艺术验收）。
- **文档**：native-float-measured-20260720.md；路线图 §11.8 增量。

### P-34【P1，已修 2026-07-20】「她记着的那句，现在说给你听」——卡里的名字得是真的

- **上一片自己留下的口子**：那些句子是**她说过的**（句子里标着「我先记一下」），卡片标题「她还没说的」是**多说了**。P-32 的规矩是「不要用系统口吻替她说话」，这条是它的延伸：**不要替她多说话**。现在标题改成「她自己记下的」/「她已经说过的」，摘要改成「她记着 N 句」。
- **「读给我听」真的有后果**：Core 记录同意之后，把**她那一句**作为一条**她自己的消息**写进当前对话（正文取自那道闸：shared_line → public_export），用和别的消息一样的广播发出去——她出现在聊天里，不只是卡片里。没有模型参与：那些字本来就是她说的。
- **门禁**：tests/test_inner_her_voice.py 加两项（分享后对话里多一条她的消息；**封着的心事永远进不了对话**）；tests/test_inner_surface.py 改写措辞断言（并新增「不许再出现多说的说法」）。
- **一件容易测歪的事**（记下来）：inner.share 作用在一条被 hide 过的心事上是**用户请她说**，所以它会重新打开决定并说出口——闸管的是「没有分享决定时谁能出去」，不是「拒绝用户」。第一版测试把它当成漏洞，改成直接测「说话这条路本身不导出闸会拒绝的东西」。
- **仍然没做的**：她的私密内容**进不了她的提示**（提示要发去云端；11.9 规矩 + 静态门都守着）。她心里话稀薄的根因（捕捉靠话术）没变。
- **文档**：inner-voice-20261020.md §7；路线图 §11.9 增量。

### P-33【P1，已修 2026-07-20】「她的心里话」：有表、有决定，**没有人**

- **量到的两件事**：① **方向反了**：捕捉私密话术的调用点一直传的是**用户**的消息——用户说「我先记一下」被存成**她**的心里话，正是 inner-life §9 点名的「私密空间成为隐藏用户事实的后门」（捕捉函数自己的 docstring 写的是 companion-side content，意图与调用点相反）；② **有里没有面**：§11.6「缺陷十四」早就记下「分享是只写不读的动作」，public_export 在生产树里零调用者，壳里 inner.* 零命中。
- **已做**：Core 四处（捕捉只认她的话且只取那一句、新增 list_shared 且**经过 public_export 那道唯一出口**、用户回合两条写入路径都不再往她的私密空间写、inner.list/share/hide 一次给两半）；壳一处：新卡「她心里的话」（收起是「她有 N 句还没说的」，展开分「她还没说的」/「她告诉你的」，每条一个「告诉我」/「收回」，**她没话说时卡不出现**）。
- **隐私没松**：list_shared 走唯一出口，share → hide → 后悔仍然重新封上；卡片默认收起（规格 §4：用户可以要求查看私密自我）。
- **门禁**：tests/test_inner_her_voice.py（7 项，**两条写入路径各验一遍**）、tests/test_inner_surface.py（5 项）、ui 旅程 16 步。
- **踩到的坑**：第一版测试**变异存活**（测试台没装 committer，走的是旧式路径），补上后又发现旧式路径缺 cognition store 会让回合早夭、断言**空过**——修法是两条路都装齐，并在断言前先读她真的说过那句。
- **没做的**：她的内心生活仍然稀薄（捕捉靠话术，规格 §2 那一整套没建）；分享后不会自动变成聊天里的一条消息；没有删除按钮（Core 没这条命令）；没有「她主动想说」。
- **文档**：inner-voice-20261020.md；路线图 §11.9 增量。

### P-32【P1，已修 2026-07-20】「把她当成一个真实的人来设计」：界面不再替她说话

- **指令**：用户说「**把她当成一个真实的人来设计**」。落成一条可验收的判断：**界面上任何一句关于早空的话，要么是她自己说的，要么是系统转述的事实**。
- **量到的四件事**：① **她自己的话本来就在壳手里**——Core 早为八个信号写了「她最近很想和人交流」并随快照下发，生命卡收到后没渲染、改印档位「连接偏高」（而模型提示里用的却是前者）；② 「她的一天」记她自己的活却写成第三人称；③ 提议面板把 Core 的闸门／冷却／预算讲给用户听，并印原始代码；④ 反思队列叫自己「待确认的观察」。
- **已做**：Core 五处（needs 词表补齐两个档位、步骤记录改第一人称、life_day 纪律写进模块说明、persona 槽位改成写给她的话、INITIATIVE_REASONS 从注释变成代码并校验）；壳五处（生命卡渲染她的句子并删掉档位、进展卡／提议面板／反思卡去掉系统口吻、新增 initiativeReasonText）。
- **门禁**：`tests/test_person_voice_surface.py`（7 项），其中两条是**集合对照**（Core 的每个闸门理由都要有句子；每个信号两个档位都要有人话——当场抓到 expression/low 缺句）；浏览器旅程 ui 加一步（15 步）。
- **没做的**：她的内心生活仍然是空的（inner_thoughts 几乎没有生产者，且 maybe_capture_private 抓的是**用户**的话；inner.share 之后没有任何读者）——下一块砖。
- **文档**：`person-voice-surfaces-20261020.md`；路线图 §11.5 增量。

### P-31【P1，已修 2026-07-20】「我们之间的约定」Core 早有、壳上全无

- **怎么发现的**：这一轮先做了一次**全量对照**——Core 命令表 **147** 条，壳里用到 **72** 条，**75** 条没有界面。大多数「没界面」是**设计如此**（内部机制、无消费者的读面），但有一类是**真的缺面**：**关系约定**。
- **为什么它是真缺口**：Core 侧 `agreement.list` / `agreement.add` / `agreement.supersede` 一直在，而 §11.5 明写「关系约定影响后续倾听、建议、主动候选与沉默」——这些约定**在影响她的行为**，用户却既**看不到**也**没法新增**。
- **已做**：共同项目面板顶部多一段「**我们之间的约定**」——列出当前有效的约定（文本来自 Core）、输入框「记下」= 新增、每条一个「换一句」= `supersede`（Core 词表里**没有**删除命令，界面不发明不存在的「删」）；别的窗口变更时当前窗口重读。
- **真跑过**：`life-project.e2e.mjs` 加两步并通过（「写下的约定出现在列表」「换一句是替换而不是多一条」），该旅程现 **14 步**。测试 `tests/test_agreement_surface.py` 4 项。
- **没做的**：「项目事务读有写无」那一类（问题/决策/分歧能看不能改）**故意不建**——路线图已写明「用户直接表态的正门将来再提为必填——现在发明是猜测」。
- **文档**：`agreement-surface-20260720.md`（含 147/72/75 的全量对照底账）；路线图 §11.5 增量。

### P-30【P2，机器那半已闭 2026-07-20】§11.7「真实 ASR 听写」：第一次有真读数

- **挂着的是什么**：§11.7 的「真实 ASR 听写/试听九步人工清单（H5）」一直只有人工清单这一种验法——所有 ASR 测试都用**假 transport**，所以从没有读数回答过「请求到底发出去没有」「返回结构对不对」「它到底听见了什么」。
- **已做**：新脚本 `core/scripts/verify_asr_provider.py`，用**用户本机已配置的 ASR provider**（api.siliconflow.cn / XingChenAGI-XingChenGSR-V1.0，`asr_settings()` 与产品口径一致：环境变量 → 本地 provider-env.json，**不需要把密钥放进命令行**）跑真实链路；语料是**真实中文语音**（`dist/mimo-tts-eval/*.wav`，TTS 评测留下的五段），原文在 `mimo_tts_eval.CASES` 里，所以能**逐字比**。
- **读数**：5 个用例全部拿到非空转写，`requests=5`（**真的发出去了**——计数 transport 转发到真网络并数数），逐字相似度 0.8 / 0.8533 / **1.0（逐字命中）** / 0.6087 / 0.9032，合计 **0.833**、exact 1/5、时延 1.2–2.8 s，标记 `ASR_PROVIDER_OK`。
- **边界**：**真人麦克风音频**（噪声、距离、房间）完全未测（语料是 TTS 合成、干净无气口）；**九步人工清单**（H5）仍开放（要人在真机上按住说话、听回放、看口型）；相似度是字符级不是 WER，0.83 只说明「大致听对」，不构成质量声明。
- **过程中修掉的一个自己的错**：第一版用**包装** httpx transport 的类来数请求，而 httpx 会把 transport 当上下文管理器进入 → 请求**根本没出去**就报了 `__aenter__` 缺失；改成**继承** `httpx.AsyncHTTPTransport` 再覆盖 `handle_async_request` 才对。差点让「通路已通」这句话建立在一次没触网的读数上。
- **文档**：`real-asr-provider-20260720.md`；路线图 §11.7 增量。

### P-29【P2，已闭 2026-07-20】§11.4 的「真实 Provider 的 36/36 未复跑」——今天复跑了，全过

- **挂着的是什么**：路线图 §11.4 明写「仍未做，不据此关闭 11.4：真实 Provider 的 36/36 **本轮未复跑**（Provider 门槛读数仍是 2026-09-26 那次的）」。也就是说这项门槛**从 2026-09-26 之后就没再跑过**。
- **为什么现在能跑**：门槛用的 embedding profile 是 `api.siliconflow.cn / BAAI/bge-m3 / 1024 维`——正好就是用户本机已配置的那一套（`SORA_EMBEDDING_*`），而 `embedding_settings_from_env()` 本身就有「环境变量 → 本地 provider-env.json」的回落（产品口径），所以**评测不用手工注入密钥也能找到它**。
- **实测（2026-07-20）**：
  - `eval_all.py --only c1-open-memory-retrieval-provider --include-provider --max-provider-requests 2` → **PASS 36 passed, 0 failed**、EVAL_ALL_OK；
  - `eval_open_embedding_retrieval.py --max-requests 2` → 36/36、final Recall@5 **1.0**、误答率 **0.0**、时序 **1.0**、重要度覆盖/准确 **1.0/1.0**、trace 完整 **1.0**；embedding：model=BAAI/bge-m3、dim=1024、inputs=37、batches=[32,5]、**requests=2（上限 2）**、失败请求 0；
  - 同日**离线零 Provider 词法路径**也复跑一次：同样 **36/36**（与 2026-09-28 记录一致）。
- **边界**：**不据此关闭 11.4**——干净 Windows、真实 Shell/UI、`perf_all.py` 全量、长期稳定性、签名与发布验收照旧开放；这次复跑的样本量与 2026-09-26 同量级，长期稳定性仍未证明。
- **成本**：用掉了用户本机的 embedding 额度：37 个输入、2 个请求（可忽略）。
- **文档**：`open-retrieval-quality-20260926.md`（复跑记录一节）、路线图 §11.4 增量。

### P-28【P1，已修 2026-07-20】采纳之后「她做了什么」看不到——决定成了故事的结尾

- **缺的是什么**：提议里带着它说的那一步（`payload.project_id` / `next_step_id`），Core 也报得出最近步骤的阶段；但提议面板**只用一句话交代「已采纳 / 先不」**就结束了。
- **为什么这是缺口**：她真正去做那一步，只出现在**共同项目**面板——而用户刚做完决定的地方，恰恰不知道结果。
- **已做**：面板把提议与它说的那一步对上（先按 `next_step_id`，再按 `project_id`），于是「已采纳」可以接着变成「已采纳 · 还在等时机」→「已开始做 · 执行中 / 已完成 / 失败了（原因）」。步骤列表由 Core 的 `project.step.list` 提供（连接时就读），壳不自己猜。
- **测试**：`tests/test_initiative_follow_up_visible.py`（3，壳侧静态）+ 上一片的 2+4 项；全量 **3203 passed / 10 skipped / 0 failed（990.95s）**；新包 `dist/sora-portable-18/`。
- **边界**：**没有浏览器旅程**渲染这一段（要造出主动提议需要自治层真的产出候选）；「还在等时机」到「已开始做」之间的那一跳由 Core 的自主调度决定，壳只是如实转述。

### P-27【P1，已修 2026-07-20】采纳/忽略一个提议之后，那条提议**凭空消失**

- **现象**：Core 里有 `initiative_candidates` 表，状态从 `proposed` 变 `accepted`/`rejected`，点「接受」/「×」**真的记下来了**；但 `list_proposed()` **只返回 `proposed` 的行** → 你一决定，那条提议**从面板里消失**，界面上什么都不留。
- **同类缺陷**：和上一轮「做完了把目标吞掉」是**同一类**——一个动作发生了，却没有任何痕迹。用户视角是「我刚点的那个提议，到底算不算数？」。
- **已做**：Core 加 `InitiativeStore.list_decided()`（读回最近处理过的，带原文与状态），`initiative.list` 的应答同时带 `candidates` 与 `decided`（存储层是记录，窗口只是读者）；壳里决定之后**重新读列表**而不是本地删行（本地删行会让面板连「回答过什么」都没有）；面板下方多一段「最近处理过」，每条标一个词：**已采纳** / **先不**。
- **测试**：`tests/test_initiative_decided_store.py`（2，Core 行为）+ `tests/test_initiative_decided_visible.py`（4，壳侧静态）。
- **边界**：**没有浏览器旅程**渲染这一段（要在旅程里造出主动提议需要自治层真的产出候选）；提议被采纳后**她做了什么**仍在**共同项目**面板，不在提议面板——把两者接起来是另一片。
- **文档**：`initiative-decided-visible-20260720.md`。

### P-26【P1，已修 2026-07-20】浮窗：发送按钮原本在窗口底下 19px——**用户根本点不到**

- **怎么发现的**：给浮窗写了第一条真读数（独立入口 `float.html`，380×600 的窄栏）。第一次跑就红了：
  `send button is below the fold: bottom=619 viewport=600`。
- **根因**：对话日志有一条 `min-height: 176px`（给空态的三个「开场白」按钮留的高度），而浮窗那 260px 的面板
  扣掉内边距只剩 236px，放不下 176px + 输入区 → **输入区被顶出面板**。
- **这不是**最近几轮加的头像/时间造成的，它**一直存在**，只是从没有人量过——这正是 P-06 说的「未验」。
- **已修**：`.compact .chat-log { min-height: 0; }`（窄栏里那三个按钮本来就不渲染，176px 是白占）。
- **新增门禁**：`shell/e2e/float.e2e.mjs` + `core/scripts/e2e_float.py`，已进 `perf_all`（成员 `shell-float-e2e`，实测 7.5s）：
  走完引导 → 浮窗渲染 → **按视口量**输入框与发送按钮 → 真发一条看回话 → 无页面错误。
- **边界**：测的是浮窗**应用**这一层；原生窗口外壳（无边框、置顶、鼠标穿透、拖动）仍要真机——P-06 剩下的那一半。
- **文档**：`float-window-journey-20260720.md`。

### P-25【P2，已修 2026-07-20】每条消息旁该有头像——QQ 最显眼的那块

- **缺的是什么**：去掉名字标签之后（「你」/「早空」那行让对话像表格），说话人**只靠左右与颜色**分辨；而 QQ 那张脸是最显眼的一块。
- **已做**：每行消息旁一个小圆头像——她那边是「早」字标（默认形象是 Live2D，没有静止图可用），你那边是中性人形标记；布局照 QQ（她的在左、你的在右，`flex-direction: row-reverse`）。
- **真跑过**：ui 旅程现在 **14 步**（新增「每条消息都有头像锚点」一步）。测试 `tests/test_chat_qq_style_bubble.py` 8 项。
- **边界**：真要在气泡旁放她那张脸，得先有一个能静态渲染的版本（定格帧/截图），那是另一片。

### P-24【P2，已修 2026-07-20】真人聊天还差一层：消息时间与日期分隔

- **缺的是什么**：QQ 聊天里每条消息旁有**时间**，消息之间立着**日期分隔条**（今天/昨天/7月18日）。没有它们，「昨天那条」只能靠猜。
- **已做**：壳给每条消息一个时间（历史消息用 **Core 的 created_at**，刚到的消息用**到达时刻**，两者差不到一秒，文档里写明了）；渲染成气泡下面一行小灰字，跨天插一条居中的日期分隔条。
- **过程中抓到自己造的回归**：第一版把渲染改成遍历「带日期的行」，而那份行是从**原始消息表**算的 → 「流式中的行不渲染」（没有加载气泡）被绕回去。由静态测试发现（断言渲染必须来自**过滤后**的列表），已修。
- **真跑过**：ui 旅程现在 **13 步**（新增「消息有时间 + 当天首条带日期分隔条」一步）。测试 `tests/test_chat_qq_style_bubble.py` 7 项。

### P-23【P1，已修 2026-07-20】「做完了」把目标吞掉了——我上一轮自己引入的

- **现象**：上一轮加了「做完了」（`goal.status` → `completed`），但**做完的目标会从列表里消失**，界面上什么都不说。用户点完「做完了」，屏幕上那条就没了——看起来像**被应用吞了**。这和「加载气泡」是同一类缺陷：**发生了、却没有任何痕迹的事件**。
- **已做**：壳多读一份 `completed` 的目标，在列表下方用一行灰字写「最近做完：…」。做完的目标**离开在办列表**（做完的事不是在办的事），但**留有记录**。
- **真跑过**：e2e 里点「做完了」→ 那条离开列表，「最近做完」出现并带着它的标题（e2e goal 现在 **11 步**）。测试 `tests/test_goal_surface_wiring.py` **12 项**；e2e 全过（ui 12 / memory 13 / goal 11 / model-failure 7 / appearance 14 / vault-privacy 16+6）；全量 **3188 passed / 10 skipped / 0 failed（1611.61s）**；新包 `dist/sora-portable-12/`。

### P-22【P1，已修 2026-07-20】目标卡片把三个归属混在一栏（路线图 D2：壳侧无 owner 分段 UI）

- **缺的是什么**：路线图 2026-10-14 那一片就记着「壳侧无 owner 分段 UI」；而我前面做的目标卡片**正是**那个被合并的列表——用户的目标、她的目标、共同的目標在一栏里，只靠每行前面的「你的 / 她的 / 共同的」**标记**区分。§3 说的是「**不能混成一个待办列表**」：标记只是标注，不是分开。
- **已做**：卡片顶部加筛选段 **全部 / 你的 / 她的 / 共同的**；Core 的 `goal.list` 本就支持 `owner=`（存储层 §3 早就有），这一段把它变成**界面上真的能分开**。切分段会**重新读**（带 owner 过滤）而不是前端过滤——前端过滤仍然把三个归属混在一张列表里，只是看不见，那不叫分开。四次读（active/accepted/paused/candidate）**每次都带过滤**，少带一次就会把别人的目标漏回来。
- **真跑过**：e2e 里切到「她的」→ **你自己的目标消失**（卡片回到「还没有目标」），切回「全部」→ 又回来。
- **测试**：`tests/test_goal_surface_wiring.py` 11 项（含「三个归属是三份列表」与「每次读都带 owner」）；e2e goal 10 步全过。见 `goal-surface-20261019.md` §4.8。

### P-17【P1，已修 2026-10-19】模型超时被渲染成空气泡——用户看到的是「发消息没反应」

- **发现方式**：真人用免安装包实测后反馈「连没连上不知道，发消息没反应」。没有截图也定位了：直接读他运行留下的库——`runs.status=error`、`error=model_provider_timeout`、耗时 **30.87 s**，助手消息 **0 字节 + status=error**；而聊天只显示一个小小「未完成」。同一数据根早先**没配模型**那次（`offline-v1`）反而正常回话——这条对比把「连不上」与「模型超时」分开。
- **直接测量**：真实配置调适配器——冷调用首块 **13.28 s**、120 s 超时下 **4.59 s**；端点可达（`/models` 1.10 s、TCP 0.27 s），本机无代理变量。结论：30 s 只是刚好不够的安全垫。
- **已修两半**：① 壳：`RUN_ERROR_TEXT`（5 个适配器失败码 → 中文，**不**并进 `CORE_ERROR_TEXT` 以免污染 `make_error` 交叉核对）+ `describeRunError` + `message.errorText` + ChatPane `chat-run-error` 行（有句子时不再叠「未完成」）；没匹配到气泡时退回应用级错误条。② 超时：默认 30 → **60 s**，新增 `SORA_OPENAI_TIMEOUT_S`（1–600 s，env 或 provider-env.json），解析放进 `OpenAICompatibleModel.__init__` 让两条构造路径一致；`PROVIDER_ENV_ALLOWLIST` 43→44。
- **修后实测**：新包 `dist/sora-portable-3` 对**用户那份 state.db 的副本** + 他的真实配置跑一轮真对话：`first_chunk_s=2.16`、`terminal=done`、回复 5 字；上一版同数据是 `run_state:error:model_provider_timeout` + 0 字节。
- **测试**：`tests/test_provider_timeout_config.py`（10）+ `tests/test_chat_run_error_visible.py`（5）；全量 **3157 passed / 9 skipped / 0 failed（792.24s）**，`ruff` / `doc_claims` / `cargo test 55` / `pnpm build` 全过。见 `provider-run-error-visible-20261019.md`。
- **边界**：没做「自动改用离线模型」（产品决策）；60 s 不是保证，只是高于实测的安全垫且可调；当时的界面是「空气泡 + 未完成」由库与代码推断，真渲染由下一次真人实测补。
### P-18【P1，已修 2026-10-19，按用户要求】聊天气泡：不要「加载气泡」，改成 QQ 那种

- **用户原话**：「聊天的时候我不喜欢那个他回复会加载那种气泡，发了就发了，没发就没发」，补充「学习qq那种的」。原实现是：助手行一出现就是空气泡（正文「…」+ 小字「正在输入…」），文字再逐字填进去。
- **已做**：`ChatPane` 新增 `visibleMessages`——**仍在流式中的助手行不渲染**，正文只在有内容时渲染（空正文本身也是那个气泡）；等待提示按用户指定放在**对话区最上面、名称下面那一行灰字**（`App.vue` 的 `conversation-heading`：`data-testid="conversation-typing"`「早空正在输入…」，由 `activeRunId` 推导；空闲时那行回到「此刻，和你」）。
- **顺带修掉的不一致**：失败原因此前只在当次会话里（刷新后只剩「未完成」）。现在 `ConversationStore.snapshot()` 把失败助手消息的 run 错误带进 payload（只查失败行），壳再翻译成中文句子。
- **测试**：新 `tests/test_chat_qq_style_bubble.py`（5）、`tests/test_history_carries_run_error.py`（3）；旧断言被**改写**而非删除（`test_reply_burst.py`、`model-failure.e2e.mjs`），改写处都写了理由。e2e：model-failure 7 步、ui 12、memory 13、appearance 14 全过；全量 **3165 passed / 9 skipped / 0 failed（662.63s）**。新包 `dist/sora-portable-5/`。见 `qq-style-chat-bubble-20261019.md`。
- **边界**：没去掉 Core 的逐字推送（只是不渲染中间态）；等待期间只有那一行提示与悬浮窗的「正在回应你」。
### P-19【P1，已修 2026-10-19】目标面：Core 早有目标生命周期，壳一次都没用过

- **缺的是什么（不是「少个面板」）**：Core 侧 `goal.propose / goal.accept / goal.explain / goal.list` 早就通了；而 `shell/src` 里 `goal` 只出现在注释里。后果：**她的提案用户看不见**——而 store 规定没有成功条件的提案不能被采纳（§4），所以看不见的提案=永远无法被同意；也没人能问「她现在在忙什么、为什么是这个」。路线图早就写着「壳侧无提案 UI / 壳侧无解释 UI」。
- **已做**：① 壳：`GoalCard.vue`（新）+ composable 的 `acceptGoal/explainGoal/refreshGoals` + 对话栏里的卡片（她的提议含「算完成的条件」、正在推进的每条一个「为什么是这件事」、解释块含血脉与下一步）；② Core：`autonomy.py` 的四个改目标的命令现在 `ctx.emit("goal.state", ...)` **推给所有窗口**——命令应答只回到请求方，实测没有广播时提案在另一个窗口**不出现**。
- **过程中量到的三个真问题**：① 同一种事件类型不能都当广播（`goal.state` 既是查询应答也是变更通知，第一版都当广播 → **请求风暴**，e2e 里表现为一次读都没完成）→ 现在只认没有 `reply_to` 的帧；② 采纳把状态改成 `accepted`，而壳只读 `active` → 用户点采纳的瞬间**目标从屏幕消失** → 现在读三份状态、显示两份列表；③ `goal.explain` 不带 id 解释的是「她现在在忙的那个」，刚采纳还没开始的目标会得到「她现在没有正在推进的目标」→ 每条目标各有一个解释自己的按钮，并区分「答 null」与「没问过」。
- **测试**：`tests/test_goal_broadcast.py`（3，Core 广播行为）+ `tests/test_goal_surface_wiring.py`（6，壳侧接线静态）；真浏览器旅程 `core/scripts/e2e_goal.py` 6 步 `GOAL_UI_E2E_OK`（第二个 WS 客户端提提案 → 壳里出现 → 点采纳 → 进入目标列表 → 点「为什么是这件事」→ 解释里有它）；**全量 3174 passed / 9 skipped / 0 failed（951.27s）**，其余四条 e2e（ui 12 / memory 13 / appearance 14 / model-failure 7）全过；新包 `dist/sora-portable-6/`。见 `goal-surface-20261019.md`。
- **边界**：卡片只展示不新建（提目标仍是 Core 的事）；解释内容是 Core 现成行的组合，没有新推理；没做「先不」按钮（store 侧没有「拒绝候选」的语义）。
### P-20【P1，已修 2026-07-20】QQ 渠道：链路从未被一个真 Core 走过

- **缺的是什么**：QQ 官方机器人是**出站**的（QQ 推事件到我们的 WS，我们用 REST 回话），适配器本身测得很厚（`tests/test_qq_adapter.py` 约 1300 行 + 完整的假 QQ 服务，含「token 打错主机」的哨兵路由），但那些用例**只驱动适配器本身**——「适配器 → 网关 → 认领 → 对话轮 → 回复 → REST」整条链路**没有被任何真 Core 走过**。适配器自己的 docstring 就写着「真实 QQ 号收发仍未验收：全部用例只打本地假服务」。
- **已做**：新脚本 `core/scripts/verify_qq_channel.py`（**已进 perf_all**：成员 `qq-channel`、component `gateway`）：起本地替身 + 起**真 Core**（`python -m sora`，SORA_QQ_* 指向替身）→ 等适配器连上并 Identify（intents=33554432）→ 从被允许的 openid 推一条 C2C 私聊 → Core 回答 → 回复经 REST 回到**同一个 openid**（kind=c2c、msg_type=0、61 字），并检查 token 没打到业务主机、业务流量没打到 token 主机。实测 `perf_all --only qq-channel` → **ok 2.8s / PERF_ALL_OK**。
- **真人怎么打开真 QQ（产品侧其实早就齐了，缺的是说明）**：① QQ 开放平台注册机器人拿 AppID/AppSecret → ② 设置 → 模型与声音 → QQ 官方机器人填入（密钥 DPAPI 本机加密） → ③ 打开**配对窗口** → ④ 用**自己的 QQ** 给机器人发一条私聊（你的 openid 只能这样被学到）→ ⑤ 设置 → 渠道 → 采纳那个 openid（会重启 Core，允许名单只在启动读一次）→ ⑥ 渠道页应显示「已连接 · 已收 N 条 · 已回 M 条」。
- **诚实边界**：**真实 QQ 收发仍未验收**（需真凭据/真网络/真机器人）；官方被动回复窗口（单聊 4 次/群聊 5 次）能否照单全收要等真机；本片只走了单聊，群聊事件构造器在替身里有但没跑。
- **文档**：`qq-channel-20261020.md`。
- **门禁**：全量 **3175 passed / 9 skipped / 0 failed（1059.06s）**；五条 e2e（ui 12 / memory 13 / goal 6 / model-failure 7 / appearance 14）全过；`perf_all --only qq-channel` **ok 2.8s / PERF_ALL_OK**；新包 `dist/sora-portable-7/`。
### P-21【P1，已修 2026-07-20】目标面补上「用户自己设定目标」，并修掉一个词表错与一个读竞态

- **缺口**：目标卡片只能**采纳**她的提案，用户**没法自己写一条**——于是「目标」始终是她的词汇，不是两人的。
- **已做**：卡片加「＋ 设定一个目标」（标题 + 类型）→ `goal.create`（owner=`user`；Core 的 `create_goal` 是快路径，直接落 `active`、**不要求成功条件**——那个要求属于候选边，她的提案在那里）；**卡片改为始终渲染**，否则「一个目标都没有」时正是入口最该存在的时刻却够不着（空时只留一行提示 + 按钮）。
- **顺带修掉两个真问题**：① **我上一版把 Core 的类型词表记错了**（卡片写 `task/habit`，Core 真实阶梯是 `value/development/project/activity`）——一个「成长方向」的目标会被标成 Core 根本不写的词；现在按 Core 的词表标，并有测试**直接从 `life.py` 读阶梯**来校对。② **慢的一次读可以盖掉新的一次**：采纳触发两次重读（命令应答 + 广播），慢的那次读的是采纳**之前**的状态、后到就把新状态盖回去（用户刚点采纳、目标却不见了）→ 现在每次重读带令牌，**只应用最新那次**。
- **e2e 自己也修了竞态**：它等的是「列表容器出现」而不是「那句话出现」，而容器里本来就有用户自己那条目标 → 断言在重读落地**之前**就读了列表；改成等**带那句话的列表**。（产品缺陷与测试缺陷分开记。）
- **顺带抓到一个真布局缺陷**：卡片最初是聊天栏的**兄弟节点**，它占掉了那一栏固定高度的一部分 → **发送按钮被页脚盖住**（memory 旅程）、**掉到屏幕外**（appearance 的手机端断言）。压扁卡片不够——问题不是它多高，是它在栏外。现在卡片渲染在**可滚动的对话流里**（`ChatPane` 的 `#top` 插槽），跟着对话滚，**占不到输入区的位置**；代价是目标列表要往上滚才看得到。
- **测试**：`tests/test_goal_surface_wiring.py` **11 项**（含词表校对、令牌守卫、卡片必须待在可滚动对话流里、三个归属是三份列表）；`tests/test_vault_key_source_note.py` **3 项**；`tests/test_database_key_rejected.py` **13 项**；真浏览器旅程 `core/scripts/e2e_goal.py` **10 步 GOAL_UI_E2E_OK**（含归属分段两步）；e2e 全过（ui 12 / memory 13 / goal 10 / model-failure 7 / appearance 14 / vault-privacy 16+6）；全量 **3187 passed / 10 skipped / 0 failed（912.69s）**；新包 `dist/sora-portable-11/`。
- **补上「做完了 / 先放一放」**：Core 的 `goal.status` 有完整 §4 词表而壳一次没用过 → 目标只能被设立与采纳，**不能被结束**。现在每条目标两个动作（`completed` / `paused`），放一放的目标**仍留在列表**并标「已放一放」（消失会被读成「没了」）；壳现在读四份状态、展示两份。
- **skip 数量说明**：同一棵树在低负载下是 **9 skipped**，多出的那一个是 `test_subproc_bounds` 里「本 OS 随父进程回收子进程」的分支——那轮我同时在跑 tauri 编译，机器负载高；它不是新增测试的跳过（新增/改动的 19 项全 passed）。
## 5. 合并/提交计划

### 5.0 已执行（2026-10-19，本树绿之后）

- `0443182` `feat(shell): 启动失败不再静默 + WebView2 档案目录回退` —— 组 A（含还原未清理的变异、NUL 修复、`test_source_hygiene`、`.gitignore` 两行、`run-app-*.ps1`）。
- `637b806` `feat(core+shell): sealed boot 默认开启（S4）+ 首屏/运行时常驻 + 错误文案一次收口` —— 组 B+C 合并（38 文件，因 App.vue/useCompanion/VaultPanel 三片同文件混改，按 hunk 拆会产生红掉的中间提交）。
- 第 3 个提交即**本文件首次所在的 docs 提交**（组 F）：路线图增量 + 交接 §6.189 + 本汇总 + 一处 EOF 空行清理。
- `350d564` `test(e2e): 补回 deferred 通知的覆盖 —— SORA_SEALED_BOOT=0 的 dedicated journey`（P-04）：sealed 14 步 + legacy 6 步，`deferred=1 / failed=0`。
- `fa68856` `test(perf): sealed boot 的两条真 Core 判据进 perf_all（P-03）`：vault 组件两成员，`perf_all --quick` 与 `--component vault` 全过。
- `787ba0b` `fix(shell): 第三类错误文案——直接边界的技术原因进「中文句子（技术原因：raw）」`（P-08 第一半）：9 处直接边界 + appearance e2e 真渲染 12 步。
- `fcf7dfb` `test(core): 错误 code 词表闭集——推翻「34 个动态 code」的记录，补 3 个传输层 code`（P-08 第二半）：209/209 字面量、补 bad_request/unauthorized/unsupported_protocol、闭集栅栏。
- `3f841f6` `feat(vault): 转换三窗口崩溃注入（S5 第一半）—— 真实 kill 测试推翻 U4 的 sidecar 风险`：CONVERSION_CRASH_WINDOWS_OK + vault 组件第三成员。
- `a4d33ae` `fix(scripts): 崩溃窗口脚本的临时目录改用显式 dir`（首次全量 test_temp_root 红，已修）。
- `abc0b89` `test(vault): U5 收口——转换后的库在保险库派生钥匙下也跑一轮（并收进 perf_all）`：vault 组件第 4 成员，env-key + vault-key 两 case 全 PASS。
- `31b92e6` `test(gate): 真启动可见性进 perf_all（P-01 门禁半）`：shell-visibility 成员 + 诚实跳过 + 二值判据。
- `575fdf9` `fix(gate): shell-visibility 自建数据根 —— 干净机不再「永远跳过」`：脚本自建最小数据根；直跑 SHELL_VISIBILITY_OK（33/40）。
- `75f3dd6` `docs(vault): P-02 从读码变实测——回滚归档是 1 MB 明文整库、用户不知情；决策草案就绪`：探针 + 四路决策草案。
- `574e709` `feat(vault): P-02 选项 A —— 明文回滚副本现在会告知用户（不改数据）`：payload 字段 + 面板提示 + 旅程 16 步渲染断言。
- `6c05be1` `fix(runtime): 关闭时释放 VaultService 的全局 page-key resolver（R8 剩余半）`：run_forever finally close + 2 项测试。
- `01df28d` `test(vault): U6 关闭——startup_unlock 不依赖 engine（无 DB 文件也能解锁）`：3 项测试，产品代码零改动。
- `2ee957d` `feat(shell): P-07 —— WebView2 档案目录被切换时告知用户（不改数据）`：CoreStatus 可选字段 + 可关闭通知 + appearance 14 步真渲染。
- `5bceafd` `test(runtime): U2 关闭——assemble_runtime 的后置接线不依赖「半成品 ctx」`：静态顺序 + 真实装配 2 项测试，产品代码零改动。
- `199133d` `test(ipc): U3 关闭——holder 迁移 emitter 的写法是 swap()，补测生产调用`：2 项测试覆盖 `CoreContextHolder.swap()` 的 emitter 迁移/幂等与开着的 socket 迁移（原测试只覆盖 `.current =`）。

**U9 之后（本片）**：`verify_page_key()` + `DatabaseKeyRejectedError` + `app.py` 无名 traceback 修掉 + 两来源不一致每进程告警 + `tests/test_database_key_rejected.py`（8 项）+ REFUSALS 门禁 3→4 条；见 `key-source-conflict-20261019.md`。全量 **3133 passed / 9 skipped / 0 failed（743.48s，exit 0）**，日志 `dist/lead-pytest-20261019u.log`。

**3123 的最终绿在 `199133d` 上**：同一条命令 → 3123 passed（580.95s），日志 `dist/lead-pytest-20261019s.log`。

前提：**先满足 P-05**（当前树的一次完整绿）再提交；全程 `git add -- <显式路径>`，不用 `git add -A`。组内自带测试与验证脚本，避免「测试依赖未跟踪文件」的形状。

**Lead 收敛后的执行分组（4 个提交，按顺序）**：A → B（含原 D、E）→ C → F。原因是 `App.vue`/`useCompanion.ts`/`VaultPanel.vue` 同时承载 sealed 解锁屏、错误文案接线与前端运行时改动，按 hunk 拆会产生自身红掉的中间提交；A 与 C 的文件集与 B 不重叠，可独立成立。

### 组 A：GUI 失败可见性 + WebView2 档案目录回退（Rust 侧）

- 路径：`shell/src-tauri/src/lib.rs`、`shell/src-tauri/Cargo.toml`（+1 特性 `Win32_UI_Shell`）、`core/scripts/verify_shell_visibility.py`（新）、`run-app-sandbox-safe.ps1`（新）、`run-app-current-core.ps1`（新）、`docs/compose/spec/gui-failure-baseline-20261019.md`、`gui-failure-not-silent-20261019.md`、`gui-failure-verification-20261019.md`、`webview-data-dir-fallback-20261019.md`、`webview-data-dir-verification-20261019.md`。
- 建议信息：`fix(shell): 窗口起不来不再静默 + WebView2 档案目录按进程写入范围回退`；正文写清两片各自的门（`cargo test 53`、真启动 0 弹窗）与**根因未确证**。
- 追加（Lead 本轮）：`tests/test_source_hygiene.py`（新栅栏）、`docs/compose/spec/source-mutation-left-in-worktree-20261019.md`（还原记录）。`run-app-*.ps1` 作为开发者工具入库（文件头写清了本机沙箱前提）。
- 前置检查：`cargo test` + `shell_cargo_test.py` + `verify_shell_visibility.py`（真启动）。**不要**把 `lib.rs` 拆成两个提交——两片改的是同一文件的不同段，按 hunk 拆只会制造不可独立运行的提交。

### 组 B：sealed boot S3/S4 + 默认翻转（Core + 壳 + 测试）

- 路径：`core/src/sora/app.py`、`core/src/sora/config.py`、`core/src/sora/ipc/handlers/continuity.py`、`core/src/sora/ipc/server.py`、`core/scripts/verify_sealed_boot.py`、`core/scripts/verify_vault_boot_matrix.py`、`core/scripts/probe_sealed_window.py`（新）、`shell/e2e/sealed-window.probe.mjs`（新）、`shell/e2e/vault-privacy.e2e.mjs`、`shell/src/App.vue`、`shell/src/components/VaultPanel.vue`、`shell/src/composables/useCompanion.ts`、`tests/test_sealed_boot_s2b.py`、`tests/test_vault_stage_conversion_ipc.py`、`tests/test_vault_matrix_verifier_bookkeeping.py`、`tests/test_core_context_contract.py`、`docs/compose/spec/sealed-window-u1-measured-20261019.md`、`sealed-window-s4-verification-20261019.md`、`privacy-vault-conversion-design-20261019.md`。
- 建议信息：`feat(vault): sealed boot 默认开启 + 壳侧解锁屏（W1–W4）与转换状态新鲜度修复`。
- **必须先解决的问题**：`App.vue`/`VaultPanel.vue`/`useCompanion.ts` 与「错误文案」「前端运行时」两片**同文件混改**。选一条：① 按 hunk 拆（逐段 `git add -p`，每个中间态都要能编译）；② 把这几片作为**一次主题提交**。**推荐 ②**，理由与 `commit-plan-20261019.md` §2 对 `coreErrorText.ts` 的判断同构：只提交映射不提交接线，那个提交自身就是红的。

### 组 C：前端性能与运行时

- 路径：`shell/src/avatar/cubismCore.ts`（新）、`shell/src/avatar/cubismRenderer.ts`、`shell/src/components/AvatarStage.vue`、`ChatPane.vue`、`InitiativesPanel.vue`、`PresenceScene.vue`、`ProviderConfig.vue`、`RecentActivityCard.vue`、`shell/index.html`、`shell/float.html`、`shell/vite.config.ts`、`shell/e2e/appearance.e2e.mjs`、`docs/compose/spec/frontend-perf-slice-20261019.md`、`frontend-runtime-slice-20261019.md`。
- 建议信息：`perf(shell): 首屏瘦身（Live2D 按需）+ 头像常驻与面板惰性挂载`。
- 前置检查：`pnpm build` + `e2e_ui`（12 步）+ `e2e_appearance`（11 步）。

### 组 D：用户可见错误文案（Core → 壳边界）

- 路径：`shell/src/lib/coreErrorText.ts`（新）、`tests/test_core_error_text_covers_codes.py`（新）、`docs/compose/spec/core-error-text-at-the-shell-boundary-20261018.md`。
- 建议信息：`fix(shell): Core 诊断不再原样进用户眼睛——26 码 → 中文，诊断留作技术原因`。
- 注意：网关那半（`gatewayErrorText.ts` + 33 码）**已在 `da59cdb` 提交**；本组只补 Core 那半。因 `useCompanion.ts` 的接线在组 B，**本组单独提交会是红的**——并入组 B，或把组 B 排在前面。

### 组 E：测试维护（栅栏收窄 + red-suite）

- 路径：`tests/test_reply_hold.py`、`docs/compose/spec/red-suite-repair-after-sealed-window-20261019.md`。
- 建议信息：`test: 词表栅栏收窄到裸字段 + 恢复 deferral 断言（并如实记下覆盖缺口）`。

### 组 F：路线图与交接

- 路径：`docs/spec/sora-overall-plan.md`、`docs/compose/spec/handoff-20260922-perf-polish.md`。
- 建议信息：`docs: 路线图 §11.6 补 U1/S4 增量 + 交接 §6.188`。前置：`doc_claims.py` 通过（它核对索引名/脚本名/测试名是否仍存在）。

### 明确不提交

- `core/src/sora/application/shared_project.py`、`core/src/sora/presence/agenda.py`：仅 mtime 变化，`git diff` 为空。
- 垃圾/临时（13:22 见到、13:35 已不在列表）：`$null`、`core/uv-*.lock`；`core/tmp*` 若再出现同样排除。建议把 `$null` 与 `core/uv-*.lock` 写进 `.gitignore`（**本片不改**，留给提交者）。
- `dist/`（日志、截图、`_s4_verify/`）、`output/`、`core/.venv/`：已被 gitignore，不入库。
- ~~不属于本分组的并发产物~~：`source-mutation-left-in-worktree-20261019.md` 与 `tests/test_source_hygiene.py` 是**本轮 Lead 自己**写的，已随组 A 提交（见 §0.1 的现场更正）。
- 待定：`run-app-*.ps1` 是否作为**开发者工具**入库（它们解释了本机沙箱下怎么起壳，但含本机路径假设）。若入库，放组 A 并在正文写清适用条件。

## 6. 下一步建议（按优先级）

1. ~~**先把当前树的绿拿到手**（P-05）~~ **已闭**：ruff / pnpm build / cargo test 55 / doc_claims / 协议零漂移 / 三条 e2e / perf_all 均已拿到；在 `199133d` 上取到最终全量 **3123 passed / 9 skipped / 0 failed（580.95s）**，见 §1.6 与 §5.0。
2. **真人无沙箱复跑一次壳**（P-01）：唯一能把「沙箱」与「代码回归」分开的实验。**必须真人 + 外部条件**（关掉 DeepSeek Harness 后重启）。
3. ~~**把真启动可见性收进自动门禁**（P-01 后半）~~ **已做**：`shell-visibility` 进 perf_all（long_running），脚本自建数据根、前置缺失诚实跳过，`--only` 直跑 22.1s；剩余是真人无沙箱复跑（P-01 本体）。
4. **对 P-02 做产品决策**（明文回滚归档）：不能由工程单方面决定；决策前不要把 §11.6 的「已加密」说成完成。**需要真人拍板**。
5. **S5**：崩溃注入已实测（`CONVERSION_CRASH_WINDOWS_OK`，进 perf_all quick）；**R8 的「两个 VaultService」在代码上已不成立**——两个构造点条件互斥（`app.py:324` 仅在有 vault 时建，`:556` 仅在 preflight 没建时兜底），每次启动至多一个实例；剩余「单实例从不 `close()`」**已修**：run_forever 在 dispose_engine 之后调用 `vault_service.close()`（正常装配与 sealed 未完成两形状都覆盖），2 项测试；见 `vault-service-shutdown-close-20261019.md`。
6. ~~**U5 已关闭**~~：转换后的库在保险库派生钥匙下也能跑一轮（`CONVERTED_DB_SERVES_OK`，env-key + vault-key 两 case），已进 perf_all。见 `converted-db-serves-vault-key-20261019.md`。
7. **把前端两片并入 D4 原生实测清单**（P-06）：web 读数已足够好，缺的是原生窗口与浮窗的同一组读数。
8. **P-09 的现场已安静**：本轮多轮检查未再观察到并发写入者；`.gitignore` 已收 `$null`/`uv-*.lock`，提交仍沿用显式路径。
9. **U6 已审查并关闭**：`startup_unlock()` 不依赖 engine，便利库/隐私库在无 DB 文件下行为正确；3 项测试。见 `vault-unlock-without-engine-20261019.md`。
10. **U2 已审计并关闭**：`assemble_runtime` 的后置接线不依赖「运行中的 ctx 已完整」（emitter 构造时可用；observer 只在步骤完成时触发，而 heartbeat/gateway 在 assembly 之后才启动；runs/tools/committer 在 return 前赋值）。2 项测试。见 `assemble-runtime-ctx-completeness-20261019.md`。
11. **U3 已关闭**：`CoreContextHolder.swap()` 就是 emitter 迁移 API（S2a 实现、S2b 生产调用），读循环每帧重挂是第二层保障；补 2 项测试覆盖 `swap()` 本身（原测试只覆盖 `.current =`）。见 `holder-emitter-swap-20261019.md`。
12. **U9 工程半已关闭、决策半待产品**：两来源冲突从「36 帧 codec traceback、真启动 112 行」变成「有名字的拒绝、启动 4 行、末行即句子」，并每进程告警一次谁被忽略；**没有**决定两来源都在且不同时文件该用哪把。见 `key-source-conflict-20261019.md`（P-16）。

## 7. 本文件没做的事

- 没有运行任何测试/构建/lint/e2e；§1.5 的读数全部转引日志或切片文档。
- 没有验证 §5 的分组在每个中间提交上可编译/可运行（这需要真正 `git add -p` 与试跑，属提交者）。
- 没有读完 `docs/compose/spec` 全部文档：§3 覆盖 10-15–10-19 的 73 份带 `status:` 行的切片中的主要项，其余按主题合并成一句（3.7）。