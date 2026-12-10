"""One loaded FM career; save parsing runs once per load, outside the Store lock."""

from concurrent.futures import Future, ThreadPoolExecutor
import json
from pathlib import Path
import re
import time
import traceback
import xml.etree.ElementTree as ET

from . import fm
from .career_portraits import switch_career_portraits
from .careers import confirmed_witness
from .fm import game_major
from .saved_attributes import (attribute_index, can_preload, file_fingerprint, index_players,
                               lookup_attributes, read_attribute_index, visible_fallback)
from .store import timestamp, write_json


def _probe_load(path, ids, snapshots):
    from .careers import probe_career
    before = file_fingerprint(path)
    rows = None

    def collect(players):
        nonlocal rows
        try:
            rows = index_players(players)
        except Exception:
            # Optional attributes must not invalidate independently verified witnesses.
            traceback.print_exc()

    probe = probe_career(path, ids, known_snapshot_ids=snapshots, on_players=collect)
    if file_fingerprint(path) != before:
        raise ValueError('识别期间存档已变化，请重新载入。')
    return probe, rows


def _preload(path, snapshot):
    try:
        return read_attribute_index(path, snapshot)
    except Exception:
        # Do not retain the parser traceback and its player table. Retry on demand.
        return None


def _rotation_family(path):
    stem = re.sub(r' \(v[0-9]{2,}\)$', '', path.stem, flags=re.I)
    family = re.compile(re.escape(stem) + r'(?: \(v[0-9]{2,}\))?\.fm', re.I)
    try:
        return sorted(p for p in path.parent.iterdir() if family.fullmatch(p.name)
                      and not p.is_symlink() and p.is_file())
    except OSError:
        return []


def _stamp(path):
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns // 100 + 621355968000000000  # .NET UTC ticks since 0001-01-01


def _stamped_output(path, expected):
    """Only follow the exact version observed by FM, even if it is now in an older slot."""
    from .careers import probe_career
    deadline = time.monotonic() + 1.2
    while True:
        matches = [p for p in _rotation_family(path) if _stamp(p) == expected]
        if len(matches) == 1:
            actual = matches[0]
            try:
                probe = probe_career(actual)
            except Exception:
                pass  # FM may still be writing or moving this version.
            else:
                if [p for p in _rotation_family(path) if _stamp(p) == expected] == matches:
                    return actual, probe
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('未能从本次轮换文件中唯一读回游戏报告的保存版本，未登记。')
        time.sleep(min(0.1, remaining))


def _rotation_probes(path, witness_ids, known_snapshots, *, snapshot_path=None):
    from .careers import probe_career
    slots = []
    for sibling in _rotation_family(path):
        if sibling == path or sibling == snapshot_path:
            continue
        try:
            stamp = _stamp(sibling)
            if stamp is not None:
                probe = probe_career(sibling, witness_ids, known_snapshot_ids=known_snapshots)
                if _stamp(sibling) == stamp:
                    slots.append((str(sibling), probe))
        except Exception:
            # A partially rotated or unreadable optional file does not invalidate the successful save.
            continue
    return slots


def registered_paths(record):
    """Keep every observed load/save path; a snapshot ID alone is not a file location."""
    paths = [*record.get('observed_paths', []), record.get('last_loaded', {}).get('save_path')]
    paths.extend(event.get('save_path') for event in record.get('saved_events', {}).values())
    return sorted({str(path) for path in paths if path})


