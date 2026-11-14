"""扫描 models 目录，生成画廊页面使用的清单 models/manifest.json。"""

import json
from pathlib import Path

GALLERY = Path(__file__).resolve().parents[1]
MODELS = GALLERY / "models"

ORIGINS = {
    "imuncle": {
        "label": "imuncle/live2d",
        "note": "个人整理的模型集合，多数提取自游戏客户端，仓库没有授权声明，仅供本地预览。",
    },
    "eikanya": {
        "label": "Eikanya/Live2d-model",
        "note": "按游戏分类的提取资源，仓库没有授权声明，仅供本地预览。",
    },
    "live2d-official": {
        "label": "Live2D 官方示例",
        "note": "Live2D Cubism 官方示例模型，适用 Free Material License，商用需先确认条款。",
    },
    "sora": {
        "label": "本仓库自带",
        "note": "来自 shell/public/live2d，是仓库当前部署的测试模型；"
                "提取自游戏客户端，对外分发前必须先解决授权。",
    },
}


def directory_size(directory):
    total = 0
    for path in directory.rglob("*"):
        if path.is_file():
            total += path.stat().st_size
    return total


def relative(path):
    return path.relative_to(GALLERY).as_posix()


def read_json(path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


# Cubism 2 的配置文件名很杂：model.json、model.default.json、.model.json 都有，
# 同一目录里每个文件是一套服装。判据是名称形状，不看内容，省得读了半天才发现不是配置。
def is_cubism2_config(path):
    """Cubism 2 的配置文件名很杂：model.json、<角色>.model.json、model.default.json、
    隐藏文件 .model.json，还有 Rem 那种 rem.json。统一按内容判断：一个 JSON 同时有
    model 与 textures 两项就是配置，一个目录里的每个配置文件是一套服装。"""
    if not path.is_file() or path.suffix.lower() != ".json":
        return False
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("model"), str) and isinstance(data.get("textures"), list)


def scan_cubism2(directory):
    variants = sorted(p.name for p in directory.iterdir() if is_cubism2_config(p))
    if not variants:
        return None
    # 默认服装排在最前：model.json、model.default.json，再是其余。
    def rank(name):
        if name == "model.json":
            return (0, name)
        if name == "model.default.json":
            return (1, name)
        return (2, name)

    variants.sort(key=rank)
    entry = directory / variants[0]
    try:
        config = read_json(entry)
    except (OSError, ValueError) as error:
        print("跳过 " + str(entry) + "：" + str(error))
        return None
    textures = config.get("textures") or []
    motions = config.get("motions") or {}
    preview = entry.parent / textures[0] if textures else None
    return {
        "entry": relative(entry),
        "variants": variants,
        "preview": relative(preview) if preview and preview.exists() else None,
        "textureCount": len(textures),
        "motionGroups": sorted(motions.keys()),
        "expressions": [item.get("name") for item in config.get("expressions") or []],
        "version": 2,
    }


def scan_cubism3(directory):
    configs = sorted(p for p in directory.iterdir() if p.is_file() and p.name.endswith(".model3.json"))
    if not configs:
        return None
    entry = configs[0]
    try:
        config = read_json(entry)
    except (OSError, ValueError) as error:
        print("跳过 " + str(entry) + "：" + str(error))
        return None
    references = config.get("FileReferences") or {}
    textures = references.get("Textures") or []
    motions = references.get("Motions") or {}
    expressions = [item.get("Name") for item in references.get("Expressions") or []]
    preview = entry.parent / textures[0] if textures else None
    return {
        "entry": relative(entry),
        "variants": [entry.name],
        "preview": relative(preview) if preview and preview.exists() else None,
        "textureCount": len(textures),
        "motionGroups": sorted(motions.keys()),
        "motionFiles": sum(len(group) for group in motions.values()),
        "expressions": [name for name in expressions if name],
        "version": config.get("Version"),
        "hasPhysics": bool(references.get("Physics")),
        "hasPose": bool(references.get("Pose")),
    }


def scan(kind, scanner):
    root = MODELS / kind
    entries = []
    if not root.exists():
        return entries
    for origin_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        origin = origin_dir.name
        meta = ORIGINS.get(origin, {"label": origin, "note": ""})
        for model_dir in sorted(p for p in origin_dir.iterdir() if p.is_dir()):
            detail = scanner(model_dir)
            if not detail:
                continue
            item = {
                "id": kind + "/" + origin + "/" + model_dir.name,
                "type": kind,
                "name": model_dir.name,
                "origin": origin,
                "originLabel": meta["label"],
                "note": meta["note"],
                "directory": relative(model_dir),
                "sizeMB": round(directory_size(model_dir) / 1048576, 2),
            }
            item.update(detail)
            entries.append(item)
    return entries


def apply_health(models):
    """把 check_models.mjs 写出的加载检查结果并进清单，页面据此标出加载失败的模型。"""
    path = MODELS / "health.json"
    if not path.exists():
        return 0
    health = read_json(path)
    results = health.get("results") or {}
    marked = 0
    for item in models:
        result = results.get(item["id"])
        if not result:
            continue
        item["health"] = {"ok": bool(result.get("ok")), "note": result.get("note") or ""}
        marked += 1
    return marked


def main():
    models = scan("cubism2", scan_cubism2) + scan("cubism3", scan_cubism3)
    marked = apply_health(models)
    models.sort(key=lambda item: (item["type"], item["originLabel"], item["name"]))
    manifest = {
        "generatedBy": "tools/live2d-gallery/scripts/scan_models.py",
        "total": len(models),
        "cubism2": sum(1 for item in models if item["type"] == "cubism2"),
        "cubism3": sum(1 for item in models if item["type"] == "cubism3"),
        "broken": sum(1 for item in models if not (item.get("health") or {}).get("ok", True)),
        "checked": marked,
        "models": models,
    }
    target = MODELS / "manifest.json"
    with target.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, ensure_ascii=False, indent=2)
    print("清单写入 " + str(target))
    print("Cubism 2 模型 " + str(manifest["cubism2"]) + " 个，Cubism 3 模型 " + str(manifest["cubism3"]) + " 个")
    if marked:
        print("其中加载检查覆盖 " + str(marked) + " 个，加载失败 " + str(manifest["broken"]) + " 个")


if __name__ == "__main__":
    main()
