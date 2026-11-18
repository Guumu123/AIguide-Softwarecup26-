from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = APP_ROOT / "live2d-models"
MODEL_DICT = APP_ROOT / "model_dict.json"
CONF = APP_ROOT / "conf.yaml"


EMOTION_KEYWORDS = {
    "neutral": ("正常", "默认", "平静", "neutral"),
    "joy": ("笑眼", "微笑", "开心", "高兴", "爱心眼", "joy", "happy"),
    "sadness": ("哭", "悲", "委屈", "难过", "流泪", "sad"),
    "anger": ("生气", "怒", "黑脸", "angry"),
    "surprise": ("惊", "惊讶", "圈圈眼", "surprise"),
    "fear": ("害怕", "恐惧", "冷汗", "fear"),
    "disgust": ("嫌弃", "厌恶", "斜眼", "屑屑眼", "disgust"),
    "smirk": ("坏笑", "得意", "屑屑眼", "smirk"),
}

IDLE_KEYWORDS = ("idle", "待机", "呼吸")
LIPSYNC_KEYWORDS = ("mouthopen", "mouthopeny", "嘴", "口型")


def find_model_json(source: Path) -> Path:
    candidates = list(source.rglob("*.model3.json"))
    if not candidates:
        raise SystemExit(f"没有找到 .model3.json：{source}")
    preferred = [p for p in candidates if "大肥鱼" in p.name or "deepfish" in p.name.lower()]
    if len(preferred) == 1:
        return preferred[0]
    if len(candidates) == 1:
        return candidates[0]
    listing = "\n".join(f"  - {p}" for p in candidates)
    raise SystemExit(f"找到多个模型，请先只保留一个：\n{listing}")


def emotion_map(expressions: list[dict]) -> dict[str, int]:
    names = [str(item.get("Name", "")).lower() for item in expressions]
    result: dict[str, int] = {}
    for emotion, keywords in EMOTION_KEYWORDS.items():
        match = next(
            (
                index
                for index, name in enumerate(names)
                if any(keyword.lower() in name for keyword in keywords)
            ),
            None,
        )
        if match is not None:
            result[emotion] = match
    if expressions and "neutral" not in result:
        result["neutral"] = 0
    return result


def load_model_info(model_json: Path) -> dict:
    return json.loads(model_json.read_text(encoding="utf-8-sig"))


def relative_path(model_root: Path, path: Path) -> str:
    return path.relative_to(model_root).as_posix()


def discover_expressions(model_root: Path) -> list[dict[str, str]]:
    return [
        {
            "Name": path.name[: -len(".exp3.json")],
            "File": relative_path(model_root, path),
        }
        for path in sorted(
            model_root.rglob("*.exp3.json"),
            key=lambda item: (item.name.casefold(), item.as_posix()),
        )
    ]


def discover_motions(model_root: Path) -> dict[str, list[dict]]:
    result: dict[str, list[dict]] = {}
    for path in sorted(
        model_root.rglob("*.motion3.json"),
        key=lambda item: (item.name.casefold(), item.as_posix()),
    ):
        group = (
            "Idle"
            if any(keyword in path.stem.casefold() for keyword in IDLE_KEYWORDS)
            else "Gesture"
        )
        result.setdefault(group, []).append(
            {
                "File": relative_path(model_root, path),
                "FadeInTime": 0.5,
                "FadeOutTime": 0.5,
            }
        )
    return result


def discover_lipsync_parameter(model_root: Path, info: dict) -> str | None:
    references = info.get("FileReferences") or {}
    display_info = references.get("DisplayInfo")
    if not isinstance(display_info, str):
        return None
    path = model_root / display_info
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return None
    parameters = data.get("Parameters") or []
    for parameter in parameters:
        parameter_id = str(parameter.get("Id", ""))
        label = f"{parameter_id} {parameter.get('Name', '')}".casefold()
        if any(keyword in label for keyword in LIPSYNC_KEYWORDS):
            if parameter_id:
                return parameter_id
    return None


def enrich_model_info(model_root: Path, info: dict) -> dict:
    references = info.setdefault("FileReferences", {})

    expressions = references.get("Expressions")
    if not isinstance(expressions, list):
        expressions = []
    known_expression_files = {
        str(item.get("File", "")).casefold()
        for item in expressions
        if isinstance(item, dict)
    }
    for expression in discover_expressions(model_root):
        if expression["File"].casefold() not in known_expression_files:
            expressions.append(expression)
            known_expression_files.add(expression["File"].casefold())
    if expressions:
        references["Expressions"] = expressions

    motions = references.get("Motions")
    if not isinstance(motions, dict):
        motions = {}
    known_motion_files = {
        str(item.get("File", "")).casefold()
        for group in motions.values()
        if isinstance(group, list)
        for item in group
        if isinstance(item, dict)
    }
    for group_name, group_motions in discover_motions(model_root).items():
        for motion in group_motions:
            if motion["File"].casefold() in known_motion_files:
                continue
            motions.setdefault(group_name, []).append(motion)
            known_motion_files.add(motion["File"].casefold())
    if motions:
        references["Motions"] = motions

    groups = info.get("Groups")
    if not isinstance(groups, list):
        groups = []
    lipsync_group = next(
        (
            group
            for group in groups
            if isinstance(group, dict) and group.get("Name") == "LipSync"
        ),
        None,
    )
    if lipsync_group is not None and not lipsync_group.get("Ids"):
        parameter_id = discover_lipsync_parameter(model_root, info)
        if parameter_id:
            lipsync_group["Ids"] = [parameter_id]
    info["Groups"] = groups
    return info


