"""Withdraw verified FM27 portrait directories after the game has exited."""
import argparse
from contextlib import closing, nullcontext, ExitStack
import json
from pathlib import Path
import re
import sys
import tempfile

SCRIPT_DIR = Path(__file__).resolve().parent
if __name__ == '__main__' and (SCRIPT_DIR / 'mymod' / 'fm.py').is_file():
    # The standalone installer can place its verified modules beside this script.
    sys.path.insert(0, str(SCRIPT_DIR))

from mymod import career_portraits, fm
from mymod.locking import DataLock


UID = re.compile(r'(?:r-)?[1-9][0-9]{0,18}')
SCOPE = re.compile(r'[0-9a-f]{32}')


def plain(path):
    if fm._linked(path) or path.resolve() != path:
        raise ValueError('头像或备份目录含文件系统链接，请保留现场。')
    return path


def children(path):
    plain(path)
    if not path.exists():
        return []
    if not path.is_dir():
        raise ValueError('预期的头像目录已被其他文件占用。')
    return sorted(path.iterdir())


def check_folder(folder, owners, parked_scope):
    if not UID.fullmatch(folder.name) or not plain(folder).is_dir():
        raise ValueError('本工具头像目录中有无法确认的项目，请保留现场。')
    owner = career_portraits._pack_owner(folder, owners)
    if not owner or parked_scope and career_portraits._scope(owner[0]) != parked_scope:
        raise ValueError('头像缺少相符的归属备份，或所在生涯目录不匹配。')
    career_portraits._verify_files(folder, owner)


def cross_drive(source, dest):
    return source.drive.lower() != dest.drive.lower()


def remaining(source, dest, owners, scope):
    # A published copy is complete. A crash may leave only part of the source.
    check_folder(dest, owners, scope)
    files = children(source)
    for file in files:
        copy = plain(dest / file.name)
        if not plain(file).is_file() or not copy.is_file() or file.read_bytes() != copy.read_bytes():
            raise ValueError('原头像与跨盘备份不一致，已保留两份头像。')
    return files


def withdraw(source, dest, owners, scope, local):
    if not plain(dest).exists():
        check_folder(source, owners, scope)
        plain(dest.parent).mkdir(parents=True, exist_ok=True)
        if not cross_drive(source, dest):
            source.rename(dest)
            return
        # Publish only a complete verified copy on the backup volume.
        with tempfile.TemporaryDirectory(dir=local) as tmp:
            staged = Path(tmp) / source.name
            staged.mkdir()
            for file in children(source):
                (staged / file.name).write_bytes(plain(file).read_bytes())
            check_folder(staged, owners, scope)
            staged.rename(dest)
    elif not cross_drive(source, dest):
        raise ValueError('卸载备份目标已被占用，请保留现场。')
    for file in remaining(source, dest, owners, scope):
        file.unlink()
    source.rmdir()


def inventory(active, inactive, holding, owners, other_roots=()):
    moves, empty = [], []
    known_ids = {uid for uid, _ in owners}
    known_scopes = {career_portraits._scope(context) for context, _, _ in owners.values()}
    for child in children(holding):
        if child.name not in ('active', 'inactive', *other_roots) or not plain(child).is_dir():
            raise ValueError('卸载备份目录已有其他内容，请保留现场。')
    # A completed rename is itself the retry record. Check every archived folder too.
    for archived, active_root, parked_root in ((True, holding / 'active', holding / 'inactive'),
                                               (False, active, inactive)):
        locations = [(active_root, None)]
        for scope in children(parked_root):
            if not SCOPE.fullmatch(scope.name) or scope.name not in known_scopes or not plain(scope).is_dir():
                raise ValueError('停用头像目录中有无法确认的项目，请保留现场。')
            locations.append((scope, scope.name))
        for root, scope in locations:
            for folder in children(root):
                if not archived and scope is None and folder.name == '.portrait.lock':
                    if not plain(folder).is_file() or folder.stat().st_size != 0:
                        raise ValueError('头像目录的锁文件已被替换。')
                    continue
                if (not archived and scope is None and folder.name in known_ids and
                        plain(folder).is_dir() and not any(folder.iterdir())):
                    empty.append(folder)
                    continue
                if archived:
                    check_folder(folder, owners, scope)
                    continue
                dest = (holding / 'inactive' / scope if scope else holding / 'active') / folder.name
                if plain(dest).exists():
                    if not cross_drive(folder, dest):
                        raise ValueError('相同位置已存在卸载备份，已保留两份头像。')
                    remaining(folder, dest, owners, scope)
                else:
                    check_folder(folder, owners, scope)
                moves.append((folder, dest, scope))
            if not archived and scope:
                empty.append(root)
    return moves, empty


