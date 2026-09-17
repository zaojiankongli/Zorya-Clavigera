---
feature: m0-avatar-port
status: delivered
updated: 2026-09-17
branch: m0-skeleton
commits: e7a9d4eaf149b8c824a197973bd78e092a39a47a..4abc4b868d9ebaa02ef8e95a6e1e136b09498af3
---

# M0锛欰I 鍙┍鍔ㄧ殑琛ㄦ儏/鍔ㄤ綔绔彛锛圓vatarRenderer锛?
## Report

**What was built** 鈥?璇箟琛ㄧ幇灞傦細Core 鎸佹湁 `PresentationState`锛坋motion/expression/motion/gaze/lip_sync/listen锛夛紱WS `presentation.set|get|reset`銆傚３渚?`AvatarRenderer` 绔彛 + `StubAvatarRenderer`锛坈anvas 鍗犱綅锛屽弬鏁板彲椹卞姩鍙鍙樺寲锛夈€備互鍚庡彲鎹?Cubism 鎴栬嚜鐮旂綉鏍艰繍琛屾椂锛?*涓嶅繀鏀?Core 鍗忚**銆傝繖鏄粰銆孉I 鎺?Live2D 琛ㄦ儏鍔ㄤ綔銆嶇暀鐨勯€氳矾銆?
**Verification** 鈥?`uv run pytest -q` PASS **40**锛沗pnpm build` PASS锛況uff PASS銆?
**Journey log**
1. 涓嶅厛鍐?Cubism/鑷爺鍙樺舰锛涘厛鎶婅涔夊绾︿笌鍙浛鎹㈢鍙ｉ拤姝汇€?2. ADR-08 榛樿 Cubism锛涜嚜鐮旂綉鏍间粛鏄悎娉曠殑鍙︿竴 `AvatarRenderer` 瀹炵幇锛岄渶鍚庣画 amendment銆?
## [S1] Problem

浜у搧鐩爣鏄瑙掕壊鏍稿績锛堝惈鍚庣画 AI锛夊喅瀹氳〃鎯呫€佸姩浣滀笌鍙ｅ瀷锛岃€屼笉鏄璇煶/UI 鍚勮嚜涔辩敾銆侻0 杩樹笉鑳藉畬鏁村疄鐜拌嚜鐮旂綉鏍?鐗╃悊锛屼篃涓嶈兘鍋囧畾宸叉帴鍏?Cubism 璧勪骇锛屼絾蹇呴』鍏堟妸**璇箟琛ㄧ幇濂戠害**鍜屽３渚х鍙ｅ畾姝伙紝閬垮厤浠ュ悗鎺?Live2D 鎴栬嚜鐮旇繍琛屾椂鍐嶆敼鍗忚銆?
## [S2] Design

### 鍒嗗眰

```text
瑙掕壊鏍稿績 / AI
    |  璇箟 Presentation锛堣〃鎯呭悕銆佸姩浣溿€佸彛鍨嬨€佹敞瑙嗐€佹儏缁爣绛撅級
    v
鍗忚  presentation.set / presentation.state
    v
澹? AvatarRenderer 绔彛
    |-- StubRenderer锛圡0 鍗犱綅锛氬彲瑙嗗寲鍙傛暟 + 绠€鍗?canvas锛?    |-- 浠ュ悗锛欳ubismRenderer锛堝畼鏂?SDK锛?    |-- 浠ュ悗锛欳ustomMeshRenderer锛堣嚜鐮旂綉鏍?鐗╃悊/琛ㄦ儏锛?```

**鏈墖涓嶅疄鐜?* Cubism 鍏煎鎴栬嚜鐮斿彉褰㈢綉鏍硷紱鍙繚璇佽涔夊眰鍙┍鍔ㄣ€佹覆鏌撳彲鏇挎崲銆?
### 璇箟妯″瀷锛堟渶灏忥級

```json
{
  "emotion": "neutral | happy | sad | surprised | thinking | listening",
  "expression": "neutral | smile | blink | frown | wide_eyes",
  "motion": "idle | nod | shake | wave",
  "gaze": { "x": 0, "y": 0 },
  "lip_sync": { "active": false, "level": 0.0 },
  "listen": { "active": false }
}
```

鑼冨洿锛歚emotion` 涓?`expression/motion` 骞跺瓨鏃讹紝娓叉煋灞傚彲鏄犲皠锛汣ore 鍙彂璇箟锛屼笉鍙戦楠肩煩闃点€?
### 鍗忚

| type | 鏂瑰悜 | payload |
|---|---|---|
| `presentation.set` | 鍛戒护 | 涓婅〃瀛楁鐨勫閲忥紙鑷冲皯涓€椤癸級 |
| `presentation.state` | 浜嬩欢 | 瀹屾暣褰撳墠鐘舵€?+ `renderer: stub\|鈥 |
| `presentation.reset` | 鍛戒护 | `{}` 鈫?neutral/idle |

Core 鎸佹湁鍗曚竴 `PresentationState`锛堣繘绋嬪唴锛汳0 涓嶈惤搴擄級銆傚３杞鎴栨敹浜嬩欢鍚庤皟鐢?`AvatarRenderer.apply(state)`銆?
### 澹崇鍙?
```ts
export interface AvatarRenderer {
  readonly id: string;
  mount(canvas: HTMLCanvasElement): Promise<void>;
  apply(state: PresentationState): void;
  setLipLevel(level: number): void;
  dispose(): void;
}
```

Stub 鐢诲竷锛氱敤绠€鍗曞嚑浣曠ず鎰忥紙鑴搞€佺溂銆佸槾寮€鍚堬級锛屼究浜庨獙鏀躲€孉I 鍙傛暟 鈫?鐢婚潰鍙樺寲銆嶃€? 
鑷爺缃戞牸/鐗╃悊鎴?Cubism 浣滀负鍚庣画 `AvatarRenderer` 瀹炵幇锛屼笉鏀瑰崗璁€?
### 涓?ADR-08 鐨勫叧绯?
ADR-08 榛樿 **Cubism SDK**銆傛湰鐗囧厑璁稿厛 stub锛?*涓嶇姝?*浠ュ悗 `CustomMeshRenderer`銆傝嫢鏈€缁堥€夎嚜鐮旓紝闇€鍦ㄦ灦鏋勬枃妗ｈ amendment锛屽苟浠嶅疄鐜板悓涓€绔彛銆?
## [S3] Out of Scope

- .moc3 鍔犺浇銆丆ubism Framework 缁戝畾
- 鑷爺楠ㄩ钂欑毊 / Verlet 鐗╃悊姹傝В
- 澶氱獥鍙ｅ悓涓€ GPU 瀹炰緥
- 娴獥鐐瑰嚮绌块€?
## Tasks

- [x] T1: Protocol + Core PresentationState 鈥?acceptance: WS `presentation.set/state/reset` 鍙敤 (covers: S2)
- [x] T2: 澹?AvatarRenderer + Stub 鍙鍖?鈥?acceptance: 鏀?emotion/鍙ｅ瀷 canvas 鏈夊彲瑙佸彉鍖?(covers: S2; depends: T1)
- [x] T3: 娴嬭瘯涓庢枃妗?鈥?acceptance: pytest 瑕嗙洊澧為噺鍚堝苟涓庨潪娉曞瓧娈碉紱瑙勬牸 delivered (covers: S2; depends: T1)

