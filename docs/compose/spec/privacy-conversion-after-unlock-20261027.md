---
feature: 隐私库解锁之后，暂存的转换到底会不会落地——第一次被真实测过
status: done
updated: 2026-10-27
---

# P-298 设计承诺的第 4 次启动：从「写了但没落地」到「真的量到了」

## 1. 缺口是什么

`privacy-vault-conversion-design-20261019.md` §6.2 有一条明确承诺：

> `core/scripts/verify_staged_conversion_boot.py`：增加"隐私库 + 密码"的第 4 次启动。

**它从来没被写。** 脚本里连 `privacy` 这个词都没有。

而它守的是一个实的产品问题：**隐私库用户解锁之后，之前暂存的转换到底会不会真的落下。**
启动矩阵只证明了「privacy / conversion staged → 等待解锁」，**没有任何东西证明解锁之后**。

## 2. 上一轮我失败在哪（以及真正的根因）

上一轮（P-297）我尝试写它，握手**始终 HTTP 403**，试了三种解析方式都没用，最后回退了。

这一轮我先去读鉴权路径，而不是继续试解析：

```
server.py:482   @app.websocket("/ws")
server.py:484       await ws.accept()          <- 先 accept，**不会**返回 HTTP 403
server.py:503       make_error("unauthorized")  <- 鉴权失败是 WS 层的 4401 关闭码
```

**结论：403 根本不来自鉴权。** 我拼的 URI 是 `ws://host:port`，
而路由是 `/ws` —— **路径不存在**，所以是 403。

一处对照就确认了：`verify_converted_db_serves.py` 里写的是
`websockets.connect(f"ws://127.0.0.1:{port}/ws")`。

**教训**：上一轮我把「403」读成「鉴权失败」，于是去试解析、换解释器——全都在错误的
方向上。真正的做法是先读那 25 行鉴权代码。

## 3. 第二个坑：创建一个「隐私库」却不创建隐私库

补上 `/ws` 后第一次跑通，读数却是：

```
  ready=True port=64067
  unlock_error=None state=missing      <- 保险库状态是 missing！
  db_before=PLAINTEXT db_after=PLAINTEXT
  privacy_chain_landed=False
```

**`state=missing`**：我只写入了暂存标记，**从来没有创建隐私库**。于是「隐私库 + 密码」
这个场景其实是「没有库 + 密码」，解锁成功但没有任何钥匙可用，转换自然不会发生。

**一个名字里写着 privacy 的测试，可以完全不含 privacy。** 这正是需要用读数验证而不是
用名字相信的地方。

修法：在写标记之前，先用 `onboarding.set_vault {mode: privacy, password}` 真建一个库。

## 4. 最终读数（390 行脚本，22.4s）

```
[boot 4] privacy vault + password: the conversion must land AFTER the unlock
  ready=True port=64056
  unlock_error=None state=unlocked
  db_before=PLAINTEXT db_after=CIPHERTEXT marker_left=False
  privacy_chain_landed=True
BOOT_CONVERSION_OK
```

**隐私库解锁之后，暂存的转换真的落地了**：明文库 → 密文库、标记被消费、解锁无错。
这是那条链路第一次被真实测量。

## 5. 负对照：不解锁，就不该落地

把解锁那一步换成一次普通启动（不解锁）：

```
  db_before=PLAINTEXT db_after=PLAINTEXT marker_left=True
  privacy_chain_landed=False
BOOT_CONVERSION_FAILED
```

**精确证明 `privacy_chain_landed` 量的是解锁的功劳**，不是碰巧——
不解锁时数据库保持明文、标记还在。

## 6. 进门

`PerformanceSpec(id="staged-conversion-boot", component="vault", gates=True,
long_running=False, timeout_s=900)`，**22.4s**，进 `--quick`。

```
$ uv run python scripts/perf_all.py --only staged-conversion-boot
[  ok  ] verify_staged_conversion_boot.py a staged conversion lands after the
         privacy-vault unlock, not before it  (22.4s)
PERF_ALL_OK
```

`test_performance_catalog.py`：41→**42** 成员；vault 组件成员列表也钉住了顺序。

## 7. 诚实的边界

- **`vault_mode=None`**：`onboarding.set_vault` 的返回字段名我猜错了（payload 里没有
  `mode`）。不影响结论（`state=unlocked` 已证明库真的存在且解开了），但那一行打印
  是空的，**应当修掉**。
- **只测了一种密码路径**：正确密码。**错误密码**、忘记密码的恢复路径**没测**。
- **转换是靠 4 秒等待捕捉的**，不是事件驱动：如果转换更慢，这个测试会假红；更快则无妨。
  **没有断言「转换日志出现在哪一行」**。
- **只用一个隐私库**：没有测「已有数据的大库」「多轮之后」的情形。
- **无真机**：全程进程级 + WS，不涉及界面。
- **`--quick` 又变慢 22.4s**（加上 P-296 的 57.5s、P-297 的 5.9s，本轮累计约 +86s）。