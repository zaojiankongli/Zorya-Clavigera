// 两个 soullink 行为检查（speech / idle）共享的所有权断言：所有权集合的
// 形状与「可投影集合」的推导只写一处——SORA_OWNED_SPEECH_PARAMS 或
// parameterMap 变化时不会只改一半。
import assert from "node:assert/strict";

import { SORA_OWNED_SPEECH_PARAMS } from "../src/avatar/speechOwnership.ts";

export function assertOwnershipSetShape() {
  assert.deepEqual(
    [...SORA_OWNED_SPEECH_PARAMS].sort(),
    ["ParamBreath", "ParamEyeLOpen", "ParamEyeROpen", "ParamMouthOpenY"],
    "Sora 所有权参数必须覆盖 mouth/eyeOpen/眨眼/breath",
  );
}

/** 映射规则的可投影目标：去掉目标属于 Sora 所有权参数的通道。 */
export function deriveProjectable(rules) {
  const projectable = new Set();
  for (const rule of rules) {
    if (!rule) continue;
    const targets = rule.targets ?? (rule.target ? [rule.target] : []);
    if (targets.length === 0) {
      // 两个字段都缺失的规则会让 [undefined] 混进集合，静默弱化
      // 「所有权参数不可投影」的守卫——直接失败，指向数据问题。
      throw new Error("parameterMap 规则缺少 target/targets");
    }
    if (targets.some((target) => SORA_OWNED_SPEECH_PARAMS.has(target))) continue;
    for (const target of targets) projectable.add(target);
  }
  return projectable;
}

/** 单帧采样的逐参数断言（speech/idle 两份检查共用）：
 * 目标可投影、不写 Sora 所有权参数、值有限。 */
export function assertProjectableDelta(
  deltas,
  projectable,
  label,
) {
  for (const [name, value] of Object.entries(deltas)) {
    assert.ok(projectable.has(name), `${label}: ${name} 不在可投影集合`);
    assert.ok(
      !SORA_OWNED_SPEECH_PARAMS.has(name),
      `${label}: 写入 Sora 所有权参数 ${name}`,
    );
    assert.ok(Number.isFinite(value), `${label}: ${name} 的值非有限数`);
  }
}