def check_references(model_root: Path, info: dict) -> list[str]:
    refs = info.get("FileReferences") or {}
    paths: list[str] = []
    for key in ("Moc", "Physics", "Pose", "DisplayInfo"):
        value = refs.get(key)
        if isinstance(value, str):
            paths.append(value)
    paths.extend(item for item in refs.get("Textures", []) if isinstance(item, str))
    paths.extend(
        item.get("File", "")
        for item in refs.get("Expressions", [])
        if isinstance(item, dict)
    )
    for group in (refs.get("Motions") or {}).values():
        for item in group:
            if isinstance(item, dict):
                paths.append(item.get("File", ""))
    return [path for path in paths if path and not (model_root / path).exists()]


def copy_model(source_root: Path, name: str, dry_run: bool) -> Path:
    target = MODELS_DIR / name
    if dry_run:
        return target
    if source_root.resolve() == target.resolve():
        return target
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    for item in source_root.iterdir():
        destination = target / item.name
        if item.is_dir():
            shutil.copytree(item, destination)
        else:
            shutil.copy2(item, destination)
    return target


def rename_entry_model_json(target: Path, name: str, original: Path, dry_run: bool) -> Path:
    destination = target / f"{name}.model3.json"
    if destination.resolve() == original.resolve():
        return destination
    if not dry_run:
        shutil.copy2(original, destination)
    return destination


def write_model_info(model_json: Path, info: dict, dry_run: bool) -> None:
    if dry_run:
        return
    model_json.write_text(
        json.dumps(info, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def update_model_dict(name: str, entry: dict, dry_run: bool) -> None:
    data = json.loads(MODEL_DICT.read_text(encoding="utf-8-sig"))
    data = [item for item in data if item.get("name") != name]
    data.append(entry)
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    if not dry_run:
        MODEL_DICT.write_text(
            json.dumps(data, ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
        )


def update_conf(name: str, dry_run: bool) -> None:
    text = CONF.read_text(encoding="utf-8")
    updated, count = re.subn(
        r"(?m)^(\s*live2d_model_name:\s*)['\"]?[^'\"\r\n]+['\"]?",
        rf"\1'{name}'",
        text,
        count=1,
    )
    if count == 0:
        raise SystemExit(f"没有在 {CONF} 找到 live2d_model_name")
    if not dry_run:
        CONF.write_text(updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", help="模型目录或 zip 压缩包")
    parser.add_argument("--name", default="deepfish")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    source = Path(args.source).expanduser().resolve()
    if not source.exists():
        raise SystemExit(f"路径不存在：{source}")

    temp_dir = None
    try:
        if source.is_file() and source.suffix.lower() == ".zip":
            temp_dir = Path(tempfile.mkdtemp(prefix="live2d-import-"))
            with zipfile.ZipFile(source) as archive:
                archive.extractall(temp_dir)
            source = temp_dir
        if not source.is_dir():
            raise SystemExit("请提供模型目录或 .zip 文件")

        model_json = find_model_json(source)
        model_root = model_json.parent
        info = enrich_model_info(model_root, load_model_info(model_json))
        refs = info.get("FileReferences") or {}
        expressions = refs.get("Expressions") or []
        motions = refs.get("Motions") or {}
        missing = check_references(model_root, info)

        print(f"模型文件: {model_json}")
        print(f"表达式: {[item.get('Name') for item in expressions]}")
        print(f"动作组: {list(motions)}")
        if missing:
            print("缺少引用文件:")
            for item in missing:
                print(f"  - {item}")

        target = copy_model(model_root, args.name, args.dry_run)
        entry_json = rename_entry_model_json(target, args.name, model_json, args.dry_run)
        write_model_info(entry_json, info, args.dry_run)
        entry = {
            "name": args.name,
            "description": "",
            "url": f"/live2d-models/{args.name}/{entry_json.name}",
            "kScale": 0.5,
            "initialXshift": 0,
            "initialYshift": 0,
            "kXOffset": 1150,
            "idleMotionGroupName": (
                "Idle" if motions.get("Idle") else next(iter(motions), "Idle")
            ),
            "emotionMap": emotion_map(expressions),
            "tapMotions": {},
        }
        update_model_dict(args.name, entry, args.dry_run)
        update_conf(args.name, args.dry_run)
        print(f"目标目录: {target}")
        print("完成后重启数字人并强制刷新页面。")
    finally:
        if temp_dir:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
