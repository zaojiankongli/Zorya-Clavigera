// 原生 motion 冲突仲裁的行为检查（v3 §8.6 表现层剩余缝）。
//
// 运行方式：由 pytest 入口 tests/test_motion_lease.py 用本机 node 子进程跑
// （type stripping 由 node 版本决定，那里已处理）；不要直接 \`node\` 本文件。
//
// 直接 import 纯模块 motionLease.ts，对**每一个已注册模型**用真实的
// motion3.json 验证：一次性 motion（语义名 wave / nod）的曲线确实动画手写层的
// 参数（冲突存在，仲裁有对象）；租约剔除口型（E8 语音内容不被人写手势遮蔽）；
// 常驻 idle 的曲线集同样覆盖手写层——证明 idle 不租借的分层是有意的。
// 动作文件按 profile 的 motionMap 解析：语义名到文件的对应只有一处声明。

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { curveParameterIds, leaseFrom, LIP_SYNC_PARAM } from "../src/avatar/motionLease.ts";

const shellRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const manifest = JSON.parse(
  fs.readFileSync(path.join(shellRoot, "src", "avatar", "live2d-models.json"), "utf8"),
);

function modelDir(model) {
  return path.join(shellRoot, "public", model.directory.replace(/^\/|\/$/g, ""));
}

function readProfile(model) {
  return JSON.parse(fs.readFileSync(path.join(modelDir(model), model.profile), "utf8"));
}

function readMotion(model, semanticName) {
  const binding = readProfile(model).motionMap?.[semanticName];
  assert.ok(binding, model.id + ": profile 的 motionMap 缺少 " + semanticName);
  return JSON.parse(fs.readFileSync(path.join(modelDir(model), binding.file), "utf8"));
}

// 手写层每帧绝对写入的参数（cubismRenderer.update 的 ambient 名单）。
const AMBIENT_WRITES = new Set([
  "ParamAngleX",
  "ParamAngleY",
  "ParamEyeBallX",
  "ParamEyeBallY",
  "ParamBreath",
  "ParamEyeLOpen",
  "ParamEyeROpen",
  "ParamMouthForm",
]);

for (const model of manifest.models) {
  // --- 1. 冲突真实存在：一次性 motion 的曲线覆盖手写层参数 -------------------
  for (const name of ["wave", "nod"]) {
    const curves = curveParameterIds(readMotion(model, name));
    const conflicts = [...AMBIENT_WRITES].filter((param) => curves.has(param));
    assert.ok(
      conflicts.length >= 4,
      model.id + ": " + name + " 的曲线只覆盖 " + conflicts.length + " 个手写层参数——冲突前提不成立，重新评估本切片",
    );
  }

  // --- 2. 租约 = 曲线参数 − 口型 ----------------------------------------------
  const waveCurves = curveParameterIds(readMotion(model, "wave"));
  const waveLease = leaseFrom(waveCurves);
  assert.ok(waveCurves.has(LIP_SYNC_PARAM), model.id + ": wave 曲线包含口型参数（冲突面）");
  assert.ok(!waveLease.has(LIP_SYNC_PARAM), model.id + ": 租约必须剔除口型：E8 语音内容不被人写手势遮蔽");
  for (const param of AMBIENT_WRITES) {
    if (waveCurves.has(param)) {
      assert.ok(waveLease.has(param), model.id + ": " + param + " 在 wave 曲线内，必须在租约中让位");
    }
  }

  // --- 3. 常驻 idle 同样覆盖手写层：idle 不租借是有意分层 --------------------
  const idleCurves = curveParameterIds(readMotion(model, "idle"));
  const idleConflicts = [...AMBIENT_WRITES].filter((param) => idleCurves.has(param));
  assert.ok(
    idleConflicts.length >= 4,
    model.id + ": idle 曲线只覆盖 " + idleConflicts.length + " 个手写层参数",
  );
}

// 空曲线 / 无 Curves 字段：租约为空集（不会让任何参数误让位）。
assert.equal(curveParameterIds({}).size, 0);
assert.equal(leaseFrom(curveParameterIds({})).size, 0);
assert.equal(curveParameterIds({ Curves: [{ Target: "Model" }] }).size, 0);

// idle 的曲线叠着手写层是既有分层（ambient drift）；本切片不改变它——
// idle 不进租约由 cubismRenderer.play 的 name === "idleMotionName" 分支承担
// （源码门在 appearance e2e 的 pin 里）。

console.log("MOTION_LEASE_OK");
