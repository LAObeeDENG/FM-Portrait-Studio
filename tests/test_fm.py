from pathlib import Path
import hashlib
import json
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from mymod import fm
from PIL import Image


class PortraitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.graphics = root / "Football Manager 27" / "graphics"
        self.graphics.parent.mkdir()
        self.backups = root / "backup"
        self.image = root / "sample.png"
        Image.new("RGB", (512, 512), "red").save(self.image)
        self.player = {"source": "user_provided", "name": "Test", "game_version": "27.1.1",
                       "save_context": "Sandbox", "player_id": "r-12345"}
        self.pack = self.graphics / fm.PACK / "r-12345"

    def apply(self, **overrides):
        return fm.apply_portrait({**self.player, **overrides}, self.image, self.graphics, self.backups)

    def remove(self, **overrides):
        return fm.remove_portrait({**self.player, **overrides}, self.graphics, self.backups,
                                  portrait_target_id="r-12345",
                                  expected_sha256=hashlib.sha256(self.image.read_bytes()).hexdigest())

    def test_remove_reveals_game_original_and_can_undo_the_removal(self):
        self.apply()
        Image.new("RGB", (512, 512), "blue").save(self.image)
        self.apply()  # A second real portrait must not reveal the first on removal.
        before = {p.name: p.read_bytes() for p in self.pack.iterdir()}
        self.assertEqual(len(before), 3)
        other = self.graphics / "third-party" / "config.xml"
        other.parent.mkdir()
        foreign = b'<record from="other" to="graphics/pictures/person/r-999/portrait"/>'
        other.write_bytes(foreign)

        result = self.remove()
        self.assertEqual(result['status'], 'original')
        self.assertEqual(set(result['written_files']), {str(self.pack / name) for name in before})
        self.assertEqual(list(self.pack.iterdir()), [])
        self.assertEqual(other.read_bytes(), foreign)
        manifest = json.loads((Path(result['backup_dir']) / 'manifest.json').read_text())
        self.assertEqual(manifest['schema'], 2)
        self.assertEqual(manifest['after'], dict.fromkeys(before))
        again = self.remove()
        self.assertEqual((again['status'], again['written_files'], again['backup_dir']), ('already_original', [], None))
        self.pack.rmdir()
        self.assertEqual(self.remove()['status'], 'already_original')
        self.assertEqual(list(self.pack.iterdir()), [])
        fm.restore_portrait(result['backup_dir'], self.graphics)
        self.assertEqual({p.name: p.read_bytes() for p in self.pack.iterdir()}, before)

    def test_remove_checks_owner_expected_image_version_and_extra_files(self):
        fm.apply_portrait(self.player, self.image, self.graphics, self.backups, portrait_target_id="r-12345")
        version = next(self.pack.glob('portrait-*.png'))
        for field in ('name', 'save_context'):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, '其他姓名/存档'):
                self.remove(**{field: 'another'})
        extra = self.pack / 'notes.txt'
        extra.write_text('keep')
        with self.assertRaisesRegex(ValueError, '额外'):
            self.remove()
        self.assertEqual(extra.read_text(), 'keep')
        extra.unlink()
        for path in (version, self.pack / 'portrait.png', self.pack / 'config.xml'):
            with self.subTest(file=path.name):
                original = path.read_bytes()
                path.write_bytes(b'external edit')
                with self.assertRaises(ValueError):
                    self.remove()
                self.assertEqual(path.read_bytes(), b'external edit')
                path.write_bytes(original)
        self.assertEqual(len(list(self.backups.iterdir())), 1)

    def test_remove_rolls_back_a_partial_unlink_and_supports_legacy_mapping(self):
        self.apply()
        before = {p.name: p.read_bytes() for p in self.pack.iterdir()}
        actual = fm._write
        def fail_image(path, data):
            if path == self.pack / 'portrait.png' and data is None:
                raise OSError('image locked')
            actual(path, data)
        with patch.object(fm, '_write', side_effect=fail_image), self.assertRaisesRegex(OSError, 'image locked'):
            self.remove()
        self.assertEqual({p.name: p.read_bytes() for p in self.pack.iterdir()}, before)
        self.assertEqual(self.remove()['status'], 'original')
        self.assertEqual(list(self.pack.iterdir()), [])

    def test_map_one_player_and_restore_in_order(self):
        other = self.graphics / "another pack"
        other.mkdir(parents=True)
        existing = b'<record><list id="maps"><record from="abc" to="graphics/pictures/person/r-999/portrait"/></list></record>'
        (other / "config.xml").write_bytes(existing)
        first = self.apply()
        cfg = ET.parse(self.pack / "config.xml").findall(".//list/record")
        self.assertEqual([row.attrib for row in cfg], [{"from": "portrait", "to": "graphics/pictures/person/r-12345/portrait"}])
        self.assertEqual(self.apply()["status"], "already_applied")
        previous = (self.pack / "portrait.png").read_bytes()
        Image.new("RGB", (512, 512), "blue").save(self.image)
        second = self.apply()
        with self.assertRaisesRegex(ValueError, "之后已被修改"):
            fm.restore_portrait(first["backup_dir"], self.graphics)
        backup = Path(second["backup_dir"])
        self.assertEqual((backup / "portrait.png").read_bytes(), previous)
        fm.restore_portrait(backup, self.graphics)
        self.assertEqual((self.pack / "portrait.png").read_bytes(), previous)
        self.assertEqual(fm.restore_portrait(backup, self.graphics)["status"], "already_restored")
        fm.restore_portrait(first["backup_dir"], self.graphics)
        self.assertFalse(self.pack.exists())
        self.assertEqual((other / "config.xml").read_bytes(), existing)

    def test_identity_and_invalid_image_rejected_before_writing(self):
        for change in ({"source": "synthetic"}, {"player_id": "12345"}, {"save_context": ""},
                       {"game_version": "25"}, {"name": ""}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.apply(**change)
        self.image.write_bytes(b"not an image")
        with self.assertRaises(OSError):
            self.apply()
        self.assertFalse(self.graphics.exists())

    def test_known_other_mapping_is_preserved(self):
        other = self.graphics / "pack" / "config.xml"
        other.parent.mkdir(parents=True)
        previous = b'<record from="foreign" to="graphics/pictures/person/r-12345/portrait"/>'
        other.write_bytes(previous)
        with self.assertRaisesRegex(ValueError, "另一个头像包"):
            self.apply()
        self.assertEqual(other.read_bytes(), previous)
        self.assertFalse((self.pack / "portrait.png").exists())

    def test_verified_stock_and_newgen_ids_get_distinct_mappings(self):
        stock = {**self.player, "player_id": "12345", "source": "game_read"}
        saved = fm.apply_portrait(stock, self.image, self.graphics, self.backups,
                                  portrait_target_id="12345")
        self.apply()
        stock_pack = self.graphics / fm.PACK / "12345"
        stock_config = ET.parse(stock_pack / "config.xml").find(".//list/record")
        self.assertEqual(stock_config.get("to"), "graphics/pictures/person/12345/portrait")
        referenced = stock_pack / (stock_config.get("from") + ".png")
        self.assertEqual(referenced.read_bytes(), self.image.read_bytes())
        self.assertEqual(fm.restore_portrait(saved["backup_dir"], self.graphics)["status"], "restored")
        self.assertFalse(stock_pack.exists())
        self.assertTrue((self.pack / "portrait.png").is_file())

    def test_new_image_gets_a_new_resource_name_and_restores_legacy_pack(self):
        first = self.apply()
        # Prior releases emitted schema 1 with just portrait.png and config.xml.
        manifest_path = Path(first["backup_dir"]) / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["schema"] = 1
        manifest_path.write_text(json.dumps(manifest))
        original = self.image.read_bytes()
        Image.new("RGB", (512, 512), "blue").save(self.image)
        second = self.apply()
        stem = ET.parse(self.pack / "config.xml").find(".//list/record").get("from")
        self.assertRegex(stem, r"^portrait-[0-9a-f]{16}$")
        versioned = self.pack / (stem + ".png")
        self.assertEqual(versioned.read_bytes(), self.image.read_bytes())
        self.assertEqual(self.apply()["status"], "already_applied")
        fm.restore_portrait(second["backup_dir"], self.graphics)
        self.assertFalse(versioned.exists())
        self.assertEqual((self.pack / "portrait.png").read_bytes(), original)
        fm.restore_portrait(first["backup_dir"], self.graphics)
        self.assertFalse(self.pack.exists())

    def test_explicit_newgen_target_from_numeric_game_binding(self):
        saved = fm.apply_portrait({**self.player, "source": "game_read", "player_id": "12345"},
                                  self.image, self.graphics, self.backups, portrait_target_id="r-12345")
        self.assertEqual(ET.parse(self.pack / "config.xml").find(".//list/record").get("to"),
                         "graphics/pictures/person/r-12345/portrait")
        self.assertFalse((self.graphics / fm.PACK / "12345").exists())
        fm.restore_portrait(saved["backup_dir"], self.graphics)
        self.assertFalse(self.pack.exists())

    def test_verified_target_cannot_strip_newgen_prefix_or_change_identity(self):
        for uid, target in (("12345", "r-12346"), ("r-12345", "12345"), ("12345", "12346"),
                            ("0", "0"), ("../123", "../123")):
            with self.subTest(uid=uid, target=target), self.assertRaises(ValueError):
                fm.apply_portrait({**self.player, "player_id": uid}, self.image, self.graphics,
                                  self.backups, portrait_target_id=target)
        self.assertFalse(self.graphics.exists())

    def test_same_uid_in_different_save_needs_restore(self):
        first = self.apply()
        with self.assertRaisesRegex(ValueError, "其他姓名/存档"):
            self.apply(save_context="Second save")
        fm.restore_portrait(first["backup_dir"], self.graphics)
        self.assertEqual(self.apply(save_context="Second save")["status"], "applied")

    def test_partial_write_rolls_back(self):
        actual = fm._write
        def fail_config(path, data):
            if path == self.pack / "config.xml" and data is not None:
                raise OSError("config locked")
            return actual(path, data)
        with patch.object(fm, "_write", side_effect=fail_config), self.assertRaisesRegex(OSError, "config locked"):
            self.apply()
        self.assertFalse((self.pack / "portrait.png").exists())
        self.assertFalse((self.pack / "config.xml").exists())
        self.assertEqual(len(list(self.backups.glob("*/manifest.json"))), 1)

    def test_restore_double_failure_names_backup_and_preserves_original_error(self):
        backup = self.apply()["backup_dir"]
        with patch.object(fm, "_set_files", side_effect=[OSError("restore failed"), OSError("rollback failed")]):
            with self.assertRaises(OSError) as error:
                fm.restore_portrait(backup, self.graphics)
        self.assertIn(str(backup), str(error.exception))
        self.assertIn("rollback failed", str(error.exception))
        self.assertEqual(str(error.exception.__cause__), "restore failed")

    def test_edited_or_corrupt_backup_is_preserved(self):
        first = self.apply()
        Image.new("RGB", (512, 512), "green").save(self.image)
        backup = Path(self.apply()["backup_dir"])
        (backup / "portrait.png").write_bytes(b"wrong content")
        with self.assertRaisesRegex(ValueError, "备份内容"):
            fm.restore_portrait(backup, self.graphics)
        self.assertEqual((self.pack / "portrait.png").read_bytes(), self.image.read_bytes())
        (self.pack / "portrait.png").write_bytes(b"third party edit")
        with self.assertRaisesRegex(ValueError, "在此备份之后"):
            fm.restore_portrait(first["backup_dir"], self.graphics)
        self.assertEqual((self.pack / "portrait.png").read_bytes(), b"third party edit")
