# R6 的门禁：表现词表两端必须逐字一致。
#
# Core 说语义 emotion，壳把它翻成 engine 参数。两端词表一旦分叉，Core 发一个壳
# 不认识的词，运行时会拿到 undefined 并在渲染层静默退到中性——表情坏掉而没有任何
# 报错。这里双向比对，任何一边多一个或少一个都会红。
#
# 模型侧的门禁按 live2d-models.json 逐个模型检查：模型清单是壳与门禁共用的
# 唯一声明，新模型忘了写 motionMap 或指向不存在的动作文件时这里会红。

from __future__ import annotations

import json
import re
from pathlib import Path

from sora.presence.presentation import EMOTIONS, EXPRESSIONS, MOTIONS

ROOT = Path(__file__).resolve().parents[1]
SHELL = ROOT / "shell"
TYPES = SHELL / "src" / "avatar" / "types.ts"
PROJECTION = SHELL / "src" / "avatar" / "soullinkProjection.ts"
PROFILE = SHELL / "src" / "avatar" / "soullinkProfile.ts"
EMOTION_MOTION = SHELL / "src" / "avatar" / "emotionMotion.ts"
MANIFEST = SHELL / "src" / "avatar" / "live2d-models.json"
MOOD_FACE = SHELL / "src" / "avatar" / "moodFace.ts"
STUB = SHELL / "src" / "avatar" / "stubRenderer.ts"


def registered_models() -> list[dict[str, str]]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))["models"]


def model_dir(model: dict[str, str]) -> Path:
    return SHELL / "public" / model["directory"].strip("/")


def model_profile(model: dict[str, str]) -> dict:
    return json.loads((model_dir(model) / model["profile"]).read_text(encoding="utf-8"))


def _union(text: str, name: str) -> set[str]:
    block = re.search(rf"export type {name} =([^;]+);", text, re.S)
    assert block is not None, f"export type {name} not found in {TYPES.name}"
    return set(re.findall(r'"([a-z_]+)"', block.group(1)))


def test_the_shell_unions_match_the_core_vocabulary() -> None:
    text = TYPES.read_text(encoding="utf-8")
    assert _union(text, "Emotion") == set(EMOTIONS)
    assert _union(text, "Expression") == set(EXPRESSIONS)
    assert _union(text, "Motion") == set(MOTIONS)


def test_the_profile_motion_list_matches_the_core_vocabulary() -> None:
    """装载期报缺口的那张清单必须与 Core 的 MOTIONS 一致。

    只列四个时，tilt 与 shrug 缺失不会被报出来，而画面看起来只是「模型没动」。
    """

    text = PROFILE.read_text(encoding="utf-8")
    block = re.search(r"PRESENTATION_MOTIONS = \[(.*?)\] as const;", text, re.S)
    assert block is not None, "PRESENTATION_MOTIONS not found in soullinkProfile.ts"
    assert set(re.findall(r'"([a-z_]+)"', block.group(1))) == set(MOTIONS)


def test_every_model_profile_covers_every_semantic_motion() -> None:
    """Core 词表里的每个动作都必须在每个模型的 motionMap 里有一个文件。

    少一个时 play() 静默返回：Core 说「点头」，画面什么都没发生，而且没有报错。
    """

    models = registered_models()
    assert models, "live2d-models.json 必须至少注册一个模型"
    for model in models:
        motion_map = model_profile(model)["motionMap"]
        missing = sorted(set(MOTIONS) - set(motion_map))
        assert not missing, f"{model['id']} 的 motionMap 缺这些语义动作: {missing}"


def test_every_emotion_gesture_points_at_a_mapped_motion() -> None:
    """情绪手势的每一项都必须在每个模型的动作表里有条目，且文件真实存在。

    动作名就是情绪名：渲染器按 filled 的 emotion 去动作表里查。少一项不会报错，
    只会让那个情绪在画面上没有任何动作。
    """

    source = EMOTION_MOTION.read_text(encoding="utf-8")
    block = re.search(r"GESTURE_EMOTIONS = \[(.*?)\] as const;", source, re.S)
    assert block is not None, "GESTURE_EMOTIONS not found in emotionMotion.ts"
    gestures = set(re.findall(r'"([a-z_]+)"', block.group(1)))
    assert gestures <= set(EMOTIONS), sorted(gestures - set(EMOTIONS))

    models = registered_models()
    assert models, "live2d-models.json 必须至少注册一个模型"
    for model in models:
        profile = model_profile(model)
        motion_map = {**profile["motionMap"], **profile["emotionMotionMap"]}
        missing = sorted(gestures - set(motion_map))
        assert not missing, f"{model['id']} 的情绪手势在 motionMap 里没有动作: {missing}"
        for name in sorted(gestures):
            relative = motion_map[name]["file"]
            assert (model_dir(model) / relative).is_file(), (
                f"{model['id']}: {name} 指向的文件不存在: {relative}"
            )


def test_the_stub_renderer_colours_by_face_shape() -> None:
    """占位渲染器的颜色表按面形索引，不按情绪名。

    键换成面形名之后仍用 `s.emotion` 取值时，happy/sad 与四个新情绪都查不到
    条目，画面上全部退回中性肤色：表情看起来没有变化，而类型检查不会报错。
    """

    shapes = _union(MOOD_FACE.read_text(encoding="utf-8"), "FaceShape")
    text = STUB.read_text(encoding="utf-8")
    block = re.search(r"const COLOR: Record<string, string> = \{(.*?)\};", text, re.S)
    assert block is not None, "COLOR table not found in stubRenderer.ts"
    keys = set(re.findall(r"^\s*([a-z_]+):", block.group(1), re.M))
    assert keys <= shapes, f"颜色表出现面形以外的键：{sorted(keys - shapes)}"
    assert "COLOR[s.emotion]" not in text, "颜色表按面形命名，却仍用情绪名取值"
    assert "COLOR[face]" in text, "颜色表必须用 draw() 里算出的 face 取值"


def test_every_emotion_has_an_engine_word() -> None:
    text = PROJECTION.read_text(encoding="utf-8")
    block = re.search(r"EMOTION_TO_ENGINE: Record<Emotion, string> = \{(.*?)\};", text, re.S)
    assert block is not None, "EMOTION_TO_ENGINE not found"
    entries = dict(re.findall(r'(\w+):\s*"([^"]+)"', block.group(1)))
    assert set(entries) == set(EMOTIONS), (
        "每条语义 emotion 都必须有一个 engine 词；少一条会让那一类表情静默退到中性"
    )
    for emotion, engine in entries.items():
        assert engine.strip(), f"{emotion} 的 engine 词是空的"
