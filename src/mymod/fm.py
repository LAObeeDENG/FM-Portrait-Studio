"""Read local FM installation metadata and manage a verified player portrait."""

import contextlib
import hashlib
import json
import os
import re
import string
import tempfile
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACK = "MymodPortraits"
FILES = ("portrait.png", "config.xml")
_NO_EXPECTED_HASH = object()
REFRESH = "重新载入游戏界面或完全重启 FM，再打开同一存档的球员页，核对姓名、ID、头像和一名对照球员。"


def game_major(version):
    match = re.fullmatch(r"(?:Football Manager\s*|FM\s*)?(?:20)?(26|27)(?:\.\d+)*", str(version).strip(), re.I)
    if not match:
        raise ValueError("仅支持已确认的 FM26 / FM27 版本。")
    return match.group(1)


def newgen_uid(value):
    value = str(value).strip().lower()
    if not re.fullmatch(r"r-[1-9][0-9]{0,18}", value):
        raise ValueError("请使用游戏显示的完整随机人 ID（r- 加数字）。")
    return value


def portrait_uid(player_id, portrait_target_id=None):
    """Keep a verified stock-player ID or an explicitly prefixed newgen target."""
    uid = str(player_id).strip().lower()
    if portrait_target_id is None:
        return newgen_uid(uid)
    target = str(portrait_target_id).strip().lower()
    # FM's current-profile binding is numeric even when its newgen image has an r- target.
    if not re.fullmatch(r"(?:r-)?[1-9][0-9]{0,18}", target) or uid not in (target, target.removeprefix("r-")):
        raise ValueError("已核对的头像映射 ID 与球员完整 ID 不一致。")
    return target


def _steam_libraries():
    roots = set()
    for var in ("PROGRAMFILES(X86)", "PROGRAMFILES"):
        if var in os.environ:
            roots.add(Path(os.environ[var]) / "Steam")
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                roots.add(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
        except OSError:
            pass
        import ctypes
        drives = ctypes.windll.kernel32.GetLogicalDrives()
        for index, letter in enumerate(string.ascii_uppercase):
            if drives & (1 << index) and ctypes.windll.kernel32.GetDriveTypeW(letter + ":\\") == 3:
                roots.update(Path(letter + ":/") / folder for folder in ("Steam", "SteamLibrary"))
    for path in list(roots):
        manifest = path / "steamapps" / "libraryfolders.vdf"
        try:
            exists = manifest.is_file()
        except OSError:
            exists = False
        if exists:
            entries = re.findall(r'"path"\s+"([^"]+)"', manifest.read_text(encoding="utf-8", errors="replace"))
            roots.update(Path(entry.replace("\\\\", "\\")) for entry in entries)
    return sorted(roots)


def probe_environment():
    """Bounded survey. Save names and timestamps do not identify a selected player."""
    installs, users = [], []
    for library in _steam_libraries():
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            fields = dict(re.findall(r'"(\w+)"\s+"([^"]*)"', manifest.read_text(encoding="utf-8", errors="replace")))
            title = fields.get("name", "")
            if not re.fullmatch(r"Football Manager (?:20)?(?:26|27)", title, re.I):
                continue
            exe = manifest.parent / "common" / fields["installdir"] / "fm.exe"
            installs.append({"name": title, "app_id": fields.get("appid"), "build_id": fields.get("buildid"),
                             "executable": str(exe), "executable_exists": exe.is_file()})
    documents = {Path.home() / "Documents", ROOT.parent.parent}
    if os.name == "nt":
        import winreg
        try:
            key_name = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name) as key:
                documents.add(Path(os.path.expandvars(winreg.QueryValueEx(key, "Personal")[0])))
        except OSError:
            pass
    for base in sorted(documents):
        for path in sorted((base / "Sports Interactive").glob("Football Manager *")):
            if not re.fullmatch(r"Football Manager (?:20)?(?:26|27)", path.name, re.I):
                continue
            log = Path.home() / "AppData" / "LocalLow" / "Sports Interactive" / path.name / "Player.log"
            ver = None
            for candidate in (log, log.with_name("Player-prev.log")):
                if candidate.is_file():
                    with candidate.open("rb") as stream:
                        text = stream.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
                    m = re.search(re.escape(path.name) + r" version:\s*(\d+\.\d+\.\d+\.\d+)", text)
                    if m:
                        ver = m.group(1)
                        break
            games = []
            for save in sorted((path / "games").glob("*.fm")):
                info = save.stat()
                games.append({"name": save.name, "path": str(save), "bytes": info.st_size,
                              "modified": datetime.fromtimestamp(info.st_mtime).astimezone().isoformat()})
            graphics = path / "graphics"
            users.append({"directory": str(path), "name": path.name, "last_logged_version": ver,
                          "saves": games, "graphics": str(graphics), "graphics_exists": graphics.is_dir(),
                          "config_count": sum(1 for _ in graphics.rglob("config.xml"))})
    return {"checked_at": datetime.now().astimezone().isoformat(), "installations": installs,
            "user_data": users, "selected_player": None, "selection_method": "manual_profile_id",
            "portrait_display_verified": False}


