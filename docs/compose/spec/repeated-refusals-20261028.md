---
feature: 连续输错密码会不会累积损害——以及一条我写了却没有分辨力的断言
status: done
updated: 2026-10-28
---

# P-300 三次错密码之后，正确的那次还能开

## 1. 先确认「没有锁定」是不是缺陷

P-299 的边界写着「多次输错、锁定/退避都没测」。我先去确认这条线是否有真实机制：

```
$ grep -n "attempt|throttle|lockout|backoff|rate_limit" core/src/sora/continuity/vault.py
0 处
```

`Vault.unlock()` 不做尝试计数、不做延迟、不锁定。**但这可能是有意的**，于是去查规格：

- `docs/plans/2026-09-26-roadmap-11-series.md:557`：「privacy 无密码不能解锁，**错误密码不会
  破坏原库**」；
- `handoff:4160`：「`vault.json` 失败前后**字节相同**——错误密码/损坏 DPAPI blob 既不解锁也
  不改字节」。

**规格要求的是「不破坏」，不是「限制次数」。** 这是一个本地离线文件，不是远程登录；
没有锁定是**符合规格的状态**，不是缺陷。所以这一片不去「修」它，而是**把「不累积损害」
真实测出来**。

## 2. 读数

```
[boot 7] three consecutive wrong passwords, then the right one
  attempt 1: state=sealed
  attempt 2: state=sealed
  attempt 3: state=sealed
  final: state=unlocked unlock_error=None
  meta_unchanged=True
  repeated_refusals_fail_closed=True
BOOT_CONVERSION_OK
```

三次拒绝全部停在 `sealed`，**然后正确密码照样开库**。这是「失败不累积」的直接证据。

## 3. 一条我写了、却没分辨力的断言

我同时断言了 `meta_unchanged`（`vault.json` 启动前后字节相同），规格里也确实这么写。

**然后我去做负对照，两次都没杀死它：**

| 植入的破坏 | 结果 |
|---|---|
| 失败时 `self._write_meta(meta)`（把读出来的那份写回去） | `meta_unchanged=True` —— 写回**相同内容**，字节当然不变 |
| 每次尝试往 `meta.kdf` 里记 `attempts+1` 再写盘 | 仍然 `meta_unchanged=True` |

第二条暴露了真正的问题：**`meta_unchanged` 比较的是「每次启动前后」，而植入的写盘发生在
启动内部**——同一次启动里改了状态，前后比较看不出来。

再读代码才明白：`Vault.unlock` 的失败路径 `except` 里**根本不调用 `_write_meta`**。
所以「字节不变」是**结构上必然的**，不是我测出来的性质。

> **这条断言对「有没有尽力保护」没有分辨力。** 它恒真，于是它什么也没证明。

**我没有删掉它**（留着它挡「有人往失败路径里加写盘」这类改动是有价值的），
但**把它从结论里摘出来**：这一片的证据是 `final: state=unlocked`，不是 `meta_unchanged`。

## 4. 诚实说明：我没能杀死它

两次负对照都失败，说明**在当前代码结构下，`meta_unchanged` 无法被证伪**——因为它读的
两个时点之间没有写盘的机会。真要杀死它，需要构造「失败路径确实写盘」的实现，
而那样的实现是**另一个设计**（带尝试计数），不是本片要验证的东西。

所以这一片的取舍是：**保留断言、降低它的地位、并在文档里写清它为什么弱**。

## 5. 门

同一成员 `staged-conversion-boot`（`component=vault`、进 `--quick`），实测 **80.8s**
（P-299 是 79.9s，多出的 boot 7 是三次拒绝 + 一次正确）。

## 6. 边界

- **没有做锁定/退避**：规格没要求，且那是产品决策（安全策略），不应由我单方面加。
- **`meta_unchanged` 是弱断言**（见 §3），它恒真，不承载本片结论。
- **只测了 3 次连续拒绝**：更多次、以及「换用户/换机」场景没测。
- **忘记密码后的恢复路径仍没测**：`backup.restore` 通道存在（`messages.py:201`），但
  「隐私库锁定 + 从备份恢复」这条完整链**没走过**。
- **无真机**：进程级 + WS，不涉及密码框。