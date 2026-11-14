// SoulLink engine vendoring 的行为检查（P1 切片）。
//
// 直接 import vendored dist（纯 ESM、零运行时依赖），用真实引擎函数检查：
// 1. 每一个已注册模型的 profile 合法性与 model3 路径；
// 2. FACS 通道映射（与校准结果逐字一致，目标全部由 motion Curves 证明存在）；
// 3. speech performance 输出不拥有 mouthOpen/eyeOpen/眨眼（上游同语义边界，
//    见 SDK SpeechPerformancePlanner.test.ts 的 "without taking mouth ownership"）。
// 由 tests/test_soullink_engine_contract.py 派生 node 运行；哈希清单也在该 pytest 里核对。
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  CURRENT_SCHEMA_VERSION,
  computeAdaptationCoverage,
  deriveSpeechPerformanceCapabilities,
  facsKeys,
  planSpeechPerformance,
  sampleSpeechPerformance,
  speechExpressionChannels,
  speechGestureChannels,
  validateSpeechPerformanceRegistries,
} from "../vendor/soullink-engine/dist/index.js";
import {
  SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS,
  validateModelProfile,
} from "../vendor/soullink-engine/dist/internal.js";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const manifest = JSON.parse(
  fs.readFileSync(path.join(shellRoot, "src", "avatar", "live2d-models.json"), "utf8"),
);

function modelDir(model) {
  return path.join(shellRoot, "public", model.directory.replace(/^\/|\/$/g, ""));
}

function readProfile(model) {
  const profilePath = path.join(modelDir(model), model.profile);
  try {
    return JSON.parse(fs.readFileSync(profilePath, "utf8"));
  } catch (error) {
    // vendoring/模型包问题的第一现场是文件本身：带上绝对路径再失败。
    throw new Error("读取/解析 profile 失败: " + profilePath + ": " + error.message, { cause: error });
  }
}

// 期望映射与人工校准结果完全一致；两个模型的标准参数集相同，共用这一份。
const expectedMap = {
  browInnerUp: { targets: ["ParamBrowLY", "ParamBrowRY"], mode: "set", scale: 1, min: -1, max: 1 },
  eyeOpen: { targets: ["ParamEyeLOpen", "ParamEyeROpen"], mode: "set", scale: 1, min: 0, max: 1.2 },
  eyeSquint: { targets: ["ParamEyeLOpen", "ParamEyeROpen"], mode: "subtract", scale: 0.22, min: 0, max: 1.2 },
  eyeBlinkL: { target: "ParamEyeLOpen", mode: "subtract", scale: 1, min: 0, max: 1.2 },
  eyeBlinkR: { target: "ParamEyeROpen", mode: "subtract", scale: 1, min: 0, max: 1.2 },
  mouthSmile: { target: "ParamMouthForm", mode: "set", scale: 1, min: -1, max: 1 },
  mouthFrown: { target: "ParamMouthForm", mode: "subtract", scale: 1, min: -1, max: 1 },
  mouthOpen: { target: "ParamMouthOpenY", mode: "set", scale: 1, min: 0, max: 1 },
  gazeX: { target: "ParamEyeBallX", mode: "set", scale: 1, min: -1, max: 1 },
  gazeY: { target: "ParamEyeBallY", mode: "set", scale: 1, min: -1, max: 1 },
  headX: { target: "ParamAngleX", mode: "set", scale: 30, min: -30, max: 30 },
  headY: { target: "ParamAngleY", mode: "set", scale: 30, min: -30, max: 30 },
  headZ: { target: "ParamAngleZ", mode: "set", scale: 30, min: -30, max: 30 },
  bodyX: { target: "ParamBodyAngleX", mode: "set", scale: 12, min: -12, max: 12 },
  bodyZ: { target: "ParamBodyAngleZ", mode: "set", scale: 12, min: -12, max: 12 },
  blush: { target: "ParamCheek", mode: "set", scale: 1, min: 0, max: 1 },
  breath: { target: "ParamBreath", mode: "set", scale: 1, min: 0, max: 1 },
};
// 这两个模型没有 EyeSmile、BrowAngle/BrowForm、MouthPucker、Tear、Sweat 参数，
// 对应通道保持未映射——能力表与映射表必须一致，否则运行期投影写到不存在的参数上。
const unmappedKeys = ["bodyY", "browDown", "browOuterUp", "eyeSmile", "mouthPucker", "sweat", "tear"];

assert.equal(CURRENT_SCHEMA_VERSION, 2, "vendored engine 的 schema 版本必须是 2");
assert.equal(facsKeys.length, 24, "engine 的 FACS 键总数必须是 24");
assert.ok(manifest.models.length > 0, "live2d-models.json 必须至少注册一个模型");

