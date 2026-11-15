// 读取还没回来时又来了新的请求：不丢弃，合成一次补读。
//
// 面板的读取由推送驱动（例如项目页收到 project.updated 就重新读一次）。若在
// 读取进行中直接丢掉后来的那次，面板会停在那次读取开始之前的状态上——而它看上去
// 是刚更新过的。这里把后来的请求记成「还要再读一次」，等这一轮结束立刻补上。
//
// 运行方式由 pytest 入口 tests/test_refresh_queue.py 用本机 node 子进程跑；
// 不要直接 `node` 本文件。

export function createCoalescingQueue(run: () => Promise<void>): () => Promise<void> {
  let busy = false;
  let pending = false;

  const trigger = async (): Promise<void> => {
    if (busy) {
      // 已经有一轮在跑：记下补读，不并发、不丢弃。
      pending = true;
      return;
    }
    busy = true;
    try {
      await run();
    } finally {
      busy = false;
      if (pending) {
        pending = false;
        await trigger();
      }
    }
  };

  return trigger;
}
