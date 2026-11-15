// 合流队列的行为检查（读取进行中来的请求不许被丢弃）。
//
// 运行方式：由 pytest 入口 tests/test_refresh_queue.py 用本机 node 子进程跑。

import assert from "node:assert/strict";

import { createCoalescingQueue } from "../src/lib/refreshQueue.ts";

function deferred() {
  let resolve;
  const promise = new Promise((r) => { resolve = r; });
  return { promise, resolve };
}

async function testARequestDuringAReadIsNotDropped() {
  const gate = deferred();
  let runs = 0;
  const trigger = createCoalescingQueue(async () => {
    runs += 1;
    if (runs === 1) await gate.promise;
  });

  const first = trigger();
  const second = trigger();
  // 第一轮还没结束：第二次请求只记下来，不会并发。
  assert.equal(runs, 1, "第二次请求不该并发跑起来");
  gate.resolve();
  await first;
  await second;
  assert.equal(runs, 2, "第二次请求必须在一轮结束后补上一次");
}

async function testOverlappingRequestsNeverRunConcurrently() {
  let runs = 0;
  let active = 0;
  let maxActive = 0;
  const trigger = createCoalescingQueue(async () => {
    runs += 1;
    active += 1;
    maxActive = Math.max(maxActive, active);
    await new Promise((r) => setTimeout(r, 1));
    active -= 1;
  });

  await Promise.all([trigger(), trigger(), trigger()]);
  assert.equal(maxActive, 1, "同一时刻只许有一轮在跑");
  assert.equal(runs, 2, "三次请求合成两轮：第一轮加一次补读");
}

async function testAFailingReadDoesNotWedgeTheQueue() {
  let runs = 0;
  let failed = false;
  const trigger = createCoalescingQueue(async () => {
    runs += 1;
    if (runs === 1) throw new Error("第一轮读失败");
  });

  await trigger().catch(() => { failed = true; });
  assert.equal(failed, true, "失败要能被调用方看见");
  await trigger();
  assert.equal(runs, 2, "一次失败之后队列还要能继续跑");
}

await testARequestDuringAReadIsNotDropped();
await testOverlappingRequestsNeverRunConcurrently();
await testAFailingReadDoesNotWedgeTheQueue();
console.log("refresh queue behaviour ok");
