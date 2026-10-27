---
feature: 隐私库密码输错之后会怎样——用户最容易走到的那个分支
status: done
updated: 2026-10-28
---

# P-299 错误密码：不转换、不毁请求、之后还能救

## 1. 为什么先做这一条

P-298 只测了**正确密码**。而隐私库用户最容易真的走到的分支是**输错密码**——
那是一个人对着密码框会做的事，不是一个边角情况。

## 2. 三件事必须同时成立

| # | 断言 | 为什么 |
|---|---|---|
| 1 | 库**不开**（`state != unlocked`） | 错密码不该开库 |
| 2 | **不转换**（库仍是 `PLAINTEXT`） | 没有钥匙还去转换，等于写出一份用户打不开的密文 |
| 3 | **暂存请求还在**（marker 存在） | 错密码不该把用户的请求毁掉 |

外加一条**更重要的**：错密码之后，用**正确**密码在同一目录上，那个幸存的请求
**仍然要能落下**。否则「marker 还在」只说明一个永远不会被捡起来的标记还在。

## 3. 读数

```
[boot 5] privacy vault + WRONG password: refuse, do not convert, keep the marker
  ready=True unlock_error=None
  state=sealed db_before=PLAINTEXT db_after=PLAINTEXT
  marker_left=True
  wrong_password_refused_cleanly=True
[boot 6] same data dir + CORRECT password: the surviving request still lands
  unlock_error=None state=unlocked
  db_after=CIPHERTEXT marker_left=False
  deferred_request_recovered=True
BOOT_CONVERSION_OK
```

**这是隐私库在真实出错路径上的行为第一次被证明**：错密码 → 库不开、不转换、请求保留；
改对密码 → 转换落下。

## 4. 三次我自己的断言写错了（都不是产品缺陷）

这一片的价值一半在读数，一半在这三次。

### 4.1 `vault_mode=None`：猜字段名

P-298 遗留的空打印。`onboarding.set_vault` 的 reply 是
`make_onboarding_state(asdict(snapshot))`，字段叫 **`vault_mode` / `vault_exists`**，
不是 `mode`。改对后打印 `vault_mode=privacy`。

### 4.2 `unlock_error`：错密码不返回 error

第一版断言 `unlock_error is not None`，红了。

读 `ipc/handlers/continuity.py:85` 才明白：`vault.unlock` **回复的是结果状态对象**，
错密码时状态停在 `sealed`，**不是**一个 error 帧。

**我的断言在查一个不存在的字段**，于是把正确的产品行为判成缺陷。改成
`vault_state != "unlocked"` 后通过。

### 4.3 在密文库上测「会不会转换」

第二版在 boot 4 那个**已经转换过**的目录上重新写 marker，于是
`db_after=CIPHERTEXT` 看起来像「错密码也转换了」。

**在一个已经加密的库上问「有没有转换」是无法回答的问题。** 改用独立的新目录
（明文库 + 新隐私库 + 新标记），问题才成立。

## 5. 负对照

在「错误密码」的位置塞入**正确**密码：

```
[boot 5] ... WRONG password ...
  state=unlocked db_before=PLAINTEXT db_after=CIPHERTEXT
  marker_left=False
  wrong_password_refused_cleanly=False
BOOT_CONVERSION_FAILED
```

精确证明这条断言在验证「错密码确实被拒绝且不转换」，而不是永远绿。恢复后再次
`BOOT_CONVERSION_OK`。

## 6. 门

同一成员 `staged-conversion-boot`（`component=vault`、进 `--quick`），描述改为
「a staged conversion survives a wrong password and lands on the correct one」，
`timeout_s` 900→**1200**，实测 **79.9s**（原 22.4s，多出的两次启动是 5/6）。

## 7. 诚实的边界

- **`unlock_error` 那个字段仍然恒为 None**：错密码走的是状态路径，不是错误路径。
  打印里保留它只是为了看清「没有 error 帧」这件事，**它不承载判据**。
- **只测了「输错一次然后输对」**：多次输错、锁定/退避、忘记密码后的归档恢复**都没测**。
- **转换仍靠固定等待捕捉**（每次 4 秒），不是事件驱动——转换更慢会假红。
- **只有两份数据目录**，没有测大库、多轮之后。
- **无真机**：进程级 + WS，不涉及密码框本身。
- **`--quick` 累计变慢**：P-296 +57.5s、P-297 +5.9s、P-298 +22.4s、本片 +57.5s。