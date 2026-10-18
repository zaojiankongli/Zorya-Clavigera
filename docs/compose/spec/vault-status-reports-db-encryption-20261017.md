---
feature: vault-status-reports-db-encryption
status: product change (reporting only); 4 tests; leak fixed
updated: 2026-10-17
baseline: 未提交工作树
---

# 保险库说"已解锁"，数据库却是明文——把这句话还回去

## 1. 起因：最长的那个开放缺陷，但换一个问法

`state.db` 停留在**明文**（第 22–24 轮实测：四次连续启动、每次保险库都解锁成功，
`state.db` 头部**每次都是 `PLAINTEXT`**）。根因早在代码里写着（`backup.py:38-46`）：

```text
engine 在 app.py:216 建好
vault 在 app.py:287 才构造、:292 才 unlock
```

**`create_engine` 问钥匙的那一刻，钥匙还不存在**，而且**没有任何东西事后转换已有数据库**。

> **本片发布后的修正（同日，由截图审阅触发）**：本文最初把这件事写成
> **"隐私库"**的问题。**实测两种模式都停在明文**：
>
> ```text
> mode         vault state  reported mode  db_encrypted  file header
> convenience  unlocked     convenience    False         PLAINTEXT
> privacy      unlocked     privacy        False         PLAINTEXT
> ```
>
> 所以**这不是隐私库的边缘情形，而是默认安装（convenience）的常态**——
> 那条警告在**普通安装**上就会亮，覆盖面比原文写的大。
> 而第 23 轮的实测更精确：**单纯把保险库挪到 `create_engine` 之前，
> convenience 变 ENCRYPTED、privacy 那格仍 PLAINTEXT**（privacy 开机按设计 sealed，
> 采样时依然没有密钥）——所以"开机顺序"这个说法**只在 convenience 成立**。
> §11.6 第 60 行也早已把「**普通 SQLite 与备份库仍明文**」记成已知缺口。
> **故：明文不是本轮新发现的缺陷，本轮新发现的是"界面没说"这件事。**

第 23 轮还实测过：**naive 的重排会把已有安装搞砖**
（`sqlcipher3.dbapi2.DatabaseError: file is not a database`）。

**所以"改启动顺序"是产品决策，不是本轮该顺手做的事。**
但另一件事**没有人做过**：**用户能不能知道这件事？**

## 2. 实测：界面在说一句让人安心的半真话

按 app 的顺序真实引导（engine 先、vault 后），建隐私库、解锁：

```text
after create_engine : state.db = PLAINTEXT
after unlock(password): state=unlocked mode=privacy
state.db now         : PLAINTEXT
```

而 `vault.state` 这个 IPC 事件发布的内容是：

```text
exists=True  state='unlocked'  mode='privacy'  locked=False  last_error=None
```

**没有任何一个字段提到"数据库是否加密"**（`status mentions DB encryption at all: False`）。
壳里 `VaultPanel.vue` 据此渲染成 **「已解锁 / 隐私锁定」**——
**用户看到的是"保护中"，而磁盘上的数据仍可被直接读取，锁定保险库也不会让它变得不可读。**

**这不是"再加个功能"，是把一句已经存在的事实还回去。**

## 3. 修法：只报告，不转换

**故意把"报告事实"和"改变事实"分开**：转换明文库是产品决策（且已知会搞砖安装），
本轮**只让真实状态可见**。

- `VaultStatus` 新增 `db_encrypted: bool | None`（**None = 无法判定**）。
- **判据是文件，不是保险库对象**：`header_is_plaintext_sqlite()` 看头部——
  与 `backup.py` 只对"确实加密的文件"用钥匙是同一套推理。
- **无法判定时返回 None，绝不猜**。没有接路径（所有既有测试都是这种）、文件不存在、
  读不了 → `None`。**返回 `False` 会虚报、返回 `True` 会撒谎。**
- `app.py` 把 `paths.db_path` 传进去（`create_engine` 那行之前就已可用）。
- 壳：`VaultPanel.vue` 只在**能判定**时渲染一行「数据库：未加密（明文文件）」/「已加密」，
  并在明文时给出说明；**`null` 时什么都不显示**，不制造假警报。
- 同步补 `useCompanion.ts` 与组件内**两处** `VaultStatus` 类型——
  **第一次构建就红了**（`TS2339: Property 'db_encrypted' does not exist`），
  **因为我只改了 composable 里那一处，组件里还有自己的一份声明**。

## 4. 顺手挖出一个真缺陷：全局钥匙解析器会泄漏

写测试时出现**"单跑绿、进套件红"**——这正是**泄漏**的签名。追下去：

`VaultService.__init__` 把 page-key resolver 注册进 `db.py` 的**模块级列表**
（`_DB_KEY_RESOLVER`），**没有任何东西在对象销毁时摘掉它**。
于是**一个已经离开作用域的服务，仍握着一个"已解锁"的 vault**，
继续把 DEK 交给**同进程里下一次 `create_engine`**。实测：

