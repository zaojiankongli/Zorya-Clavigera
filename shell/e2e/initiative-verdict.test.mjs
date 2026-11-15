// 裁定解析是行为：形状对就返回那一对，读不到就抛。
//
// 由 tests/test_initiative_verdict_not_fabricated.py 派生 node 运行：真实 import
// initiativeVerdict.ts（里面的 InitiativeVerdict 是 `import type`，类型剥离时会被
// 抹掉，所以不需要能解析那个无扩展名的相对导入）。
import assert from "node:assert/strict";

import { initiativeVerdictFrom } from "../src/lib/initiativeVerdict.ts";

assert.deepEqual(initiativeVerdictFrom({ allowed: true, reason: "allowed" }), {
  allowed: true,
  reason: "allowed",
});
assert.deepEqual(initiativeVerdictFrom({ allowed: false, reason: "busy" }), {
  allowed: false,
  reason: "busy",
});

const malformed = [
  {},
  { allowed: true },
  { reason: "allowed" },
  { allowed: "true", reason: "allowed" },
  { allowed: 1, reason: "allowed" },
  { allowed: true, reason: "" },
  { allowed: true, reason: 7 },
];
for (const payload of malformed) {
  assert.throws(
    () => initiativeVerdictFrom(payload),
    /缺少裁定/,
    `形状不对的裁定必须抛: ${JSON.stringify(payload)}`,
  );
}

console.log("INITIATIVE_VERDICT_OK");
