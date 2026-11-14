# B4 · 内容包 manifest 的边界

> 调研出处：`new-architecture-and-astrbot-survey-20261031.md` §3.2 · B4
> ADR：`companion-architecture-v2.md:442-446`
> 实现范围：manifest 解析 + 资源哈希校验 + 只读挂载，**任何路径下都不 import 包内 Python**

## 1. 现状与借什么

ADR 早就写了内容包要有什么（ID、API 版本、运行平台、入口、能力、资源哈希、权限），
但**代码里 0 命中**——只有 docs 提过。而 ADR 里那句话是全片的基准：

> 内容包是数据，代码插件是程序，两者分开。……**元数据声明不是安全沙箱。**

第二句决定了这一片**不能**声称自己做了沙箱。它做的是门口规则：
拒绝一个**校验不过**的包，拒绝一个**带可执行代码**的包。

AstrBot 那边借的是它市场规范里的一条纪律：「**安装时必须校验身份，校验失败必须安装失败**」。
借的是**严格性**（不是「装上了但给个警告」），不借市场、分发、评分、更新检测
——产品规格一期不做插件市场。

## 2. 实现范围：`core/src/sora/capability/content_pack.py`

| 函数 | 职责 |
|---|---|
| `load_manifest(dir)` | 解析 + 身份/版本/kind/资源声明校验；**永不抛异常**，返回 `PackManifest` 或 `PackRefusal` |
| `verify_resources(dir, manifest)` | 逐个声明资源核对 sha256 与字节数；**返回全部**不符项而非第一条 |
| `inspect_pack(dir)` | 上面两步合一；任何拒绝即安装失败 |
| `scan_packs(root)` | 只读挂载：一个坏包**不影响**其余包，且拒绝原因可读 |
| `read_resource(pack, rel)` | 读取方自己的越界防护（manifest 未声明的路径也要拦） |

### 为什么失败返回而不是抛异常

抛异常会让「这个包是坏的」看起来像「加载器坏了」——对读诊断的人来说是两件完全不同的事。

### 几个不太显眼但必须做的检查

- **目录名就是身份**（沿用技能系统的先例）：manifest 里的 `id` 必须等于目录名。
  否则一个包能以它自己 manifest 不承认的名字被装上，提示词引一个名、界面显示另一个。
- **资源路径不得越界**：绝对路径和 `..` 会让校验器去核对**包外**的字节，
  等于校验了错误的东西。解析阶段查一遍，`resolve()` 之后再查一遍（符号链接能绕过前者）。
- **未声明的文件不算错**（一个 README 不是攻击）；**带可执行代码就算错**，声明与否都一样——
  **未声明的 `.py` 恰恰是最值得拦的那种**。

## 3. 验收线：不 import 包内 Python（两条互补的证明）

这条不能靠注释声称，必须证明。两条都用，因为各自的盲区不同：

1. **按效果**：放一个真的 `.py`，内容是「被 import 就写一个哨兵文件」；
   走公开 API 检查这个包，哨兵**必须不存在**。
2. **按机制**：AST 静态扫描该模块，`importlib` / `runpy` / `exec` / `eval` /
   `__import__` / `compile` **一个都不许出现**。

第一条证明「今天没有跑」，第二条证明「做这件事的机制不存在」，
所以它不可能藏在一个第一条没覆盖到的分支里。

## 4. 验证