def _identity(player, portrait_target_id=None):
    if player.get("source") not in ("game_read", "user_provided"):
        raise ValueError("示例资料无法应用到游戏。")
    name = str(player.get("name") or "").strip()
    save = str(player.get("save_context") or "").strip()
    if not name or not save:
        raise ValueError("请先核对姓名和存档。")
    return {"name": name, "save_context": save, "game_major": game_major(player.get("game_version")),
            "uid": portrait_uid(player.get("player_id"), portrait_target_id)}


def _config(identity, stem="portrait"):
    token = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    target = "graphics/pictures/person/" + identity["uid"] + "/portrait"
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<record>\n'
            f'  <!-- MymodPortraits identity {token} -->\n'
            '  <boolean id="preload" value="false"/>\n  <boolean id="amap" value="false"/>\n'
            f'  <list id="maps"><record from="{stem}" to="{target}"/></list>\n</record>\n').encode()


def _linked(path):
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def validate_graphics(graphics_dir, major='27', *, custom=False):
    graphics = Path(graphics_dir)
    root = graphics.parent
    if (not graphics.is_absolute() or graphics.drive.startswith('\\') or '..' in graphics.parts
            or graphics.name.lower() != 'graphics' or root == root.parent or root.name.lower() == 'graphics'
            or any(p.endswith((' ', '.')) or any(ord(c) < 32 for c in p) for p in graphics.parts)):
        raise ValueError('请在 FM 偏好设置中选择有效的本地用户目录。')
    version = re.fullmatch(r'(?:Football Manager |FM\s*)(?:20)?(\d{2})', root.name, re.I)
    if version and version[1] != major:
        raise ValueError('当前用户目录属于其他 FM 版本，请在游戏设置中核对。')
    if not custom and not version:
        raise ValueError('未确认 FM 用户目录，请检查游戏偏好设置。')
    if not root.is_dir() or (root / 'fm.exe').exists() or (graphics.exists() and not graphics.is_dir()):
        raise ValueError('找不到可用的 FM 用户目录，请检查游戏偏好设置。')
    if _linked(root) or _linked(graphics) or graphics.resolve() != graphics:
        raise ValueError('头像目录包含链接，请在 FM 中选择实际目录。')
    return graphics


def registered_graphics(local):
    path = local / 'portrait-roots.txt'
    if _linked(path):
        raise ValueError('头像目录记录含链接，请核对本地配置。')
    return [Path(line) for line in path.read_text('utf-8').splitlines()] if path.exists() else []


def remember_graphics(local, graphics):
    # The uninstaller may run after FM's preferences have changed again.
    roots = registered_graphics(local)
    if graphics not in roots:
        _write(local / 'portrait-roots.txt', ''.join(f'{p}\n' for p in [*roots, graphics]).encode())


def _locate(graphics_dir, identity):
    graphics = validate_graphics(graphics_dir, identity['game_major'], custom=True)
    pack = graphics / PACK / identity["uid"]
    for path in (pack.parent, pack, *(pack / name for name in FILES)):
        if _linked(path):
            raise ValueError(f"该路径是文件系统链接，请核对实际头像目录：{path}")
    return graphics, pack


@contextlib.contextmanager
def _locked(parent):
    parent.mkdir(exist_ok=True, parents=True)
    path = parent / ".portrait.lock"
    if _linked(path):
        raise ValueError("头像锁文件是文件系统链接。")
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _conflicts(graphics, own, uid):
    target = "graphics/pictures/person/" + uid + "/portrait"
    def onerror(error):
        raise error
    for folder, dirs, files in os.walk(graphics, onerror=onerror):
        folder = Path(folder)
        if any(_linked(folder / d) for d in dirs):
            raise ValueError(f"发现链接目录，无法完整核对头像映射：{folder}")
        for filename in files:
            config = folder / filename
            if filename.casefold().endswith(".fmf"):
                raise ValueError(f"发现未能核对映射的打包资源，请先核对或移出：{config}")
            if filename.casefold() != "config.xml" or config == own:
                continue
            try:
                for _, elem in ET.iterparse(config, events=("end",)):
                    if elem.get("to", "").replace("\\", "/").strip("/").casefold() == target:
                        raise ValueError(f"另一个头像包已映射该人物：{config}")
                    elem.clear()
            except ET.ParseError as exc:
                raise ValueError(f"无法核对现有头像配置：{config}") from exc


