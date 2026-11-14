"""把公开来源的 Live2D 模型收集到 gallery 的 models 目录。

来源：
  imuncule/live2d            整理好的 Cubism 2 模型，另有 live2d_3 下的 Cubism 3 模型
  Live2D/CubismWebSamples    官方示例模型，授权见 Free Material License
  Eikanya/Live2d-model       按游戏分类的提取资源，只用其中的部分目录

脚本可以重复执行：已经存在的目录直接跳过。
"""

import argparse
import json
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

GALLERY = Path(__file__).resolve().parents[1]
SOURCES = GALLERY / ".sources"
MODELS = GALLERY / "models"
REPO_ROOT = GALLERY.parents[1]

IMUNCLE_ZIP = "https://codeload.github.com/imuncle/live2d/zip/refs/heads/master"
SAMPLES_ZIP = "https://codeload.github.com/Live2D/CubismWebSamples/zip/refs/heads/develop"

# 这两个目录是成人向游戏里的资源，默认取，用 --skip-adult 可以不要。
ADULT_GAME_DIRS = ["Sacred Sword princesses", "VenusScramble"]

EIKANYA_DIRS = [
    "Live2D",
    "galgame live2d/Fox Hime Zero",
    "BanG Dream!",
    "Sacred Sword princesses",
    "VenusScramble",
]


def log(message):
    print(message, flush=True)


def download(url, dest):
    if dest.exists() and dest.stat().st_size > 0:
        log("已有 " + dest.name)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    log("下载 " + url)
    with urllib.request.urlopen(url) as response, dest.open("wb") as handle:
        shutil.copyfileobj(response, handle)


def extract(zip_path, dest, only_prefix=None):
    if dest.exists():
        log("已解压 " + dest.name)
        return
    log("解压 " + zip_path.name)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.namelist():
            if only_prefix and not member.startswith(only_prefix):
                continue
            archive.extract(member, dest)


def copy_model(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst)


def model_name(prefix, directory, root):
    """目标目录名带上相对于来源根的路径：VenusScramble 里有 18 个都叫 live2d 的目录，
    只用末级名称会互相覆盖。"""
    relative = directory.relative_to(root)
    return safe_name(prefix + "-" + "-".join(relative.parts))


def copy_cubism2_model(directory, destination):
    """复制一套 Cubism 2 模型。配置里带上一级目录名时，复制的是上一级，
    并把配置文件放到复制根：运行库按配置所在位置解析 res/angella.moc 这类路径。"""
    root = resolve_copy_root(directory) or directory
    copy_model(root, destination)
    if root is directory:
        return
    for config_path in sorted(path for path in directory.iterdir() if is_cubism2_config(path)):
        shutil.copy2(config_path, destination / config_path.name.lstrip("."))


def safe_name(name):
    cleaned = name.strip().replace("\\", "-").replace("/", "-").replace(":", "-")
    cleaned = cleaned.replace(" ", "-")
    return cleaned.strip("-.") or "model"


def read_json(path):
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def is_cubism2_config(path):
    """按内容判断 Cubism 2 配置：一个 JSON 同时有 model 与 textures 两项。"""
    if not path.is_file() or path.suffix.lower() != ".json":
        return False
    try:
        data = read_json(path)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and isinstance(data.get("model"), str) and isinstance(data.get("textures"), list)


def resolve_copy_root(directory):
    """配置里的路径若都带本级目录名（配置在 res 里，引用写成 res/angella.moc），
    说明这些路径是相对上一级的；这时要连上一级一起复制，运行库才找得到文件。"""
    configs = [path for path in sorted(directory.iterdir()) if is_cubism2_config(path)]
    if not configs:
        return None
    for config_path in configs:
        data = read_json(config_path)
        references = [data.get("model")] + list(data.get("textures") or [])
        for reference in references:
            if not isinstance(reference, str):
                continue
            if not reference.replace("\\", "/").startswith(directory.name + "/"):
                return None
    return directory.parent


def has_cubism2_config(directory):
    for path in directory.iterdir():
        if is_cubism2_config(path):
            return True
    return False


def has_cubism3_config(directory):
    for path in directory.iterdir():
        if path.is_file() and path.name.endswith(".model3.json"):
            return True
    return False


def iter_config_dirs(root, predicate):
    for path in sorted(root.rglob("*")):
        if not path.is_dir():
            continue
        try:
            if predicate(path):
                yield path
        except OSError:
            continue


def fetch_imuncle():
    archive = SOURCES / "imuncle.zip"
    download(IMUNCLE_ZIP, archive)
    tree = SOURCES / "imuncle"
    extract(archive, tree)
    base = tree / "live2d-master"
    if not base.exists():
        candidates = [p for p in tree.iterdir() if p.is_dir()]
        base = candidates[0]

    cubism2_root = base / "model"
    count2 = 0
    for directory in sorted(p for p in cubism2_root.iterdir() if p.is_dir()):
        copy_model(directory, MODELS / "cubism2" / "imuncle" / safe_name(directory.name))
        count2 += 1
    log("imuncle Cubism 2 模型 " + str(count2) + " 个")

    cubism3_root = base / "live2d_3" / "model"
    count3 = 0
    if cubism3_root.exists():
        for directory in iter_config_dirs(cubism3_root, has_cubism3_config):
            name = safe_name(directory.parent.name) + "-" + safe_name(directory.name)
            copy_model(directory, MODELS / "cubism3" / "imuncle" / name)
            count3 += 1
    log("imuncle Cubism 3 模型 " + str(count3) + " 个")