```text
constructing one VaultService : 1 resolver
after dropping the service    : 1 resolver        <- 仍然在
fresh db created afterwards   : header = b'\xad\x8f@<3\x98Is...'   <- 被加密了！
```

**后果**：一个期望明文库的测试会看到密文——**取决于哪个测试先跑**。
我的 `test_a_missing_vault_still_reports_the_database_state` 就是这样红的
（单跑 1 passed，进套件 `True is False`），**这不是断言错，是我的读数被上一个测试污染了**。

**修法（产品侧，不只是测试侧）**：补 `close()` / 上下文管理器，显式释放这个进程级钩子；
测试用 `autouse` fixture 前后清空，使各测试与顺序无关。

**边界**：生产里服务是**进程级长生命周期**，所以这个泄漏在线上的表现是"看不见的"——
它**只在测试里显形**。我没有把它说成线上缺陷。

## 5. 验证：变异 4/4 全杀

```
MUT1 永远声称已加密（去掉头部探测）  -> killed by [missing_vault, plaintext]
MUT2 永远声称明文                     -> killed by [encrypted_case_reports_true]
MUT3 未知当成 False                   -> killed by [unknown_is_not_reported_as_safe]
MUT4 IPC payload 里删掉该字段         -> killed by [plaintext]
restored: True
```

**MUT2 由"正对照"杀死**是这轮的重点：**没有它，一个永远返回 False 的谓词
能把前三项全骗过去**。

新增 4 项（`tests/test_vault_status_reports_db_encryption.py`）：
明文库报 `False`（**并断言文件头部真的是明文**，验见证物而不只验结论）；
**未知必须是 None**（不许虚报也不许撒谎）；**缺 vault 也照报**（那条早返回分支）；
**加密情形必须能报 True**（正对照）。

既有 vault 测试 24 项 + 本轮 4 项 + IPC 3 项 = **31 passed**，无回归。

## 6. 真浏览器里验过一遍（补上一轮留的缺口）

上一轮结尾自己写着"**未在真壳里点一遍**"——构建过、类型过，
但**没有用真实浏览器确认那行文案真的会出现在 DOM 里**。这轮补掉。

**加进 `shell/e2e/ui.e2e.mjs` 第 7b 步**（真实 Core + 真实 WS + 真实浏览器）：

```text
PASS  settings: vault panel reports database encryption
shell ui e2e passed 10 step(s)      <- 原 9 步
```

**断言方式按 AGENTS.md**：用 `data-testid` 结构化断言，**不匹配中文文案**
（文案会变，testid 是契约）。**明文与加密两种变体命中其一即算通过**——
这步要证的是**"这个事实被呈现出来了"**，不是"这台机器该给哪个答案"。
另外：**若判定为明文，则必须同时出现那段说明**——
只有警告没有后果（"锁定保险库不会让这段数据不可读"），
**正是这次要消除的那种半真话**。

**这步必须被证明不是真空通过**：把 `VaultPanel.vue` 里那两行 `data-testid` 删掉再跑——

```text
baseline e2e green            : True
after removing the db row     : green=False   (预期红)
UI_E2E_FAIL locator.waitFor: Timeout 20000ms exceeded
  waiting for locator('[data-testid="vault-db-plaintext"], [data-testid="vault-db-encrypted"]')
restored e2e green            : True
file byte-identical           : True
E2E_STEP_HAS_TEETH
```

**删掉那行 → 整条旅程红、且失败信息点名那个选择器**，恢复后逐字节一致。
所以这步不是"等一个永远在的元素"。

## 7. 未做与边界（重要）

- **没有转换数据库**：**明文库→加密库的转换流程依然不存在**，
  下次启动仍然是明文。本轮只是**让用户看得见**。
- **没有改启动顺序**：第 23 轮实测会搞砖已有安装，**这是产品决策**。
- **没有让锁定保险库变得更有意义**：锁定明文库仍然不会使数据不可读，
  本轮**只是不再隐瞒**这一点。
- **`db_encrypted` 只在 Core 有 `paths.db_path` 时才有值**；
  其余构造点（全部是测试）为 `None`。
- **e2e 只验"那行出现了"**：没有断言**具体的明文/加密结论**与真实文件头一致
  （那需要控制这台机器的引导状态；Core 侧 4 项单测已经覆盖两种结论）。
- **截图未人工审阅**：`04b-settings-vault.png` 已产出，但本轮没有对它做视觉审查
  （构图/换行/配色是否符合设计语言）。
- 更早的开放项不变：`SORA_DB_KEY` 与 vault **优先级**、`public_export` 未接线、
  `keep_days` 未接 IPC、真 QQ 凭据验收未做、跨机恢复演练需第二台机器。
