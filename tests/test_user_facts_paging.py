"""「她记得的关于你」也要**说清自己在截断**（P-172）。

P-171 把事实列表做出来了，但它把整份列表直接铺在设置页上：Core 最多推 200 条，屏上一屏就是几十行。
这一片沿用 P-157 / P-158 那两条纪律：

- **截断要说**：只显示前 3 条，并写「还有 N 条」；
- **说了要能打开**：「还有 N 条」是按钮，点开显示全部，并变「收起」；
- **顺序要说**：「最近记下的在前。」——按 `updated_at` 倒序是 Core 的 SQL 决定的，界面得说。

## 这一片**没能**在浏览器里证明的（如实记）

「还有 N 条」这个分支需要**多于 3 条事实**，而记忆旅程的快照里只有 1 条（事实是在旅程中途写的，
快照只在连接时读一次）。我试过两条更重的路，都**撤回**了：

1. **在旅程里多写几条事实** → 后面几条「命中数恰为 1」的断言变红（实测 `2 !== 1`）；
2. **进入记忆视图时用 `memory.working` 重读** → 面板的 `memory.state` 回复匹配被打乱，
   旅程出现 strict-mode 冲突（两个「查看依据」按钮）。修它要单独看回复匹配，不是这一片的量。

所以：**paging 的形状由静态门钉住，浏览器只证明「列表 + 顺序说明」**。这个边界写在切片文档里，
不假装证明过。

本文件钉住：

- 面板里 `FACT_PAGE = 3`，切片与「还有 N」用同一个数字；
- 「还有 N 条」/「收起」两个 testid 都在，且**不是**一次性文案；
- 顺序说明那句在（`user-facts-order`）；
- store **不再预切 20 条**（P-171 的 `slice(0, 20)` 已去掉，由面板决定显示多少）。
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "shell" / "src" / "components" / "SettingsPanel.vue"
STORE = ROOT / "shell" / "src" / "composables" / "useCompanion.ts"
ADMIN_DATA = ROOT / "shell" / "src" / "admin" / "useAdminMemory.ts"


def test_the_page_size_is_one_number() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert "const FACT_PAGE = 3;" in panel
    assert "slice(0, FACT_PAGE)" in panel
    assert "(props.userFacts?.length ?? 0) - FACT_PAGE" in panel


def test_the_count_is_a_button_that_opens_the_rest() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="user-facts-more"' in panel
    assert 'data-testid="user-facts-less"' in panel
    assert "还有 {{ factsRemaining }} 条" in panel
    assert "showAllFacts = true" in panel
    assert "showAllFacts = false" in panel


def test_the_order_is_stated() -> None:
    panel = PANEL.read_text(encoding="utf-8")
    assert 'data-testid="user-facts-order"' in panel
    assert "最近记下的在前。" in panel


def test_the_admin_layer_keeps_what_core_sent() -> None:
    data = ADMIN_DATA.read_text(encoding="utf-8")
    assert "userFacts.value = (payload.user_facts as UserFact[] | null) ?? [];" in data, (
        "the panel decides how much to show; the data layer must not pre-truncate"
    )
    assert "userFacts.value = ((payload.user_facts as UserFact[] | null) ?? []).slice" not in data