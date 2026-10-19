---
feature: red-suite-repair-after-sealed-window
status: 全量 pytest 3087 passed / 0 failed；两条红是「S4 重写 e2e 时丢了一条断言」+「静态词表栅栏被新字段误报」，都已修并各自变异杀一次
updated: 2026-10-19
baseline: HEAD af9f2f0 + 多会话共享工作树（未提交的 S4/sealed 窗口切片）
---

# 全量套件的两条红（2026-10-19）：都不是产品缺陷，但一条是真丢了的覆盖

## 0. 来源：这是接手时的真实读数，不是推测

本轮开工先跑 `cd core; uv run pytest -q`，**3104 项里 2 red**：

```text
FAILED tests/test_conversion_entrance_ui.py::test_the_journey_that_found_it_still_asserts_it
FAILED tests/test_reply_hold.py::test_hold_vocabulary_stays_about_presence
2 failed, 3085 passed, 9 skipped, 2 warnings in 1031.21s (0:17:11)
```

先做了 fail-fast 复跑定位第一条（`uv run pytest -q -x`，481 项后停在
`test_conversion_entrance_ui.py:241`），因为它比全量快 5 倍。

## 1. 红一：S4 重写 e2e 时把「deferral 不等于 failure」那条断言丢了

### 形状

`tests/test_conversion_entrance_ui.py::test_the_journey_that_found_it_still_asserts_it`
是一条**静态守卫**：它读 `shell/e2e/vault-privacy.e2e.mjs` 的源文本，要求里面出现
`data-testid="vault-convert-failed"` 与步骤名 `a deferral is not ALSO reported as a failure`。
S4 把这条 journey 从 11 步重写成 14 步（解锁屏 / W2-W4 / 刷新后不重新封印）时，
**整段 Phase B 被删掉**（连同那次 reload + 写 last-conversion-outcome.json + 点击
「下次启动时加密数据库」），于是这两个字符串**在文件里都不再出现**——守卫转红。

**这正是守卫存在的理由**：它不是 style 检查，它拦的是一次真实发生的覆盖丢失。
写这条 journey 的原始动机（文件头注释仍在）是「读 v-if/v-else-if 链不等于渲染它」，
而 2026-10-18 那次**看截图才发现**两个通知（failed + deferred）会同时渲染同一个事件。
S4 删掉断言后，漫画式的自相矛盾就没有机器守着了。

### 为什么不是「把断言塞回去」那么简单

S4 的删除**在行为上是正确的**：sealed 路径现在把这次暂存的转换**在本次启动内**消费掉，
所以解锁后 `converted === true`、没有 deferred，旧的「deferred === 1」断言**在这个形状里
不可达**（写回去只会立刻失败）。正确的做法是断言**该形状真正支持的规则**：
解锁后失败通知与 deferred 通知**都不在**（都为 0），并保留守卫要求的步骤名与 testid。

### 修法（`shell/e2e/vault-privacy.e2e.mjs`）

在 W3 的 db 行断言之后加回一个步骤，锚点是两个通知 testid 的 **count**：

```js
const failedNotices = await page.locator('[data-testid="vault-convert-failed"]').count();
const deferredNotices = await page.locator('[data-testid="vault-convert-deferred"]').count();
step(
  "a deferral is not ALSO reported as a failure",
  failedNotices === 0 && deferredNotices === 0,
  `failed=${failedNotices} deferred=${deferredNotices}`,
);
```

**两个计数都断，不只是失败那个**：解锁后转换已经落地（`converted === true`、无 deferred），
所以正确读数是**两条都不在屏上**。红条如果回来，任一 count 不再是 0，这步就失败。
（另：把测试名 `test_the_journey_that_found_it_still_asserts_it` 的「查什么」写进了注释，
免得下一轮再有人按「它只是查字符串」把它顺手删掉。）

**覆盖损失如实写在这里，没有粉饰**：旧的 `deferred === 1` 读数（在仍封印的库上渲染
deferred 通知）**现在没有 agent 断言它**。这是真实缺口，不是「已等价覆盖」。

### 真跑（不是静态替代）

`cd core; uv run python scripts/e2e_vault_privacy.py`：**14 步全 PASS**，
末行 `VAULT_PRIVACY_E2E_OK`，退出 0。新增那步的实际读数：

```text
PASS  a deferral is not ALSO reported as a failure — failed=0 deferred=0
```

其余覆盖仍然在：解锁屏出现、无应用级红条、W4 文案「先请你解锁保险库」、
解锁后「数据库 已加密」、刷新后解锁屏不回来且仍已加密、转换块消失、无 page error。

## 2. 红二：词表栅栏被一个**带前缀的同名**新字段误报

### 形状

`tests/test_reply_hold.py::test_hold_vocabulary_stays_about_presence` 的第 232 行原本是
**裸子串**检查：

```python
assert "reason?: string" not in companion
```

它的**意图**（上一条注释写得很清楚）是：一次 hold 的 `reason` 是**关于她的日程**的事实，
不能变成一个可选的、跟着消息进到壳里的字段。但 S4/W1 在
`shell/src/composables/useCompanion.ts` 里新增了

```ts
startup_block_reason?: string | null;
```

——Core 自己拥有的封闭词表（当前只有 `"vault-locked"`），表示「启动在等保险库解锁」。
**它只是以 `reason` 结尾**，裸子串匹配照样命中，栅栏转红。

### 先证「这是误报，不是泄漏」

不靠推理，直接数：

