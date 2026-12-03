import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from mymod import career_portraits as careers, fm


class CareerPortraitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.graphics = self.root / "Football Manager 27" / "graphics"
        self.graphics.parent.mkdir()
        self.backups = self.root / "backups"
        self.pack = self.graphics / fm.PACK / "r-123"

    def apply(self, context, colour):
        image = self.root / "candidate.png"
        Image.new("RGB", (512, 512), colour).save(image)
        player = dict(name="Test", source="game_read", save_context=context, game_version="FM27", player_id="123")
        return fm.apply_portrait(player, image, self.graphics, self.backups, portrait_target_id="r-123")

    def switch(self, key, *aliases):
        return careers.switch_career_portraits(self.graphics, self.backups, game_version="FM27",
                                                career_key=key, legacy_contexts=aliases)

    def test_same_uid_legacy_round_trip_and_original_backup_restore(self):
        a = self.apply("legacy-A", "blue")
        config_a = (self.pack / "config.xml").read_bytes()
        self.assertFalse(self.switch("career-A", "legacy-A")["changed"])
        self.assertEqual(self.switch(None)["deactivated"], ["r-123"])
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertFalse(self.switch(None)["changed"])
        self.apply("career-B", "red")
        config_b = (self.pack / "config.xml").read_bytes()
        result = self.switch("career-A", "legacy-A")
        self.assertEqual(result, {"changed": True, "deactivated": ["r-123"], "activated": ["r-123"]})
        self.assertEqual((self.pack / "config.xml").read_bytes(), config_a)
        self.assertFalse(self.switch("career-A", "legacy-A")["changed"])
        self.switch("career-B")
        self.assertEqual((self.pack / "config.xml").read_bytes(), config_b)
        self.switch("career-A", "legacy-A")
        self.assertEqual(fm.restore_portrait(a["backup_dir"], self.graphics)["status"], "restored")

    def test_extra_files_modified_project_image_and_third_party_map_are_preserved(self):
        self.apply("A", "blue")
        extra = self.pack / "other-mod.txt"
        extra.write_text("keep")
        with self.assertRaisesRegex(ValueError, "额外"):
            self.switch(None)
        self.assertEqual(extra.read_text(), "keep")
        extra.unlink()
        self.switch(None)
        foreign = self.graphics / "OtherPack" / "config.xml"
        foreign.parent.mkdir()
        foreign.write_bytes(b'<record to="graphics/pictures/person/r-123/portrait"/>')
        with self.assertRaisesRegex(ValueError, "另一个头像包"):
            self.switch("A")
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertTrue(foreign.is_file())
        foreign.unlink()
        extra.write_text("keep")
        with self.assertRaises(FileExistsError):
            self.switch("A")
        self.assertEqual(extra.read_text(), "keep")
        extra.unlink()
        self.switch("A")
        image = self.pack / "portrait.png"
        image.write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "记录不同"):
            self.switch(None)
        self.assertEqual(image.read_bytes(), b"edited")

    def test_interrupted_switch_restores_both_previous_locations(self):
        self.apply("A", "blue")
        self.switch(None)
        self.apply("B", "red")
        before = (self.pack / "config.xml").read_bytes()
        move = careers._move

        def fail_publish(source, dest):
            if dest == self.pack and source.parent.name == careers._scope("A"):
                raise PermissionError("sharing violation")
            move(source, dest)

        with patch.object(careers, "_move", side_effect=fail_publish), self.assertRaises(PermissionError):
            self.switch("A")
        self.assertEqual((self.pack / "config.xml").read_bytes(), before)
        self.switch(None)
        with patch.object(careers, "_move", side_effect=fail_publish), self.assertRaises(PermissionError):
            self.switch("A")
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertTrue(self.switch("A")["changed"])
