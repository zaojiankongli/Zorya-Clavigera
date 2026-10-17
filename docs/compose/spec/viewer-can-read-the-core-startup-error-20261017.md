---
feature: viewer-can-read-the-core-startup-error
status: fixed and mutation-verified (§4)
updated: 2026-10-17
baseline: 未提交工作树
---

# 消息送到了壳里，然后被**渲染成一团**

## 1. 起因：链条的最后一段一直没人看

这三轮是在同一条链上往前走，每一轮看的是**用户实际能看到的那一段**：

| 轮次 | 那一段 | 结果 |
|---|---|---|
| 24 | Core 拒绝 + 打日志 | 修了 |
| 25 | 壳把 Core 的遗言带进 `CoreStatus.error` | 修了 |
| **26** | **`App.vue` 把它显示出来** | **本轮：坏的** |

上一轮我在"未做"里写的原话是「没改 UI 呈现（`error` 现在含多行文本，
各展示处是否截断/换行**未测**）」。这一轮就查它——**它比"未测"更糟：是坏的。**

## 2. 实测：两个缺陷，都在真浏览器里量出来的

`App.vue:114` 用
`<p v-if="status?.error" class="error">{{ status.error }}</p>` 渲染，
而 **`App.vue` 的 `<style>` 里根本没有 `.error` 规则**（实测计数为 0）。
于是它按浏览器默认值渲染，两个后果都是可量的（真 Chromium，420px 宽的设置栏）：

```text
horizontal overflow : true   (scrollWidth 594 vs clientWidth 420)
newlines collapsed  : true   (white-space: normal)
```

1. **换行被吃掉。** `white-space` 默认 `normal`，Core 输出里的换行**折叠成空格**，
   于是"原因句 + 异常行 + 文件路径"**连成一整段**。
   而上一轮特意保留的多行结构，到这里正好**白做了**——
   §6.148 论证过"原因在 traceback **之前**，所以要靠行结构把它认出来"，
   换行一没，这个论证也就不成立了：那句中英文混排的建议**埋在一段长文里**。
2. **溢出。** 没有 `overflow-wrap`，`C:\Users\...\store\db.py` 这种长串
   把它自己顶出容器（594 > 420）。

**注意这两个缺陷的性质**：不是"样式不好看"，而是
**上一轮为了可读性做的功被下一层抹掉**。链条上每一环单独看都对。

## 3. 改了什么：一条规则，对齐已有的同族写法

```css
.error { margin: 4px 0 0; font-size: 12px; line-height: 1.6; color: #9b515e;
         white-space: pre-wrap; overflow-wrap: anywhere; }
```

`pre-wrap` 保住 Core 输出的行结构；`anywhere` 与**紧邻的 `.connection-error`
已经在用的同一味药**一致（`App.vue:152`）——**没有新造一套**。
`margin`/`font-size`/`color` 是让这条消息与同栏的 `.muted` 对齐，
不至于像一段没上样式的裸文本。

**复测（同一个探针，且读的是 `App.vue` 里的真规则，不是副本）：**

```text
horizontal overflow : false  (scrollWidth 420 vs clientWidth 420)
newlines collapsed  : false  (white-space: pre-wrap)
RENDERS_FINE
```

## 4. 验证

**负对照先跑**：把探针指向一个**删掉了** `.error` 规则的 `App.vue`，
它必须**红**——否则这个探针什么也没测：

```text
NO_.error_RULE_IN_App.vue: status.error renders with browser defaults.   (exit 1)
```

**新增静态回归门** `tests/test_core_error_is_readable.py`（2 项）。
一次性探针删掉之后就什么都不守了，所以把它做成常驻的门：
读 `App.vue` 的真实文本，断言**元素仍然走 `class="error"`**
（若不成立，下面那条规则可能已经挂到别的东西上）**且规则里两条声明都在**。

**变异 5/5 全杀**：

| 变异 | 结果 |
|---|---|
| MUT1 删掉整条 `.error` 规则（回到原缺陷） | killed |
| MUT2 去掉 `white-space: pre-wrap`（换行又塌） | killed |
| MUT3 去掉 `overflow-wrap`（长路径又溢出） | killed |
| MUT4 把 `pre-wrap` 改回 `normal`（"看着有样式"但照坏） | killed |
| MUT5 把元素挪出 `class="error"`（规则不再适用） | killed |

**MUT3 第一次是幸存的，而且原因是我写错了变异。** 它的锚点
`overflow-wrap: anywhere; }` 在**上一行 `.connection-error` 里也出现**，
`replace(..., 1)` 改的是**那一条**，`.error` 根本没被碰过——
所以"幸存"是我的变异无效，不是守门有洞。换成唯一锚点后即被杀死。
（这条与 §6.148 那轮 MUT2 是同一类错误：**先证明变异真的改变了被测对象**，
再解释它为什么活着。）

## 5. 未做与边界

- **没有加浏览器级 e2e。** 本轮的浏览器测量是一次性探针（已删），
  留下的是一道**静态**门；静态门能保证"规则还在且内容对"，
  但**不能**保证布局在真实窗口尺寸下一定不溢出
  （420px 是我选的探针宽度，不是从真实窗口量出来的）。
- **没有测 `.error` 这个类在别处的复用**：仓库里多个组件各自定义了
  `.error`（`ProviderConfig.vue`/`ProjectPanel.vue`/`InitiativesPanel.vue`/
  `CoPresencePanel.vue`），**没有查它们是否同样收到多行文本**——
  本轮只处理 `App.vue` 这一处（唯一渲染 `status.error` 的地方）。
- **没有改 Core 或壳的 Rust 侧**（只在 `App.vue` 加了一条 CSS 与一道测试）。
- 前几轮的三项仍未做：明文库→加密库的**转换流程**、
  `SORA_DB_KEY` 与 vault 的**优先级**、`CoreStatus.error` 多行文本在
  其它展示处（若有）的表现。
