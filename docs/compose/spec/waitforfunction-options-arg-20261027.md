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
