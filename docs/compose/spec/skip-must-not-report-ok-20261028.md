---
feature: 那道新门在测不了的时候会说 OK——换上 perf_all 已有的 skip 协议
status: 已修（消除一处假绿）；含真实负对照
updated: 2026-10-28
---

# P-320 门测不了的时候，它说 OK

## 1. 上一轮我自己记下的那条「弱约定」

P-319 的边界里写着：

> **门依赖 node + `shell/node_modules/typescript`**：缺失时打印 `MOOD_FACE_SKIPPED` 并**返回 0**。
> 这是「跳过」不是「通过」…… **这一处我承认是弱约定**：跳过应当不报 OK。

**「承认是弱约定」不是修好。** 而且这正是本会话反复在打的那类东西：门没干活，却印出 OK。

## 2. 我造了一个和仓库既有协议并行的东西

`core/scripts/perf_all.py:131-151` 本来就有协议：

```python
# A member may decide it CANNOT check anything (no packaged artifact yet).
# Exit 0 alone would be recorded as a pass, which is exactly the fake-green
# shape this file has been fighting ...
skip_line = next((line.strip() for line in result.stdout.splitlines()
                  if line.strip().startswith("PERF_MEMBER_SKIPPED")), None)
if result.returncode == 0 and skip_line is not None:
    ... PerformanceRunResult(spec.id, "SKIP", skip_reason=skip_line)
```

**`perf_all` 的注释几乎就是在预演我这个错误。** 而我用了一个自己发明的 `MOOD_FACE_SKIPPED`，
谁都不认，于是退出码 0 落进 `ok = result.returncode == 0` 那一行——**记成 PASS**。

## 3. 修法：用既有协议，不另造

```python
if not TSC.is_file():
    print(
        "PERF_MEMBER_SKIPPED no TypeScript in shell/node_modules "
        "(run `pnpm install` in shell/; shell_build needs it too)"
    )
    return 0
```

退出码仍是 0（协议要求），但**那一行**让它被记成 `SKIP` 而不是 `PASS`。

## 4. 负对照：真的把 tsc 挪走

```powershell
Rename-Item shell/node_modules/typescript/bin/tsc tsc.bak
uv run python scripts/perf_all.py --only shell-face-shape
```

```
[ SKIP ] verify_face_shape.py     both avatar renderers map her mood to the same face
         PERF_MEMBER_SKIPPED no TypeScript in shell/node_modules (...)

ran 0 step(s) in 0.2s
skipped: shell-face-shape (...)
every one of the 1 selected step(s) was skipped -- nothing was checked
PERF_ALL_NOTHING_RAN
```

**不是 `[ ok ]`，是 `[ SKIP ]`；而且整套门拒绝说 OK。** 恢复 tsc 后：

```
[  ok  ] verify_face_shape.py     ...  (1.8s)
ran 1 step(s) in 1.8s
PERF_ALL_OK
```

## 5. 这一片的真正教训

**「我知道这里弱，并且写进了边界」不等于处理了。** P-319 我把这条清清楚楚写在边界里，
然后它就那样过了一轮——差一点就变成仓库里一个永久存在的、会说 OK 的假门。

而且它旁边就有一条现成协议，注释还写着「exit 0 alone would be recorded as a pass, which is
exactly the fake-green shape this file has been fighting」。**我造新标记之前没先读那里。**

## 6. 边界

- **只修了这一处**：`probe_mood_driven_face.py`（P-318）仍不进 `perf_all`，它不冒充门，
  **但也没有任何东西守它**。
- **没有审计其它成员是否也在造自己的 skip 标记**：`grep SKIPPED` 全仓我只看了我自己那处。
  **这是一份没做的清单。**
- **`MOOD_FACE_MISSING`（helper 文件不存在）仍返回 1**：那是代码缺件、不是环境缺件，
  判 FAIL 是对的——**但这条我没有跑负对照验证**。
- **没有真机**。