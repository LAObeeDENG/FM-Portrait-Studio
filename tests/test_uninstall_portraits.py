import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from mymod import career_portraits, fm
from mymod.locking import DataLock
from PIL import Image
from scripts.uninstall_portraits import uninstall


class UninstallPortraitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.runtime = Path(tmp.name).resolve() / 'FM27 Portrait Test'
        self.local = self.runtime / 'local'
        self.local.mkdir(parents=True)
        self.graphics = self.runtime.parent / 'Football Manager 27' / 'graphics'
        self.graphics.parent.mkdir()
        self.active = self.graphics / fm.PACK
        self.inactive = self.graphics.parent / 'MymodPortraits-Inactive'
        self.holding = self.local / 'uninstall-portraits'
        self.backups = self.local / 'backups'

    def put(self, career, colour, uid='r-123', legacy=False):
        image = self.runtime / 'candidate.png'
        Image.new('RGB', (512, 512), colour).save(image)
        player = dict(name='Example', source='game_read', save_context=career, game_version='FM27', player_id=uid)
        fm.apply_portrait(player, image, self.graphics, self.backups, portrait_target_id=None if legacy else uid)
        return {p.name: p.read_bytes() for p in (self.active / uid).iterdir()}

    def park(self):
        career_portraits.switch_career_portraits(self.graphics, self.backups, game_version='FM27', career_key=None)

    def remove(self, apply=True):
        return uninstall(self.runtime, self.graphics, apply)

    def test_unused_install_preview_is_read_only(self):
        self.assertEqual(self.remove(False), dict(status='ok', active=0, inactive=0))
        self.assertEqual(list(self.local.iterdir()), [])
        self.assertFalse(self.graphics.exists())
        self.assertEqual(self.remove()['active'], 0)
        self.assertFalse(self.graphics.exists())

    def test_first_and_repeated_uninstall_with_two_careers_and_external_images(self):
        a = self.put('A', 'red', legacy=True)
        self.park()
        self.put('B', 'green')
        b = self.put('B', 'blue')
        other = self.graphics / 'ThirdParty' / 'config.xml'
        other.parent.mkdir()
        foreign = b'<record from="third" to="graphics/pictures/person/r-123/portrait"/>'
        other.write_bytes(foreign)
        (self.local / 'state.json').write_bytes(b'keep unchanged')
        expected = dict(status='ok', active=1, inactive=1)
        self.assertEqual(self.remove(False), expected)
        self.assertFalse(self.holding.exists())
        self.assertEqual(self.remove(), expected)
        self.assertFalse(self.active.exists())
        self.assertFalse(self.inactive.exists())
        self.assertEqual(other.read_bytes(), foreign)
        self.assertEqual((self.local / 'state.json').read_bytes(), b'keep unchanged')
        for folder, originals in ((self.holding / 'active/r-123', b),
                                  (self.holding / 'inactive' / career_portraits._scope('A') / 'r-123', a)):
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, originals)
        self.assertEqual(self.remove(), dict(status='ok', active=0, inactive=0))

    def test_unknown_or_modified_folder_blocks_whole_batch(self):
        self.put('A', 'red')
        self.park()
        self.put('B', 'green')
        folder = self.inactive / career_portraits._scope('A') / 'r-123'
        extra = folder / 'unrelated.txt'
        extra.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            self.remove()
        self.assertTrue((self.active / 'r-123/config.xml').is_file())
        self.assertFalse(self.holding.exists())
        extra.unlink()
        image = folder / 'portrait.png'
        image.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.remove()
        self.assertFalse(self.holding.exists())
        self.assertEqual(image.read_bytes(), b'changed')

    def test_interrupted_second_move_resumes_without_overwriting(self):
        self.put('A', 'red')
        self.park()
        self.put('B', 'green')
        actual = Path.rename

        def interrupted(path, target):
            if path.parent.parent == self.inactive:
                raise PermissionError('busy')
            return actual(path, target)

        with patch.object(Path, 'rename', interrupted), self.assertRaises(PermissionError):
            self.remove()
        self.assertTrue((self.holding / 'active/r-123/config.xml').is_file())
        self.assertTrue((self.inactive / career_portraits._scope('A') / 'r-123/config.xml').is_file())
        self.assertEqual(self.remove(), dict(status='ok', active=0, inactive=1))
        (self.holding / 'active/r-123/extra').touch()
        with self.assertRaises(ValueError):
            self.remove()

    def test_existing_backend_lock_or_unknown_destination_preserves_source(self):
        self.put('A', 'red')
        with closing(DataLock(self.local)), self.assertRaises(RuntimeError):
            self.remove()
        self.assertTrue((self.active / 'r-123/config.xml').is_file())
        dest = self.holding / 'active/r-123'
        dest.mkdir(parents=True)
        with self.assertRaises(ValueError):
            self.remove()
        self.assertTrue((self.active / 'r-123/config.xml').is_file())
