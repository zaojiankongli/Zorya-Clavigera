"""P-168：两个修复，都来自「跑一遍才知道」。

### 1. 产物上的旅程从一条变成两条

P-167 的成员只跑设置旅程：产物能服务设置页，不能证明它能承载一段对话（写记忆、遗忘、再学）。
一个旅程会让整个另一半悄悄不被检查，而成员照样报 ok。现在成员依次跑 ui 与 memory 两条，
**每条各自打 OK/FAILED**，任一条失败即整员失败。

### 2. 一处时间断言是 flaky 的（真跑出来的）

inner-space.e2e.mjs 里「一条消息的时间在重载前后不变」用的是 chat-time 的 **.last()**。这条旅程
十几步之前刚把自主性打开、心跳会真跑，于是**两条读数之间可能插进一条新的主动消息**，.last() 指向
另一条消息——断言就变成「两条不同消息的时间相等」。实测在 04:06 炸过一次（expected 04:06），
单独重跑又绿——典型的 flaky，而且是**断言写错了对象**。

修法：把比较**锚在那条具体消息上**（按气泡文本定位 article，再读它的 chat-time），新消息插进来
也不影响。

### 3. 顺带：wrapper 报了另一条旅程的名字

e2e_inner_space.py 成功时印的是 life-project e2e passed …——所以失败日志里会出现
「life-project e2e failed」而实际崩的是 inner-space 那一员。改成自己的名字。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MEMBER = ROOT / "core" / "scripts" / "e2e_ui_packaged.py"
INNER = ROOT / "shell" / "e2e" / "inner-space.e2e.mjs"
WRAPPER = ROOT / "core" / "scripts" / "e2e_inner_space.py"


def test_the_member_runs_more_than_one_journey() -> None:
    src = MEMBER.read_text(encoding="utf-8")
    assert '("ui", ROOT / "core" / "scripts" / "e2e_ui.py")' in src
    assert '("memory", ROOT / "core" / "scripts" / "e2e_memory.py")' in src
    assert "for name, script in JOURNEYS" in src
    assert 'print(f"PACKAGED_JOURNEY_OK {name} in {elapsed:.1f}s")' in src


def test_the_time_assertion_names_the_row_and_cannot_confuse_two_of_them() -> None:
    """P-363: this comparison produced a minute of difference twice, and both causes are
    statement-level, so both can be pinned here.

    1. `locator("article", { hasText: … })` matched every <article> CONTAINING the
       sentence -- including cards with no message id and no time -- so `.last()` picked
       whatever came last in DOM order and two reads could land on different elements.
       Measured: the first instrumented run printed three `{"id":null,"time":null}` rows.
    2. Even scoped to real rows the sentence is not unique (measured: two chat rows said
       it), so a comparison anchored on the text alone can compare two different messages.

    What the journey does now: scope to `article.chat-row`, and require the sentence to
    identify at least one row on each side while comparing the rendered times
    with a one-minute allowance for the clock boundary.
    It does NOT compare ids: measured 2026-10-29, a reload shares ZERO message ids with the
    live session (064c860e…/e655ec67… before, 1cc9a683…/e1d4a289… after, same minutes), so
    an id-based comparison cannot identify "the same message" here.
    """

    src = INNER.read_text(encoding="utf-8")
    assert 'hasText: "我先记一下"' in src, (
        "the comparison must name the message it is about"
    )
    assert 'locator("article.chat-row", { hasText: "我先记一下" })' in src, (
        "the anchor must be a CHAT ROW: a bare `article` also matches cards that carry no"
        " message id and no time, and `.last()` then picks by DOM order"
    )
    assert 'locator("article", { hasText: "我先记一下" })' not in src, (
        "the bare-article selector is the measured cause of the flake"
    )
    assert "saidAfter[0].id" not in src and "stampsAfter[0].id" not in src, (
        "message ids do not survive a reload, so they cannot identify the row"
    )
    assert "const timesBefore = saidBefore.map((row) => row.time)" in src, (
        "the comparison must read the rendered TIMES, which is all a reload preserves"
    )
    assert "distance(before, t) <= 1" in src, (
        "a reload may cross one clock-minute boundary; larger drift must still fail"
    )
    assert "assert.deepEqual(\n    drifted," in src, (
        "the drift result must be asserted, not just computed"
    )


def test_the_inner_space_wrapper_names_its_own_journey() -> None:
    src = WRAPPER.read_text(encoding="utf-8")
    assert 'print(f"inner-space e2e passed {len(steps)} step(s)")' in src
    assert "life-project e2e passed" not in src