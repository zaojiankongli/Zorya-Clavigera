# 原生 motion 冲突仲裁（v3 §8.6 表现层剩余缝）的门禁。
#
# 两部分：
# 1. shell/e2e/motionLease.test.mjs 用**真实的** motion3.json 验证：一次性
#    motion（wave/nod）的曲线确实覆盖手写层的参数（冲突存在），租约剔除口型
#    （E8 语音内容不被人写手势遮蔽），空曲线不产生误让位；动作文件按每个模型
#    profile 的 motionMap 解析，逐个已注册模型都要过。
# 2. cubismRenderer 的接线由 appearance 旅程的源码 pin 钉住（与 mergePins
#    同一先例：渲染器依赖 WebGL，node 无法运行）。
#
# 模式与 test_soullink_engine_contract.py 相同。

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from node_runtime import find_node

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
SCRIPT = SHELL / "e2e" / "motionLease.test.mjs"
MANIFEST = SHELL / "src" / "avatar" / "live2d-models.json"

AMBIENT_WRITES = {
    "ParamAngleX",
    "ParamAngleY",
    "ParamEyeBallX",
    "ParamEyeBallY",
    "ParamBreath",
    "ParamEyeLOpen",
    "ParamEyeROpen",
    "ParamMouthForm",
}


def registered_models() -> list[dict[str, str]]:
    """live2d-models.json 是模型清单的唯一声明（壳与门禁共用一份）。"""
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["models"]


def model_dir(model: dict[str, str]) -> Path:
    return SHELL / "public" / model["directory"].strip("/")


def model_profile(model: dict[str, str]) -> dict:
    return json.loads((model_dir(model) / model["profile"]).read_text(encoding="utf-8"))


def test_the_motion_lease_check_exists() -> None:
    assert SCRIPT.exists(), f"{SCRIPT} is the check itself"


def test_one_shot_motions_really_cover_the_ambient_writes() -> None:
    """冲突前提在真实模型文件上成立：一次性动作的曲线覆盖手写层。

    没有这个前提，租约仲裁就是在解决一个不存在的问题；动作文件换了
    （曲线不再覆盖手写参数）时这条会红，提醒重新评估本切片。
    """

    models = registered_models()
    assert models, "live2d-models.json 必须至少注册一个模型"
    for model in models:
        motion_map = model_profile(model)["motionMap"]
        for name in ("wave", "nod"):
            motion = json.loads(
                (model_dir(model) / motion_map[name]["file"]).read_text(encoding="utf-8")
            )
            curve_ids = {
                curve["Id"]
                for curve in motion.get("Curves", [])
                if curve.get("Target") == "Parameter"
            }
            covered = AMBIENT_WRITES & curve_ids
            assert len(covered) >= 4, (
                f"{model['id']} 的 {name} 曲线只覆盖 {sorted(covered)}——手写层冲突前提重新评估"
            )


def test_the_lease_never_includes_the_lip_param() -> None:
    """租约剔除口型的规则由 node 检查（motionLease.test.mjs）在真实 motion
    文件上验证：ParamMouthOpenY 必须从租约中剔除（E8 语音内容）。Python 侧
    无对应实现可 import（纯 TS 模块），本文件只钉文件存在与源码接线。"""

    source = (SHELL / "src" / "avatar" / "motionLease.ts").read_text(encoding="utf-8")
    assert 'lease.delete(LIP_SYNC_PARAM)' in source, (
        "租约构建必须剔除口型参数"
    )
    assert "LIP_SYNC_PARAM" in source, "口型参数名必须单一声明"


def test_renderer_routes_ambient_writes_through_the_lease() -> None:
    source = (SHELL / "src" / "avatar" / "cubismRenderer.ts").read_text(encoding="utf-8")
    assert 'this.ambient("ParamAngleX"' in source, (
        "drag 写入必须经 ambient 让位给 motion 租约"
    )
    assert 'this.ambient("ParamBreath"' in source, "呼吸写入必须经 ambient"
    assert "this.leased" in source, "租约状态必须存在于 CompanionModel"
    assert "name === this.idleMotionName ? null :" in source, (
        "常驻 motion 不租借（有意分层）；判定按声明的 idle 语义名"
    )


def test_the_node_check_passes_on_the_real_model_files() -> None:
    node = find_node()
    if node is None:
        pytest.skip("node is not on PATH; the lease behaviour check needs it")
    result = subprocess.run(
        [node, SCRIPT.relative_to(SHELL)],
        cwd=SHELL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    assert result.returncode == 0, (
        f"motion lease 行为检查失败:\n{result.stdout}\n{result.stderr}"
    )
    assert "MOTION_LEASE_OK" in result.stdout


def test_the_motion_manifest_comes_from_the_profile_declaration() -> None:
    """motion 清单与语义映射来自 profile 的 motionMap 声明（P-389）。

    渲染器不再硬编码 ["idle", "login", "touch_head"]：加载清单、常驻
    motion 的判定（loop）与语义名映射都在模型自己的 profile.json 里。
    换模型或增删 motion 只改 profile。
    """

    from sora.presence.presentation import MOTIONS

    models = registered_models()
    assert models, "live2d-models.json 必须至少注册一个模型"
    for model in models:
        motion_map = model_profile(model)["motionMap"]
        # 语义键是 Core 表现层词表的子集（presence/presentation.py 的 MOTIONS）。
        assert set(motion_map) <= set(MOTIONS), (
            f"{model['id']} 的 motionMap 键 {sorted(motion_map)} 必须在表现层词表内"
        )
        loop_keys = [name for name, entry in motion_map.items() if entry.get("loop")]
        assert loop_keys == ["idle"], f"{model['id']}: 恰好一个常驻 motion，且是 idle"
        for name, entry in motion_map.items():
            assert (model_dir(model) / entry["file"]).exists(), (
                f"{model['id']}: {name} 声明的 motion 文件 {entry['file']} 不存在"
            )


def test_the_renderer_loads_motions_from_the_declaration() -> None:
    source = (SHELL / "src" / "avatar" / "cubismRenderer.ts").read_text(encoding="utf-8")
    assert 'const names = ["idle", "login", "touch_head"]' not in source, (
        "motion 清单不许再硬编码——它来自 profile 的 motionMap"
    )
    assert "loadLive2DProfile(this.entry)" in source, "渲染器必须从 profile 声明读清单"
    assert "profile.modelPath" in source, "model3 路径也必须来自 profile 声明"
    for model in registered_models():
        assert f'{model["id"]}.model3.json' not in source, (
            "渲染器不许再自带模型文件名——它来自被选中模型的 profile"
        )


def test_every_registered_model_is_deployed() -> None:
    """清单里的模型目录、profile 与 model3 必须真的在同一处。"""

    models = registered_models()
    assert models, "live2d-models.json 必须至少注册一个模型"
    default = json.loads(MANIFEST.read_text(encoding="utf-8"))["default"]
    assert default in {model["id"] for model in models}, "default 必须是已注册的模型 id"
    for model in models:
        directory = model_dir(model)
        assert directory.is_dir(), f"{model['id']} 的目录不存在: {directory}"
        profile_path = directory / model["profile"]
        assert profile_path.is_file(), f"{model['id']} 的 profile 不存在: {profile_path}"
        model_path = model_profile(model)["modelPath"]
        assert (directory / Path(model_path).name).is_file(), (
            f"{model['id']} 的 model3 不存在: {model_path}"
        )
