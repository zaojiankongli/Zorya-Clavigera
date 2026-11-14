// 面形判定的行为检查（G8）：四个新情绪不再共用 smile/frown 的形状。

import assert from "node:assert/strict";
import { faceShape } from "../src/avatar/moodFace.ts";

const at = (emotion) => ({
  emotion,
  expression: "neutral",
  motion: "idle",
  gaze: { x: 0, y: 0 },
  lip_sync: { active: false, level: 0 },
  listen: { active: false },
});

// 旧词表的形状不变。
assert.equal(faceShape(at("happy")), "smile");
assert.equal(faceShape(at("sad")), "frown");
assert.equal(faceShape(at("surprised")), "surprised");
assert.equal(faceShape(at("thinking")), "thinking");
assert.equal(faceShape(at("neutral")), "neutral");

// 四个新情绪各有自己的形状。
assert.equal(faceShape(at("excited")), "grin");
assert.equal(faceShape(at("amused")), "laugh");
assert.equal(faceShape(at("confused")), "puzzled");
assert.equal(faceShape(at("embarrassed")), "bashful");

// 它们不再共用旧形状：这是「新情绪看起来跟以前一模一样」那条缺陷本身。
const shapes = ["excited", "amused", "confused", "embarrassed"].map((e) => faceShape(at(e)));
assert.equal(new Set(shapes).size, 4, "四个新情绪必须映射到四个不同的形状");
for (const shape of shapes) {
  assert.ok(!["smile", "frown"].includes(shape), `新形状不该复用旧形状: ${shape}`);
}

// 显式表情通道仍然优先于情绪。
const explicit = { ...at("sad"), expression: "smile" };
assert.equal(faceShape(explicit), "smile", "显式表情压过情绪");

// 空状态与未知情绪都退到中性，不抛。
assert.equal(faceShape(null), "neutral");
assert.equal(faceShape(at("something_new")), "neutral");

console.log("MOOD_FACE_OK");