def _digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def _read(path):
    return path.read_bytes() if path.exists() else None


def _write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, suffix=".tmp") as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _set_files(pack, contents):
    # Publish an immutable image before its mapping, then retire replaced files.
    pictures = [name for name in contents if name != "config.xml"]
    order = ([name for name in pictures if contents[name] is not None] + ["config.xml"] +
             [name for name in pictures if contents[name] is None])
    for name in order:
        if _read(pack / name) != contents[name]:
            _write(pack / name, contents[name])


def _png(path):
    from PIL import Image
    from io import BytesIO
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("头像超过 16 MiB。")
    data = path.read_bytes()
    with Image.open(BytesIO(data)) as img:
        if img.format != "PNG" or img.size != (512, 512) or getattr(img, "is_animated", False):
            raise ValueError("请选择工作台已采用的 512×512 静态 PNG。")
        img.verify()
    with Image.open(BytesIO(data)) as img:
        img.load()
    return data


def _mapped_file(identity, sums):
    """Validate the ownership marker and derive the only legal versioned filename."""
    image_sum, config_sum = sums["portrait.png"], sums["config.xml"]
    if image_sum is not None and not re.fullmatch(r"[0-9a-f]{64}", image_sum):
        raise ValueError("头像摘要格式无效。")
    if (image_sum is None and config_sum is None) or config_sum == _digest(_config(identity)):
        return None
    if image_sum and config_sum == _digest(_config(identity, "portrait-" + image_sum[:16])):
        return f"portrait-{image_sum[:16]}.png"
    raise ValueError("该人物目录已有未知配置或属于其他姓名/存档，请先恢复原映射。")


def _read_checked(path):
    if _linked(path):
        raise ValueError(f"该路径是文件系统链接，请核对实际头像目录：{path}")
    return _read(path)


def _backup_location(backup_root, graphics):
    backup_root = Path(backup_root).resolve()
    if backup_root.is_relative_to(graphics.resolve()):
        raise ValueError("备份必须放在游戏 graphics 目录之外。")
    return backup_root


def _backup_and_set(pack, graphics, backup_root, identity, before, after, status, *, portrait_sha256):
    """Caller holds the pack lock. Keep both mappings restorable on partial failure."""
    backup = backup_root / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex)
    backup.mkdir(parents=True)
    for name, content in before.items():
        if content is not None:
            _write(backup / name, content)
    manifest = {"schema": 2, "graphics": str(graphics), "identity": identity,
                "before": {k: _digest(v) for k, v in before.items()},
                "after": {k: portrait_sha256 if v is after["portrait.png"] else _digest(v)
                          for k, v in after.items()}}
    _write(backup / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode())
    pack.mkdir(exist_ok=True)
    try:
        _set_files(pack, after)
    except OSError as exc:
        try:
            _set_files(pack, before)
        except OSError:
            raise OSError(f"写入和回滚均未成功，请使用备份恢复：{backup}") from exc
        raise
    return {"status": status, "written_files": [str(pack / name) for name in before if before[name] != after[name]],
            "backup_dir": str(backup), "refresh_instructions": REFRESH}


def apply_portrait(player, image_path, graphics_dir, backup_root, *, portrait_target_id=None,
                   expected_sha256=_NO_EXPECTED_HASH):
    identity = _identity(player, portrait_target_id)
    graphics, pack = _locate(graphics_dir, identity)
    portrait = _png(Path(image_path))
    digest = _digest(portrait)
    if expected_sha256 is not _NO_EXPECTED_HASH and digest != expected_sha256:
        raise ValueError("候选图片与导入记录不一致，未应用。")
    after = {"portrait.png": portrait, "config.xml": _config(identity)}
    backup_root = _backup_location(backup_root, graphics)
    with _locked(pack.parent):
        _conflicts(graphics, pack / "config.xml", identity["uid"])
        before = {name: _read(pack / name) for name in FILES}
        old_file = _mapped_file(identity, {name: _digest(data) for name, data in before.items()})
        if old_file:
            before[old_file] = _read_checked(pack / old_file)
            if before[old_file] != before["portrait.png"]:
                raise ValueError("当前游戏映射头像与采用记录不一致，请核对第三方修改。")
        if before["portrait.png"] == after["portrait.png"]:
            return {"status": "already_applied", "written_files": [], "backup_dir": None,
                    "refresh_instructions": REFRESH}
        if old_file:
            after[old_file] = None
        if portrait_target_id is not None or before["config.xml"] is not None:
            stem = "portrait-" + digest[:16]
            new_file = stem + ".png"
            before[new_file] = _read_checked(pack / new_file)
            if before[new_file] is not None:
                raise ValueError(f"目标版本文件已存在且不属于当前映射：{pack / new_file}")
            after["config.xml"] = _config(identity, stem)
            after[new_file] = after["portrait.png"]
        return _backup_and_set(pack, graphics, backup_root, identity, before, after, "applied",
                               portrait_sha256=digest)


