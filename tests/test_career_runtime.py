"""Exercise save-load and panel lifetimes with a real temporary Store."""

from io import BytesIO
import json
from pathlib import Path
from shutil import copy2
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from mymod.career_runtime import CareerRuntime
from mymod.native_bridge import NativeBridge
from mymod.saved_attributes import index_players
from mymod.store import Store


class CareerRuntimeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / 'local')
        self.graphics = self.root / 'Football Manager 27' / 'graphics'
        self.graphics.mkdir(parents=True)
        (self.store.root / 'native-settings.json').write_text(
            json.dumps({'enabled': True, 'graphics_dir': str(self.graphics)}), encoding='utf-8')
        self.runtime = CareerRuntime(self.store)
        self.addCleanup(self.runtime.close)
        self.bridge = NativeBridge(self.store, self.runtime)
        self.switch = self.enterContext(patch('mymod.career_runtime.switch_career_portraits',
                                              return_value={'changed': False, 'activated': [], 'deactivated': []}))
        self.probe = self.enterContext(patch('mymod.careers.probe_career'))
        self.read = self.enterContext(patch('mymod.career_runtime.read_attribute_index', return_value=(index_players([]), {})))
        self.enterContext(patch('mymod.career_runtime.can_preload', return_value=True))

    def career(self, action, load, **body):
        return self.bridge.career(action, {'session_id': 'session', 'load_id': load, **body})

    def start_probe(self, load):
        self.career('begin', load, game_version='FM27')
        path = self.root / (load + '.fm')
        path.touch()
        self.career('resolve', load, save_path=str(path), load_name=path.name)
        return self.runtime.future

    def recognize(self, load, witnesses=None):
        self.probe.return_value = {'snapshot_id': load, 'game_version': 'FM27', 'witnesses': witnesses or {}}
        self.start_probe(load).result(timeout=5)
        return self.career('status', load)

    def open_player(self, load, uid='101'):
        return self.bridge.context({'view_id': 'view-' + load, 'session_id': 'session', 'load_id': load,
                                    'game_version': 'FM27', 'name': '球员' + uid, 'player_id': uid})

    def test_ready_preloads_once_and_old_read_does_not_block_next_load(self):
        started, release = Event(), Event()
        def read(path, snapshot):
            if snapshot == 'first':
                started.set()
                release.wait(5)
            return index_players([]), {}
        self.read.side_effect = read
        try:
            self.assertEqual(self.recognize('first')['status'], 'ready')
            self.assertTrue(started.wait(1))
            self.probe.return_value = dict(snapshot_id='next', game_version='FM27', witnesses={})
            self.start_probe('next').result(timeout=1)
        finally:
            release.set()
        self.career('status', 'next')
        self.runtime.player_attributes('session', 'next', '101')
        self.assertEqual(self.read.call_count, 2)

    def test_failed_preload_retries_on_first_request(self):
        self.read.side_effect = [OSError('busy'), (index_players([]), {})]
        self.assertEqual(self.recognize('first')['status'], 'ready')
        self.runtime.attribute_future.result(timeout=2)
        result = self.runtime.player_attributes('session', 'first', '101')
        self.assertEqual(self.read.call_count, 2)
        self.assertIn('未找到当前球员', result['source']['reason'])

    def test_changed_file_during_probe_cannot_seed_index(self):
        def replace(path, ids, **kwargs):
            path.write_bytes(b'new content')
            return dict(snapshot_id='same', game_version='FM27', witnesses={})
        self.probe.side_effect = replace
        with self.assertRaisesRegex(ValueError, '存档已变化'):
            self.start_probe('first').result(timeout=2)
        self.assertIsNone(self.runtime.attribute_future)

    def test_reuses_witness_table_without_persisting_index(self):
        def probe(path, ids, *, known_snapshot_ids, on_players):
            on_players([SimpleNamespace(unique_id=101, birth_date=None, attributes=SimpleNamespace(pace=15))])
            return dict(snapshot_id='new', game_version='FM27', witnesses={}, save_date='2031-05-25',
                        known_build=False, build='test', parser_version='test')
        self.probe.side_effect = probe
        loaded = self.recognize('new')
        self.assertEqual(loaded['status'], 'ready')
        result = self.runtime.player_attributes('session', 'new', '101')
        self.assertEqual(result['attributes'], {'pace': 15})
        self.read.assert_not_called()
        self.assertNotIn('pace', self.runtime.path.read_text('utf8'))

    def test_low_memory_and_save_defer_read_until_needed(self):
        with patch('mymod.career_runtime.can_preload', return_value=False):
            loaded = self.recognize('first')
        self.assertIsNone(self.runtime.attribute_future)
        self.runtime.player_attributes('session', 'first', '101')
        self.probe.return_value = dict(snapshot_id='new', game_version='FM27', witnesses={})
        self.career('saved', 'first', **self.save_event(loaded, 'new', 'event'))
        self.assertIsNone(self.runtime.attribute_future)
        self.assertEqual(self.read.call_count, 1)

    def test_reload_checks_current_files_without_activating_previous_career(self):
        self.recognize('first')
        self.career('begin', 'reload', game_version='FM27')
        self.switch.reset_mock()
        def verify(name):
            return self.career('verify-reload', 'reload', save_path=str(self.root / name), load_name=name)
        with patch('mymod.careers.matches_loaded_world', return_value=True) as check:
            self.assertFalse(verify('unknown.fm')['matches'])
            check.assert_not_called()
            self.assertTrue(verify('first.fm')['matches'])
            self.assertEqual(self.career('status', 'reload')['status'], 'loading')
            def switch_during_read(_):
                self.career('begin', 'next', game_version='FM27')
                return True
            check.side_effect = switch_during_read
            self.assertFalse(verify('first.fm')['matches'])
            with self.assertRaises(ValueError):
                verify('first.fm')
            self.assertEqual(check.call_count, 2)
        self.assertFalse(any(c.kwargs['career_key'] for c in self.switch.call_args_list))

    def save_event(self, loaded, name, save_id):
        path = self.root / (name + '.fm')
        path.touch()
        return {'career_id': loaded['career_id'], 'parent_snapshot_id': loaded['snapshot_id'],
                'save_id': save_id, 'save_path': str(path)}

    def test_save_as_inherits_without_witnesses_and_keeps_open_view_and_request(self):
        loaded = self.recognize('first')
        player = self.open_player('first')
        view = {field: player[field] for field in ('view_id', 'player_key')}
        request = self.bridge.prepare({**view, 'style': 'studio'})
        state_before = self.store.path.read_bytes()
        self.switch.reset_mock()
        self.probe.return_value = {'snapshot_id': 'renamed', 'game_version': 'FM27', 'witnesses': {}}
        saved = self.career('saved', 'first', **self.save_event(loaded, 'renamed', 'save-1'))
        self.assertEqual((saved['status'], saved['career_id'], saved['snapshot_id']),
                         ('saved', loaded['career_id'], 'renamed'))
        self.switch.assert_not_called()
        self.assertEqual(self.store.path.read_bytes(), state_before)
        self.assertEqual(self.bridge.portraits(view['player_key'], view['view_id'])['player_key'], view['player_key'])
        self.assertEqual(self.career('status', 'first')['snapshot_id'], 'renamed')
        reloaded = self.recognize('renamed')
        self.assertEqual((reloaded['career_id'], reloaded['recognition']), (loaded['career_id'], 'known_snapshot'))
        self.assertEqual(self.open_player('renamed')['player_key'], view['player_key'])
        self.assertEqual(self.store.data['requests'][0]['id'], request['id'])

    def test_reject_unknown_parent_owned_output_and_switch_while_reading_saved_file(self):
        self.recognize('other')
        loaded = self.recognize('active')
        event = self.save_event(loaded, 'output', 'save-2')
        registry_before = self.runtime.path.read_bytes()
        self.probe.reset_mock()
        with self.assertRaises(ValueError):
            self.career('saved', 'active', **{**event, 'parent_snapshot_id': 'unknown'})
        self.probe.assert_not_called()
        self.probe.return_value = {'snapshot_id': 'other', 'game_version': 'FM27', 'witnesses': {}}
        with self.assertRaises(ValueError):
            self.career('saved', 'active', **event)

        def switch_during_read(*args, **kwargs):
            self.career('begin', 'next', game_version='FM27')
            return {'snapshot_id': 'delayed', 'game_version': 'FM27', 'witnesses': {}}

        self.probe.side_effect = switch_during_read
        with self.assertRaises(ValueError):
            self.career('saved', 'active', **event)
        self.assertEqual(self.runtime.path.read_bytes(), registry_before)
        self.assertEqual(self.career('status', 'next')['status'], 'loading')

    def test_confirmed_rotation_registers_only_proven_slots_and_replays_receipt(self):
        self.recognize('other')
        loaded = self.recognize('before')
        births = {'101': '2000-01-01', '102': '2001-02-02', '103': '2002-03-03'}
        for uid, dob in births.items():
            self.runtime.observe_player({
                'player_id': uid, 'date_of_birth': dob, 'is_newgen': True, 'portrait_target_id': 'r-' + uid,
                'portrait_evidence': 'PersonPicture.PersonImage.m_imageAddressableID=newgen_' + uid,
                'provenance': {'fields': {'date_of_birth': {'source': 'game_read'}}}})
        # The save callback may itself name a numbered slot. Brackets are literal filename characters.
        stem = '队[1]'
        event = self.save_event(loaded, stem + ' (v101)', 'rotate')
        files = {name: self.root / (stem + name + '.fm') for name in ('', ' (v100)', ' (v04)', ' (v05)', ' (v06)', 'old')}
        for path in files.values():
            path.touch()
        self.probe.reset_mock()

        def read(path, ids=(), *, known_snapshot_ids=()):
            if path == files[' (v05)']:
                raise OSError('partial rotation')
            if path == files[' (v100)']:
                return {'game_version': 'FM27', 'snapshot_id': 'matched', 'witnesses': births}
            snapshots = {files['']: 'before', files[' (v04)']: 'other', files[' (v06)']: 'unproven'}
            return {'game_version': 'FM27', 'snapshot_id': snapshots.get(path, 'new'), 'witnesses': {}}

        self.probe.side_effect = read
        result = self.career('saved', 'before', scan_rotations=True, **event)
        calls = self.probe.call_args_list.copy()
        expected_files = (set(files.values()) - {files['old']}) | {Path(event['save_path'])}
        self.assertEqual({c.args[0] for c in calls}, expected_files)
        for call in calls[1:]:
            self.assertEqual(call.args[1], set(births))
            self.assertEqual(call.kwargs['known_snapshot_ids'], {'before', 'other', 'new'})
        self.assertCountEqual(result['rotation_paths'], [str(files['']), str(files[' (v100)'])])
        self.assertEqual((self.runtime.current['save_path'], self.runtime.current['snapshot_id']), (event['save_path'], 'new'))
        record = next(r for r in self.runtime.records if r['id'] == loaded['career_id'])
        self.assertCountEqual(record['observed_paths'], [str(self.root / 'before.fm'), event['save_path'], *result['rotation_paths']])
        self.assertCountEqual(record['snapshot_ids'], ['before', 'new', 'matched'])
        self.assertEqual(self.career('saved', 'before', scan_rotations=True, **event), result)
        self.assertEqual(self.probe.call_args_list, calls)

    def test_optional_rotation_rejects_non_boolean_and_never_guesses_without_witnesses(self):
        loaded = self.recognize('initial')
        event = self.save_event(loaded, 'team', 'rotate')
        (self.root / 'team (v02).fm').touch()
        self.probe.reset_mock()
        with self.assertRaisesRegex(ValueError, '布尔'):
            self.career('saved', 'initial', scan_rotations='false', **event)
        self.probe.assert_not_called()
        self.probe.side_effect = [
            {'game_version': 'FM27', 'snapshot_id': snapshot, 'witnesses': {}} for snapshot in ('new', 'unknown')]
        result = self.career('saved', 'initial', scan_rotations=True, **event)
        self.assertEqual(result['rotation_paths'], [])
        self.assertEqual(self.probe.call_args.args[1], set())

    def test_load_switch_during_rotation_scan_discards_whole_save_event(self):
        loaded = self.recognize('before')
        event = self.save_event(loaded, 'output', 'rotate')
        slot = self.root / 'output (v02).fm'
        slot.touch()
        registry = self.runtime.path.read_bytes()

        def read(path, *args, **kwargs):
            if path == slot:
                self.career('begin', 'next', game_version='FM27')
            return {'game_version': 'FM27', 'snapshot_id': 'new', 'witnesses': {}}

        self.probe.side_effect = read
        with self.assertRaisesRegex(ValueError, '失效'):
            self.career('saved', 'before', scan_rotations=True, **event)
        self.assertEqual(self.runtime.path.read_bytes(), registry)

    def test_recover_version_moved_during_probe_and_keep_receipt_on_replay(self):
        loaded = self.recognize('before')
        event = self.save_event(loaded, 'rolling', 'save-middle')
        main = Path(event['save_path'])
        slot = main.with_stem('rolling (v02)')
        main.write_bytes(b'confirmed-middle')
        stamp = main.stat()
        event.update(scan_rotations=True, output_length=stamp.st_size,
                     output_written_ticks=stamp.st_mtime_ns // 100 + 621355968000000000)

        def read(path, *args, **kwargs):
            if path == main:
                main.rename(slot)
                main.write_bytes(b'newer')
                raise OSError('rotation interrupted read')
            return {'game_version': 'FM27', 'snapshot_id': 'middle', 'save_date': '2026-02-04', 'witnesses': {}}

        self.probe.side_effect = read
        self.probe.reset_mock()
        saved = self.career('saved', 'before', **event)
        self.assertEqual([c.args[0] for c in self.probe.call_args_list], [main, slot])
        self.assertEqual((saved['save_path'], saved['snapshot_path'], saved['snapshot_id']),
                         (str(main), str(slot), 'middle'))
        self.assertEqual((self.runtime.current['save_path'], self.runtime.current['snapshot_id']), (str(slot), 'middle'))
        record = self.runtime.records[0]
        self.assertTrue({str(main), str(slot)}.issubset(record['observed_paths']))
        self.assertEqual(record['saved_events']['save-middle']['save_date'], '2026-02-04')
        slot.rename(main.with_stem('rolling (v03)'))
        self.assertEqual(self.career('saved', 'before', **event), saved)
        self.assertEqual(self.probe.call_count, 2)

    def test_ambiguous_rotation_stamp_and_invalid_stamp_never_register(self):
        loaded = self.recognize('before')
        event = self.save_event(loaded, 'rolling', 'save-duplicate')
        main = Path(event['save_path'])
        main.write_bytes(b'same')
        copy2(main, main.with_stem('rolling (v02)'))
        ticks = main.stat().st_mtime_ns // 100 + 621355968000000000
        self.probe.reset_mock()
        for extra in ({'output_length': 4}, {'output_length': True, 'output_written_ticks': ticks},
                      {'output_length': 4, 'output_written_ticks': ticks, 'scan_rotations': False}):
            with self.assertRaisesRegex(ValueError, '长度'):
                self.career('saved', 'before', **{**event, 'scan_rotations': True, **extra})
        with patch('mymod.career_runtime.time.monotonic', side_effect=[0, 2]), self.assertRaisesRegex(ValueError, '唯一'):
            self.career('saved', 'before', **event, scan_rotations=True, output_length=4, output_written_ticks=ticks)
        self.probe.assert_not_called()
        self.assertNotIn('saved_events', self.runtime.records[0])

    def test_restart_replays_saved_events_once_even_after_the_output_path_is_reused(self):
        original = self.recognize('before-restart')
        first_event = self.save_event(original, 'autosave', 'first-save')
        self.runtime.close()
        self.runtime = CareerRuntime(Store(self.store.root))
        self.addCleanup(self.runtime.close)
        self.bridge = NativeBridge(self.runtime.store, self.runtime)
        self.switch.reset_mock()
        self.probe.return_value = {'snapshot_id': 'saved-first', 'game_version': 'FM27', 'witnesses': {}}
        first = self.career('saved', 'before-restart', **first_event)
        self.probe.return_value = {'snapshot_id': 'saved-second', 'game_version': 'FM27', 'witnesses': {}}
        second_event = {**first_event, 'parent_snapshot_id': first['snapshot_id'], 'save_id': 'second-save'}
        second = self.career('saved', 'before-restart', **second_event)
        self.assertEqual(second['snapshot_id'], 'saved-second')
        registry = self.runtime.path.read_bytes()
        with patch('mymod.careers.probe_career', side_effect=AssertionError('duplicate event reopened the save')):
            self.assertEqual(self.career('saved', 'before-restart', **second_event), second)
            self.assertEqual(self.career('saved', 'before-restart', **first_event), first)
        self.assertEqual(self.runtime.path.read_bytes(), registry)
        self.assertIsNone(self.runtime.current)
        self.switch.assert_not_called()

    def test_verified_legacy_alias_preserves_player_key_and_release_keeps_history(self):
        legacy = '旧版生涯标签'
        births = {'101': '2011-02-05', '102': '2011-05-06', '103': '2012-08-01'}
        players = {}
        for uid, dob in births.items():
            players[uid] = self.store.bind_game_player({
                'game_version': 'FM27', 'save_context': legacy, 'name': '球员' + uid, 'player_id': uid,
                'profile': {'date_of_birth': dob, 'is_newgen': True, 'portrait_target_id': 'r-' + uid,
                            'portrait_evidence': 'PersonPicture.PersonImage.m_imageAddressableID=newgen_' + uid}})
        state = self.recognize('A', births)
        self.assertEqual((state['status'], state['save_context']), ('ready', legacy))
        self.assertEqual(self.switch.call_args.kwargs['legacy_contexts'], [legacy])
        player = self.open_player('A')
        self.assertEqual(player['player_key'], players['101']['key'])
        view = {field: player[field] for field in ('view_id', 'player_key')}
        # A duplicated begin can occur when the client retries a lost HTTP response.
        self.career('begin', 'A', game_version='FM27')
        request = self.bridge.prepare({**view, 'style': 'studio'})
        with BytesIO() as buffer, Image.new('RGB', (32, 32), 'blue') as image:
            image.save(buffer, 'PNG')
            candidate_id = self.store.save_candidate(request['id'], 'fixture.png', buffer.getvalue())
        self.store.accept(player['player_key'], candidate_id)
        state_before = self.store.path.read_bytes()
        registry_before = self.runtime.path.read_bytes()
        self.assertEqual(self.bridge.release({'session_id': 'session'})['released'], 1)
        self.assertIsNone(self.switch.call_args.kwargs['career_key'])
        with self.assertRaises(ValueError):
            self.bridge.portraits(view['player_key'], view['view_id'])
        self.assertEqual(self.store.path.read_bytes(), state_before)
        self.assertEqual(self.runtime.path.read_bytes(), registry_before)
        self.assertTrue(self.store.image_path(candidate_id).is_file())

    def test_unknown_load_and_refresh_failure_cannot_open_or_apply_old_view(self):
        with self.assertRaises(ValueError):
            self.open_player('unknown')
        self.assertEqual(self.recognize('A')['status'], 'ready')
        player = self.open_player('A')
        self.switch.side_effect = [
            {'activated': [], 'deactivated': ['r-101'], 'changed': True},  # Load B parks old A.
            {'activated': [], 'deactivated': [], 'changed': False},       # C supersedes B before refresh.
            {'activated': [], 'deactivated': [], 'changed': False}]
        self.career('begin', 'B', game_version='FM27')
        with patch.object(self.store, 'apply_game') as apply_game, self.assertRaises(ValueError):
            self.bridge.apply({**player, 'candidate_id': 'previous'})
        apply_game.assert_not_called()
        active = self.recognize('C')
        self.assertEqual(active['status'], 'refreshing')
        self.assertEqual(active['refresh_targets'], [{'player_id': 'r-101', 'active': False}])
        with self.assertRaises(ValueError):
            self.career('refresh-result', 'B', succeeded=True)
        failed = self.career('refresh-result', 'C', succeeded=False, message='模拟局部扫描失败')
        self.assertEqual(failed['status'], 'error')
        with self.assertRaises(ValueError):
            self.open_player('C')

    def test_superseded_running_probe_cannot_activate_or_register_old_save(self):
        started, finish = Event(), Event()
        self.addCleanup(finish.set)

        def read_save(path, ids, **options):
            if path.stem == 'old':
                started.set()
                if not finish.wait(5):
                    raise TimeoutError('test did not finish the old probe')
            return {'snapshot_id': path.stem, 'game_version': 'FM27', 'witnesses': {}}

        self.probe.side_effect = read_save
        old = self.start_probe('old')
        self.assertTrue(started.wait(5))
        current = self.start_probe('new')
        finish.set()
        old.result(timeout=5)
        current.result(timeout=5)
        self.assertEqual(self.career('status', 'old')['status'], 'unrecognized')
        ready = self.career('status', 'new')
        self.assertEqual(ready['status'], 'ready')
        activated = [c.kwargs['career_key'] for c in self.switch.call_args_list if c.kwargs['career_key']]
        self.assertEqual(activated, [ready['career_id']])
        records = json.loads(self.runtime.path.read_text(encoding='utf-8'))
        self.assertEqual([r['snapshot_ids'] for r in records], [['new']])
