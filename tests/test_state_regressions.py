import tempfile
import unittest
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from mymod.store import Store
from PIL import Image


class SavedPortraitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = Store(self.root)
        self.request = self.store.prompt("demo-a", "studio")
        with Image.new("RGB", (32, 32), "gray") as image, BytesIO() as output:
            image.save(output, "PNG")
            self.content = output.getvalue()
        state = self.store.import_candidate(self.request["id"], "one.png", self.content)
        self.accepted_id = state["candidates"][0]["id"]
        self.store.accept("demo-a", self.accepted_id)

    def test_missing_accepted_image_rejects_reference_without_recording_request(self):
        self.store.image_path(self.accepted_id).unlink()
        with self.assertRaisesRegex(ValueError, "参考"):
            self.store.prompt("demo-a", "match", use_reference=True)
        state = Store(self.root).state()
        self.assertEqual(state["accepted"], {"demo-a": self.accepted_id})
        self.assertEqual([entry["id"] for entry in state["requests"]], [self.request["id"]])

    def test_deletion_keeps_history_but_protects_current_face_and_game_restore(self):
        old = self.accepted_id
        with self.assertRaisesRegex(ValueError, '认可'):
            self.store.delete_candidate('demo-a', old)
        history = self.store.prompt('demo-a', 'match', identity_mode='preserve')
        old_folder = self.store.image_path(old).parent
        new = self.store.save_candidate(self.request['id'], 'new.png', self.content)
        self.store.accept('demo-a', new)
        self.store.delete_candidate('demo-a', old)
        self.assertFalse(old_folder.exists())
        saved = Store(self.root).data
        self.assertEqual(saved['requests'][-1], history)
        self.assertEqual(saved['accepted']['demo-a'], new)
        self.assertEqual(self.store.prompt('demo-a', 'match', identity_mode='preserve')['reference_id'], new)
        applied = self.store.save_candidate(self.request['id'], 'applied.png', self.content)
        for field in ('candidate_id', 'previous_candidate_id'):
            self.store.data['game_applied'] = {'demo-a': {field: applied}}
            with self.assertRaisesRegex(ValueError, '游戏头像'):
                self.store.delete_candidate('demo-a', applied)
        self.store.data['other_applications'] = {'demo-a': [{'candidate_id': applied}]}
        self.store.data['game_applied'] = {}
        with self.assertRaisesRegex(ValueError, '游戏头像'):
            self.store.delete_candidate('demo-a', applied)
        self.assertTrue(self.store.image_path(applied).is_file())

    def test_deletion_commit_failure_preserves_images_and_interrupted_unlink_can_resume(self):
        cid = self.store.save_candidate(self.request['id'], 'spare.png', self.content)
        folder = self.store.image_path(cid).parent
        with patch.object(self.store, '_commit', side_effect=OSError('模拟提交失败')), self.assertRaises(OSError):
            self.store.delete_candidate('demo-a', cid)
        self.assertTrue((folder / 'portrait.png').exists())
        self.assertEqual((folder / 'original.bin').read_bytes(), self.content)
        self.assertTrue(Store(self.root).image_path(cid).exists())
        unlink = Path.unlink
        def busy(file, *args, **kwargs):
            if file == folder / 'portrait.png':
                raise PermissionError('模拟占用')
            return unlink(file, *args, **kwargs)
        with patch.object(Path, 'unlink', busy), self.assertRaisesRegex(OSError, '重试'):
            self.store.delete_candidate('demo-a', cid)
        restored = Store(self.root)
        self.assertTrue(restored.data['deleted_candidates'][cid]['cleanup_pending'])
        with self.assertRaises(ValueError):
            restored.image_path(cid)
        restored.retry_candidate_deletions()
        self.assertFalse(folder.exists())
        self.assertNotIn('cleanup_pending', restored.data['deleted_candidates'][cid])

    def test_delete_preserves_unrelated_files_and_history(self):
        cid = self.store.save_candidate(self.request['id'], 'spare.png', self.content)
        folder = self.store.image_path(cid).parent
        (folder / 'notes.txt').write_text('keep', encoding='utf8')
        self.store.delete_candidate('demo-a', cid)
        self.assertEqual([p.name for p in folder.iterdir()], ['notes.txt'])
        self.assertEqual(self.store.data['requests'][-1]['id'], self.request['id'])

    def test_delete_preserves_replaced_record(self):
        cid = self.store.save_candidate(self.request['id'], 'spare.png', self.content)
        record = self.store.image_path(cid).parent / 'record.json'
        record.write_text('{"id":"other"}', encoding='utf8')
        self.store.delete_candidate('demo-a', cid)
        self.assertEqual(record.read_text(encoding='utf8'), '{"id":"other"}')

    def test_failed_candidate_commit_removes_only_incomplete_candidate_folder(self):
        previous_contents = self.store.image_path(self.accepted_id).read_bytes()
        with patch.object(self.store, "_commit", side_effect=OSError("模拟磁盘写入失败")):
            with self.assertRaises(OSError):
                self.store.import_candidate(self.request["id"], "retry.png", self.content)
        state = Store(self.root).state()
        self.assertEqual(self.store.data['candidates'], state['candidates'])
        self.assertEqual(state["accepted"], {"demo-a": self.accepted_id})
        self.assertEqual([entry["id"] for entry in state["candidates"]], [self.accepted_id])
        self.assertEqual([entry.name for entry in (self.root / "candidates").iterdir()], [self.accepted_id])
        self.assertEqual(self.store.image_path(self.accepted_id).read_bytes(), previous_contents)

    def test_failed_reference_replacement_keeps_memory_and_old_files(self):
        player = self.store.bind_game_player({'name': '参考图测试人物', 'player_id': '1001',
                    'game_version': 'FM27', 'save_context': '测试生涯', 'profile': {'club': '测试球队'}})
        key = player['key']
        self.store.save_original_portrait(key, 'newgen_1001', self.content)
        self.store.set_team_kit(key, content=self.content)
        before = deepcopy(self.store.data)
        on_disk = self.store.path.read_bytes()
        files = {folder: set((self.root / folder).iterdir()) for folder in ('original_portraits', 'team_kits')}
        with Image.new('RGB', (32, 32), 'red') as image, BytesIO() as output:
            image.save(output, 'PNG')
            replacement = output.getvalue()
        for save in (lambda: self.store.save_original_portrait(key, 'newgen_1001', replacement),
                     lambda: self.store.set_team_kit(key, content=replacement),
                     lambda: self.store.set_team_kit(key, source_mode='game')):
            with patch.object(self.store, '_commit', side_effect=OSError('模拟保存失败')):
                with self.assertRaises(OSError):
                    save()
            self.assertEqual(self.store.data, before)
            self.assertEqual(self.store.path.read_bytes(), on_disk)
            for folder, old_files in files.items():
                self.assertEqual(set((self.root / folder).iterdir()), old_files)
