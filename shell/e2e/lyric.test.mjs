// 歌词判定的行为检查（G4）：真实模块、纯函数、不依赖浏览器。
//
// 与字幕同形：唱歌期间显示当前行，结束之后留同一段白再撤，不猜。

import assert from "node:assert/strict";
import { currentLyric } from "../src/stream/lyric.ts";
import { HOLD_AFTER_DONE_MS, MAX_SUBTITLE_CHARS } from "../src/stream/subtitle.ts";

const T0 = Date.parse("2026-11-16T12:00:00+00:00");
const line = (text, extra = {}) => ({ text, songId: "life", endedAt: null, ...extra });

// 没有歌词、空正文的都不显示。
assert.equal(currentLyric(null, T0), "");
assert.equal(currentLyric(line(""), T0), "");

// 唱歌期间：显示当前行。
assert.equal(currentLyric(line("第一句"), T0), "第一句");

// 超长截断：与说话字幕同一个上限。
const long = "很长".repeat(MAX_SUBTITLE_CHARS);
const clamped = currentLyric(line(long), T0);
assert.ok(clamped.length <= MAX_SUBTITLE_CHARS, "歌词不该超过上限");
assert.ok(clamped.endsWith("…"), "截断要有省略号");

// 唱完了：留 HOLD 之内，撤在 HOLD 之后。
const done = line("最后一句", { endedAt: T0 });
assert.equal(currentLyric(done, T0 + 1), "最后一句");
assert.equal(currentLyric(done, T0 + HOLD_AFTER_DONE_MS - 1), "最后一句", "留白还没结束");
assert.equal(currentLyric(done, T0 + HOLD_AFTER_DONE_MS + 1), "", "唱完了就该撤");

// 被打断与唱完同形：endedAt 之后按同一段留白撤下。
const stopped = line("唱到一半", { endedAt: T0 });
assert.equal(currentLyric(stopped, T0 + HOLD_AFTER_DONE_MS + 1), "");

console.log("LYRIC_OK");