def cleanup_empty(directory):
    if plain(directory).is_dir() and not any(directory.iterdir()):
        directory.rmdir()


def portrait_roots(local, default):
    roots = {default: ''}
    record = plain(local / 'portrait-roots.txt')
    if record.exists():
        for line in record.read_text(encoding='utf-8').splitlines():
            path = Path(line)
            if (not path.is_absolute() or path.drive.startswith('\\\\') or path.name.lower() != 'graphics'
                    or path.parent == path.parent.parent or '..' in path.parts):
                raise ValueError('头像路径记录无效。')
            if path not in roots:
                plain(path)
                if (path / fm.PACK).exists() or (path.parent / 'MymodPortraits-Inactive').exists():
                    fm.validate_graphics(path, '27', custom=True)
                roots[path] = career_portraits._scope(str(path).lower())
    # A missing/truncated directory list must not silently orphan an installed pack.
    for folder in plain(local / 'backups').glob('*'):
        if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{32}', folder.name):
            continue
        manifest = plain(plain(folder) / 'manifest.json')
        if manifest.is_file():
            saved = json.loads(manifest.read_text('utf-8'))
            if saved['identity']['game_major'] == '27' and Path(saved['graphics']) not in roots:
                raise ValueError('头像目录记录不完整，请保留备份并核对 local/portrait-roots.txt。')
    return roots


def uninstall(runtime, graphics, apply=False):
    runtime, graphics = Path(runtime), Path(graphics)
    if (not runtime.is_absolute() or runtime.name != 'FM27 Portrait Test' or
            graphics != runtime.parent / 'Football Manager 27' / 'graphics'):
        raise ValueError('卸载目录与测试版标准安装目录不匹配。')
    local = plain(runtime / 'local')
    plain(runtime)
    if not local.is_dir():
        raise ValueError('找不到已安装的头像工具资料目录。')
    archive = plain(local / 'uninstall-portraits')
    backups = plain(local / 'backups')
    if not apply:
        data_lock = nullcontext()
    else:
        server_lock = plain(local / 'server.lock')
        if server_lock.exists() and (not server_lock.is_file() or server_lock.stat().st_nlink != 1):
            raise ValueError('资料锁文件已被替换。')
        data_lock = closing(DataLock(local))
    moves, empty, locked = [], [], []
    with data_lock:
        roots = portrait_roots(local, graphics)
        with ExitStack() as locks:
            for root, key in roots.items():
                if key and not Path(root.anchor).is_dir() and career_portraits._ownership(backups, root, '27'):
                    raise OSError('请接回曾存放头像的硬盘后重试。')
                active = plain(root / fm.PACK)
                inactive = plain(root.parent / 'MymodPortraits-Inactive')
                holding = plain(archive / key)
                if not any(p.exists() for p in (active, inactive, holding)):
                    continue
                lock = plain(active / '.portrait.lock')
                if lock.exists() and (not lock.is_file() or lock.stat().st_size != 0 or lock.stat().st_nlink != 1):
                    raise ValueError('头像目录的锁文件已被替换。')
                owners = career_portraits._ownership(backups, root, '27')
                if apply and active.is_dir() and owners:
                    locks.enter_context(fm._locked(active))
                    locked.append((active, lock))
                batch, dirs = inventory(active, inactive, holding, owners, () if key else roots.values())
                moves.extend((source, dest, scope, owners) for source, dest, scope in batch)
                if owners:
                    empty.extend([*dirs, inactive])
            if apply:
                for source, dest, scope, owners in moves:
                    withdraw(source, dest, owners, scope, local)
                for directory in empty:
                    cleanup_empty(directory)
        for active, lock in locked:
            if lock.exists() and list(active.iterdir()) == [lock] and plain(lock).stat().st_size == 0:
                lock.unlink()
            cleanup_empty(active)
    inactive_count = sum(scope is not None for _, _, scope, _ in moves)
    return {'status': 'ok', 'active': len(moves) - inactive_count, 'inactive': inactive_count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--graphics', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        if Path(fm.__file__).resolve().parent not in (SCRIPT_DIR / 'mymod', plain(args.runtime / 'mymod')):
            raise ValueError('请使用此测试版安装目录中的 Python 组件。')
        result = uninstall(args.runtime, args.graphics, args.apply)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        parser.exit(1, '头像卸载未完成。请保留头像与备份，检查硬盘是否连接、文件占用和目录归属后重试。\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
