// P3 适配器的行为检查（soullink-idle-emotion 切片）。
//
// node type stripping 直接 import 真实的 soullinkIdleAdapter.ts，用真实
// engine（EmotionStateController/IdleActionScheduler/VADExpressionMapper）
// 与默认模型的 profile（lafei）检查：
// 1. ambient drift 关闭：无事件时 VAD 长时间保持 neutral，engine 不自己
//    产生心情变化；
// 2. idle 动作输出全部属于「profile 映射目标 − Sora 所有权参数」集合，
//    head/body 确实移动，动作有多样性；
// 3. 语义情绪事件改变投影（happy 抬 ParamMouthForm，sad 压 ParamMouthForm），
//    回到 neutral 后投影收敛；
// 4. 说话时 idle 退让（suppressed、输出归零），停止说话后恢复调度；
// 5. 同 seed 同输入确定（浏览器旅程用同一性质复现）。
// 由 tests/test_soullink_idle_adapter.py 派生 node 运行。
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { SoullinkIdleAdapter } from "../src/avatar/soullinkIdleAdapter.ts";
import { SORA_OWNED_SPEECH_PARAMS } from "../src/avatar/speechOwnership.ts";
import {
  assertOwnershipSetShape,
  assertProjectableDelta,
  deriveProjectable,
} from "./soullinkOwnership.mjs";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const profile = JSON.parse(fs.readFileSync(
  path.join(shellRoot, "public", "live2d", "lafei", "lafei.profile.json"), "utf8"));

// eyeSmile 通道有没有，由 profile 自己说：模型没有 EyeSmile 参数时这条通道
// 保持未映射，「开心抬起眼睛」的断言就不该存在，改成断言它一个参数都不写。
const eyeSmileTargets = profile.parameterMap.eyeSmile
  ? (profile.parameterMap.eyeSmile.targets ?? [profile.parameterMap.eyeSmile.target])
  : [];

// --- 1. 所有权集合与可投影集合 -----------------------------------------------
assertOwnershipSetShape();

// 可投影参数集合：profile 全部映射通道的目标，去掉目标属于 Sora 所有权
// 参数的通道（eyeOpen/eyeSquint/eyeBlinkL/R/mouthOpen/breath 整体不投影）。
const projectable = deriveProjectable(Object.values(profile.parameterMap));
for (const name of ["ParamAngleX", "ParamBodyAngleX", "ParamEyeBallX", "ParamMouthForm", "ParamBrowLY", "ParamCheek"]) {
  assert.ok(projectable.has(name), `${name} 必须可投影`);
}
for (const name of SORA_OWNED_SPEECH_PARAMS) {
  assert.ok(!projectable.has(name), `${name} 归 Sora 手写逻辑，不可投影`);
}

const checkDeltas = (deltas, label) => assertProjectableDelta(deltas, projectable, label);

// --- 2. ambient drift 关闭 ----------------------------------------------------
const quiet = new SoullinkIdleAdapter(profile);
for (let i = 0; i < 400; i += 1) quiet.sample(0.5); // 200 秒无事件
assert.deepEqual(quiet.emotionState.current, { valence: 0, arousal: 0, dominance: 0 },
  "无 Core 事件时 engine VAD 必须保持 neutral（ambient drift 关闭）");
assert.deepEqual(quiet.emotionState.ambient, { valence: 0, arousal: 0, dominance: 0 },
  "ambient drift 分量必须恒为零");
assert.equal(quiet.emotionState.dominantEmotion, "neutral");

// --- 3. idle 动作：head/body 微动、通道边界、动作多样性 ------------------------
const idle = new SoullinkIdleAdapter(profile, { seed: 7, minIntervalSeconds: 0.3, maxIntervalSeconds: 0.6 });
assert.deepEqual(idle.sample(0.1), {}, "neutral 且无动作时投影必须归零");
let headBodyMoved = false;
const labels = new Set();
for (let t = 0; t < 12; t += 0.05) {
  const deltas = idle.sample(0.05);
  checkDeltas(deltas, `idle@${t.toFixed(2)}s`);
  for (const [name, value] of Object.entries(deltas)) {
    if (/^Param(Angle|BodyAngle)[XYZ]$/.test(name) && value !== 0) headBodyMoved = true;
  }
  if (idle.idleState.activeAction) labels.add(idle.idleState.activeAction);
}
// 语义是「head 或 body 有任一非零」：Ambient 不写 ParamAngleZ，head 三轴
// 与 body 三轴在投影里共享这条判定，分开断言需要改投影采样面。
assert.ok(headBodyMoved, "安静时 idle 动作必须移动 head 或 body 的参数");
assert.ok(labels.size >= 2, `idle 动作必须有多样性，实际只有 ${[...labels]}`);

