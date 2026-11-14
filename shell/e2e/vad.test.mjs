// 本地断句状态机的行为检查（live-presence R2b）。
// 由 tests/test_vad_gate.py 派生 node 运行：真实 import src/audio/vad.ts。
import assert from "node:assert/strict";

import { VadGate, computeRms, VAD_DEFAULT_CONFIG } from "../src/audio/vad.ts";

// --- 电平本身 ---------------------------------------------------------------

assert.equal(computeRms(new Float32Array(0)), 0);
assert.equal(computeRms(new Float32Array([0, 0, 0, 0])), 0);
const full = computeRms(new Float32Array([1, -1, 1, -1]));
assert.ok(Math.abs(full - 1) < 1e-9, `full-scale RMS should be 1, got ${full}`);
const half = computeRms(new Float32Array([0.5, -0.5]));
assert.ok(Math.abs(half - 0.5) < 1e-9);

// --- 起音要连续三帧 ---------------------------------------------------------

const gate = new VadGate();
const loud = VAD_DEFAULT_CONFIG.speechRms * 2;
assert.equal(gate.update(loud, false), null);
assert.equal(gate.update(loud, false), null);
assert.equal(gate.update(loud, false), "speech_started");
assert.equal(gate.speaking, true);
// 再持续 10 帧，让这一段超过 minSpeechFrames（3 帧起音 + 10 ≠ 太短）
for (let index = 0; index < 10; index += 1) {
  assert.equal(gate.update(loud, false), null);
}

// --- 收尾要连续 25 帧静音 ---------------------------------------------------

let stopped = null;
for (let index = 0; index < VAD_DEFAULT_CONFIG.holdFrames - 1; index += 1) {
  assert.equal(gate.update(0, false), null);
}
// 上面已经不足 minSpeechFrames 之外还差一帧：再补一帧才收尾
stopped = gate.update(0, false);
assert.equal(stopped, "speech_stopped");
assert.equal(gate.speaking, false);

// --- 太短的片段不产生收尾边沿 ------------------------------------------------

const shortGate = new VadGate();
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  shortGate.update(loud, false);
}
let shortStop = null;
for (let index = 0; index < VAD_DEFAULT_CONFIG.holdFrames; index += 1) {
  shortStop = shortGate.update(0, false) ?? shortStop;
}
assert.equal(shortStop, null, "a two-frame blip is not an utterance");
assert.equal(shortGate.speaking, false);

// --- 她自己说话时门限抬高 ----------------------------------------------------

const selfGate = new VadGate();
const between = (VAD_DEFAULT_CONFIG.speechRms + VAD_DEFAULT_CONFIG.speechRms * VAD_DEFAULT_CONFIG.selfSpeechScale) / 2;
let selfOnset = null;
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  selfOnset = selfGate.update(between, true) ?? selfOnset;
}
assert.equal(selfOnset, null, "her own voice must not open a user utterance");

const normalGate = new VadGate();
let normalOnset = null;
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  normalOnset = normalGate.update(between, false) ?? normalOnset;
}
assert.equal(normalOnset, "speech_started", "the same level is speech when she is quiet");

// --- 复位 -------------------------------------------------------------------

const resetGate = new VadGate();
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  resetGate.update(loud, false);
}
assert.equal(resetGate.speaking, true);
resetGate.reset();
assert.equal(resetGate.speaking, false);
assert.equal(resetGate.update(loud, false), null, "reset forgets the onset run");

// --- 非法配置当场抛出 --------------------------------------------------------

assert.throws(() => new VadGate({ ...VAD_DEFAULT_CONFIG, silenceRms: 1, speechRms: 0.5 }));
assert.throws(() => new VadGate({ ...VAD_DEFAULT_CONFIG, onsetFrames: 0 }));
// NaN 比较恒为 false，会绕过所有「大于/小于」校验：必须单独挡住，否则门限
// 变成 NaN、断句器永远不触发，看起来跟「一直没人说话」一模一样。
assert.throws(() => new VadGate({ ...VAD_DEFAULT_CONFIG, speechRms: Number.NaN }));
assert.throws(() => new VadGate({ ...VAD_DEFAULT_CONFIG, selfSpeechScale: 0 }));
assert.throws(() => new VadGate({ ...VAD_DEFAULT_CONFIG, holdFrames: -3 }));

// --- 坏帧不进状态 -----------------------------------------------------------

const nanGate = new VadGate();
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  nanGate.update(loud, false);
}
assert.equal(nanGate.speaking, true);
for (let index = 0; index < VAD_DEFAULT_CONFIG.holdFrames * 2; index += 1) {
  assert.equal(nanGate.update(Number.NaN, false), null, "a NaN frame is not a silence frame");
}
assert.equal(nanGate.speaking, true, "bad data must not close an utterance");

// --- 她开口不改变收尾门限 ----------------------------------------------------

const midGate = new VadGate();
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  midGate.update(loud, false);
}
for (let index = 0; index < 10; index += 1) {
  midGate.update(loud, false);
}
// 0.05 高于 silenceRms（0.03）、低于 speechRms * selfSpeechScale（0.135）：
// 她在这时候开口，旧实现会把这段当成静音并把还没说完的句子闭合。
const between2 = (VAD_DEFAULT_CONFIG.silenceRms + VAD_DEFAULT_CONFIG.speechRms) / 2;
let earlyStop = null;
for (let index = 0; index < VAD_DEFAULT_CONFIG.holdFrames * 2; index += 1) {
  earlyStop = midGate.update(between2, true) ?? earlyStop;
}
assert.equal(earlyStop, null, "her own voice must not close the user's sentence");
assert.equal(midGate.speaking, true);

// --- 流结束要把未闭合的句子收尾 ----------------------------------------------

const finishGate = new VadGate();
for (let index = 0; index < VAD_DEFAULT_CONFIG.onsetFrames; index += 1) {
  finishGate.update(loud, false);
}
for (let index = 0; index < 10; index += 1) {
  finishGate.update(loud, false);
}
assert.equal(finishGate.finish(), "speech_stopped");
assert.equal(finishGate.speaking, false);
assert.equal(finishGate.finish(), null, "nothing to flush twice");

console.log("VAD_GATE_OK");
