import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mymod.locking import DataLock
from scripts.cleanup_exports import cleanup


class ExportCleanupTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.local = self.project / 'local'
        self.exports = self.local / 'exports'
        self.exports.mkdir(parents=True)
        self.requests = []

    def make_bundle(self):
        uid = f'{len(self.requests) + 1:032x}'
        request = {'id': uid, 'text': '近正面自然站立。\n平视镜头。', 'references': []}
        folder = self.exports / uid
        (folder / 'incoming').mkdir(parents=True)
        for name, data in [('request.json', json.dumps(request, ensure_ascii=False, indent=2) + '\n'),
                           ('prompt.txt', request['text']), ('attachments.txt', '无需附图，使用 prompt.txt 中的服装说明。')]:
            (folder / name).write_bytes(data.replace('\n', '\r\n').encode())
        self.requests.append(request)
        (self.local / 'state.json').write_text(json.dumps({'requests': self.requests, 'candidates': []}), encoding='utf-8')
        return folder

    def test_apply_only_removes_pristine_legacy_bundle(self):
        clean, incoming, image, edited, evidence, missing, extra = [self.make_bundle() for _ in range(7)]
        (incoming / 'incoming' / 'result.png').write_bytes(b'fixture')
        (image / 'kit.png').write_bytes(b'fixture')
        (edited / 'prompt.txt').write_text('自定义', encoding='utf-8')
        (missing / 'request.json').unlink()
        (extra / 'note.txt').touch()
        docs = self.project / 'docs'
        docs.mkdir()
        (docs / 'review.md').write_text(evidence.name)
        manual = self.local / 'manual_exports' / clean.name
        manual.mkdir(parents=True)
        original_state = (self.local / 'state.json').read_bytes()
        self.assertEqual(set(cleanup(self.project)['eligible']), {clean.name})
        self.assertTrue(clean.exists())
        removed = cleanup(self.project, apply=True)
        self.assertEqual(set(removed['eligible']), {clean.name})
        audit = json.loads(Path(removed['report']).read_text('utf-8'))
        self.assertEqual(audit, {'plan': removed['eligible'], 'removed': [clean.name], 'in_progress': None, 'error': None})
        self.assertFalse(clean.exists())
        self.assertTrue(manual.is_dir())
        self.assertEqual((self.local / 'state.json').read_bytes(), original_state)
        self.assertEqual(set(self.exports.iterdir()), {incoming, image, edited, evidence, missing, extra})

    def test_interrupted_apply_retains_plan_completed_ids_and_partial_progress(self):
        first, second, third = [self.make_bundle() for _ in range(3)]
        original_unlink = Path.unlink
        def interrupt(path, *args, **kwargs):
            if path == second / 'request.json':
                raise PermissionError('fixture')
            return original_unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', interrupt), self.assertRaises(PermissionError):
            cleanup(self.project, apply=True)
        report, = (self.local / 'maintenance').glob('*-export-cleanup/cleanup-*.json')
        audit = json.loads(report.read_text('utf-8'))
        self.assertEqual(set(audit['plan']), {first.name, second.name, third.name})
        self.assertEqual(audit['removed'], [first.name])
        self.assertEqual(audit['in_progress']['id'], second.name)
        self.assertGreater(audit['in_progress']['removed_bytes'], 0)
        self.assertIn('PermissionError', audit['error'])
        self.assertEqual(set(cleanup(self.project)['eligible']), {third.name})

    def test_active_server_allows_preview_and_blocks_deletion(self):
        folder = self.make_bundle()
        lock = DataLock(self.local)
        try:
            self.assertIn(folder.name, cleanup(self.project)['eligible'])
            with self.assertRaises(RuntimeError):
                cleanup(self.project, apply=True)
            self.assertTrue((folder / 'prompt.txt').is_file())
        finally:
            lock.close()