def remove_portrait(player, graphics_dir, backup_root, *, portrait_target_id, expected_sha256):
    """Withdraw this project's applied mapping and leave the player's directory scannable."""
    identity = _identity(player, portrait_target_id)
    graphics, pack = _locate(graphics_dir, identity)
    backup_root = _backup_location(backup_root, graphics)
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("缺少已应用头像的有效摘要。")
    with _locked(pack.parent):
        pack.mkdir(exist_ok=True)
        names = {path.name for path in pack.iterdir()}
        if not names:
            return {"status": "already_original", "written_files": [], "backup_dir": None,
                    "refresh_instructions": REFRESH}
        if not all(name in names for name in FILES):
            raise ValueError("项目头像目录缺少原映射文件，保留现场。")
        before = {name: _read_checked(pack / name) for name in FILES}
        sums = {name: _digest(content) for name, content in before.items()}
        if sums["portrait.png"] != expected_sha256:
            raise ValueError("当前项目头像与已应用记录的摘要不一致，保留现场。")
        version = _mapped_file(identity, sums)
        if version:
            before[version] = _read_checked(pack / version)
            if before[version] != before["portrait.png"]:
                raise ValueError("当前版本头像与已应用记录不一致，保留现场。")
        if names != before.keys():
            raise ValueError("项目头像目录有额外或缺失文件，保留现场。")
        return _backup_and_set(pack, graphics, backup_root, identity, before,
                               dict.fromkeys(before), "original", portrait_sha256=None)


def restore_portrait(backup_dir, graphics_dir):
    backup = Path(backup_dir)
    manifest = json.loads((backup / "manifest.json").read_text(encoding="utf-8"))
    ident = manifest["identity"]
    identity = _identity({"source": "user_provided", "name": ident["name"], "save_context": ident["save_context"],
                          "game_version": ident["game_major"], "player_id": ident["uid"]}, ident["uid"])
    graphics, pack = _locate(graphics_dir, identity)
    if manifest.get("schema") not in (1, 2) or graphics.resolve() != Path(manifest["graphics"]).resolve():
        raise ValueError("备份指向另一个 graphics 目录，或格式无法识别。")
    active_files = [_mapped_file(identity, manifest[stage]) for stage in ("before", "after")]
    names = list(FILES) + list(dict.fromkeys(name for name in active_files if name))
    for stage, active in zip(("before", "after"), active_files):
        sums = manifest[stage]
        if set(sums) != set(names) or any(sums[n] != (sums["portrait.png"] if n == active else None)
                                          for n in names if n not in FILES):
            raise ValueError("备份内容与清单不一致。")
    before = {name: _read_checked(backup / name) for name in names}
    if manifest["before"] != {name: _digest(value) for name, value in before.items()}:
        raise ValueError("备份内容与清单不一致。")
    with _locked(pack.parent):
        current = {name: _read_checked(pack / name) for name in names}
        if current == before:
            return {"status": "already_restored", "written_files": [], "refresh_instructions": REFRESH}
        for name in names:
            if _digest(current[name]) not in (manifest["after"][name], manifest["before"][name]):
                raise ValueError(f"{name} 在此备份之后已被修改，请先恢复较新的备份。")
        pack.mkdir(exist_ok=True)
        try:
            _set_files(pack, before)
        except OSError as exc:
            try:
                _set_files(pack, current)
            except OSError as rollback_error:
                raise OSError(f"恢复中断，回滚也失败（{rollback_error}）。解决文件占用或写入权限后，"
                              f"请再次从此备份恢复：{backup}") from exc
            raise
        if not any(pack.iterdir()):
            pack.rmdir()
    return {"status": "restored", "written_files": [str(pack / n) for n in names if current[n] != before[n]],
            "refresh_instructions": REFRESH}
