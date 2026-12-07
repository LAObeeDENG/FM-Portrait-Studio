import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from mymod.fm import PACK
from mymod.native_bridge import NativeBridge
from mymod.store import Store
from PIL import Image


class NativeApplyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.graphics = root / "Football Manager 27" / "graphics"
        self.graphics.mkdir(parents=True)
        self.store = Store(root / "local")
        self.bridge = NativeBridge(self.store)
        self.save = "原生头像测试存档"
        self.settings = self.store.root / "native-settings.json"
        self.settings.write_text(json.dumps({"enabled": True, "save_context": self.save,
                                             "graphics_dir": str(self.graphics)}), encoding="utf-8")
        self.primary = self.open_player("test-panel-a", "测试球员 A", "5101")
        self.pack = self.graphics / PACK / self.primary["player_id"]

    def open_player(self, view_id, name, player_id, save=None):
        return self.bridge.context({"view_id": view_id, "name": name, "player_id": player_id,
                                    "game_version": "27.1.1", "save_context": save or self.save,
                                    "profile": {"portrait_target_id": player_id, "is_newgen": False,
                                                "portrait_evidence": f"Person.UniqueId={player_id};PersonPicture.PersonImage=person_default"}})

    def incoming(self, context, color="red"):
        brief = self.bridge.prepare({"view_id": context["view_id"], "player_key": context["player_key"],
                                     "style": "studio", "identity_mode": "redesign"})
        # Legacy inbox import remains readable, but prepare no longer creates it.
        incoming = self.store.root / 'exports' / brief['id'] / 'incoming'
        incoming.mkdir(parents=True)
        with Image.new("RGB", (100, 120), color) as photo:
            photo.save(incoming / "candidate.png")
        return {"view_id": context["view_id"], "player_key": context["player_key"], "request_id": brief["id"]}

    def new_candidate(self, context, color):
        result = self.bridge.import_inbox(self.incoming(context, color))
        self.assertEqual(result["imported_count"], 1)
        self.assertEqual(result["errors"], [])
        return result["candidates"][-1]["id"]

    def mapped_png(self):
        mapping = ET.parse(self.pack / "config.xml").findall(".//list/record")
        self.assertEqual(len(mapping), 1)
        return self.pack / (mapping[0].attrib["from"] + ".png")

    def test_inbox_is_idempotent_and_requires_matching_player_and_view(self):
        body = self.incoming(self.primary)
        other = self.open_player("test-panel-b", "测试球员 B", "5102")
        for invalid in ({**body, "view_id": "missing-view"},
                        {**body, "view_id": other["view_id"]},
                        {**body, "view_id": other["view_id"], "player_key": other["player_key"]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.bridge.import_inbox(invalid)
        first = self.bridge.import_inbox(body)
        second = self.bridge.import_inbox(body)
        self.assertEqual(first["imported_count"], 1)
        self.assertEqual(second["imported_count"], 0)
        self.assertEqual(first["candidates"], second["candidates"])
        self.assertEqual(self.store.state()["accepted"], {})
        self.assertFalse(self.pack.exists())

    def test_reopened_panel_recovers_its_players_request_but_other_save_cannot(self):
        original = self.incoming(self.primary)
        second = self.open_player("test-panel-a-reopened", self.primary["name"], self.primary["player_id"])
        other_save = self.open_player("test-panel-other-save", self.primary["name"], self.primary["player_id"],
                                      save="另外一个职业生涯测试存档")
        with self.assertRaises(ValueError):
            self.bridge.import_inbox({**original, "view_id": other_save["view_id"], "player_key": other_save["player_key"]})
        self.assertEqual(self.store.state()["candidates"], [])
        result = self.bridge.import_inbox({**original, "view_id": second["view_id"]})
        self.assertEqual(result["imported_count"], 1)
        self.assertEqual(result["candidates"][0]["request_id"], original["request_id"])
        self.assertEqual(result["view_id"], second["view_id"])

    def test_simultaneous_inbox_imports_create_only_one_candidate(self):
        body = self.incoming(self.primary)
        start = Barrier(2)

        def attempt():
            start.wait(timeout=5)
            return self.bridge.import_inbox(body)["imported_count"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(attempt) for _ in range(2)]
            counts = sorted(attempt.result(timeout=10) for attempt in attempts)
        self.assertEqual(counts, [0, 1])
        self.assertEqual(len(self.store.state()["candidates"]), 1)

    def test_stock_resource_binds_automatically_and_can_restore(self):
        page = dict(view_id='unknown-panel', name='测试真人', player_id='5300',
                    game_version='27.1.1', save_context=self.save)
        context = self.bridge.context(page)
        request = {**context, 'candidate_id': self.new_candidate(context, 'red')}
        folder = self.graphics / PACK / '5300'
        with self.assertRaises(ValueError):
            self.bridge.apply(request)
        self.assertFalse(folder.exists())
        context = self.bridge.context({**page, 'view_id': 'stock-panel', 'profile': {
            'is_newgen': False, 'portrait_target_id': '5300',
            'portrait_evidence': 'SI.UI.Image.m_imageAddressableID=person_5300'}})
        result = self.bridge.apply({**context, 'candidate_id': request['candidate_id']})
        self.assertEqual(result['portrait_target_id'], '5300')
        self.assertTrue((folder / 'config.xml').exists())
        self.assertEqual(self.bridge.restore(context)['mode'], 'original')
        reopened = self.bridge.context({**page, 'view_id': 'reopen-panel'})
        self.assertEqual(reopened['portrait_target_id'], '5300')
        self.assertEqual(self.bridge.apply({**reopened, 'candidate_id': request['candidate_id']})['mode'], 'candidate')

    def test_default_silhouette_cannot_override_newgen_detected_in_another_view(self):
        page = dict(view_id='old-panel', name='测试随机人', player_id='5400',
                    game_version='27.1.1', save_context=self.save)
        context = self.bridge.context(page)
        cid = self.new_candidate(context, 'blue')
        fresh = self.bridge.context({**page, 'view_id': 'new-panel', 'profile': {
            'is_newgen': True, 'portrait_target_id': 'r-5400',
            'portrait_evidence': 'SI.UI.Image.m_imageAddressableID=newgen_5400'}})
        with self.assertRaises(ValueError):
            self.bridge.apply({**context, 'candidate_id': cid})
        later = self.open_player('stock-panel', page['name'], '5400')
        self.assertEqual(later['portrait_target_id'], 'r-5400')
        self.assertFalse((self.graphics / PACK / '5400').exists())
        self.assertEqual(self.bridge.apply({**fresh, 'candidate_id': cid})['portrait_target_id'], 'r-5400')

    def test_unapplied_silhouette_expires_when_next_view_has_no_evidence(self):
        cid = self.new_candidate(self.primary, 'blue')
        page = dict(name=self.primary['name'], player_id='5101', game_version='27.1.1', save_context=self.save)
        blank = self.bridge.context({**page, 'view_id': 'blank-panel'})
        self.assertIsNone(blank['portrait_target_id'])
        player = self.store._player(blank['player_key'])
        for field in ('portrait_target_id', 'is_newgen', 'portrait_evidence'):
            self.assertNotIn(field, player['provenance']['fields'])
            self.assertIsNone(player.get(field))
        for stale in (blank, self.primary):
            with self.assertRaises(ValueError):
                self.bridge.apply({**stale, 'candidate_id': cid})
        self.assertFalse(self.pack.exists())
        verified = self.open_player('verified-panel', page['name'], '5101')
        self.bridge.apply({**verified, 'candidate_id': cid})
        applied = self.bridge.context({**page, 'view_id': 'applied-panel'})
        self.assertEqual(applied['portrait_target_id'], '5101')
        self.bridge.restore(applied)
        restored = self.bridge.context({**page, 'view_id': 'restored-panel'})
        self.assertEqual(restored['portrait_target_id'], '5101')

    def test_newgen_can_restore_previous_numeric_mapping_then_apply_same_candidate(self):
        cid = self.new_candidate(self.primary, 'blue')
        first = self.bridge.apply({**self.primary, 'candidate_id': cid})
        self.bridge.refresh_result({**first, 'succeeded': True})
        page = dict(name=self.primary['name'], player_id='5101', game_version='27.1.1', save_context=self.save)
        fresh = self.bridge.context({**page, 'view_id': 'newgen-panel', 'profile': {
            'is_newgen': True, 'portrait_target_id': 'r-5101',
            'portrait_evidence': 'SI.UI.Image.m_imageAddressableID=newgen_5101'}})
        panel = self.bridge.portraits(fresh['player_key'], fresh['view_id'])
        self.assertIsNone(panel['applied_candidate_id'])
        self.assertTrue(panel['can_restore_original'])
        self.assertEqual(panel['accepted_id'], cid)
        with self.assertRaisesRegex(ValueError, '恢复游戏原头像'):
            self.bridge.apply({**fresh, 'candidate_id': cid})
        removed = self.bridge.restore(fresh)
        self.assertEqual(removed['portrait_target_id'], '5101')
        self.assertEqual(list(self.pack.iterdir()), [])
        self.bridge.refresh_result({**removed, 'succeeded': True})
        reopened = self.bridge.context({**page, 'view_id': 'again-panel'})
        self.assertEqual(reopened['portrait_target_id'], 'r-5101')
        applied = self.bridge.apply({**reopened, 'candidate_id': cid})
        self.assertEqual(applied['portrait_target_id'], 'r-5101')
        self.assertTrue((self.graphics / PACK / 'r-5101' / 'config.xml').is_file())

    def test_apply_rechecks_identity_candidate_and_configured_save(self):
        own = self.new_candidate(self.primary, "red")
        other = self.open_player("test-panel-b", "测试球员 B", "5102")
        theirs = self.new_candidate(other, "blue")
        apply = {**self.primary, "candidate_id": own}
        for changes in ({"name": other["name"]}, {"player_id": other["player_id"]}, {"save_context": "其他存档"},
                        {"view_id": other["view_id"]}, {"player_key": other["player_key"]}, {"candidate_id": theirs}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.bridge.apply({**apply, **changes})
        self.settings.write_text(json.dumps({"enabled": True, "save_context": "另一个存档",
                                             "graphics_dir": str(self.graphics)}), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.bridge.apply(apply)
        self.assertFalse(self.pack.exists())
        self.assertEqual(self.store.state()["accepted"], {})

    def test_numeric_mapping_backup_and_refresh_are_recorded(self):
        cid = self.new_candidate(self.primary, "red")
        key = self.primary["player_key"]
        apply = {**self.primary, "candidate_id": cid}
        result = self.bridge.apply(apply)
        self.assertEqual(result["portrait_target_id"], "5101")
        self.assertEqual(result["refresh_status"], "pending")
        before_refresh = self.bridge.portraits(key, self.primary["view_id"])
        self.assertEqual(before_refresh["accepted_id"], cid)
        self.assertIsNone(before_refresh["applied_candidate_id"])
        image = self.mapped_png().read_bytes()
        self.assertEqual(image, self.store.image_path(cid).read_bytes())
        mapping = ET.parse(self.pack / "config.xml").findall(".//list/record")
        self.assertEqual([m.get("to") for m in mapping], ["graphics/pictures/person/5101/portrait"])
        manifest = json.loads((Path(result["backup_dir"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["identity"]["save_context"], self.save)
        self.assertTrue(all(value is None for value in manifest["before"].values()))
        saved = Store(self.store.root).state()
        self.assertEqual(saved["accepted"], {key: cid})
        self.assertEqual(saved["game_applied"][key]["refresh_status"], "pending")
        with self.assertRaises(ValueError):
            self.bridge.refresh_result({**apply, "candidate_id": "stale", "succeeded": True})
        pending = self.store.data['game_applied'][key]
        with patch.object(self.store, '_commit', side_effect=OSError('模拟刷新保存失败')):
            with self.assertRaisesRegex(OSError, '模拟刷新保存失败'):
                self.bridge.refresh_result({**apply, 'operation_id': result['operation_id'], 'succeeded': True})
        self.assertEqual(self.store.data['game_applied'][key], pending)
        self.assertEqual(pending['refresh_status'], 'pending')
        self.bridge.refresh_result({**apply, "operation_id": result['operation_id'], "succeeded": True, "message": "测试刷新完成"})
        self.assertEqual(pending['refresh_status'], 'pending')
        self.assertEqual(self.bridge.portraits(key, self.primary["view_id"])["applied_candidate_id"], cid)
        saved = Store(self.store.root).state()
        self.assertEqual(saved["game_applied"][key]["refresh_status"], "completed")

    def test_already_applied_retry_preserves_the_original_backup(self):
        cid = self.new_candidate(self.primary, "red")
        body = {**self.primary, "candidate_id": cid}
        first = self.bridge.apply(body)
        backup = Path(first["backup_dir"])
        self.assertTrue((backup / "manifest.json").is_file())
        again = self.bridge.apply(body)
        self.assertEqual(again["status"], "already_applied")
        self.assertEqual(again["backup_dir"], first["backup_dir"])
        self.assertEqual(again["written_files"], [])
        self.assertEqual(self.mapped_png().read_bytes(), self.store.image_path(cid).read_bytes())
        saved = Store(self.store.root).state()["game_applied"][self.primary["player_key"]]
        self.assertEqual(saved["backup_dir"], first["backup_dir"])

    def test_failed_state_commit_restores_previous_png_mapping_and_acceptance(self):
        key = self.primary["player_key"]
        previous = self.new_candidate(self.primary, "red")
        result = self.bridge.apply({**self.primary, "candidate_id": previous})
        self.bridge.refresh_result({**self.primary, "candidate_id": previous, "operation_id": result['operation_id'], "succeeded": True})
        old_png = self.mapped_png().read_bytes()
        old_xml = (self.pack / "config.xml").read_bytes()
        replacement = self.new_candidate(self.primary, "blue")
        self.assertEqual(self.store.state()["accepted"], {key: previous})
        prior_state = self.store.state()["game_applied"]
        prior_events = list(self.store.data['events'])
        with patch.object(self.store, "_commit", side_effect=OSError("模拟磁盘提交失败")):
            with self.assertRaisesRegex(OSError, "模拟磁盘提交失败"):
                self.bridge.apply({**self.primary, "candidate_id": replacement})
        self.assertEqual(self.mapped_png().read_bytes(), old_png)
        self.assertEqual((self.pack / "config.xml").read_bytes(), old_xml)
        self.assertEqual(self.store.data['accepted'], {key: previous})
        self.assertEqual(self.store.data['game_applied'], prior_state)
        self.assertEqual(self.store.data['events'], prior_events)
        saved = Store(self.store.root).state()
        self.assertEqual(saved["accepted"], {key: previous})
        self.assertEqual(saved["game_applied"], prior_state)
