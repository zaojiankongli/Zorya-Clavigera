"""打包产物上的旅程是常规门里的一员，而不是「记得就跑」（P-167）。

P-166 给了每个旅程一个开关（`SORA_E2E_CORE_EXE`），但**常规门里没人去设它**：产物只在有人记得时
被跑过一次。这一片把它变成成员 `shell-packaged-journey`，并且**两个方向都诚实**：

- **没有产物** → 打印 `PERF_MEMBER_SKIPPED: …` 并退出 0；`perf_all.py` 把它记成 **SKIP**
  （不是 PASS），选中的步骤全被跳过时整轮报 `PERF_ALL_NOTHING_RAN` 并**失败**；
- **产物比源码旧** → 警告 + `PACKAGED_JOURNEY_STALE`，照样跑（陈旧产物也证明真事，但报告必须说
  「量的不是当前源码」，与 `frozen_staleness` 同一规则）。

本文件钉住：

- 成员在目录里、在 shell 组件里、`gates=True`、有硬期限；
- 脚本本身产出两个标记，并且**没有产物时不假装通过**；
- `perf_all.py` 认得这个标记（否则「跳过」会被读成「通过」）；
- 跳过摘要写**原因**，不再把「没有产物」说成「被 --quick 跳过」。
"""

from __future__ import annotations

from pathlib import Path

from sora.performance import DEFAULT_PERFORMANCE_REGISTRY

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "core" / "scripts" / "e2e_ui_packaged.py"
RUNNER = ROOT / "core" / "scripts" / "perf_all.py"


def test_the_packaged_journey_is_a_gating_member() -> None:
    spec = next(
        s for s in DEFAULT_PERFORMANCE_REGISTRY.specs if s.id == "shell-packaged-journey"
    )
    assert spec.script == "e2e_ui_packaged.py"
    assert spec.component == "shell"
    assert spec.gates is True, "a journey that cannot fail is decoration"
    assert spec.timeout_s > 0, "every member carries a hard deadline"


def test_the_member_is_honest_when_there_is_no_artifact() -> None:
    src = SCRIPT.read_text(encoding="utf-8")
    assert "PERF_MEMBER_SKIPPED" in src
    assert "PACKAGED_JOURNEY_STALE" in src
    assert "PACKAGED_JOURNEY_OK" in src
    assert "build_core_exe.ps1" in src, (
        "a skip must say how to produce the artifact it wanted"
    )


def test_the_runner_treats_the_marker_as_a_skip() -> None:
    src = RUNNER.read_text(encoding="utf-8")
    assert "PERF_MEMBER_SKIPPED" in src
    assert "PACKAGED_JOURNEY_STALE" in src
    assert 'skip_reasons[spec.id] = skip_line' in src, (
        "the summary must quote WHY it skipped"
    )
    assert "skipped by --quick: " not in src, (
        "a member skip is not a --quick skip"
    )