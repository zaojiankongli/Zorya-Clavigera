// 原生 motion 与程序化参数的冲突仲裁（v3 §8.6 表现层剩余缝）。
//
// 模型自带的 motion3.json 是全曲线编排：一次性的 login（wave 触发）与
// touch_head 动画 ParamAngleX/Y/Z、ParamBreath、ParamEyeLOpen/ROpen 等
// 手写层参数——而 CompanionModel.update() 的常驻写入（drag/呼吸/眨眼）
// 每帧都发生在 motion 更新之后，把同一批参数原样盖掉，手势完全不可见。
//
// 仲裁规则：一次性 motion 播放期间，它动画的参数获得**临时租约**，常驻
// 程序化写入让位；motion 结束（isFinished → idle 重播）租约归还。例外：
// ParamMouthOpenY（口型）归播放层——E8 的单一语音权威，说话时的口型是
// 内容，手势不遮蔽它。常驻 idle motion 不租借：程序化层叠在 idle 之上
// 是有意分层（ambient drift）。
//
// 零依赖纯模块：cubismRenderer（浏览器）与 node 行为检查共同引用。

export interface MotionCurve {
  Target?: string;
  Id?: string;
}

export interface MotionJson {
  Curves?: MotionCurve[];
}

/** 口型归播放层（E8 单一语音权威）：租约永远不包含它。 */
export const LIP_SYNC_PARAM = "ParamMouthOpenY";

/** motion3.json 的 Parameter 曲线 id 集：native motion 实际写哪些参数。 */
export function curveParameterIds(motion: MotionJson): Set<string> {
  const ids = new Set<string>();
  for (const curve of motion.Curves ?? []) {
    if (curve.Target === "Parameter" && curve.Id) ids.add(curve.Id);
  }
  return ids;
}

/** 从曲线参数集中剔除口型参数，得到一次性 motion 的租约。 */
export function leaseFrom(curveIds: Set<string>): Set<string> {
  const lease = new Set(curveIds);
  lease.delete(LIP_SYNC_PARAM);
  return lease;
}