def fetch_official_samples():
    archive = SOURCES / "cubism-web-samples.zip"
    download(SAMPLES_ZIP, archive)
    tree = SOURCES / "cubism-web-samples"
    extract(archive, tree)
    roots = [p for p in tree.iterdir() if p.is_dir()]
    base = roots[0] if roots else tree
    resources = base / "Samples" / "Resources"
    count = 0
    for directory in sorted(p for p in resources.iterdir() if p.is_dir()):
        if not has_cubism3_config(directory):
            continue
        copy_model(directory, MODELS / "cubism3" / "live2d-official" / safe_name(directory.name))
        count += 1
    log("Live2D 官方示例模型 " + str(count) + " 个")


def fetch_eikanya(include_adult=True):
    repo = SOURCES / "eikanya"
    wanted = EIKANYA_DIRS if include_adult else [item for item in EIKANYA_DIRS if item not in ADULT_GAME_DIRS]
    if not (repo / ".git").exists():
        log("克隆 Eikanya/Live2d-model 的目录清单")
        subprocess.run(
            ["git", "clone", "--filter=blob:none", "--depth", "1", "--no-checkout",
             "https://github.com/Eikanya/Live2d-model", str(repo)],
            check=True,
        )
    # 这一处的目标目录名带相对路径，改了命名规则就会留下上一轮的旧目录，
    # 先清掉再从本地缓存复制，保证 models 目录里只有一套。
    for kind in ("cubism2", "cubism3"):
        stale = MODELS / kind / "eikanya"
        if stale.exists():
            shutil.rmtree(stale)
    log("按目录取出 Eikanya 的部分模型")
    subprocess.run(["git", "sparse-checkout", "init", "--cone"], cwd=repo, check=True)
    subprocess.run(["git", "sparse-checkout", "set", *wanted], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "master"], cwd=repo, check=True)

    count2 = 0
    count3 = 0

    for game in ["BanG Dream!", "Sacred Sword princesses", "VenusScramble"]:
        if game not in wanted:
            continue
        root = repo / game
        if not root.exists():
            continue
        for directory in iter_config_dirs(root, has_cubism2_config):
            copy_root = resolve_copy_root(directory) or directory
            copy_cubism2_model(directory, MODELS / "cubism2" / "eikanya" / model_name(game, copy_root, root))
            count2 += 1

    galgame = repo / "galgame live2d" / "Fox Hime Zero"
    if galgame.exists():
        for directory in iter_config_dirs(galgame, has_cubism3_config):
            copy_model(directory, MODELS / "cubism3" / "eikanya" / model_name("Fox-Hime-Zero", directory, galgame))
            count3 += 1

    archives = repo / "Live2D"
    if archives.exists():
        for directory in iter_config_dirs(archives, has_cubism3_config):
            copy_model(directory, MODELS / "cubism3" / "eikanya" / model_name("Live2D", directory, archives))
            count3 += 1
        for zip_path in sorted(archives.glob("*.zip")):
            target = SOURCES / "eikanya-zip" / zip_path.stem
            extract(zip_path, target)
            for directory in iter_config_dirs(target, has_cubism2_config):
                copy_root = resolve_copy_root(directory) or directory
                copy_cubism2_model(directory, MODELS / "cubism2" / "eikanya" / model_name(zip_path.stem, copy_root, target))
                count2 += 1
            for directory in iter_config_dirs(target, has_cubism3_config):
                copy_model(directory, MODELS / "cubism3" / "eikanya" / model_name(zip_path.stem, directory, target))
                count3 += 1

    log("Eikanya Cubism 2 模型 " + str(count2) + " 个")
    log("Eikanya Cubism 3 模型 " + str(count3) + " 个")


def fetch_project_model():
    """仓库自己部署的测试模型也进画廊：它们与游戏提取资源是同一批，但已经
    进了 shell/public/live2d，改 profile 或换动画时需要在同一处对照。"""
    manifest_path = REPO_ROOT / "shell" / "src" / "avatar" / "live2d-models.json"
    if not manifest_path.exists():
        log("仓库里没有 shell/src/avatar/live2d-models.json，跳过")
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    shipped = REPO_ROOT / "shell" / "public" / "live2d"
    count = 0
    for model in manifest["models"]:
        src = shipped / model["id"]
        if not src.exists():
            log("仓库里没有 " + str(src) + "，跳过")
            continue
        copy_model(src, MODELS / "cubism3" / "sora" / model["id"])
        count += 1
    log("仓库自带模型 " + str(count) + " 个已复制")


def main():
    parser = argparse.ArgumentParser(description="收集 Live2D 模型到本地画廊")
    parser.add_argument("--skip", action="append", default=[],
                        choices=["imuncle", "official", "eikanya", "project"],
                        help="跳过某个来源")
    parser.add_argument("--skip-adult", action="store_true",
                        help="不取 Sacred Sword 与 VenusScramble 这两个成人向游戏的资源")
    args = parser.parse_args()

    MODELS.mkdir(parents=True, exist_ok=True)
    if "imuncle" not in args.skip:
        fetch_imuncle()
    if "official" not in args.skip:
        fetch_official_samples()
    if "eikanya" not in args.skip:
        fetch_eikanya(include_adult=not args.skip_adult)
    if "project" not in args.skip:
        fetch_project_model()
    log("模型收集完成，接着运行 scripts/scan_models.py 生成清单")


if __name__ == "__main__":
    main()
