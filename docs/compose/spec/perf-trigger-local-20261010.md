# E12 设计：perf_all 本地半自动触发（2026-10-10）

- 状态：设计+实现（波次二基建；完成后回填 [S5]）
- 服务目标：plan-review §2.1 E12「perf_all 自动触发（仓库无远端无 CI，
  只能手动收口）」；§0.3 P2 行
- 判定（授权代做）：**本地 pre-push git hook + 约定文档**，不假装 CI

## [S1] Problem

perf_all 已是 25 成员的门，但它只在人记得时手动跑。ui.e2e 在树上
烂了几周没人发现的教训（perf_all.py 注释原文记录的就是这件事）说明
「门存在」与「门被跑」是两回事。本仓库无远端无 CI，任何「自动触发」
都只能是本机约定。

## [S2] Design

1. **pre-push hook**（`scripts/hooks/pre-push`，bash）：push 前跑
   `perf_all.py --quick`（quick 档 ~20s，不跑长场景与 e2e 全家）。
   语义：
   - 失败 → 阻止 push（exit 1），输出落 `dist/pre-push-last.log`；
   - `SORA_SKIP_PERF=1` 环境变量显式跳过（跳过时 hook 打印提醒，
   不是静默）；
   - hook 未安装时什么都不发生（opt-in 安装，见 3）。
2. **安装器**（`scripts/install_hooks.py`）：把 hook 复制进
   `.git/hooks/pre-push`（幂等：内容一致则跳过）。**不自动安装**——
   运行 `uv run python scripts/install_hooks.py` 是每个开发者自己的
   明确动作；安装器只写 `.git/hooks/`（本地目录，不进版本库）。
3. **约定文档**：AGENTS.md 开发命令节加一行安装命令与跳过变量；
   hook 文件头注释写满语义（谁读代码谁明白）。
4. 完整档仍手动：hook 只跑 quick（push 高频动作不能挡 30 分钟长跑）；
   波次收尾/发版前的完整档跑法照旧由人判断——这是「半自动」的
   诚实边界，不假装全自动。

## [S3] Verification（计划）

- hook 单测不现实（需要真实 push）；验证面：安装器幂等测试
  （tests 内 subprocess 跑两遍断言 .git/hooks/pre-push 存在且内容
  一致）+ hook 脚本 bash -n 语法检查 + 一次真实的手动触发演练
  （直接执行 hook 文件，断言 quick 门绿时退出 0）。
- lint：hook 是 bash 不进 ruff；install_hooks.py 进 scripts lint。

## [S4] Limitations / not accepted

1. pre-push 只在有人 push 时触发；本仓库当前甚至无远端——hook 的
   实际触发频率取决于未来的远端设置。这是约定能到达的边界。
2. quick 档不含长场景/e2e 全家/冻结烟测；完整档时机仍由人定。
3. hook 不自动安装、不进 CI（无 CI 可进）；「自动」的最高本地面
   就是 opt-in 的本地 hook。

## [S5] Verification（实际执行结果）

- 状态：已实现并收口（2026-10-10）。`scripts/hooks/pre-push`
  （quick 档、失败阻断 push、`SORA_SKIP_PERF=1` 显式跳过且公告、
  日志落 `core/dist/pre-push-last.log`）+ `core/scripts/install_hooks.py`
  （幂等安装器，改动时备份旧 hook，不自动安装——opt-in 是诚实边界）+
  AGENTS.md 开发命令首行安装约定。
- 测试 `tests/test_install_hooks.py` 2 项：安装器幂等（两遍运行第二遍
  "already up to date"、字节一致）；hook 脚本 bash 语法检查。
- 过程坑（如实记录，测试注释已固定）：裸 `bash` 在 pytest subprocess 里
  解析到 `C:\Windows\System32\bash.exe`（WSL 启动器，拒收 Windows 路径
  → returncode 1），而终端里 `which bash` 给 Git Bash——PATH 顺序因
  调用环境而异。修法：测试显式固定 Git Bash 已知路径，找不到则 skip
  （诚实降级，不假装覆盖没装 Git 的机器）。
- 门（实际执行）：定向 1 passed / 1 skipped（skip 即上述路径固定的
  语义）；ruff 全绿（install_hooks.py 进 scripts lint 范围）；
  `bash -n` 直跑 exit 0。全量 pytest 见波次二收尾轮（+2 测试）。
- 边界重申（[S4]）：本仓库当前无远端，hook 的实际触发频率取决于
  未来远端设置；quick 档不含长场景/e2e/冻结烟测，完整档时机仍由
  人定——「半自动」不假装全自动。

## [S5.1] 30 分钟那条前提已被实测推翻（2026-10-18）

**[S1] 与 [S2] 里都有一个现在时的前提是错的，本片测了并更正。**
（保留原文不改：它们记录了当时的判断，改写会掩盖判断依据变过。）

**（一）成员数：写的 25，实际 28。**
[S1] 原文「perf_all 已是 25 成员的门」。现在 `DEFAULT_PERFORMANCE_REGISTRY`
注册 **28** 个成员（2026-10-17 加 `frozen-staleness`，另有两条同期加入）。
quick 档跑 9、跳过 19（原文按 25 记，现按 28 记）。

**（二）完整档耗时：写的「30 分钟」，实测约 4–5 分钟。**

```text
2026-10-18 首次全量：ran 28 step(s) in 244.9s   PERF_ALL_OK
2026-10-18 复跑    ：ran 28 step(s) in 243.7s   PERF_ALL_OK（重建产物后，无 stale）
2026-10-18 再跑    ：ran 28 step(s) in 290.9s   PERF_ALL_OK（附 STALE ARTIFACTS）
```

最慢的成员是 `cancel_latency`（33.5s）与 `session_stability`（约 30–36s），
**没有任何成员接近它 1800s 的硬期限**。

**为什么这条更正有用**：[S2] 用「push 高频动作不能挡 30 分钟长跑」论证
「hook 只跑 quick、完整档交给人」。若真实成本是 ~5 分钟而不是 30，这条论证的
**代价项缩了约 6 倍** —— 值不值得改 hook 是产品判断（本片**不改**，也没有改），
但判断所依据的数字必须是当前的。三个「记录里的数字」本会话已误导过三次：
「30 分钟」、检索测试的「2.38x」、`MAX_LIMIT` 的「选的不是测出来的」。

**未做（重申）**：本片没有改 pre-push hook。它只存在于 `.git/hooks/pre-push`
（**未被 git 跟踪**），且「完整档是否进 hook」是工作流决策，不是我能替
owner 拍板的。相关状态项登记在 `sora-overall-plan.md` 的 P2 行
（该文件当前由另一片在改，本片未动）。
