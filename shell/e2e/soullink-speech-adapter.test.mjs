// P2 适配器的行为检查（soullink-speech-performance 切片）。
//
// node type stripping 直接 import 真实的 soullinkAdapter.ts，用真实 engine
// 函数与默认模型的 profile（lafei）检查：
// 1. 输出参数全部属于「白名单通道映射目标 − Sora 所有权参数」集合；
// 2. mouthOpen/eyeOpen/眨眼/breath 的参数永远不出现；
// 3. 说话期间 head 参数确实移动，停止后采样归零；
// 4. 同 emotion + 时长的计划确定（浏览器旅程用同一性质复现舞台的计划）。
// 由 tests/test_soullink_speech_adapter.py 派生 node 运行。
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { SoullinkSpeechAdapter } from "../src/avatar/soullinkAdapter.ts";
import { SORA_OWNED_SPEECH_PARAMS } from "../src/avatar/speechOwnership.ts";
import { EMOTION_TO_ENGINE } from "../src/avatar/soullinkProjection.ts";
import {
  speechExpressionChannels,
  speechGestureChannels,
} from "../vendor/soullink-engine/dist/index.js";
import { SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS } from "../vendor/soullink-engine/dist/internal.js";
import { assertOwnershipSetShape, assertProjectableDelta, deriveProjectable } from "./soullinkOwnership.mjs";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const profile = JSON.parse(fs.readFileSync(
  path.join(shellRoot, "public", "live2d", "lafei", "lafei.profile.json"), "utf8"));

// --- 1. 所有权集合本身 -------------------------------------------------------
assertOwnershipSetShape();

// 可投影参数集合：白名单通道的映射目标，去掉目标属于 Sora 所有权参数的通道。
const projectable = deriveProjectable(
  [...speechGestureChannels, ...speechExpressionChannels].map((key) => profile.parameterMap[key]),
);
assert.ok(projectable.has("ParamAngleX"), "head 通道必须可投影");
assert.ok(projectable.has("ParamBodyAngleX"), "body 通道必须可投影");
assert.ok(projectable.has("ParamEyeBallX"), "gaze 通道必须可投影");
assert.ok(projectable.has("ParamMouthForm"), "表情重音必须可投影");
assert.ok(!projectable.has("ParamEyeLOpen"), "eyeSquint 复用 eyeOpen 参数，整体不投影");
assert.ok(!projectable.has("ParamMouthOpenY"));
assert.ok(!projectable.has("ParamBreath"));

// --- 2. 全部语义 emotion 的采样边界 ------------------------------------------
const adapter = new SoullinkSpeechAdapter(profile);
const DURATION_MS = 4200;
const STEP_MS = 100;
for (const elapsed of [0, 1000, -1, 1e9]) {
  assert.deepEqual(adapter.sample(elapsed), {}, `没有计划时 elapsed=${elapsed} 必须安静`);
}

const headParams = new Set(["ParamAngleX", "ParamAngleY", "ParamAngleZ"]);
// Core 的六种语义 emotion。写死清单会让 engine 新增情绪时这里的覆盖静默失效，
// 所以逐个断言「映射到 engine 词表的目标确实在集合内」——thinking/listening
// 在 engine 里没有同名项，映射目标才是真正要校验的值。
const emotions = ["neutral", "happy", "sad", "surprised", "thinking", "listening"];
for (const emotion of emotions) {
  assert.ok(
    SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS.includes(EMOTION_TO_ENGINE[emotion]),
    `${emotion} 映射到的 ${EMOTION_TO_ENGINE[emotion]} 不在 engine 词表里`,
  );
}
for (const emotion of emotions) {
  adapter.begin(emotion, DURATION_MS);
  let headMoved = false;
  for (let elapsed = 0; elapsed <= DURATION_MS; elapsed += STEP_MS) {
    const deltas = adapter.sample(elapsed);
    assert.ok(deltas && typeof deltas === "object", `${emotion}@${elapsed}ms: sample 必须返回对象`);
    for (const [name, value] of Object.entries(deltas)) {
      assertProjectableDelta({ [name]: value }, projectable, `${emotion}@${elapsed}ms`);
      if (headParams.has(name) && value !== 0) headMoved = true;
    }
  }
  assert.ok(headMoved, `${emotion}: 说话期间 head 参数必须移动`);
  adapter.end();
  // end() 之后 plan 已清空：任意时间点都必须安静（与 elapsed 无关）。
  for (const elapsed of [0, DURATION_MS / 2, -1, 1e9]) {
    assert.deepEqual(adapter.sample(elapsed), {}, `${emotion}: 停止后 elapsed=${elapsed} 必须归零`);
  }
}

// --- 3. 计划确定性（seed 由 emotion + duration 派生） -------------------------
// 两次 begin 之间先 end()：不清空旧计划的话，第二次采样可能命中缓存的
// 旧 plan，「确定性」与「复用」两种实现都过。时间轴取两端与中段各一点。
adapter.begin("happy", DURATION_MS);
const first = {
  mid: adapter.sample(2200),
  start: adapter.sample(0),
  end: adapter.sample(DURATION_MS),
};
adapter.end();
adapter.begin("happy", DURATION_MS);
assert.deepEqual(adapter.sample(2200), first.mid, "同 emotion + 时长中段必须得到同一个计划");
assert.deepEqual(adapter.sample(0), first.start, "起点必须一致");
assert.deepEqual(adapter.sample(DURATION_MS), first.end, "终点必须一致");
adapter.end();
assert.deepEqual(adapter.sample(0), {}, "end 之后立即归零");

console.log("SOULLINK_SPEECH_ADAPTER_OK");