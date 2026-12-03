"""Withdraw verified FM27 portrait directories after the game has exited."""
import argparse
from contextlib import closing, nullcontext
import json
from pathlib import Path
import re
import sys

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


def inventory(active, inactive, holding, owners):
    moves, empty = [], []
    known_ids = {uid for uid, _ in owners}
    known_scopes = {career_portraits._scope(context) for context, _, _ in owners.values()}
    for child in children(holding):
        if child.name not in ('active', 'inactive') or not plain(child).is_dir():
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
                check_folder(folder, owners, scope)
                if not archived:
                    dest = (holding / 'inactive' / scope if scope else holding / 'active') / folder.name
                    if plain(dest).exists():
                        raise ValueError('相同位置已存在卸载备份，已保留两份头像。')
                    moves.append((folder, dest, scope))
            if not archived and scope:
                empty.append(root)
    return moves, empty


def cleanup_empty(directory):
    if plain(directory).is_dir() and not any(directory.iterdir()):
        directory.rmdir()


def uninstall(runtime, graphics, apply=False):
    runtime, graphics = Path(runtime), Path(graphics)
    if (not runtime.is_absolute() or runtime.name != 'FM27 Portrait Test' or
            graphics != runtime.parent / 'Football Manager 27' / 'graphics'):
        raise ValueError('卸载目录与测试版标准安装目录不匹配。')
    local = plain(runtime / 'local')
    plain(runtime)
    if not local.is_dir():
        raise ValueError('找不到已安装的头像工具资料目录。')
    active = plain(graphics / fm.PACK)
    inactive = plain(graphics.parent / 'MymodPortraits-Inactive')
    holding = plain(local / 'uninstall-portraits')
    backups = plain(local / 'backups')
    lock = plain(active / '.portrait.lock')
    if lock.exists() and (not lock.is_file() or lock.stat().st_size != 0 or lock.stat().st_nlink != 1):
        raise ValueError('头像目录的锁文件已被替换。')
    if not apply:
        data_lock = nullcontext()
    else:
        server_lock = plain(local / 'server.lock')
        if server_lock.exists() and (not server_lock.is_file() or server_lock.stat().st_nlink != 1):
            raise ValueError('资料锁文件已被替换。')
        data_lock = closing(DataLock(local))
    with data_lock:
        if not any(p.exists() for p in (active, inactive, holding)):
            return {'status': 'ok', 'active': 0, 'inactive': 0}
        with fm._locked(active) if apply and active.is_dir() else nullcontext():
            owners = career_portraits._ownership(backups, graphics.resolve(), '27')
            moves, empty = inventory(active, inactive, holding, owners)
            if apply:
                for source, dest, scope in moves:
                    check_folder(source, owners, scope)
                    plain(dest.parent).mkdir(parents=True, exist_ok=True)
                    if plain(dest).exists():
                        raise ValueError('卸载备份目标已被占用，请保留现场。')
                    source.rename(dest)
                for directory in empty:
                    cleanup_empty(directory)
                cleanup_empty(inactive)
        if apply and active.is_dir():
            if lock.exists() and list(active.iterdir()) == [lock] and plain(lock).stat().st_size == 0:
                lock.unlink()
            cleanup_empty(active)
    inactive_count = sum(scope is not None for _, _, scope in moves)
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
        parser.exit(1, '头像卸载未完成。请保留头像与备份，检查文件占用、目录归属或手工改动后重试。\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