let defaultProfile = null;
for (const model of manifest.models) {
  const profile = readProfile(model);
  if (!defaultProfile || model.id === manifest.default) defaultProfile = profile;

  // --- 1. schema 版本与合法性 ------------------------------------------------
  assert.equal(profile.schemaVersion, 2, model.id + ": profile 必须声明 schemaVersion 2");
  const validation = validateModelProfile(profile);
  assert.ok(validation.ok, model.id + ": validateModelProfile 失败: " + validation.errors.join("; "));
  assert.equal(profile.modelPath, model.directory + path.basename(profile.modelPath),
    model.id + ": modelPath 必须落在自己的部署目录里");
  assert.ok(fs.existsSync(path.join(modelDir(model), path.basename(profile.modelPath))),
    model.id + ": profile 声明的 model3 文件不存在");

  // --- 2. FACS 通道映射 ------------------------------------------------------
  assert.deepEqual(profile.parameterMap, expectedMap, model.id + ": FACS 映射与校准结果不一致");
  assert.deepEqual(
    Object.keys(profile.capabilities).filter((key) => profile.capabilities[key]).sort(),
    ["blush", "bodyControl", "breath", "browControl", "eyeBlink", "gazeControl", "headControl", "mouthOpen", "mouthSmile"],
    model.id + ": 能力表必须与映射到的通道一致",
  );

  // 真实参数清单来自模型自带 motion3.json 的 Curves（Target=Parameter）。
  const realIds = new Set();
  const motionsDir = path.join(modelDir(model), "motions");
  assert.ok(fs.existsSync(motionsDir), model.id + ": motions 目录不存在: " + motionsDir);
  for (const file of fs.readdirSync(motionsDir)) {
    if (!file.endsWith(".motion3.json")) continue;
    const motion = JSON.parse(fs.readFileSync(path.join(motionsDir, file), "utf8"));
    for (const curve of motion.Curves ?? []) {
      if (curve.Target === "Parameter") realIds.add(curve.Id);
    }
  }
  assert.ok(realIds.size > 0, model.id + ": 未从 " + motionsDir + " 收集到 Parameter 曲线：素材可能缺失");
  for (const [key, rule] of Object.entries(profile.parameterMap)) {
    const targetList = rule.targets ?? (rule.target ? [rule.target] : []);
    assert.ok(targetList.length > 0, model.id + ": " + key + " 的 parameterMap 规则缺少 target/targets");
    for (const target of targetList) {
      assert.ok(realIds.has(target), model.id + ": " + key + " -> " + target + " 不在 motion Curves 的真实参数集合里");
    }
  }
  const params = [...realIds].sort().map((id) => ({ id, name: "", groupId: "", groupName: "" }));
  const coverage = computeAdaptationCoverage(profile, params, { modelDir: model.id, provider: "manual" });
  assert.equal(coverage.facsKeyCount, 24, model.id + ": FACS 键总数");
  assert.equal(coverage.mappedKeyCount, Object.keys(expectedMap).length, model.id + ": 已映射通道数");
  assert.deepEqual(coverage.unmappedKeys.slice().sort(), unmappedKeys, model.id + ": 未映射通道清单");
  assert.deepEqual(coverage.lowConfidenceKeys, [], model.id + ": 不应有低置信度通道");
  assert.equal(coverage.capabilities.mouthOpen, true, model.id + ": 模型有 mouthOpen 通道；边界检查才有意义");
}

// --- 3. speech performance 不拥有 mouthOpen/眨眼 ----------------------------
const registries = validateSpeechPerformanceRegistries();
assert.ok(registries.valid, "speech performance registry 非法: " + registries.errors.join("; "));

const capabilities = deriveSpeechPerformanceCapabilities(defaultProfile);
assert.ok(!capabilities.gestureChannels.includes("mouthOpen"), "gesture 通道不得包含 mouthOpen");
assert.ok(!capabilities.expressionChannels.includes("mouthOpen"), "expression 通道不得包含 mouthOpen");
assert.ok(!capabilities.expressionChannels.includes("eyeOpen"), "expression 通道不得包含 eyeOpen");

const ownedBySora = ["mouthOpen", "eyeOpen", "eyeBlinkL", "eyeBlinkR"];
for (const emotion of SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS) {
  const plan = planSpeechPerformance({ emotion, durationMs: 4200, intensity: 0.8, seed: 42, capabilities });
  for (const key of Object.keys(plan.expression.facs)) {
    assert.ok(!ownedBySora.includes(key), emotion + ": expression.facs 出现 " + key);
    assert.ok(speechExpressionChannels.includes(key), emotion + ": expression 通道 " + key + " 不在白名单");
  }
  for (const gesture of plan.gestures) {
    for (const key of Object.keys(gesture.channels)) {
      assert.ok(speechGestureChannels.includes(key), emotion + ": gesture 通道 " + key + " 不在白名单");
    }
  }
  const probes = [0, plan.durationMs / 2, plan.durationMs];
  for (const gesture of plan.gestures) probes.push(gesture.peakMs);
  for (const elapsed of probes) {
    const sample = sampleSpeechPerformance(plan, elapsed);
    for (const key of ownedBySora) {
      assert.ok(!(key in sample.speechGesture), emotion + "@" + elapsed + "ms: speechGesture 出现 " + key);
      assert.ok(!(key in sample.expressionAccent), emotion + "@" + elapsed + "ms: expressionAccent 出现 " + key);
    }
  }
}

// 短连接段保持安静（上游同语义）。情绪取自已校验的集合：\`.mjs\` 里的字符串字面量
// 没有类型检查，engine 调整词表或这里拼错时只会在运行时以内部错误的形式失败。
assert.ok(SUPPORTED_SPEECH_PERFORMANCE_EMOTIONS.includes("neutral"));
const short = planSpeechPerformance({ emotion: "neutral", durationMs: 500, capabilities });
assert.deepEqual(short.gestures, []);

console.log("SOULLINK_ENGINE_CONTRACT_OK");
