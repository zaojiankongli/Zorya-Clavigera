---
feature: convenience-vault-cannot-rescue-encrypted-db
status: baseline measured; wrong remedy in message fixed; 2 tests + 2 mutations
updated: 2026-10-18
baseline: 未提交工作树
---

# 便利保险库救不了加密库——而我的错误提示说它能救

## 1. 起因：想验证"顺序问题能不能绕开"

前几轮把顺序问题记成"产品决策"，因为**两个方向各弄坏一类安装**。
本轮先问一个更具体的问题：**加密库 + 便利保险库**这个组合能不能自己好？
便利保险库**不需要密码**（DPAPI 当前用户），所以"没人解锁"不是理由。

**真实三次启动实测**：

```text
[1] 建便利保险库            db=PLAINTEXT
[2] 用 SORA_DB_KEY 转换     db=ENCRYPTED  ready=True
[3] 无 key 但保险库在       ready=False  exit=1
    ERROR ... state.db is encrypted but no page key is available ...
BASELINE_CONFIRMED
```

**结论比"转换不落"更严重**：**任何已加密的库在便利保险库下也起不来**——
机器明明持着钥匙（DPAPI 可解），却因为**保险库构造在 `create_engine` 之后**
而拿不到。**这不只是"转换功能不生效"，是"转换之后就打不开了"。**

## 2. 我上一轮写的提示在推荐一个没用的办法

上一轮我写的那句话是：

> If this install uses the vault, the key is derived from it and becomes available
> after unlock; a privacy vault must be unlocked, and **a convenience vault unlocks
> automatically**.

**"便利保险库会自动解锁"读起来就是"解锁就行"**——而实测证明**它救不了**：
自动解锁是真的，但**保险库构造得太晚**，密钥在 `create_engine` 时依然不存在。
**这正是 §6.171/§6.173 修过的同一类缺陷（给错建议），我又犯了一次。**

**修法**：两处文案（`db.py` 的异常文档 + `app.py` 的启动日志）都改成
**点名"这是已知的顺序限制，不是文件坏了"**，并明确
**"两种保险库模式都一样（便利保险库免密解锁也没用）"**，
同时**保留 "Nothing was modified"**（用户最需要的那句）。
异常类的 docstring 里**记下了便利保险库的实测**——
否则"两种模式都受影响"这句话以后看起来像过度声明，很容易被"改回"成更友好但错误的版本。

## 3. 测试与变异

`tests/test_encrypted_db_without_key.py` 新增 2 项：

- `test_the_message_does_not_prescribe_a_remedy_that_does_not_work`：
  断言**误导性短语不得出现**、必须含 "known ordering limitation"、
  必须含 "either vault mode"（否则用户会拿另一种模式重试）、
  必须保留 "Nothing was modified"。
- `test_the_exception_docstring_records_the_measured_fact`：
  断言 docstring 里**记着便利保险库的实测**，
  否则这句话以后像是凭空加严。

**变异 2/2 杀死**：

```text
MUT1 恢复旧的误导性建议 -> killed by [message_does_not_prescribe_a_remedy…]
MUT2 删掉 "Nothing was modified" -> killed by [message_does_not_prescribe…,
                                              startup_path_logs_the_condition…]
```

## 4. 一个重要边界：**只改了话，没改行为**

**这个缺陷本身没有修。** 加密库在便利保险库下**依然起不来**，
只是**不再给用户一个没用的建议**。这是有意的：修它需要动启动顺序，
而顺序问题**两个方向各弄坏一类安装**（§6.174 实测），**取舍是产品决策**。

**下一步的正确做法（已想清，未实施）**：把保险库构造移到 `create_engine` 之前，
并用一条**能同时避免两类损坏的规则**——**只在磁盘文件确实是加密的时候才暴露密钥**：

- 明文库 + 保险库 + 无标记 → 不注册 resolver → 照旧明文打开（**不变**）
- 加密库 + 保险库 → 注册 resolver → **能打开了（修好）**
- 明文库 + 标记 + 有钥匙 → 先转换 → 文件变加密 → 注册 → 打开（**功能可用**）
- 标记 + 转换失败 → 文件仍明文 → 不注册 → 明文打开（**不砖**）

难点在于：`create_engine` 目前**用"有没有钥匙"来决定明密**，
而这条规则要求**用文件头来决定**；一旦改成看文件头，
`PlaintextDatabaseWithKeyError`（显式 `SORA_DB_KEY` + 明文库 → 拒绝）
的语义就要重新划界——**那是产品决策，不该我单方面改**。

## 5. 未做（必须写明）

- **缺陷未修**：加密库 + 便利保险库**仍然起不来**；本轮只修提示。
- **没有量隐私保险库 + 加密库**：本轮量的是便利保险库；
  隐私模式按同样推理也起不来（且还多一层"必须解锁"），**但没有直接测量**。
- **没有量"启动后保险库解锁、engine 复用"**：`create_engine` 之后、
  保险库解锁之前还有迁移与 health probe，**这些会先建连接**——
  所以"让密钥按连接解析"这条捷径**不足以**解决问题，但没有实测确认。
- **§6.174 的四个尾巴场景已重跑**：文案改了之后重跑
  `verify_refusals_reach_the_operator.py`，仍是
  **`REFUSALS_REACH_THE_OPERATOR_OK`**（四个场景的栈行占比都 ≤ 一半、
  必需短语都命中、退出码都非 0）——即**改文案没有破坏那句"能读的失败"**。
- 真实启动证据来自一次性探针（已删除），**未固化成脚本**。
