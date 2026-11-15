# 裸 `except: pass` 必须登记：静默吞掉的位置要么写明为什么，要么改成留痕。

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "core" / "src" / "sora"

#: 允许「只有 pass」的 except：全部是取消、一次性关闭或轮询等待这类正常路径。
ALLOWED = frozenset({
    ("application/life_loop.py", "except asyncio.CancelledError:"),
    ("capability/broadcast.py", "except asyncio.CancelledError:"),
    ("capability/chess_agent.py", "except (BrokenPipeError, ConnectionResetError):"),
    ("gateway/service.py", "except TimeoutError:"),
    ("ipc/server.py", "except ValueError:"),

    ("ports/omni_realtime.py", "except asyncio.CancelledError:"),
    ("store/vector.py", "except Exception:"),
    # busy_timeout 的恢复：连接即将归还，读不到与后续无关（本文件另有无害说明）。
    ("store/db.py", "except Exception:"),
})


def _pass_only_blocks():
    for path in CORE.rglob("*.py"):
        relative = str(path.relative_to(CORE)).replace("\\", "/")
        if "evaluation" in relative:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.match(r"^(\s*)except\b", line)
            if m and line.rstrip().endswith(":"):
                indent = len(m.group(1))
                body, j = [], i + 1
                while j < len(lines):
                    nxt = lines[j]
                    if not nxt.strip():
                        j += 1
                        continue
                    if len(nxt) - len(nxt.lstrip()) <= indent:
                        break
                    body.append(nxt.strip())
                    j += 1
                if body == ["pass"] or all(b.startswith("#") for b in body):
                    yield relative, i + 1, line.strip(), body
            i += 1


def test_no_bare_pass_except_is_unregistered() -> None:
    """出现一个没登记的裸 swallow 就红。"""

    offenders = []
    for relative, number, text, body in _pass_only_blocks():
        if (relative, re.sub(r"\s+#.*$", "", text)) in ALLOWED:
            continue
        offenders.append(f"{relative}:{number}: {text} -> {body}")
    assert not offenders, "这些 except 只 pass，且没有登记：" + "; ".join(offenders)


def test_the_allow_list_still_matches_real_blocks() -> None:
    """登记项必须仍对应源码里的真实块，否则名单会长期替一个不存在的吞掉开绿灯。"""

    found = {
        (relative, re.sub(r"\s+#.*$", "", text))
        for relative, _number, text, _body in _pass_only_blocks()
    }
    stale = sorted(entry for entry in ALLOWED if entry not in found)
    assert not stale, f"登记项在源码里找不到：{stale}"
