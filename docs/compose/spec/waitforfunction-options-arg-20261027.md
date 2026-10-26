---
feature: waitforfunction-options-arg
status: 诊断完成（P-249：waitForFunction 的第二个参数不是 options）
updated: 2026-10-27
---

# P-249：为什么我传了 20000，它还是等 30000

## 1. 现象

P-248 的结论是「把断言放到旅程末尾」。我照做了，仍然失败，报的是 Timeout 30000ms exceeded
——而我明明写了 { timeout: 20000 }。

## 2. 根因（读签名可证）

Playwright 的签名是 page.waitForFunction(fn, arg, options)：第二个参数是传给函数的 arg，
options 在第三位。我把 { timeout: 20000 } 放在第二位，于是它被当成 arg 传进了页面函数，
超时静默回落到默认 30 秒。

这正是我前几轮看到的「我的 20000 好像没生效」——它确实没生效，而且没有任何报错提示我写错了位置。

## 3. 这一片做了什么

- 把这条结论写进切片文档与交接（这就是本片的产出）；
- 没有提交那条日记断言：改成 null + options 之后，旅程在同一位置被另一条更早的步骤卡住
  （inner-thought 删除那一步，inner-space.e2e.mjs:823，30 秒超时），与本片无关；
- 旅程文件已 git checkout 回到 HEAD：48 步全绿。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    inner-space e2e passed 48 step(s)

## 5. 边界

- 记录页仍然没有浏览器证据（P-209/P-210/P-244 的边界没变）；
- 没有定位 :823 那一步为什么现在会红：它在今晨是绿的；只知道它卡在「删除她的一条私事」，
  且与本片的改动无关（本片没碰它）；
- 没有验证「修好签名后尾部断言就能过」：那需要先让 :823 稳定。

## 6. 第五次尝试（P-250）：签名修好后，剩下的是折叠时序

把 options 放到第三位（null, { timeout: 20000 }）之后，报错变了：Timeout 20000ms exceeded——
这证明 P-249 的结论是对的：之前那 30000 就是默认值。

于是换成「按需展开」的等待（按钮不在就点 summary，轮询 250ms）。这次展开成功了（等到按钮出现），
但紧接着的 page.evaluate(... .click()) 报 Cannot read properties of null：在等待与点击之间，
卡片又被折回去了——轮询里每次都点 summary，展开后仍在点，于是又收起。

仍然没有把断言留下：第三次撤掉，旅程回到 48 步全绿。下一次要做的不是再试一次，而是
让展开变成一次确定的状态设置（例如断言 aria-expanded=true 后再点按钮），而不是在轮询里反复点。

## 7. 这一串尝试的净产出

- P-246：在 DOM 里 ≠ 可见；
- P-247：换视图不解决，失败点更早；
- P-248：旅程是有状态的链，中途插副作用会弄红后面；
- P-249：waitForFunction 第二个参数是 arg，options 在第三位；
- P-250：轮询里的 click() 会把「展开」变成「反复开关」。

五条都是测量出来的，而不是推出来的；产品侧那条结论（离线写页=记录页）仍然只有单测。

## 8. 第六次尝试（P-251）：展开确定了，写页没有回声

改成「一次确定的状态设置」：读 aria-expanded，若不为 true 点一次 summary，等它变成 true，再点写页按钮。
这次前两步**都成立**：展开被观察到、点击没有抛错。

失败落在最后一步：**20 秒内 diary-record-note 始终没有出现**。

这是本轮唯一的新事实：**按钮点到了，但没有一页出现**。三种可能都还没排除：
- diary.write 在浏览器这条路径上没有被派发到（或返回 unavailable）；
- 写成功但卡片没有重新读（refresh 没跑 / today 没变）；
- 今天已经有页（written: false），所以没有新页可显示。

**单测证明命令本身能写记录页**（P-245），所以问题在壳这一侧——但**没有证据说是哪一处**。

又一次撤掉，旅程回到 48 步全绿。下一片的第一件事：**在点完之后把 diary.state 的 payload 打出来**
（或读卡片 innerText 判断它说的是「还没写过」还是「已有页」），再决定往哪边修。

## 9. 第七次尝试（P-252）：`soraTestRpc("diary.write")` 返回 undefined

按上一轮的计划，唯一要回答的问题是「点完之后 Core 回了什么」。于是改成直接问 RPC：
`window.soraTestRpc("diary.write", {})`。

**结果是 `undefined`**——旅程当场以 `diary.write answered undefined` 失败。

这说明**测试用的 RPC 钩子不代理这条命令**（或它对未列入的命令不返回报文），
而不是命令本身坏了（P-245 的单测仍证明它能写记录页）。

又一次撤掉，旅程回到 48 步全绿。

**下一片的正确通道**：不要用 `soraTestRpc` 问这条命令，而是**监听壳自己的 `diary.state` 事件**
（或直接读卡片 innerText，看它说「还没写过」还是「已有页」）。
