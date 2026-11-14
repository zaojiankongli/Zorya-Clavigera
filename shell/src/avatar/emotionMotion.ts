// 情绪到一次性动作的映射（G8/Live2D）。
//
// 参数只能表达「脸在做什么」，动作表达「身体在做什么」。四个新情绪之前只改嘴形与
// 眉毛，看起来仍是同一个姿态；一个一次性动作能让差别被看见。
//
// 选择依据是可测量的：每个 motion3.json 里哪些参数摆幅最大。模型自带的 14 个
// 动作实测（振幅取每条曲线的 max-min）：
//
//   touch_head        AngleZ 60（倾斜主导）、6.5 秒        → 偏头
//   main_1            AngleY 36（垂直主导）、2.2 秒        → 点头
//   mission_complete  与 touch_head 同一段（字节相同）
//   wedding           11 秒，包络与 idle 相同              → 长段摆动
//   home              与 touch_head 同一段（字节相同）
//   mail              与 touch_head 同一段（字节相同）
//
// 配对规则：先按主轴（X 水平 / Y 垂直 / Z 倾斜），再看幅度与时长。名字只是辅助线索，
// 不作为依据——文件名叫 wedding 不代表它适合表达兴奋，但 14 秒与最大的全身摆幅是。
//
// 这些配对没有在画面里逐一看过：主轴与幅度是实测的，配到哪个情绪是推断。
// lafei 的 complete/home/mail/mission/mission_complete/touch_head 六个文件字节相同，
// 配给它们的六个语义或情绪播出来是同一段。

import type { Emotion } from "./types";

/// 有一次性动作的情绪。动作名就是情绪名：控制器按 `state.emotion` 去 motionMap
/// 里查，查不到就什么都不播（neutral 与 listening 没有手势）。
///
/// 这份清单是门禁的一部分：tests/test_presentation_vocabulary.py 要求每一项都是
/// 模型 motionMap 的键，并且指向的文件真实存在。少一项不会报错，只会让那个情绪
/// 在画面上没有任何动作。
export const GESTURE_EMOTIONS = [
  "happy",
  "sad",
  "surprised",
  "thinking",
  "excited",
  "amused",
  "confused",
  "embarrassed",
] as const;

/// 情绪变化时该播的动作名，没有则空串。
///
/// 三条不播的场合：第一次拿到状态（prev 未定义）不播——启动时不该跳一支舞；情绪没变
/// 不播；这个情绪没有配对也不播。
export function gestureForChange(prev: Emotion | undefined, next: Emotion): string {
  if (prev === undefined) return "";
  if (prev === next) return "";
  return (GESTURE_EMOTIONS as readonly string[]).includes(next) ? next : "";
}
