// 推流叠图层的歌曲字幕（G4）：她正在唱的那一行。
//
// 与 subtitle.ts 同形：纯判定，nowMs 由调用方给，测试不依赖墙钟。
// 唱歌期间显示当前行；整曲结束（或被打断）后按说话字幕同一段留白撤下。
// 截断与留白共用字幕的那两个常数，两种字幕在屏幕上看起来是同一种东西。

import { HOLD_AFTER_DONE_MS, clampSubtitle } from "./subtitle.ts";

export interface SongLyric {
  text: string;
  songId: string;
  endedAt: number | null;
}

/// 当前该显示的那一行歌词；没有可显示的内容时返回空串。
export function currentLyric(lyric: SongLyric | null, nowMs: number): string {
  if (!lyric || !lyric.text) return "";
  if (lyric.endedAt === null) return clampSubtitle(lyric.text);
  return nowMs - lyric.endedAt <= HOLD_AFTER_DONE_MS ? clampSubtitle(lyric.text) : "";
}
