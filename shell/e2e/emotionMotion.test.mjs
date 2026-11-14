// 情绪手势判定的行为检查：真实模块、纯函数。
//
// 三条不播的场合各自钉住：启动时不动、情绪没变不重播、没有配对的动作不播。

import assert from "node:assert/strict";
import { GESTURE_EMOTIONS, gestureForChange } from "../src/avatar/emotionMotion.ts";

// 启动第一次拿到状态：不播。
assert.equal(gestureForChange(undefined, "excited"), "", "启动时不该跳一支舞");

// 情绪没变：不重播。
for (const emotion of GESTURE_EMOTIONS) {
  assert.equal(gestureForChange(emotion, emotion), "", `${emotion} 没变不该重播`);
}

// 情绪变了且有配对：播那个情绪名的动作。
assert.equal(gestureForChange("neutral", "excited"), "excited");
assert.equal(gestureForChange("happy", "confused"), "confused");
assert.equal(gestureForChange("sad", "amused"), "amused");

// 没有配对动作的情绪：不播。
assert.equal(gestureForChange("happy", "neutral"), "");
assert.equal(gestureForChange("happy", "listening"), "");

// 清单本身：八个有手势的情绪，都在 Core 词表里，不含 neutral 与 listening。
assert.equal(GESTURE_EMOTIONS.length, 8);
assert.ok(!GESTURE_EMOTIONS.includes("neutral"));
assert.ok(!GESTURE_EMOTIONS.includes("listening"));
assert.equal(new Set(GESTURE_EMOTIONS).size, GESTURE_EMOTIONS.length, "清单不该有重复");

console.log("EMOTION_MOTION_OK");