// --- 4. 语义情绪事件改变投影 --------------------------------------------------
const emo = new SoullinkIdleAdapter(profile); // 默认间隔：短窗口内无 idle 动作干扰
emo.setEmotion("happy");
let happyMouth = 0;
let happyEye = 0;
for (let i = 0; i < 50; i += 1) {
  const deltas = emo.sample(0.1);
  checkDeltas(deltas, "happy");
  happyMouth = Math.max(happyMouth, deltas.ParamMouthForm ?? 0);
  happyEye = Math.max(happyEye, deltas.ParamEyeLSmile ?? 0);
}
assert.ok(happyMouth > 0, `happy 事件必须抬起 ParamMouthForm，峰值 ${happyMouth}`);
if (eyeSmileTargets.length) {
  assert.ok(happyEye > 0, `happy 事件必须抬起 ${eyeSmileTargets[0]}，峰值 ${happyEye}`);
} else {
  assert.equal(happyEye, 0, "profile 没有 eyeSmile 通道时不得写出 EyeSmile 参数");
}
// 先回到 neutral 再切 sad：不先归零的话，sad 的负向峰值要靠 nudge 在
// 60 步内压过 happy 的正向残余——那是对 EVENT_INTENSITY 与混合速率的
// 隐式假设，调参会让这条断言假阴性。
emo.setEmotion("neutral");
for (let i = 0; i < 120; i += 1) emo.sample(0.1);
emo.setEmotion("sad");
let sadMouth = 0;
for (let i = 0; i < 60; i += 1) {
  const deltas = emo.sample(0.1);
  checkDeltas(deltas, "sad");
  sadMouth = Math.min(sadMouth, deltas.ParamMouthForm ?? 0);
}
assert.ok(sadMouth < 0, `sad 事件必须压低 ParamMouthForm，峰值 ${sadMouth}`);
// 回到 neutral：投影幅度以绝对阈值收敛（target 立即归零，current 快速
// 逼近基线）；相对 sad 峰值的比值会随引擎插值速率漂移。
emo.setEmotion("neutral");
let neutralMouth = 0;
for (let i = 0; i < 300; i += 1) {
  const deltas = emo.sample(0.1);
  checkDeltas(deltas, "neutral-return");
  neutralMouth = Math.abs(deltas.ParamMouthForm ?? 0);
}
assert.ok(neutralMouth < 0.05,
  `回到 neutral 后投影必须收敛，残余 ${neutralMouth}`);

// --- 5. 说话退让与恢复 --------------------------------------------------------
const yielding = new SoullinkIdleAdapter(profile, { seed: 7, minIntervalSeconds: 0.3, maxIntervalSeconds: 0.6 });
yielding.setSpeaking(true);
for (let t = 0; t < 6; t += 0.05) {
  assert.deepEqual(yielding.sample(0.05), {}, "说话期间 idle 投影必须归零（speech projection 优先）");
}
assert.equal(yielding.idleState.suppressed, true);
assert.equal(yielding.idleState.activeAction, null);
yielding.setSpeaking(false);
let resumed = false;
for (let t = 0; t < 6 && !resumed; t += 0.05) {
  const deltas = yielding.sample(0.05);
  checkDeltas(deltas, "idle-resume");
  if (Object.keys(deltas).length > 0) resumed = true;
}
assert.ok(resumed, "停止说话后 idle 调度必须恢复");

// --- 6. 确定性：同 seed 同输入得到同一投影 ------------------------------------
const a = new SoullinkIdleAdapter(profile, { seed: 99, minIntervalSeconds: 0.3, maxIntervalSeconds: 0.6 });
const b = new SoullinkIdleAdapter(profile, { seed: 99, minIntervalSeconds: 0.3, maxIntervalSeconds: 0.6 });
a.setEmotion("happy");
b.setEmotion("happy");
for (let i = 0; i < 240; i += 1) {
  assert.deepEqual(a.sample(0.05), b.sample(0.05), `第 ${i} 步投影必须确定`);
}

console.log("SOULLINK_IDLE_ADAPTER_OK");