class CareerRuntime:
    def __init__(self, store, preference=None):
        self.store = store
        self.preference = preference
        self.graphics = None
        self.graphics_major = None
        self.path = store.root / 'careers.json'
        self.records = json.loads(self.path.read_text('utf-8')) if self.path.exists() else []
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='fm-career')
        self.reader = ThreadPoolExecutor(max_workers=1, thread_name_prefix='fm-attributes')
        self.current = None
        self.future = None
        self.attribute_future = None
        self.read_revision = 0

    def _clear_attributes(self):
        self.read_revision += 1
        if self.attribute_future is not None:
            self.attribute_future.cancel()
            self.attribute_future = None

    def _settings(self, major):
        settings = json.loads((self.store.root / 'native-settings.json').read_text('utf-8-sig'))
        if not settings.get('enabled'):
            raise ValueError('本机头像目录尚未启用。')
        if major == '27' and self.preference is not None:
            try:
                xml = ET.parse(self.preference)
            except FileNotFoundError:
                pass  # FM does not create this file until the location is changed.
            except (ET.ParseError, LookupError) as error:
                raise ValueError('无法读取 FM 用户目录，请在游戏偏好设置中重新确认。') from error
            else:
                values = xml.findall("./string[@id='value']")
                if xml.getroot().tag != 'record' or len(values) != 1 or not values[0].get('value'):
                    raise ValueError('FM 用户目录设置无效，请在游戏偏好设置中重新确认。')
                root = Path(values[0].get('value'))
                return fm.validate_graphics(root / 'graphics', major, custom=True)
        return fm.validate_graphics(settings['graphics_dir'], major)

    def _switch(self, context, aliases=()):
        current = self.current
        if self.graphics is None:
            return
        result = switch_career_portraits(self.graphics, self.store.root / 'backups',
                                        game_version=current['game_version'], career_key=context,
                                        legacy_contexts=aliases)
        current['refresh'].update({uid: False for uid in result['deactivated']})
        current['refresh'].update({uid: True for uid in result['activated']})

    def begin(self, session_id, load_id, version):
        with self.store.lock:
            if self.current and (session_id, load_id) == self._token():
                return self._result()
            if self.future:
                self.future.cancel()
            self.future = None
            self._clear_attributes()
            previous = self.graphics
            self.graphics = None
            pending = dict(self.current['refresh']) if self.current and self.current['status'] != 'ready' else {}
            self.current = {'session_id': session_id, 'load_id': load_id, 'game_version': version,
                            'status': 'loading', 'message': '正在识别当前生涯…', 'refresh': {}}
            try:
                self.graphics_major = game_major(version)
                self.graphics = self._settings(self.graphics_major)
                if self.graphics == previous:
                    self.current['refresh'] = pending
                self._switch(None)
            except (OSError, ValueError) as error:
                self.current.update(status='error', message=str(error))
            return self._result()

    def _token(self):
        return self.current['session_id'], self.current['load_id']

    def _require_load(self, session_id, load_id):
        if not self.current or (session_id, load_id) != self._token():
            raise ValueError('当前载入记录已失效，请等待游戏重新绑定生涯。')

    def _legacy_witnesses(self):
        contexts = {}
        for player in self.store.data['players']:
            witness = confirmed_witness(player)
            if witness and game_major(player['game_version']) == game_major(self.current['game_version']):
                contexts.setdefault(player['save_context'], {})[witness[0]] = witness[1]
        return contexts

    def verify_reload(self, session_id, load_id, save_path, load_name):
        from .careers import matches_loaded_world
        path = Path(save_path)
        with self.store.lock:
            self._require_load(session_id, load_id)
            if (self.current['status'] != 'loading' or not path.is_absolute() or path.name != load_name
                    or path.suffix.lower() != '.fm' or not any(
                        path == Path(p) for record in self.records for p in registered_paths(record))):
                return False
        matches = matches_loaded_world(path)
        with self.store.lock:
            return matches and self._token() == (session_id, load_id) and self.current['status'] == 'loading'

    def resolve(self, session_id, load_id, save_path, load_name):
        with self.store.lock:
            self._require_load(session_id, load_id)
            if self.current['status'] != 'loading':
                return self._result()
            path = Path(save_path)
            # load_name is captured from StartLoadingSave; the path is read only
            # after the game's completed load and must name that same file.
            if not path.is_absolute() or path.suffix.lower() != '.fm' or path.name != Path(load_name).name:
                raise ValueError('实际载入事件与存档路径不一致，未绑定生涯。')
            legacy = self._legacy_witnesses()
            ids = set(uid for group in legacy.values() for uid in group)
            for record in self.records:
                ids.update(record['witnesses'])
            self.current.update(status='resolving', save_path=str(path), legacy=legacy)
            snapshots = {snapshot for record in self.records for snapshot in record['snapshot_ids']}
            self.future = self.executor.submit(_probe_load, path, ids, snapshots)
            return self._result()

    def status(self, session_id, load_id):
        with self.store.lock:
            if not self.current or (session_id, load_id) != self._token():
                return {'status': 'unrecognized', 'reason': 'unknown_load', 'message': '请自动重发本次实际载入记录。', 'restart_required': True}
            if self.future and self.future.done():
                future, self.future = self.future, None
                try:
                    self._finish(*future.result())
                except Exception as error:
                    traceback.print_exc()
                    self.current.update(status='error', message='生涯读取失败：' + str(error))
            return self._result()

    def _finish(self, probe, rows):
        from .careers import resolve_career
        resolved = resolve_career(probe, self.records, self.current.pop('legacy'))
        if resolved['status'] == 'ambiguous' or not resolved['career_id']:
            self.current.update(status='unrecognized', reason='ambiguous', message='生涯证据存在冲突，暂不写入头像。')
            return
        record = {**resolved['record'], 'last_loaded': {key: probe.get(key) for key in
            ('save_path', 'save_date', 'build', 'known_build', 'identity_evidence')}}
        record['observed_paths'] = sorted(set(registered_paths(resolved['record'])) | {self.current['save_path']})
        record['last_seen'] = timestamp()
        aliases = resolved['legacy_contexts']
        # Keep old player/request/kit keys intact. Only evidence can attach an alias.
        context = aliases[0] if len(aliases) == 1 else record['id']
        records = [r for r in self.records if r['id'] != record['id']] + [record]
        write_json(self.path, records)
        self.records = records
        self._switch(record['id'], aliases)
        self.current.update(career_id=record['id'], save_context=context,
                            snapshot_id=probe['snapshot_id'],
                            recognition=resolved['status'], status='refreshing' if self.current['refresh'] else 'ready',
                            message='已自动识别当前生涯。')
        if rows is not None:
            self.attribute_future = Future()
            self.attribute_future.set_result(attribute_index(rows, probe))
        elif can_preload():
            self.attribute_future = self.reader.submit(_preload, self.current['save_path'], probe['snapshot_id'])

    def saved(self, session_id, load_id, career_id, parent_snapshot_id, save_path, save_id, scan_rotations=False,
              output_length=None, output_written_ticks=None):
        """Attach an output observed at FM's successful save callback, never by filename."""
        path = Path(save_path)
        if not path.is_absolute() or path.suffix.lower() != '.fm':
            raise ValueError('保存事件没有提供本地存档的绝对路径。')

        def source_record():
            if self.current:
                self._require_load(session_id, load_id)
                if self.current.get('career_id') != career_id:
                    raise ValueError('保存事件所属生涯与当前游戏不符。')
            record = next((r for r in self.records if r['id'] == career_id), None)
            if not record or parent_snapshot_id not in record['snapshot_ids']:
                raise ValueError('尚未确认此次保存的原始生涯，未合并存档。')
            return record

        with self.store.lock:
            record = source_record()
            if receipt := record.get('saved_events', {}).get(save_id):
                return self._saved_result(career_id, receipt)
            loaded = self.current
            if scan_rotations:
                known = {s for r in self.records for s in r['snapshot_ids']}
                witness_ids = set()
                if len(set(record['witnesses'].values())) >= 3:
                    witness_ids = {uid for r in self.records if r['game_version'] == record['game_version']
                                   for uid in r['witnesses']}
        from .careers import probe_career, resolve_career
        stamped = output_length is not None
        if stamped:
            actual, probe = _stamped_output(path, (output_length, output_written_ticks))
        else:
            actual, probe = path, probe_career(path)
        snapshot = probe['snapshot_id']
        slots = _rotation_probes(path, witness_ids, known | {snapshot}, snapshot_path=actual) if scan_rotations else []
        # Reading witnesses in another slot can outlast another automatic save.
        if stamped and _stamp(actual) != (output_length, output_written_ticks):
            actual, verified = _stamped_output(path, (output_length, output_written_ticks))
            if verified['snapshot_id'] != snapshot:
                raise ValueError('轮换过程中的存档版本不一致，未登记。')
        with self.store.lock:
            if loaded is not None and self.current is not loaded:
                raise ValueError('当前载入记录已失效，未登记保存输出。')
            record = source_record()
            if receipt := record.get('saved_events', {}).get(save_id):
                return self._saved_result(career_id, receipt)
            if (probe['game_version'] != record['game_version'] or
                    any(snapshot in r['snapshot_ids'] for r in self.records if r['id'] != career_id)):
                raise ValueError('保存输出已属于另一个生涯，未自动合并。')
            event = {'id': save_id, 'parent_snapshot_id': parent_snapshot_id, 'snapshot_id': snapshot,
                     'save_path': str(path), 'save_date': probe.get('save_date'),
                     'source': 'FM successful save event'}
            if stamped:
                event.update(snapshot_path=str(actual), output_length=output_length, output_written_ticks=output_written_ticks)
            snapshots = list(dict.fromkeys([*record['snapshot_ids'], snapshot]))
            paths = set(registered_paths(record)) | {str(path), str(actual)}
            if scan_rotations:
                records = [{**r, 'snapshot_ids': snapshots} if r['id'] == career_id else r for r in self.records]
                accepted = [str(actual)] if actual != path else []
                for slot_path, slot in slots:
                    if slot_path == str(actual):
                        continue
                    if slot['game_version'] == record['game_version'] and resolve_career(slot, records)['career_id'] == career_id:
                        accepted.append(slot_path)
                        if slot['snapshot_id'] not in snapshots:
                            snapshots.append(slot['snapshot_id'])
                event['rotation_paths'] = accepted
                paths.update(accepted)
            updated = {**record, 'snapshot_ids': snapshots,
                       'saved_events': {**record.get('saved_events', {}), save_id: event},
                       'observed_paths': sorted(paths),
                       'last_seen': timestamp()}
            records = [updated if r['id'] == career_id else r for r in self.records]
            write_json(self.path, records)
            self.records = records
            # A new save can change player data without changing the identifying members.
            self._clear_attributes()
            if self.current:
                self.current.update(snapshot_id=snapshot, save_path=str(actual))
            return self._saved_result(career_id, event)

    @staticmethod
    def _saved_result(career_id, event):
        return {'status': 'saved', 'career_id': career_id, 'snapshot_id': event['snapshot_id'],
                'save_id': event['id'], 'save_path': event['save_path'], 'message': '已记录本次生涯保存。',
                **({'snapshot_path': event['snapshot_path']} if 'snapshot_path' in event else {}),
                **({'rotation_paths': list(event['rotation_paths'])} if 'rotation_paths' in event else {})}

    def refreshed(self, session_id, load_id, succeeded, message):
        with self.store.lock:
            self._require_load(session_id, load_id)
            if self.current['status'] != 'refreshing':
                raise ValueError('当前生涯没有等待中的头像刷新。')
            self.current.update(status='ready' if succeeded else 'error',
                                message='已自动识别当前生涯。' if succeeded else '头像切换尚未刷新：' + message[:500])
            return self._result()

    def require_ready(self, session_id, load_id, context=None):
        with self.store.lock:
            self._require_load(session_id, load_id)
            if self.current['status'] != 'ready':
                raise ValueError(self.current['message'])
            selected = self.current['save_context']
            if context is not None and context != selected:
                raise ValueError('面板所属生涯已经变化，请重新打开。')
            return selected

    def cached_profile(self, player_id, date_of_birth=None):
        """Opening a panel must never start or wait for a roster read."""
        with self.store.lock:
            task = self.attribute_future
            if not task or not task.done() or task.cancelled() or task.exception() or task.result() is None:
                return None
            source = {'player_id': str(player_id).removeprefix('r-')}
            return lookup_attributes(task.result(), source, date_of_birth).get('profile')

    def player_attributes(self, session_id, load_id, player_id, date_of_birth=None):
        uid = str(player_id).removeprefix('r-')

        def current_token():
            self.require_ready(session_id, load_id)
            return (session_id, load_id, self.current['career_id'], self.current['snapshot_id'],
                    self.current['save_path'], self.read_revision)

        with self.store.lock:
            token = current_token()
            _, _, career, snapshot, path, revision = token
            task = self.attribute_future
            if task is None or (task.done() and task.exception() is None and task.result() is None):
                task = self.attribute_future = self.reader.submit(read_attribute_index, path, snapshot)
        # The backend can bind another view or observe a new save while the table loads.
        try:
            index = task.result()
            error = None if index is not None else '存档预读失败，请重新准备描述。'
        except Exception as exc:
            error = '存档属性读取失败：' + str(exc)[:240]
        with self.store.lock:
            if current_token() != token:
                raise ValueError('读取属性期间游戏存档已变化，请重新准备描述。')
            source = {'career_id': career, 'snapshot_id': snapshot, 'save_path': path, 'player_id': uid,
                      'read_revision': revision}
            if error:
                if self.attribute_future is task:
                    self.attribute_future = None
                return visible_fallback(source, error)
            return lookup_attributes(index, source, date_of_birth)

    def observe_player(self, player):
        """A confirmed current-game newgen can strengthen later save recognition."""
        witness = confirmed_witness(player)
        if not witness:
            return
        with self.store.lock:
            record = next(r for r in self.records if r['id'] == self.current['career_id'])
            uid, birthday = witness
            if record['witnesses'].get(uid) == birthday:
                return
            updated = {**record, 'witnesses': {**record['witnesses'], uid: birthday}}
            records = [updated if r['id'] == record['id'] else r for r in self.records]
            write_json(self.path, records)
            self.records = records

    def end(self, session_id):
        with self.store.lock:
            if self.current and self.current['session_id'] == session_id:
                self.current.update(status='loading', message='游戏会话已结束。')
                try:
                    self._switch(None)
                finally:
                    if self.future:
                        self.future.cancel()
                    self.future = None
                    self._clear_attributes()
                    self.current = None

    def _result(self):
        result = {k: v for k, v in self.current.items() if k not in ('legacy', 'refresh')}
        if self.graphics is not None:
            result['graphics_dir'] = str(self.graphics)
        result['refresh_targets'] = [{'player_id': uid, 'active': active} for uid, active in self.current['refresh'].items()]
        return result

    def close(self):
        self._clear_attributes()
        self.reader.shutdown(wait=False, cancel_futures=True)
        self.executor.shutdown(wait=False, cancel_futures=True)
