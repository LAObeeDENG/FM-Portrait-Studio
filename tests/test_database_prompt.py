"""A saved attribute reading changes only this request, never the observed page."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mymod.career_runtime import CareerRuntime
from mymod.native_bridge import NativeBridge
from mymod.store import Store


class DatabasePromptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.runtime = CareerRuntime(self.store)
        self.addCleanup(self.runtime.close)
        self.runtime.current = {'session_id': 'session', 'load_id': 'load', 'game_version': 'FM27',
                                'status': 'ready', 'save_context': 'career', 'career_id': 'career',
                                'snapshot_id': 'snapshot', 'save_path': str(self.store.root / 'career.fm')}
        self.bridge = NativeBridge(self.store, self.runtime)
        self.profile = {'date_of_birth': '2001-01-02', 'save_date': '2026-07-30',
                        'football_profile': {'position': 'MC', 'attributes':
                            {'vision': '11–16', 'passing': '14–19', 'first_touch': '14–20'}}}
        self.context = self.bridge.context({'view_id': 'view', 'session_id': 'session', 'load_id': 'load',
                                           'game_version': 'FM27', 'name': '数据库测试人物', 'player_id': '101',
                                           'profile': self.profile})
        self.body = {key: self.context[key] for key in ('view_id', 'player_key', 'name', 'player_id', 'save_context')}
        self.body.update(style='match', profile=self.profile)
        self.reading = {'attributes': {'vision': 14, 'passing': 17, 'first_touch': 16},
                        'source': {'kind': 'save_file', 'career_id': 'career', 'snapshot_id': 'snapshot',
                                   'read_revision': self.runtime.read_revision,
                                   'player_id': '101', 'save_path': str(self.store.root / 'career.fm'),
                                   'save_date': '2026-07-29', 'build': 'test-build', 'known_build': False,
                                   'parser_version': 'test'},
                        'evidence': '已绑定存档；保存日期2026-07-29；测试读取器'}

    def test_database_request_keeps_page_evidence_and_fallback_does_not_reuse_exact_values(self):
        with patch.object(self.runtime, 'player_attributes', return_value=self.reading):
            result = self.bridge.prepare(self.body)
        snapshot = result['player_snapshot']
        self.assertEqual(snapshot['football_profile']['attributes'], self.reading['attributes'])
        self.assertEqual(result['attribute_source'], self.reading['source'])
        self.assertEqual(snapshot['save_date'], '2026-07-30')
        self.assertEqual(snapshot['provenance']['runtime_observation']['fields']['profile'], self.profile)
        stored = self.store._player(self.context['player_key'])
        self.assertEqual(stored['football_profile']['attributes'], self.profile['football_profile']['attributes'])
        for key in self.reading['attributes']:
            item = snapshot['provenance']['fields']['football_profile.attributes.' + key]
            self.assertEqual(item['evidence'], self.reading['evidence'])
        for private in ('test-build', '2026-07-29', 'career.fm'):
            self.assertNotIn(private, result['text'])
        saved = self.store.data['requests'][-1]
        self.assertEqual(saved['attribute_source']['save_date'], '2026-07-29')
        for folder in ('exports', 'manual_exports'):
            self.assertFalse((self.store.root / folder / result['id']).exists())

        old_request = deepcopy(self.store.data['requests'][-1])
        fallback = {'attributes': None, 'source': {**self.reading['source'],
                    'kind': 'visible_fallback', 'reason': '本次存档无法读取'}}
        with patch.object(self.runtime, 'player_attributes', return_value=fallback):
            result = self.bridge.prepare(self.body)
        self.assertEqual(result['player_snapshot']['football_profile']['attributes'], self.profile['football_profile']['attributes'])
        self.assertEqual(result['attribute_source']['kind'], 'visible_fallback')
        self.assertEqual(self.store.data['requests'][-2], old_request)

    def test_new_save_between_read_and_commit_does_not_create_a_stale_request(self):
        def saved_while_reading(*args):
            # A successful save need not change the small identifying-member digest.
            self.runtime.read_revision += 1
            return self.reading
        before = self.store.path.read_bytes()
        with patch.object(self.runtime, 'player_attributes', side_effect=saved_while_reading):
            with self.assertRaisesRegex(ValueError, '存档已更新'):
                self.bridge.prepare(self.body)
        self.assertEqual(self.store.path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
