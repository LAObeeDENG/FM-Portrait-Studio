"""Expose only the verified career's MymodPortraits mappings to FM's graphics scanner."""

import json
import re
from pathlib import Path

from . import fm


def _unlinked(path):
    if fm._linked(path):
        raise ValueError(f"不移动文件系统链接：{path}")
    return path


def _scope(context):
    # Keep parked Windows paths short; the manifest also verifies the exact context.
    return fm._digest(context.encode("utf-8"))[:32]


def _ownership(backups, graphics, major):
    """Index only mappings that apply_portrait could have produced at this graphics root."""
    owners = {}
    for directory in backups.glob("*"):
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{32}", directory.name):
            continue
        manifest = _unlinked(_unlinked(directory) / "manifest.json")
        if not manifest.is_file():
            continue
        record = json.loads(manifest.read_text(encoding="utf-8"))
        root = Path(record["graphics"])
        if record.get("schema") not in (1, 2) or not root.is_absolute() or root.resolve() != graphics:
            continue
        identity = record["identity"]
        uid, context = identity["uid"], identity["save_context"]
        if (identity["game_major"] != major or not isinstance(identity.get("name"), str) or not identity["name"].strip()
                or not isinstance(context, str) or not context.strip()
                or not re.fullmatch(r"(?:r-)?[1-9][0-9]{0,18}", uid)):
            raise ValueError(f"头像备份身份无效：{manifest}")
        for stage in ("before", "after"):
            sums = record[stage]
            if not sums["config.xml"]:
                continue
            version = fm._mapped_file(identity, sums)
            image = sums["portrait.png"]
            files = {k: v for k, v in sums.items() if v is not None}
            expected = {"portrait.png": image, "config.xml": sums["config.xml"]}
            if version:
                expected[version] = image
            if not image or files != expected:
                raise ValueError(f"头像备份文件清单无效：{manifest}")
            owner = owners.setdefault((uid, sums["config.xml"]), (context, version, set()))
            owner[2].add(image)
    return owners


def _pack_owner(folder, owners):
    config = _unlinked(_unlinked(folder) / "config.xml")
    if not config.is_file():
        return None
    data = config.read_bytes()
    owner = owners.get((folder.name, fm._digest(data)))
    if owner is None and (b"MymodPortraits identity" in data or any(uid == folder.name for uid, _ in owners)):
        raise ValueError(f"项目头像映射与备份不符，保留现场：{config}")
    return owner


def _verify_files(folder, owner):
    _, version, allowed_images = owner
    expected = set(fm.FILES)
    if version:
        expected.add(version)
    if {f.name for f in folder.iterdir()} != expected:
        raise ValueError(f"头像目录包含额外或缺失文件，保留现场：{folder}")
    image = _unlinked(folder / "portrait.png").read_bytes()
    if fm._digest(image) not in allowed_images or (version and _unlinked(folder / version).read_bytes() != image):
        raise ValueError(f"头像与项目备份记录不同，保留现场：{folder}")


def _move(source, dest):
    _unlinked(source)
    _unlinked(dest.parent)
    if _unlinked(dest).exists():
        raise FileExistsError(f"目标已存在：{dest}")
    dest.parent.mkdir(exist_ok=True, parents=True)
    source.rename(dest)


def _empty_folder(path):
    return _unlinked(path).is_dir() and next(path.iterdir(), None) is None


def switch_career_portraits(graphics_dir, backup_root, *, game_version, career_key, legacy_contexts=()):
    """Run on a verified career change (None on unload). Return target IDs needing refresh."""
    major = fm.game_major(game_version)
    graphics = _unlinked(Path(graphics_dir).absolute())
    game = _unlinked(graphics.parent)
    if (graphics.name.lower() != "graphics" or not game.is_dir()
            or not re.fullmatch(r"Football Manager (?:20)?" + major, game.name, re.I)):
        raise ValueError("请选择已核对版本的 FM 用户 graphics 目录。")
    managed = _unlinked(graphics / fm.PACK)
    inactive = _unlinked(game / "MymodPortraits-Inactive")
    backups = _unlinked(Path(backup_root).absolute())
    if backups.resolve().is_relative_to(graphics.resolve()):
        raise ValueError("项目备份必须位于 graphics 之外。")
    if career_key is not None and (not isinstance(career_key, str) or not career_key.strip()):
        raise ValueError("生涯键无效。")
    if isinstance(legacy_contexts, str):
        raise ValueError("旧生涯别名应使用字符串集合。")
    contexts = {career_key, *legacy_contexts} if career_key is not None else set()
    result = {"changed": False, "activated": [], "deactivated": []}
    if not managed.exists() and not inactive.exists():
        return result

    with fm._locked(managed):
        owners = _ownership(backups, graphics.resolve(), major)
        outgoing, incoming = {}, {}
        for folder in managed.iterdir():
            if not re.fullmatch(r"(?:r-)?[1-9][0-9]{0,18}", folder.name):
                continue
            owner = _pack_owner(folder, owners)
            if owner and owner[0] not in contexts:
                _verify_files(folder, owner)
                target = _unlinked(inactive / _scope(owner[0])) / folder.name
                if _unlinked(target).exists():
                    raise FileExistsError(f"已停用目录中有重复头像：{target}")
                outgoing[folder] = target

        for context in sorted(contexts):
            scope = _unlinked(inactive / _scope(context))
            if not scope.exists():
                continue
            for folder in scope.iterdir():
                owner = _pack_owner(folder, owners)
                if not owner or owner[0] != context:
                    raise ValueError(f"停用头像与所属生涯不匹配：{folder}")
                _verify_files(folder, owner)
                target = _unlinked(managed / folder.name)
                if target in incoming.values() or (target.exists() and target not in outgoing and not _empty_folder(target)):
                    raise FileExistsError(f"启用目标已被占用：{target}")
                fm._conflicts(graphics, target / "config.xml", folder.name)
                incoming[folder] = target

        game_root = game.resolve()
        for moves, source_root, dest_root in ((outgoing, managed, inactive), (incoming, inactive, managed)):
            for source, dest in moves.items():
                for path, root in ((source, source_root), (dest, dest_root)):
                    resolved = path.resolve()
                    if game_root not in resolved.parents or root.resolve() not in resolved.parents:
                        raise ValueError(f"头像移动路径超出已核对的 FM 用户目录：{path}")

        undo = []
        try:
            for source, target in outgoing.items():
                _move(source, target)
                undo.append((_move, (target, source)))
                # FM must still be able to rescan this UID to evict its old portrait.
                source.mkdir()
                undo.append((Path.rmdir, (source,)))
            for source, target in incoming.items():
                if _empty_folder(target):
                    target.rmdir()
                    undo.append((Path.mkdir, (target,)))
                _move(source, target)
                undo.append((_move, (target, source)))
        except (OSError, ValueError) as error:
            for operation, paths in reversed(undo):
                try:
                    operation(*paths)
                except (OSError, ValueError) as rollback:
                    raise OSError(f"头像回滚未完成：{paths}（{rollback}）。请保留现场。") from error
            raise
        result.update(changed=bool(undo), deactivated=[p.name for p in outgoing],
                      activated=[p.name for p in incoming])
    return result
