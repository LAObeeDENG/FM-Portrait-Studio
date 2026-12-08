from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mymod.career_runtime import CareerRuntime
from mymod.saved_attributes import index_players, lookup_attributes, read_attribute_index


class SavedAttributeTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = SimpleNamespace(root=Path(temp.name), lock=RLock())
        self.runtime = CareerRuntime(store)
        self.addCleanup(self.runtime.close)
        self.path = store.root / 'save.fm'
        self.path.touch()
        self.runtime.current = {'session_id': 'session', 'load_id': 'load', 'career_id': 'career',
                                'game_version': 'FM27', 'save_context': 'career', 'status': 'ready',
                                'refresh': {}, 'snapshot_id': 'A', 'save_path': str(self.path)}
        self.runtime.records = [{'id': 'career', 'snapshot_ids': ['A'], 'game_version': 'FM27'}]
        self.metadata = {'save_date': '2026-07-30', 'known_build': False, 'build': '27.1.1', 'parser_version': '0.14.9'}

    def index(self, players):
        rows = [SimpleNamespace(unique_id=uid, birth_date=None, attributes=SimpleNamespace(**scores))
                for uid, scores in players.items()]
        return index_players(rows), self.metadata

    def test_unique_game_id_numeric_bounds_and_identity(self):
        def row(uid, **attributes):
            return SimpleNamespace(unique_id=uid, uid=1000, birth_date=date(2001, 1, 2),
                                   attributes=SimpleNamespace(**attributes))
        index = index_players([row(10, passing=20, pace=1, vision=0, bravery=21, reflexes=True,
                                   technique='16', dirtiness=8), row(11, pace=12), row(11, pace=12), row(12, pace=0)])
        source = {'career_id': 'career', 'snapshot_id': 'A', 'save_path': str(self.path), 'player_id': '10'}
        first = lookup_attributes((index, self.metadata), source, '2001-01-02')
        self.assertEqual(first['attributes'], {'pace': 1, 'passing': 20})
        self.assertEqual(first['profile']['date_of_birth'], '2001-01-02')
        self.assertEqual(first['source'], {**source, **self.metadata, 'kind': 'save_file'})
        for uid, dob in [('10', '2002-01-02'), ('11', None), ('12', None), ('1000', None)]:
            fallback = lookup_attributes((index, self.metadata), {**source, 'player_id': uid}, dob)
            self.assertIsNone(fallback['attributes'])
            self.assertEqual(fallback['source']['kind'], 'visible_fallback')
            self.assertTrue(fallback['source']['reason'])
            if uid == '12':
                self.assertEqual(fallback['profile']['date_of_birth'], '2001-01-02')
            else:
                self.assertNotIn('profile', fallback)

    def test_two_players_share_index_and_save_changes_snapshot(self):
        first = self.index({'10': {'passing': 15}, '11': {'passing': 17}})
        second = self.index({'10': {'passing': 16}})
        with patch('mymod.career_runtime.read_attribute_index', side_effect=[first, second]) as read:
            result = self.runtime.player_attributes('session', 'load', 'r-10')
            result['attributes']['passing'] = 1
            self.assertEqual(self.runtime.player_attributes('session', 'load', '10')['attributes']['passing'], 15)
            self.assertEqual(self.runtime.player_attributes('session', 'load', '11')['attributes']['passing'], 17)
            read.assert_called_once_with(str(self.path), 'A')
            with patch('mymod.careers.probe_career', return_value={'game_version': 'FM27', 'snapshot_id': 'B'}):
                self.runtime.saved('session', 'load', 'career', 'A', str(self.path), 'saved-id')
            updated = self.runtime.player_attributes('session', 'load', '10')
            self.assertEqual((updated['source']['snapshot_id'], updated['attributes']['passing']), ('B', 16))
            self.assertEqual(read.call_count, 2)

    def test_new_save_with_same_snapshot_invalidates_old_read_but_duplicate_receipt_does_not(self):
        first = self.index({'10': {'pace': 10}})
        second = self.index({'10': {'pace': 11}})
        event = ('session', 'load', 'career', 'A', str(self.path), 'saved-id')
        with patch('mymod.career_runtime.read_attribute_index', side_effect=[first, second]) as read, \
                patch('mymod.careers.probe_career', return_value={'game_version': 'FM27', 'snapshot_id': 'A'}):
            before = self.runtime.player_attributes('session', 'load', '10')
            self.runtime.saved(*event)
            self.assertNotEqual(before['source']['read_revision'], self.runtime.read_revision)
            after = self.runtime.player_attributes('session', 'load', '10')
            self.assertEqual(after['source']['snapshot_id'], before['source']['snapshot_id'])
            self.assertEqual(after['attributes']['pace'], 11)
            self.runtime.saved(*event)
            self.assertEqual(self.runtime.player_attributes('session', 'load', '10'), after)
            self.assertEqual(after['source']['read_revision'], self.runtime.read_revision)
            self.assertEqual(read.call_count, 2)

    def test_late_index_cannot_supply_previous_career(self):
        started, release = Event(), Event()

        def read(*args):
            started.set()
            if not release.wait(5):
                raise RuntimeError('test did not release reader')
            return self.index({'10': {'pace': 10}})

        with patch('mymod.career_runtime.read_attribute_index', side_effect=read), ThreadPoolExecutor(1) as callers:
            result = callers.submit(self.runtime.player_attributes, 'session', 'load', '10')
            try:
                self.assertTrue(started.wait(5))
                with patch.object(self.runtime, '_switch'):
                    self.runtime.begin('session', 'new-load', 'FM27')
            finally:
                release.set()
            with self.assertRaises(ValueError):
                result.result(timeout=5)

    def test_unconfirmed_file_is_rejected_and_failed_read_can_be_retried(self):
        with patch('mymod.saved_attributes.probe_career', return_value={'snapshot_id': 'different'}):
            with self.assertRaises(ValueError):
                read_attribute_index(self.path, 'A')
        with patch('mymod.career_runtime.read_attribute_index', side_effect=[
                OSError('file busy'), self.index({'10': {'pace': 15}})]):
            failed = self.runtime.player_attributes('session', 'load', '10')
            self.assertIsNone(failed['attributes'])
            self.assertEqual(failed['source']['kind'], 'visible_fallback')
            self.assertIn('file busy', failed['source']['reason'])
            self.assertEqual(self.runtime.player_attributes('session', 'load', '10')['attributes'], {'pace': 15})
