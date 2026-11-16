// 推流叠图层的字幕（G5）：她正在说的那一句。
//
// 直播软件抓的是那扇只有形象的窗，观众听得到声音却没有字。字幕补的就是这一点。
//
// 三条判定：
//
// * 只说最后一句话。整段回复铺成字幕会占满半屏，而观众需要的是「此刻在说什么」。
// * 说完了就撤。她停下之后字幕继续挂着，会让人以为她还在说。
// * 不猜。没有消息、没有助手消息、或者已经超时，就什么都不显示——空字幕比错的字幕好。

export interface SubtitleMessage {
  role: string;
  content: string;
  status?: string;
  at?: string;
}

//: 她说完之后字幕还留多久。一秒半够看完最后一句，又不至于停在屏幕上。
export const HOLD_AFTER_DONE_MS = 1500;

//: 句末标点。与 Core 的切句表同一批字符；这里只用来看「最后一句从哪开始」。
const SENTENCE_END = /[。！？!?…；;\n]/;

//: 一句话最多显示多少字。超出的截断并加省略号：字幕是一行，不是一段。
export const MAX_SUBTITLE_CHARS = 60;

function lastSentence(text: string): string {
  const trimmed = text.trim();
  if (!trimmed) return "";
  // 上一句的结束位置（含标点）。没有标点时整段就是一句。
  let cut = 0;
  for (let index = 0; index < trimmed.length - 1; index += 1) {
    if (SENTENCE_END.test(trimmed[index])) cut = index + 1;
  }
  const tail = trimmed.slice(cut).trim();
  return tail || trimmed;
}

export function clampSubtitle(text: string): string {
  if (text.length <= MAX_SUBTITLE_CHARS) return text;
  return `${text.slice(0, MAX_SUBTITLE_CHARS - 1)}…`;
}

/// 当前该显示的那一句；没有可显示的内容时返回空串。
///
/// `nowMs` 由调用方给，测试因此不依赖墙钟。
export function currentSubtitle(messages: SubtitleMessage[], nowMs: number): string {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index];
    if (message.role !== "assistant") continue;
    const text = lastSentence(message.content || "");
    if (!text) return "";
    if (message.status === "streaming") return clampSubtitle(text);
    // 说完了：留一小会儿再撤。没有时刻的旧消息视为已完成很久，直接不显示。
    const stamp = message.at ? Date.parse(message.at) : Number.NaN;
    if (Number.isNaN(stamp)) return "";
    return nowMs - stamp <= HOLD_AFTER_DONE_MS ? clampSubtitle(text) : "";
  }
  return "";
}
