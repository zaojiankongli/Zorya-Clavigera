// 字幕判定的行为检查（G5）：真实模块、纯函数、不依赖浏览器。
//
// 三条判定各自钉住：只说最后一句话、说完了留一会儿就撤、不猜。

import assert from "node:assert/strict";
import {
  HOLD_AFTER_DONE_MS,
  MAX_SUBTITLE_CHARS,
  currentSubtitle,
} from "../src/stream/subtitle.ts";

const T0 = Date.parse("2026-11-12T12:00:00+00:00");

const assistant = (content, extra = {}) => ({
  role: "assistant",
  content,
  status: "streaming",
  ...extra,
});

// 空的与没有助手消息的都不显示。
assert.equal(currentSubtitle([], T0), "");
assert.equal(
  currentSubtitle([{ role: "user", content: "你好" }], T0),
  "",
  "用户的字不是她的字幕",
);

// 流式中：只说最后一句。
assert.equal(
  currentSubtitle([assistant("第一句。第二句还没说完")], T0),
  "第二句还没说完",
);

// 结尾正好落在标点上时，取上一句的正文而不是空串。
assert.equal(currentSubtitle([assistant("第一句。第二句。")], T0), "第二句。");

// 单句没有标点也照样显示。
assert.equal(currentSubtitle([assistant("还在想")], T0), "还在想");

// 超长截断：字幕是一行，不是一段。
const long = "很长".repeat(MAX_SUBTITLE_CHARS);
const clamped = currentSubtitle([assistant(long)], T0);
assert.ok(clamped.length <= MAX_SUBTITLE_CHARS, "字幕不该超过上限");
assert.ok(clamped.endsWith("…"), "截断要有省略号");

// 说完了：留 HOLD 之内，撤在 HOLD 之后。
const done = assistant("说完了。", { status: "complete", at: new Date(T0).toISOString() });
assert.equal(currentSubtitle([done], T0 + 1), "说完了。");
assert.equal(
  currentSubtitle([done], T0 + HOLD_AFTER_DONE_MS - 1),
  "说完了。",
  "留白还没结束",
);
assert.equal(
  currentSubtitle([done], T0 + HOLD_AFTER_DONE_MS + 1),
  "",
  "说完了就该撤",
);

// 已完成但没有时刻的旧消息：不猜，什么都不显示。
assert.equal(
  currentSubtitle([assistant("旧消息。", { status: "complete" })], T0),
  "",
);

// 最新的助手消息优先：更早的那条不因为更新而抢镜。
const older = assistant("上一句。", { status: "complete", at: new Date(T0).toISOString() });
const newer = assistant("这一句")
assert.equal(currentSubtitle([older, newer], T0), "这一句");

console.log("SUBTITLE_OK");
