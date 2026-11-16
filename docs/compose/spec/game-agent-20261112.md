# 游戏代理端口与回合制棋类代理（2026-11-12）

- 状态：**实现完成，验证见 §4**。对应差距文档 G1 的最后一半。
- 上游：`docs/plans/2026-11-12-neuro-gap-solutions.md`（G1）、
  `docs/compose/spec/desktop-executor-channel-20261112.md`（通道、原生执行器、感知）。

## 1. 两个端口的分工

桌面动作端口回答「怎么动手」，游戏代理端口回答「动什么手」。分开是三件事的边界：

| 边界 | 理由 |
|---|---|
| 观察的形状由游戏决定 | 回合制棋类只要一个局面表示，实时游戏要每一帧；塞进同一个签名等于让调用方猜 |
| 决策可以很贵也可以很便宜 | 端口不知道它多贵，只规定必须是异步 |
| 动作必须是桌面动作已声明的四种之一 | 由那一层管批准与幂等；代理不能自己发明「直接操纵进程内存」，那绕过整条安全边界 |

`ports/game.py` 声明 `GameObservation`、`GameAction`、`GameAgent` 与
`DisabledGameAgent`。`GameAction` 构造时就拒绝未声明的动作种类，`check_action`
在动手之前再查三件事：同一个游戏、种类在封闭集合里、参数上限——**上限的规则只有
一份**，从 `ports/desktop.py` 的 `payload_problem` 借过来，不复制。

## 2. 棋类代理

`capability/chess_agent.py` 把局面交给一个 UCI 引擎子进程：

```
uci            -> 读到 uciok
isready        -> 读到 readyok
position fen …
go movetime …  -> 读到 bestmove
quit           -> 收尾；两秒内不退就 kill
```

三条纪律：**引擎是可选的**（没有 `SORA_CHESS_ENGINE` 就没有代理，端口整体拒绝，与零
Provider 同一条纪律）；**引擎输出不全信**（`bestmove (none)` 与 `0000` 都算「没有建议」，
不随便走一步）；**子进程有寿命上限**（`MAX_THINK_S` 默认 10 秒，超时按「想不出来」
处理并收掉进程）。

引擎给出的着法变成一次 `type_text` 的桌面动作，`payload` 是 `{"text": move}`——
它随后走既有的动作门：参数校验、批准、幂等、审计一条不少。

## 3. 接线

`app.py` 在桌面动作门之后建 `build_game_agent()` 并挂到 `ctx.game_agent`；
`autonomy.status` 增加 `game_agent` 一节报 `{game_id, available}`。
`available=false` 表示没有配引擎，与「配了但这一局还没开始」是两件事。

## 4. Verification

`cd core` 下执行：

- `uv run pytest -q -c pyproject.toml ../tests/test_game_agent.py` → **12 passed**。
  覆盖：动作种类必须是桌面动作的封闭集合、四种都可用、观察要有 game_id
  且回合非负、`check_action` 报出串局与空参数、禁用实现拒绝而非猜、未配置引擎时
  退回禁用实现（空串与不存在的路径都算）、`bestmove` 解析（取最后一行、`(none)`
  与 `0000` 与缺行都是没有着法）；以及**与一个真实 UCI 引擎脚本的完整对话**——
  假引擎是真的可执行脚本，按协议回应，于是 `uciok → readyok → position → go →
  bestmove → quit` 整条交互被走了一遍。
- 与本片相关的全部文件合跑（游戏代理、感知、感知周期、动作门、桌面工具、执行器
  通道、分层、CoreContext、自动化诊断、上下文装配）→ **118 passed**。
- `uv run ruff check src ../tests` → `All checks passed!`。
- `uv run python scripts/acceptance_smoke.py` → **ACCEPT_SMOKE_OK**。

## 5. 诚实清单

- **没有真的下一盘棋**：没有接真实棋盘窗口、没有读屏识别局面。`decide` 要的 `fen`
  得由调用方给，而目前没有生产调用方——这一片交付的是端口的形状与一个可用的代理，
  「她坐下来跟你下棋」还差一个把屏幕上的棋盘变成 `fen` 的适配器。
- **只支持棋类**：实时游戏（osu! 那类）需要专用模型与毫秒级回路，同一端口能容纳，
  训练与适配各自立项。
- **引擎路径要用户自己填**：`SORA_CHESS_ENGINE` 指向 Stockfish 之类的可执行文件，
  没有内置分发包。
- **没有对局循环**：连续走子、轮次判定、超时与认输都属于调用方的状态机，本片没有写。
  直播情节的「游戏胜利」事件（`gap-implementation-overview-20261112.md` §4）等这个
  循环才有触发点：胜利属于对局的状态，单步着法里没有它。
- **代理还没有进工具面**：模型不能主动说「我要下棋」，只能由调用方驱动。把对局循环
  做成一个工具需要与批准链、幂等相关设计，另立项。
