"""A temp FM graphics tree exercises native restore and local cache refresh receipts."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mymod.career_portraits import switch_career_portraits
from mymod.career_runtime import CareerRuntime
from mymod.native_bridge import NativeBridge
from mymod.store import Store
from PIL import Image


class NativeRestoreTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.store = Store(root / 'local')
        self.graphics = root / 'Football Manager 27' / 'graphics'
        self.graphics.mkdir(parents=True)
        (self.store.root / 'native-settings.json').write_text(json.dumps({
            'enabled': True, 'graphics_dir': str(self.graphics)}), encoding='utf-8')
        self.careers = CareerRuntime(self.store)
        self.addCleanup(self.careers.close)
        self.bridge = NativeBridge(self.store, self.careers)
        self.ready('A')
        self.player, self.candidate = self.person('101', 'blue')
        self.pack = self.graphics / 'MymodPortraits' / 'r-101'
        self.applied = self.bridge.apply({**self.player, 'candidate_id': self.candidate})
        self.report(self.applied)

    def ready(self, career):
        # Simulate the verified result of a save probe; no real save is opened.
        self.careers.current = {'session_id': 'fm-test', 'load_id': 'load-' + career, 'career_id': career,
                                'save_context': career, 'game_version': 'FM27', 'status': 'ready', 'refresh': {}}

    def person(self, uid, colour):
        career = self.careers.current['career_id']
        player = self.bridge.context({'name': '夹具' + uid, 'player_id': uid, 'game_version': 'FM27',
                    'save_context': career, 'session_id': 'fm-test', 'load_id': 'load-' + career,
                    'view_id': 'view-' + career + uid, 'profile': {'portrait_target_id': 'r-' + uid,
                    'is_newgen': True, 'portrait_evidence': 'PersonPicture.PersonImage.m_imageAddressableID=newgen_' + uid}})
        brief = self.store.prompt(player['player_key'], 'studio')
        with Image.new('RGB', (40, 40), colour) as image, BytesIO() as buf:
            image.save(buf, 'PNG')
            candidate = self.store.save_candidate(brief['id'], 'fixture.png', buf.getvalue())
        return player, candidate

    def report(self, operation, succeeded=True):
        self.bridge.refresh_result({**operation, 'succeeded': succeeded, 'message': 'fixture'})

    def panel(self):
        return self.bridge.portraits(self.player['player_key'], self.player['view_id'])

    def switch(self, career):
        return switch_career_portraits(self.graphics, self.store.root / 'backups', game_version='FM27', career_key=career)

    def test_restore_retry_reapply_and_restore_again_reject_late_receipts(self):
        first = self.bridge.restore(self.player)
        self.assertIsNone(first['candidate_id'])
        self.assertFalse(self.panel()['original_active'])
        self.report(first, False)
        self.assertTrue(self.panel()['can_restore_original'])
        retry = self.bridge.restore(self.player)
        self.assertEqual(retry['backup_dir'], first['backup_dir'])
        self.report(retry)
        self.assertTrue(self.panel()['original_active'])
        self.assertFalse(self.panel()['can_restore_original'])
        self.assertEqual(self.panel()['accepted_id'], self.candidate)
        self.assertIsNotNone(self.panel()['reference_url'])
        self.assertEqual([p['id'] for p in self.panel()['candidates']], [self.candidate])
        again = self.bridge.apply({**self.player, 'candidate_id': self.candidate})
        with self.assertRaises(ValueError):
            self.report(self.applied)  # Same candidate, earlier operation.
        self.report(again)
        self.assertEqual(self.panel()['applied_candidate_id'], self.candidate)
        original = self.bridge.restore(self.player)
        with self.assertRaises(ValueError):
            self.report(retry)  # Both original operations have candidate_id=None.
        self.report(original)
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertTrue(self.panel()['original_active'])
        self.assertIsNone(self.panel()['applied_candidate_id'])

    def test_wrong_player_and_stale_career_cannot_restore_or_report(self):
        other, _ = self.person('102', 'red')
        before = (self.pack / 'config.xml').read_bytes()
        for wrong in ({**self.player, 'player_id': other['player_id']}, {**self.player, 'player_key': other['player_key']},
                      {**self.player, 'save_context': 'B'}, other):
            with self.subTest(uid=wrong['player_id'], key=wrong['player_key']), self.assertRaises(ValueError):
                self.bridge.restore(wrong)
        self.ready('B')  # Even if the old view still exists, its load token is stale.
        with self.assertRaises(ValueError):
            self.bridge.restore(self.player)
        with self.assertRaises(ValueError):
            self.report(self.applied, False)
        self.assertEqual((self.pack / 'config.xml').read_bytes(), before)

    def test_same_uid_career_roundtrip_does_not_reactivate_restored_mapping(self):
        other, other_id = self.person('102', 'white')
        self.bridge.apply({**other, 'candidate_id': other_id})
        sibling = self.pack.parent / 'r-102' / 'portrait.png'
        sibling_image = sibling.read_bytes()
        self.report(self.bridge.restore(self.player))
        self.assertEqual(sibling.read_bytes(), sibling_image)
        self.assertEqual(self.switch(None)['deactivated'], ['r-102'])
        self.ready('B')
        second, second_id = self.person('101', 'green')
        self.bridge.apply({**second, 'candidate_id': second_id})
        other_career_image = (self.pack / 'portrait.png').read_bytes()
        change = self.switch('A')
        self.assertEqual(change['deactivated'], ['r-101'])
        self.assertEqual(change['activated'], ['r-102'])
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertEqual(sibling.read_bytes(), sibling_image)
        self.assertEqual(self.switch('B')['activated'], ['r-101'])
        self.assertEqual((self.pack / 'portrait.png').read_bytes(), other_career_image)

    def test_failed_state_commit_rolls_back_exact_applied_mapping(self):
        files = {p.name: p.read_bytes() for p in self.pack.iterdir()}
        state = self.store.path.read_bytes()
        with patch.object(self.store, '_commit', side_effect=OSError('fixture write failed')), self.assertRaises(OSError):
            self.bridge.restore(self.player)
        self.assertEqual({p.name: p.read_bytes() for p in self.pack.iterdir()}, files)
        self.assertEqual(self.store.path.read_bytes(), state)
        self.assertEqual(self.panel()['applied_candidate_id'], self.candidate)
        self.assertEqual(self.panel()['application']['operation_id'], self.applied['operation_id'])
