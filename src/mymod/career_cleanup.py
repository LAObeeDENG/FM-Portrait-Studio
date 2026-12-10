"""Offer cleanup for missing careers; removing files always requires an explicit decision."""

import json
from pathlib import Path
import re

from . import career_portraits, fm
from .career_runtime import registered_paths
from .store import timestamp


class CareerCleanup:
    def __init__(self, store, careers, jobs):
        self.store, self.careers, self.jobs = store, careers, jobs
        # Only resume work already confirmed by the player, never infer consent from missing saves.
        for career_id, receipt in store.data.get('career_photo_cleanup', {}).items():
            if receipt['status'] == 'pending':
                try:
                    with jobs.lock, store.lock:
                        record = self._record(career_id)
                        if receipt.get('seen') != record.get('last_seen'):
                            continue
                        self._eligible(record, self._keys(record))
                        self._finish(career_id, receipt)
                except (OSError, ValueError) as error:
                    print(f'生涯照片清理等待重试：{error}', flush=True)

    def _record(self, career_id):
        record = next((r for r in self.careers.records if r['id'] == career_id), None)
        if record is None:
            raise ValueError('未登记此生涯，未清理照片。')
        return record

    @staticmethod
    def _missing(record):
        paths = registered_paths(record)
        if not paths:
            return False
        for name in paths:
            path = Path(name)
            if not path.is_absolute() or path.suffix.lower() != '.fm' or not Path(path.anchor).is_dir():
                return False
            try:
                path.stat()
            except FileNotFoundError:
                # A disconnected sync folder can disappear while its drive still exists.
                try:
                    if path.parent.is_dir():
                        continue
                except OSError:
                    return False
            except OSError:
                return False
            return False
        return True

    def _keys(self, record):
        contexts = {record['id'], *record['legacy_contexts']}
        major = fm.game_major(record['game_version'])
        return {p['key'] for p in self.store.data['players']
                if p['save_context'] in contexts and fm.game_major(p['game_version']) == major}

    def _eligible(self, record, keys):
        if self.careers.current and self.careers.current.get('career_id') == record['id']:
            raise ValueError('此生涯仍在游戏中使用，不能清理照片。')
        if not self._missing(record):
            raise ValueError('仍找到此生涯的存档，或存档位置暂不可访问，未清理照片。')
        if any(job['player_key'] in keys and job['status'] not in ('completed', 'failed', 'uncertain')
               for job in self.jobs.jobs.values()):
            raise ValueError('此生涯还有未结束的图片任务，暂不能清理照片。')

    def _graphics(self):
        if self.careers.graphics is not None:
            return self.careers.graphics, self.careers.graphics_major
        if self.careers.preference is not None:
            # No successful load yet. Never guess a target after a preference error.
            return None, None
        settings = self.store.root / 'native-settings.json'
        if not settings.is_file():
            return None, None
        graphics = Path(json.loads(settings.read_text('utf-8-sig'))['graphics_dir'])
        major = fm.game_major(graphics.parent.name)
        return fm.validate_graphics(graphics, major), major

    def prune_empty_folders(self):
        """FM needs the empty UID folders for refresh until its process has exited."""
        graphics, major = self._graphics()
        if graphics is None:
            return
        active = graphics / fm.PACK
        inactive = graphics.parent / 'MymodPortraits-Inactive'
        if not active.is_dir() or active.resolve() != active or inactive.resolve() != inactive:
            return
        with self.store.lock, fm._locked(active):
            owners = career_portraits._ownership(self.store.root / 'backups', graphics, major)
            scopes = set()
            for (uid, _), (context, _, _) in owners.items():
                scope = inactive / career_portraits._scope(context)
                if not fm._linked(scope):
                    scopes.add(scope)
                    self._remove_empty(scope / uid)
                self._remove_empty(active / uid)
            for scope in scopes:
                self._remove_empty(scope)

    @staticmethod
    def _remove_empty(folder):
        try:
            if not fm._linked(folder) and folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        except OSError:
            pass  # A busy or repopulated folder can wait for the next exit.

    def _file(self, entry, game_root=None):
        """Resolve only owned image locations, including persisted retry plans."""
        area, relative = (entry['area'], entry['path']) if isinstance(entry, dict) else entry
        if area == 'local':
            root = self.store.root
            allowed = (r'candidates/[a-f0-9]{32}/(?:original\.bin|portrait\.png)|'
                       r'(?:team_kits|original_portraits)/[a-f0-9]{32}\.png|'
                       r'backups/\d{8}-\d{6}-[a-f0-9]{32}/(?:portrait(?:-[a-f0-9]{16})?\.png|config\.xml)')
        elif area == 'game':
            if not game_root:
                raise ValueError('找不到原游戏头像目录，照片清理仍待完成。')
            root = Path(game_root)
            if not root.is_absolute():
                raise ValueError('原游戏头像目录无效，已停止清理。')
            allowed = (r'(?:graphics/MymodPortraits|MymodPortraits-Inactive/[a-f0-9]{32})/'
                       r'(?:r-)?[1-9][0-9]{0,18}/(?:portrait(?:-[a-f0-9]{16})?\.png|config\.xml)')
        else:
            raise ValueError('照片清理位置无效。')
        path = root / relative
        if not re.fullmatch(allowed, relative) or path.resolve() != path.absolute():
            raise ValueError('照片位置含链接或不属于本工具，已保留。')
        return path

    def _plan(self, record, keys):
        data, root = self.store.data, self.store.root
        contexts = {record['id'], *record['legacy_contexts']}
        major = fm.game_major(record['game_version'])
        candidates = [c for c in data['candidates'] if c['player_key'] in keys]
        candidate_ids = {c['id'] for c in candidates}
        candidate_ids.update(cid for cid, c in data.get('deleted_candidates', {}).items() if c['player_key'] in keys)
        entries = {('local', f'candidates/{cid}/{name}') for cid in candidate_ids
                   for name in ('original.bin', 'portrait.png')}
        requests = [r for r in data['requests'] if r['player_key'] in keys]
        for request in requests:
            kit_path = (request.get('kit_selection') or {}).get('image_path')
            if kit_path:
                entries.add(('local', kit_path))
            for ref in request.get('references', []):
                if ref['path'].startswith(('team_kits/', 'original_portraits/')):
                    entries.add(('local', ref['path']))
        for key, original in data.get('original_portraits', {}).items():
            if key in keys:
                entries.add(('local', original['path']))
        kits = [kit for kit in data.get('team_kits', [])
                if kit['save_context'] in contexts and fm.game_major(kit['game_version']) == major]
        entries.update(('local', kit['image_path']) for kit in kits if kit.get('image_path'))
        paths = {name for area, name in entries if area == 'local'}
        if (any(k not in keys and original['path'] in paths
                for k, original in data.get('original_portraits', {}).items()) or
                any(kit not in kits and kit.get('image_path') in paths for kit in data.get('team_kits', []))):
            raise ValueError('其他生涯仍在使用这些素材，未清理。')
        image_urls = {f'/images/{cid}.png' for cid in candidate_ids}
        for request in data['requests']:
            if request['player_key'] not in keys and (
                    any(ref['path'] in paths for ref in request.get('references', [])) or
                    request.get('reference_url') in image_urls):
                raise ValueError('其他生涯仍在使用这些照片作为参考，未清理。')

        graphics, active_major = self._graphics()
        roots = {Path(a['graphics_dir']) for key in keys for a in self.store.applications(key)}
        if graphics is not None and active_major == major:
            roots.add(graphics)
        files, total = [], 0
        registered = fm.registered_graphics(root) if roots else []
        for directory in sorted(roots):
            if not (directory / fm.PACK).exists() and not (directory.parent / 'MymodPortraits-Inactive').exists():
                if not directory.parent.is_dir():
                    raise ValueError('原头像目录暂不可用，保留此生涯的照片。')
                continue
            fm.validate_graphics(directory, major, custom=directory in registered)
            owners = career_portraits._ownership(root / 'backups', directory.resolve(), major)
            folders = []
            managed = directory / fm.PACK
            if managed.exists():
                folders.extend(p for p in managed.iterdir() if re.fullmatch(r'(?:r-)?[1-9][0-9]{0,18}', p.name))
            for context in contexts:
                parked = directory.parent / 'MymodPortraits-Inactive' / career_portraits._scope(context)
                if parked.exists():
                    folders.extend(parked.iterdir())
            for folder in folders:
                owner = career_portraits._pack_owner(folder, owners)
                if owner and owner[0] in contexts:
                    career_portraits._verify_files(folder, owner)
                    for path in folder.iterdir():
                        relative = path.relative_to(directory.parent).as_posix()
                        content = self._file(('game', relative), directory.parent).read_bytes()
                        total += len(content)
                        files.append({'area': 'game', 'path': relative, 'game_root': str(directory.parent),
                                      'sha256': fm._digest(content)})

        for folder in (root / 'backups').glob('*'):
            if not re.fullmatch(r'\d{8}-\d{6}-[a-f0-9]{32}', folder.name):
                continue
            manifest = folder / 'manifest.json'
            if not manifest.is_file() or manifest.resolve() != manifest.absolute():
                continue
            backup = json.loads(manifest.read_text('utf-8'))
            identity = backup.get('identity', {})
            if identity.get('save_context') not in contexts or identity.get('game_major') != major:
                continue
            for name, digest in backup['before'].items():
                if digest is not None:
                    entry = ('local', (folder / name).relative_to(root).as_posix())
                    path = self._file(entry)
                    if path.is_file():
                        if fm._digest(path.read_bytes()) != digest:
                            raise ValueError('头像备份被修改，已保留照片。')
                        entries.add(entry)
        for entry in sorted(entries):
            path = self._file(entry)
            if path.is_file():
                content = path.read_bytes()
                total += len(content)
                files.append({'area': entry[0], 'path': entry[1], 'sha256': fm._digest(content)})
        return {'files': files, 'candidate_count': len(candidates), 'bytes': total,
                'game_root': str(graphics.parent) if graphics else None, 'game_major': major}

    def pending(self):
        items = []
        with self.jobs.lock, self.store.lock:
            receipts = self.store.data.get('career_photo_cleanup', {})
            for record in self.careers.records:
                receipt = receipts.get(record['id'], {})
                if receipt.get('status') in ('kept', 'deleted') and receipt.get('seen') == record.get('last_seen'):
                    continue
                keys = self._keys(record)
                # A career can be registered without the player ever opening the portrait tool.
                if not keys and not receipt and not any(
                    kit['save_context'] in (record['id'], *record['legacy_contexts'])
                    for kit in self.store.data.get('team_kits', [])
                ):
                    continue
                try:
                    self._eligible(record, keys)
                    plan = receipt if (receipt.get('status') == 'pending' and
                                       receipt.get('seen') == record.get('last_seen')) else self._plan(record, keys)
                except (OSError, ValueError):
                    continue
                if plan['files']:
                    paths = registered_paths(record)
                    name = record.get('last_loaded', {}).get('save_path') or paths[-1]
                    items.append({'career_id': record['id'], 'label': Path(name).stem,
                                  'candidate_count': plan['candidate_count'], 'bytes': plan['bytes']})
        return {'items': items}

    def _save_receipt(self, career_id, receipt, **changes):
        data = self.store.data
        self.store._commit({**data, **changes, 'career_photo_cleanup': {
            **data.get('career_photo_cleanup', {}), career_id: receipt}})

    def decide(self, career_id, action):
        if action not in ('keep', 'delete'):
            raise ValueError('请选择保留或清理照片。')
        with self.jobs.lock, self.store.lock:
            record = self._record(career_id)
            receipt = self.store.data.get('career_photo_cleanup', {}).get(career_id, {})
            if action == 'keep':
                # Keeping after an interrupted cleanup stops further unlink work.
                # Files already removed cannot be restored; retain the remaining plan.
                self._save_receipt(career_id, {**receipt, 'status': 'kept', 'seen': record.get('last_seen')})
                return {'status': 'kept', 'career_id': career_id}
            if receipt.get('status') == 'deleted' and receipt.get('seen') == record.get('last_seen'):
                return {'status': 'deleted', 'career_id': career_id}
            keys = self._keys(record)
            self._eligible(record, keys)
            if receipt.get('status') != 'pending' or receipt.get('seen') != record.get('last_seen'):
                if receipt.get('files'):
                    self._checked_paths(receipt)
                plan = self._plan(record, keys)
                data = self.store.data
                deleted = dict(data.get('deleted_candidates', {}))
                for candidate in data['candidates']:
                    if candidate['player_key'] in keys:
                        deleted[candidate['id']] = {**{k: candidate[k] for k in
                            ('player_key', 'request_id', 'original_sha256', 'generation_job_id') if k in candidate},
                            'deleted_at': timestamp()}
                contexts = {record['id'], *record['legacy_contexts']}
                major = fm.game_major(record['game_version'])
                receipt = {**plan, 'status': 'pending', 'seen': record.get('last_seen')}
                changes = {field: {k: v for k, v in data.get(field, {}).items() if k not in keys}
                           for field in ('accepted', 'game_applied', 'other_applications', 'original_portraits')}
                changes['team_kits'] = [kit for kit in data.get('team_kits', []) if not (
                    kit['save_context'] in contexts and fm.game_major(kit['game_version']) == major)]
                self._save_receipt(career_id, receipt, **changes, deleted_candidates=deleted,
                                   candidates=[c for c in data['candidates'] if c['player_key'] not in keys])
            self._finish(career_id, receipt)
            return {'status': 'deleted', 'career_id': career_id, 'bytes': receipt['bytes']}

    def _checked_paths(self, receipt):
        roots = {entry.get('game_root', receipt['game_root']) for entry in receipt['files'] if entry['area'] == 'game'}
        if roots:
            custom = fm.registered_graphics(self.store.root)
            for root in roots:
                if not root:
                    raise ValueError('找不到原游戏头像目录，照片清理仍待完成。')
                directory = Path(root) / 'graphics'
                fm.validate_graphics(directory, receipt.get('game_major', '27'), custom=directory in custom)
        paths = [self._file(entry, entry.get('game_root', receipt['game_root'])) for entry in receipt['files']]
        # A game UID may have been reused since an interrupted cleanup. Check the
        # entire confirmed set before resuming; never follow a new graphics setting.
        for entry, path in zip(receipt['files'], paths):
            if path.exists() and fm._digest(path.read_bytes()) != entry['sha256']:
                raise ValueError('待清理照片已被替换，已停止删除并保留现场。')
        return paths

    def _finish(self, career_id, receipt):
        # A durable, explicitly confirmed plan makes interrupted unlink operations retryable.
        paths = self._checked_paths(receipt)
        try:
            for path in paths:
                path.unlink(missing_ok=True)
            for folder in {p.parent for p in paths if p.parent.parent == self.store.root / 'candidates'}:
                self.store.finish_candidate_folder(folder)
            for parent in {path.parent for entry, path in zip(receipt['files'], paths)
                           if entry['area'] == 'game' and entry['path'].startswith('MymodPortraits-Inactive/')}:
                if parent.is_dir() and not any(parent.iterdir()):
                    parent.rmdir()
            self._save_receipt(career_id, {k: v for k, v in {**receipt, 'status': 'deleted'}.items() if k != 'files'})
        except OSError as error:
            raise OSError('清理未完成，部分照片可能已移除。可重试清理；选择保留只会保留剩余文件。') from error
