"""Preview legacy automatic exports; --apply only runs while the data directory is unlocked."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import stat
import sys

PROJECT = Path(__file__).resolve().parents[2] / 'src'
sys.path.insert(0, str(PROJECT))
from mymod.locking import DataLock

REPORT = Path('local/maintenance/2026-12-01-export-cleanup/preview.json')
EVIDENCE = ('README.md', 'AGENTS.md', 'docs', 'scripts', 'mymod', 'native', 'web', 'tests',
            'local/reports', 'local/fm_native', 'local/photo_trials', 'local/player_briefs',
            'local/experiments', 'local/maintenance')
TEXT = {'.md', '.txt', '.json', '.jsonl', '.log', '.csv', '.cs', '.js', '.cjs', '.ps1', '.py', '.yml'}
HEX_ID = re.compile(r'[0-9a-f]{32}')


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def evidence_ids(project):
    found = set()
    pattern = re.compile(rb'(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])')
    def read(path):
        found.update(m.decode().lower() for m in pattern.findall(os.fsencode(path.name)))
        if (path.parent.parent == project / 'local/maintenance' and re.fullmatch(r'\d{4}-\d{2}-\d{2}-export-cleanup', path.parent.name)
                and re.fullmatch(r'cleanup-\d{6}-\d{6}\.json', path.name)):
            return  # Our own apply plans must not turn remaining eligible IDs into historical evidence.
        if (path.suffix.lower() in TEXT and path != project / REPORT and not linked(path)
                and path.name.lower() not in ('providers.json', 'connection.json')):
            found.update(m.decode().lower() for m in pattern.findall(path.read_bytes()))

    def fail(error):
        raise error

    evidence = list(EVIDENCE)
    if project == PROJECT:
        evidence.extend(('../README.md', '../docs', '../tools/scripts', '../tests'))
    for name in evidence:
        root = project / name
        if not root.exists() or linked(root):
            continue
        if root.is_file():
            read(root)
            continue
        for current, dirs, files in os.walk(root, onerror=fail):
            current = Path(current)
            dirs[:] = [d for d in dirs if d not in ('bin', 'obj', '.git', '__pycache__', 'node_modules', '.vendor')
                       and not linked(current / d)]
            for file in files:
                read(current / file)
    return found


def legacy_files(request):
    texts = {'prompt.txt': request['text'], 'request.json': json.dumps(request, indent=2, ensure_ascii=False) + '\n',
             'attachments.txt': '无需附图，使用 prompt.txt 中的服装说明。'}
    source = request.get('attribute_source') or {}
    if source.get('kind') == 'save_file':
        build = {True: '已识别', False: '未全面验证'}.get(source.get('known_build'), '未知')
        lines = ['足球能力取自本次生涯最近确认的存档。', f"存档内日期　{source.get('save_date') or '未知'}",
                 f"游戏构建　{source.get('build') or '未知'}", f"解析器　fmsave {source.get('parser_version') or '版本未知'}",
                 f"解析器对此构建的状态　{build}"]
    elif source.get('kind') == 'visible_fallback':
        lines = ['足球能力沿用本次资料页的可见读数，侦察区间保留原样。', f"回退原因　{source.get('reason') or '未记录'}"]
    else:
        lines = []
    if lines:
        lines += [f"人物 ID　{source.get('player_id') or '未知'}", f"存档文件　{source.get('save_path') or '未记录'}"]
        texts['sources.txt'] = '\n'.join(lines) + '\n'
    return {name: value.replace('\n', '\r\n').encode('utf-8') for name, value in texts.items()}


def checked_files(folder, request):
    incoming = folder / 'incoming'
    if request.get('references') or incoming.is_symlink() or not incoming.is_dir() or linked(incoming) or any(incoming.iterdir()):
        return None
    expected = legacy_files(request)
    if {p.name for p in folder.iterdir()} != {*expected, 'incoming'}:
        return None
    for name, content in expected.items():
        p = folder / name
        if linked(p) or not p.is_file() or p.stat().st_size != len(content) or p.read_bytes() != content:
            return None
    return expected


def apply_plan(exports, plan, requests):
    now = datetime.now()
    directory = exports.parent / 'maintenance' / f'{now:%Y-%m-%d}-export-cleanup'
    if directory.resolve() != directory:
        raise ValueError('清理记录目录存在链接，已停止。')
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'cleanup-{now:%H%M%S-%f}.json'
    path.touch(exist_ok=False)
    journal = {'plan': plan, 'removed': [], 'in_progress': None, 'error': None}

    def save():
        temporary = path.with_suffix('.tmp')
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(journal, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)

    save()
    try:
        for uid in plan:
            d = exports / uid
            journal['in_progress'] = {'id': uid, 'removed_bytes': 0}
            save()
            if linked(d) or d.resolve(strict=True).parent != exports or (files := checked_files(d, requests[uid])) is None:
                raise RuntimeError('清理期间检测到目录或文件改变，已停止。')
            (d / 'incoming').rmdir()
            for name, content in files.items():
                p = d / name
                if linked(d) or linked(p) or p.read_bytes() != content:
                    raise RuntimeError('清理期间检测到目录或文件改变，已停止。')
                p.unlink()
                journal['in_progress']['removed_bytes'] += len(content)
            d.rmdir()
            journal['removed'].append(uid)
            journal['in_progress'] = None
            save()
    except BaseException as exc:
        journal['error'] = type(exc).__name__ + (f' (errno={exc.errno})' if isinstance(exc, OSError) else '')
        save()
        raise
    return str(path)


def cleanup(project, apply=False):
    project = Path(project).resolve(strict=True)
    local = project / 'local'
    exports = local / 'exports'
    result = {'mode': 'apply' if apply else 'preview', 'eligible': {}, 'retained': {}, 'bytes': 0}
    if not os.path.lexists(local):
        return result
    if linked(local):
        raise ValueError('旧导出根目录存在链接，已停止。')
    if not os.path.lexists(exports):
        return result
    if linked(exports) or exports.resolve(strict=True) != exports:
        raise ValueError('旧导出根目录存在链接，已停止。')
    lock = DataLock(local) if apply else None
    try:
        state = json.loads((local / 'state.json').read_text('utf-8'))
        requests = {r['id']: r for r in state['requests']}
        keep = evidence_ids(project) | {c['request_id'] for c in state['candidates'] if c.get('request_id')}
        jobs = local / 'generation_jobs'
        if jobs.is_dir():
            keep.update(p.name for p in jobs.iterdir())
        for d in sorted(exports.iterdir()):
            if (not HEX_ID.fullmatch(d.name) or linked(d) or not d.is_dir() or d.resolve(strict=True).parent != exports
                    or d.name not in requests):
                reason = '非标准目录或无对应请求'
            elif d.name in keep:
                reason = '证据、候选或任务关联'
            elif (files := checked_files(d, requests[d.name])) is None:
                reason = '含图片、回图、非标准文件、缺件或内容有变化'
            else:
                size = sum(map(len, files.values()))
                result['eligible'][d.name] = size
                result['bytes'] += size
                continue
            result['retained'][d.name] = reason
        if apply:
            result['report'] = apply_plan(exports, result['eligible'], requests)
        return result
    finally:
        if lock:
            lock.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', action='store_true', help='保存只读预览报告')
    args = parser.parse_args()
    if args.apply and args.report:
        parser.error('--report 只用于预览。')
    try:
        result = cleanup(PROJECT, args.apply)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f'{exc}\n')
    if args.report:
        target = PROJECT / REPORT
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"{'已清理' if args.apply else '预计可清理'} {len(result['eligible'])} 个目录，"
          f"{result['bytes']:,} 字节，保留 {len(result['retained'])} 项。")
    if result.get('report'):
        print(result['report'])
