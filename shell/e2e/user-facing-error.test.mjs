// 技术原因渲染成句子时不许带上英文前缀，也不许变成 "[object Object]"。
//
// 由 tests/test_user_facing_error_sentence.py 派生 node 运行：真实 import
// userFacingError.ts。原先主窗的 error 绑与若干面板错误行用 String(cause)，
// 界面因此显示 "Error: 连接已断开"。
import assert from "node:assert/strict";

import { CORE_ERROR_FALLBACK } from "../src/lib/coreErrorText.ts";
import {
  ERROR_SENTENCE_FALLBACK,
  describeTechnicalFailure,
  errorSentence,
  technicalDetail,
} from "../src/lib/userFacingError.ts";

// 两个模块各自持有一份兜底句子（userFacingError 不能 import coreErrorText：node 的
// 类型剥离解析不了没有扩展名的相对导入）。这一行让它无法悄悄分叉。
assert.equal(ERROR_SENTENCE_FALLBACK, CORE_ERROR_FALLBACK);

assert.equal(errorSentence(new Error("连接已断开")), "连接已断开");
assert.equal(errorSentence("write provider config failed"), "write provider config failed");
assert.equal(errorSentence({ code: 7, message: "boom" }), JSON.stringify({ code: 7, message: "boom" }));
assert.equal(errorSentence(null), "操作失败");
assert.equal(errorSentence(new Error("")), "操作失败");

assert.equal(technicalDetail(new Error("x")), "x");
assert.equal(
  describeTechnicalFailure("语音识别失败", "no such device"),
  "语音识别失败（技术原因：no such device）",
);

console.log("USER_FACING_ERROR_OK");