```text
substring hits: [1679]
bare-check hits: ['reason: stri', 'reason: stri', 'reason: stri', 'reason: Stri', ...]
all reason?: lines: ['startup_block_reason?: string | null;']
```

即全文只有**那一行**含 `reason?:`，且它是**带前缀**的。裸 `reason?: string` **一次都没有**。
所以意图仍然成立，红的是匹配器。

### 修法：把栅栏收窄到它本来要禁的那个字段

```python
assert not re.search(r"(?<![A-Za-z0-9_])reason\?:", companion), (
    "the shell must not carry an optional bare `reason` field: holds are "
    "presence facts, not something the surface renders"
)
```

用 `(?<![A-Za-z0-9_])` 前后界保证只匹配**裸**字段名：`startup_block_reason`（前缀）、
`block_reason`、`reason_code` 都不再触发；`reason?:` 自己、`{ reason?: string }` 仍然触发。

### 变异证明收窄后的栅栏还是活的

探针（`dist/_lead_probe/fence_mutation.py`，仓库外逻辑、结果如下）：在
`useCompanion.ts` 里插入一行 `  reason?: string;` → 跑该测试 → 还原：

```text
BASELINE exit= 0 | 1 passed in 0.88s
MUTATED  exit= 1 | 1 failed in 0.99s
RESTORED identical: True 9065552494798657135D6C9B826D3DA322A51A5DE6F1857667AC7E8F88AE3A55
```

即：裸字段一旦真的出现，栅栏当场转红；还原后与变异前**逐字节相同**。
（用的是 `Copy-Item` 级别的字节备份 + 写回，不是 `git checkout`。）

## 3. 顺手清掉的死代码（同一次重写的残渣）

S4 重写后 `prepareState` 仍打印 `PATHS {...}`，但**没人再读它**：解析出的
`paths` / `outcomeFile` 只服务于已被删掉的 Phase B。逐符号计数证实是死代码
（`outcomeFile` 1 次=只有声明、`writeFileSync` 1 次=只有 import）。已删除：

- `import { mkdirSync, rmSync, writeFileSync }` → 去掉 `writeFileSync`；
- python 块里的 `import json` → 去掉（只被那段 print 用）；
- `const pathsLine/paths/outcomeFile` 三行 → 删除，`prepareState(dataDir)` 不再取返回值；
- 原注释改写成「这个 payload 已被删，且删掉不是损失：sealed 路径现在**消费**暂存的转换，
  而不是伪造一个失败」。

`node --check e2e/vault-privacy.e2e.mjs` 退出 0。

## 4. Verification（全部本轮实跑）

```powershell
cd core
uv run pytest -q                                        # 3087 passed, 9 skipped, 0 failed
uv run pytest -q -x                                     # 定位第一条红用的快跑
uv run ruff check src ../tests scripts ../scripts        # ruff 0.16.8，All checks passed
uv run python scripts/doc_claims.py                     # DOC_CLAIMS_OK
uv run python scripts/generate_protocol.py              # 逐字节无漂移（git status 干净）
uv run python scripts/e2e_vault_privacy.py              # 14 PASS, VAULT_PRIVACY_E2E_OK, exit 0
```

定向相关门（本轮）：

```text
uv run pytest -q -c pytest.ini ../tests/test_conversion_entrance_ui.py ../tests/test_reply_hold.py ../tests/test_staged_conversion.py
33 passed in 14.83s
```

`git diff --check` 对我改的两个文件是干净的（它在 `shell/index.html` 上仍报
CRLF-as-trailing-whitespace，那是**另一个写入者** 0:59 的改动，本轮没有动它）。

改动范围：`shell/e2e/vault-privacy.e2e.mjs`（+145/−92，含删掉的死代码与注释）、
`tests/test_reply_hold.py`（栅栏收窄 + 理由）。**没有动任何产品代码。**

## 5. 未做 / 诚实边界

1. **[已补，2026-10-19 同日] 旧的 deferred 渲染覆盖**：本片当时恢复的是一条**更弱**的断言（两条都不在）。
   同日新增 `PRIVACY_DEFERRED_LEGACY=1`（Core 以 `SORA_SEALED_BOOT=0` 启动）的 dedicated 分支，
   真跑得 `deferred=1 / failed=0`（legacy 6 步 + sealed 14 步，两个 OK 标记）；见
   `privacy-deferred-legacy-journey-20261019.md`。下面这段是补之前的原记录，保留。
   在仍封印的库上渲染 deferred 通知（`deferred === 1`）现在无人断言——因为 sealed 路径
   让该形状不可达。要真覆盖它，需要一个**显式走旧路径**（`SORA_SEALED_BOOT=0`）的 dedicated
   journey；本片没做。
2. **没跑**：干净机 / 签名 / 真模型 / 冻结产物 / `pnpm tauri dev` 真实路径（沿用既有边界）。
   本轮 `pnpm build` 在改动**之前**跑过一次（退出 0，1996 modules），改动只碰 e2e 与
   tests，不重建壳。
3. **栅栏收窄的边界**：只覆盖 `useCompanion.ts` 一个文件（与收窄前相同）；
   其它壳文件里若出现裸 `reason` 字段仍不会被抓到——这是本片之前就有的范围，未扩大。
4. **共享工作树**：进场时已有一大批他人未提交改动（S4/sealed 窗口/前端性能等）；
   我只写了 `shell/e2e/vault-privacy.e2e.mjs` 与 `tests/test_reply_hold.py`，
   外加 gitignore 的 `dist/` 产物。没有 `git add`、没有提交。