| 项 | 读数 |
|---|---|
| `tests/test_content_pack.py` | **30 passed** |
| `test_architecture_layers` / `test_ddl_single_source` | **30 passed**（`capability` 在 L3，未越层） |
| `ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| 全量 `uv run pytest -q` | **4131 passed, 10 skipped, 2 warnings in 1763.02s (0:29:23)**，0 failed（4101 → 4131，+30 条即本片门禁） |

### 4.1 负对照（两个都跑了）

| 注入的缺陷 | 结果 |
|---|---|
| 删掉可执行代码扫描 | **7 failed**（6 个后缀参数化 + `test_the_loader_never_imports_anything`） |
| 在加载器里真的加 `importlib` 并 `exec_module` 包内 `.py` | **2 failed**：效果测试（哨兵被写入）+ 静态测试（报出 `importlib`） |

第一个负对照里最值得看的是 `test_the_loader_never_imports_anything` 也红了——
说明「带代码即拒绝」这条规则**同时**是「不 import」这条验收线的执行者：
没有它，代码扫描缺席时包内 Python 会被读、被判为合法资源，而没有任何东西说不行。

## 5. 诚实清单（未做）

- ~~**没有 IPC 命令，也没有界面**~~ → **已补**，见 §6：`app.py` 在组合期扫描
  `paths.data/packs`，`diag.get` 输出装入与拒收两份清单，设置页渲染，并有 e2e
  用**真实种下的两个包**端到端证明。
- **没有安装/卸载流程**。目录即安装的说法成立，但没有代码去 `move`/`rmtree`，
  也没有「安装前先校验」的入口；校验函数齐了，入口没接。
- **人格/主题/语音三类包都还不能被使用**（挂载与诊断可见，但没有消费者读内容）。`kind` 只是分类，每一类的**消费者**（读人格文本进提示词、
  读主题色进渲染、读音色进 TTS）都还没写。
- **权限字段只是声明**。ADR 说了它不是沙箱，这一片也没有假装它是；
  但也没有任何东西去**比对**声明的权限与实际行为。
- **没有签名，只有哈希**。哈希证明「没被动过」，不证明「谁做的」；
  一个恶意包可以自带匹配的哈希。这是明确的能力边界，不是疏忽。
- **没有 ZIP/单文件分发形态**。只支持目录。
- **Windows 符号链接的构造测试没有做**：`resolve()` 之后的重查写了，但没有真的造一个越界软链去测它。

## 6. 让 scan_packs 有真实消费者

上一轮这里写着「`scan_packs` 没有生产调用方——和 B3 第一版是同一种病」。这一轮把病治了：

| 环节 | 位置 |
|---|---|
| 组合期扫描 | `app.py`：`scan_packs(paths.data / PACKS_DIRNAME)`，结果作为 **构造参数** 进 `CoreContext`（扫描发生在 ctx 之前，没有需要 ctx 的东西，因此不必 late-bound） |
| 诊断输出 | `diag.get` 的 `packs`：装入清单（id/kind/name）+ 拒收清单（目录名 + 原因码与详情），两者都 fail-soft |
| 界面 | 设置页「内容包：已装入 N 个 · 拒收 M 个」+ 拒收原因列表 |
| 证明 | `settings-form.e2e.mjs` 在 Core 启动前种一个合规包和一个哈希不符的包（最初种在 `ui.e2e.mjs`，见 §6.4） |

### 6.1 原始拒绝码不许直接给用户看

Core 用闭集原因码，措辞归界面——这是一条真实的检查，不是风格偏好。
`test_a_refusal_reason_is_written_in_words_a_person_can_read` 从加载器源码里
正则取出**所有** `PackRefusal(...)` / `_Refused(...)` 的原因码，与页面 `PACK_REFUSAL_TEXT`
的键集合作差集。第一次跑它，**当场抓出 5 个漏翻的码**：
`id_invalid`、`manifest_not_an_object`、`resource_not_an_object`、
`resource_unreadable`、`resources_not_a_list`——那时候它们会以原始码出现在用户面前。

### 6.2 负对照

| 注入的缺陷 | 结果 |
|---|---|
| `diag.get` 把 `"packs"` 改成 `None` | e2e `the packs row does not match what was planted: 内容包：还没读到` |
| 页面打印 `r.code` 而不是 `refusalText(r.code)` | e2e `the refusal reason was not translated: e2e-bad：resource_digest_mismatch` |

第二个特别值得记：**它是「诚实但没用」的那种失败**——页面上什么都没说谎，
只是把 `resource_digest_mismatch` 原样摆给一个只想装上人格包的人看。

### 6.3 本片读数

| 项 | 读数 |
|---|---|
| `tests/test_content_pack.py` | **34 passed** |
| `tests/test_shell_testid_inventory.py` | **4 passed**（钩子 297 / 引用 208） |
| `scripts/e2e_settings_form.py` | **20 steps, SHELL_SETTINGS_FORM_E2E_OK**（含三条诊断读数；诊断组从 `ui.e2e.mjs` 搬来，见 §6.4） |
| `ruff` / `shell_lint` | `All checks passed!` / `SHELL_LINT_OK` |

### 6.4 旅程预算逼出的搬家（本轮）

把诊断读数加进 `ui.e2e.mjs` 后，全量第一次红了——不是业务测试，是
`test_e2e_journey_budget`：那个文件 37 次 `step(` 调用，预算 36。

这道门禁正是为了拦「连续几片都往同一条旅程里塞检查」而立的，它的报错原文写着
两条出路：**把一组内聚的检查搬进自己的旅程，或写明理由上调预算**。它的文档还记着
P-357/P-358 的旧账：上一轮就是这么塞的，后来靠撤回解决。所以这次不调预算，**搬家**：

- **`ui.e2e.mjs` 回到 36 步**（它继续负责「壳本身能干活」：聊天、备份、血缘、渠道），
  诊断相关的只剩点击路径，因为后面的备份/血缘组还要用同一页面。
- **`settings-form.e2e.mjs` 20 步**：本来就在设置页上驱动真实 Core，诊断读数
  （presence / 回合窗口 / 内容包）搬进来正好——**读数是设置页的事，不是「壳能不能启动」的事**。
- 种包逻辑跟着搬：旅程自己种一个合规包和一个哈希不符的包，断言「已装入 1 个 · 拒收 1 个」，
  且拒收原因必须是中文（`哈希不符`），原始码 `resource_digest_mismatch` 泄漏到页面即红。

搬家后的全量读数：**4135 passed, 10 skipped, 0 failed in 1007.09s (0:16:47)**——
上一轮唯一的红（预算门）转绿，总数不变（那次是 4134 过 + 1 红）。

搬家过程中我自己制造并修掉了两个错误，都如实记：

1. **切片边界算错，误删了不相邻的段**（channels、identity、一个 import）。
   发现方式是 diff——插入了 66 行、删了 105 行，比例不对。用 `git checkout` 恢复时
   把 B3/B4 两轮对同一文件的未提交改动也一并还原了，于是** reconstruct 成本**变成：
   把读数重建在新的归属地（`settings-form.e2e.mjs`），而不是原样加回旧文件。
   结果反而符合门禁的本意。
2. **step 名称里嵌了未转义的双引号**，旅程当场语法错误。改写名称修复。

教训落在两处：对大文件做字符串手术时以**行号为界、先 diff 确认删除集合**；
门禁红的时候先读门禁的报错文本——它写出了出路，照做比绕开便宜。