"""Deletion boundaries use isolated saves, candidates and a fake FM graphics directory."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from types import SimpleNamespace
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import Request, ProxyHandler, build_opener

from PIL import Image

from mymod.career_cleanup import CareerCleanup
from mymod.career_portraits import switch_career_portraits
from mymod.career_runtime import registered_paths
from mymod.store import Store
from mymod.server import make_server


class CareerCleanupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.store = Store(self.root / 'local')
        self.graphics = self.root / 'Football Manager 27' / 'graphics'
        self.graphics.mkdir(parents=True)
        (self.store.root / 'native-settings.json').write_text(json.dumps({'graphics_dir': str(self.graphics)}))
        self.runtime = SimpleNamespace(records=[], current=None, graphics=None, graphics_major='27', preference=None)
        self.jobs = SimpleNamespace(lock=RLock(), jobs={})
        self.cleanup = CareerCleanup(self.store, self.runtime, self.jobs)

    @staticmethod
    def image(colour):
        with BytesIO() as output:
            Image.new('RGB', (40, 40), colour).save(output, 'PNG')
            return output.getvalue()

    def career(self, name, colour='blue'):
        save = self.root / (name + '.fm')
        save.write_bytes(b'test save')
        record = {'id': name, 'game_version': 'FM27', 'legacy_contexts': [], 'last_seen': 'first',
                  'observed_paths': [str(save)], 'last_loaded': {'save_path': str(save)}}
        self.runtime.records.append(record)
        player = self.store.bind_game_player({'name': name, 'game_version': 'FM27',
            'save_context': name, 'player_id': '123', 'profile': {'club': name}})
        request = self.store.prompt(player['key'], 'studio', identity_mode='redesign')
        candidate = self.store.save_candidate(request['id'], 'test.png', self.image(colour))
        return record, player, candidate, save

    def test_exit_prunes_only_known_empty_folders_and_allows_reactivation(self):
        _, player, candidate, _ = self.career('A')
        self.store.apply_game(player['key'], candidate, {**player, 'portrait_target_id': 'r-123'}, self.graphics)
        active = self.graphics / 'MymodPortraits'
        inactive = self.graphics.parent / 'MymodPortraits-Inactive'
        backups = self.store.root / 'backups'
        switch_career_portraits(self.graphics, backups, game_version='FM27', career_key=None)
        scope = next(inactive.iterdir())
        (active / 'r-456').mkdir()
        (inactive / ('a' * 32)).mkdir()
        self.cleanup.prune_empty_folders()
        self.assertFalse((active / 'r-123').exists())
        self.assertTrue((active / 'r-456').is_dir())
        self.assertTrue((inactive / ('a' * 32)).is_dir())
        self.assertTrue((scope / 'r-123/portrait.png').is_file())
        switch_career_portraits(self.graphics, backups, game_version='FM27', career_key='A')
        self.cleanup.prune_empty_folders()
        self.assertFalse(scope.exists())
        self.assertTrue((active / 'r-123/config.xml').is_file())
        self.assertTrue((active / '.portrait.lock').is_file())

    def test_cleanup_follows_verified_copies_across_user_directory_change(self):
        from mymod import fm
        _, player, candidate, save = self.career('A')
        custom = self.root / '我的 FM 资料' / 'graphics'
        custom.parent.mkdir()
        self.runtime.graphics = custom
        fm.remember_graphics(self.store.root, custom)
        for folder in (self.graphics, custom):
            self.store.apply_game(player['key'], candidate, {**player, 'portrait_target_id': 'r-123'}, folder)
            switch_career_portraits(folder, self.store.root / 'backups', game_version='FM27', career_key=None)
        self.cleanup.prune_empty_folders()
        self.assertFalse((custom / 'MymodPortraits/r-123').exists())
        save.unlink()
        self.cleanup.decide('A', 'delete')
        for folder in (self.graphics, custom):
            self.assertFalse(list((folder.parent / 'MymodPortraits-Inactive').rglob('portrait.png')))

    def test_empty_career_does_not_rescan_graphics_on_each_panel_open(self):
        self.runtime.records.append({'id': 'unused', 'game_version': 'FM27', 'legacy_contexts': [],
                                     'observed_paths': [str(self.root / 'unused.fm')]})
        with patch('mymod.career_portraits._ownership') as scan:
            self.assertEqual(self.cleanup.pending()['items'], [])
            scan.assert_not_called()

    def test_all_registered_copies_and_keep_decision(self):
        record, player, candidate, save = self.career('A')
        copy = self.root / 'renamed.fm'
        copy.touch()
        record['saved_events'] = {'save': {'save_path': str(copy)}}
        self.assertEqual(set(registered_paths(record)), {str(copy), str(save)})
        save.unlink()
        self.assertEqual(self.cleanup.pending()['items'], [])
        copy.unlink()
        self.assertEqual(self.cleanup.pending()['items'][0]['candidate_count'], 1)
        self.cleanup.decide('A', 'keep')
        self.assertEqual(self.cleanup.pending()['items'], [])
        self.assertTrue(self.store.image_path(candidate).exists())
        record['last_seen'] = 'loaded again'
        self.assertEqual(len(self.cleanup.pending()['items']), 1)
        save.touch()
        with self.assertRaisesRegex(ValueError, '仍找到'):
            self.cleanup.decide('A', 'delete')

    def test_unknown_or_unavailable_cloud_location_is_not_evidence_of_deletion(self):
        record, _, candidate, save = self.career('A')
        save.unlink()
        sync_dir = self.root / 'local-cloud-mirror'
        mirror = sync_dir / 'rotation.fm'
        for unresolved in ('rotation.fm', 'cloud://saves/rotation.fm', str(mirror)):
            with self.subTest(location=unresolved):
                record['observed_paths'] = [unresolved]
                self.assertEqual(self.cleanup.pending()['items'], [])
                with self.assertRaisesRegex(ValueError, '暂不可访问'):
                    self.cleanup.decide('A', 'delete')
        sync_dir.mkdir()
        mirror.touch()
        self.assertEqual(self.cleanup.pending()['items'], [])
        mirror.unlink()
        self.assertEqual([i['career_id'] for i in self.cleanup.pending()['items']], ['A'])
        self.assertTrue(self.store.image_path(candidate).is_file())

    def test_delete_owned_images_but_preserve_another_career_same_uid(self):
        record, player, candidate, save = self.career('A')
        observed = {**player, 'portrait_target_id': 'r-123'}
        self.store.apply_game(player['key'], candidate, observed, self.graphics)
        # A second adoption makes a real old-picture backup as well.
        request = self.store.prompt(player['key'], 'studio', identity_mode='redesign')
        newer = self.store.save_candidate(request['id'], 'new.png', self.image('green'))
        self.store.apply_game(player['key'], newer, observed, self.graphics)
        self.store.set_team_kit(player['key'], content=self.image('yellow'))
        kit = self.store.data['team_kits'][0]['image_path']
        self.store.save_original_portrait(player['key'], 'newgen_123', self.image('gray'))
        original = self.store.data['original_portraits'][player['key']]['path']
        switch_career_portraits(self.graphics, self.store.root / 'backups', game_version='FM27', career_key=None)
        _, other, other_id, _ = self.career('B', 'red')
        self.store.apply_game(other['key'], other_id, {**other, 'portrait_target_id': 'r-123'}, self.graphics)
        self.runtime.current = {'career_id': 'B'}
        active_image = self.graphics / 'MymodPortraits/r-123/portrait.png'
        active_before = active_image.read_bytes()
        save.unlink()
        self.assertEqual(self.cleanup.decide('A', 'delete')['status'], 'deleted')
        self.assertEqual(active_image.read_bytes(), active_before)
        self.assertTrue(self.store.image_path(other_id).exists())
        for cid in (candidate, newer):
            self.assertFalse((self.store.root / 'candidates' / cid).exists())
        self.assertFalse((self.store.root / kit).exists())
        self.assertFalse((self.store.root / original).exists())
        self.assertNotIn(player['key'], self.store.data['accepted'])
        self.assertFalse(any((self.graphics.parent / 'MymodPortraits-Inactive').glob('*/*')))
        switch_career_portraits(self.graphics, self.store.root / 'backups', game_version='FM27', career_key='A')
        self.assertEqual(self.cleanup.decide('A', 'delete')['status'], 'deleted')

    def test_active_jobs_and_foreign_references_block_before_deletion(self):
        record, player, candidate, save = self.career('A')
        save.unlink()
        self.runtime.current = {'career_id': 'A'}
        with self.assertRaisesRegex(ValueError, '游戏中'):
            self.cleanup.decide('A', 'delete')
        self.runtime.current = None
        self.jobs.jobs['job'] = {'player_key': player['key'], 'status': 'paused'}
        with self.assertRaisesRegex(ValueError, '图片任务'):
            self.cleanup.decide('A', 'delete')
        self.jobs.jobs['job']['status'] = 'uncertain'
        self.assertEqual(len(self.cleanup.pending()['items']), 1)
        self.store.data['requests'].append({'player_key': 'another-career', 'references': [
            {'path': f'candidates/{candidate}/portrait.png'}]})
        with self.assertRaisesRegex(ValueError, '其他生涯'):
            self.cleanup.decide('A', 'delete')
        self.assertTrue(self.store.image_path(candidate).exists())

    def test_commit_failure_and_interrupted_cleanup_retry_are_bounded(self):
        _, player, candidate, save = self.career('A')
        save.unlink()
        with patch.object(self.store, '_commit', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.cleanup.decide('A', 'delete')
        image = self.store.image_path(candidate)
        self.assertTrue(image.exists())
        unlink = Path.unlink
        def occupied(path, *args, **kwargs):
            if path == image:
                raise PermissionError('image open')
            return unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', occupied), self.assertRaises(OSError):
            self.cleanup.decide('A', 'delete')
        self.assertEqual(self.store.data['career_photo_cleanup']['A']['status'], 'pending')
        save.touch()
        CareerCleanup(self.store, self.runtime, self.jobs)
        self.assertTrue(image.exists())
        save.unlink()
        image.write_bytes(b'replaced after failure')
        with self.assertRaisesRegex(ValueError, '已被替换'):
            self.cleanup.decide('A', 'delete')
        self.cleanup.decide('A', 'keep')
        CareerCleanup(self.store, self.runtime, self.jobs)
        self.assertEqual(image.read_bytes(), b'replaced after failure')

    def test_busy_candidate_record_is_retried_after_photos_are_gone(self):
        _, _, cid, save = self.career('A')
        save.unlink()
        folder = self.store.image_path(cid).parent
        unlink = Path.unlink

        def occupied(path, *args, **kwargs):
            if path == folder / 'record.json':
                raise PermissionError('record open')
            return unlink(path, *args, **kwargs)

        with patch.object(Path, 'unlink', occupied), self.assertRaises(OSError):
            self.cleanup.decide('A', 'delete')
        self.assertEqual([p.name for p in folder.iterdir()], ['record.json'])
        CareerCleanup(self.store, self.runtime, self.jobs)
        self.assertFalse(folder.exists())
        self.assertEqual(self.store.data['career_photo_cleanup']['A']['status'], 'deleted')

    def test_kept_interrupted_plan_is_rebuilt_after_career_returns(self):
        record, player, candidate, save = self.career('A')
        save.unlink()
        with patch.object(self.cleanup, '_finish', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.cleanup.decide('A', 'delete')
        self.cleanup.decide('A', 'keep')
        record['last_seen'] = 'second load'
        request = self.store.prompt(player['key'], 'studio', identity_mode='redesign')
        new = self.store.save_candidate(request['id'], 'new.png', self.image('green'))
        self.assertEqual(self.cleanup.pending()['items'][0]['candidate_count'], 1)
        self.cleanup.decide('A', 'delete')
        for cid in (candidate, new):
            self.assertFalse((self.store.root / 'candidates' / cid / 'portrait.png').exists())
        self.assertEqual(self.store.data['career_photo_cleanup']['A']['seen'], 'second load')

    def test_reloaded_career_requires_new_consent_for_old_pending_cleanup(self):
        record, player, candidate, save = self.career('A')
        save.unlink()
        with patch.object(self.cleanup, '_finish', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.cleanup.decide('A', 'delete')
        record['last_seen'] = 'second load'
        request = self.store.prompt(player['key'], 'studio', identity_mode='redesign')
        new = self.store.save_candidate(request['id'], 'new.png', self.image('green'))
        CareerCleanup(self.store, self.runtime, self.jobs)
        self.assertTrue((self.store.root / 'candidates' / candidate / 'portrait.png').exists())
        self.assertEqual(self.cleanup.pending()['items'][0]['candidate_count'], 1)
        self.cleanup.decide('A', 'delete')
        self.assertFalse((self.store.root / 'candidates' / new / 'portrait.png').exists())

    def test_retry_keeps_confirmed_game_root_and_removes_empty_parked_directory(self):
        _, player, candidate, save = self.career('A')
        self.store.apply_game(player['key'], candidate, {**player, 'portrait_target_id': 'r-123'}, self.graphics)
        switch_career_portraits(self.graphics, self.store.root / 'backups', game_version='FM27', career_key=None)
        save.unlink()
        with patch.object(self.cleanup, '_finish', side_effect=OSError('interrupted')):
            with self.assertRaises(OSError):
                self.cleanup.decide('A', 'delete')
        new_graphics = self.root / 'other/Football Manager 27/graphics'
        new_graphics.mkdir(parents=True)
        untouched = new_graphics / 'MymodPortraits/r-123/portrait.png'
        untouched.parent.mkdir(parents=True)
        untouched.write_bytes(b'another career')
        (self.store.root / 'native-settings.json').write_text(json.dumps({'graphics_dir': str(new_graphics)}))
        self.cleanup.decide('A', 'delete')
        self.assertEqual(untouched.read_bytes(), b'another career')
        self.assertFalse(any((self.graphics.parent / 'MymodPortraits-Inactive').glob('*/*')))

    def test_native_cleanup_http_preview_keep_and_delete(self):
        _, _, kept, save_a = self.career('A')
        _, _, removed, save_b = self.career('B')
        save_a.unlink()
        save_b.unlink()
        (self.store.root / 'careers.json').write_text(json.dumps(self.runtime.records), encoding='utf-8')
        server = make_server(0, self.store.root, development=False)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        client = build_opener(ProxyHandler({}))
        url = f'http://127.0.0.1:{server.server_address[1]}/api/native/career-cleanup'
        def call(body=None):
            request = Request(url, data=json.dumps(body).encode() if body else None,
                              headers={'Content-Type': 'application/json'})
            with client.open(request, timeout=5) as response:
                return json.load(response)
        try:
            self.assertEqual({item['career_id'] for item in call()['items']}, {'A', 'B'})
            self.assertEqual(call({'career_id': 'A', 'action': 'keep'})['status'], 'kept')
            self.assertEqual(call({'career_id': 'B', 'action': 'delete'})['status'], 'deleted')
            self.assertEqual(call()['items'], [])
            self.assertTrue((self.store.root / 'candidates' / kept / 'portrait.png').exists())
            self.assertFalse((self.store.root / 'candidates' / removed / 'portrait.png').exists())
        finally:
            server.shutdown()
            server.server_close()
            worker.join()


if __name__ == '__main__':
    unittest.main()
