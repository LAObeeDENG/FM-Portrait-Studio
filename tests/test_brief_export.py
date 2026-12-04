import json
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from mymod.brief_export import export_player_brief, export_request
from mymod.locking import DataLock
from mymod.store import Store
from PIL import Image


ROOT = Path(__file__).resolve().parents[1] / 'tools'


class PlayerBriefTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = Store(self.root / "local")
        # Fixture values exercise the same data contract without touching the real career.
        self.raw = {"name": "资料导出夹具", "game_version": "FM27", "save_context": "测试生涯", "player_id": "940123"}
        profile = {"is_newgen": True, "portrait_target_id": "r-940123",
                   "portrait_evidence": "PersonPicture.PersonImage.m_imageAddressableID=newgen_940123",
                   "save_date": "2031-05-08", "club": "测试队", "nationality": "中国",
                   "appearance": {"height_cm": 178}, "football_profile": {"position": "边锋", "attributes": {"镇定": "14–17"}}}
        self.key = self.store.bind_game_player({**self.raw, "profile": profile})["key"]
        self.store.supplement_player(self.key, {"date_of_birth": "2012-05-09", "football_profile": {"attributes": {"速度": "10-12"}}},
                                     source="game_screen", evidence="临时夹具生日及模拟可见区间")
        self.store.supplement_player(self.key, {"appearance": {"weight_kg": 69}},
                                     source="user_provided", evidence="模拟手工记录")

    def test_manual_materials_only_include_prompt_and_instructions_and_preserve_edits(self):
        request = self.store.prompt(self.key, 'match')
        legacy = self.store.root / 'exports' / request['id'] / 'incoming'
        legacy.mkdir(parents=True)
        photo = legacy / '玩家原图.jpg'
        photo.write_bytes(b'original')
        folder = export_request(self.store, request)
        self.assertEqual(folder, self.store.root / 'manual_exports' / request['id'])
        self.assertEqual({p.name for p in folder.iterdir()}, {'prompt.txt', 'README.txt'})
        self.assertEqual((folder / 'prompt.txt').read_bytes(), request['text'].encode('utf-8'))
        readme = (folder / 'README.txt').read_text(encoding='utf-8')
        for word in (self.raw['name'], self.raw['player_id'], '赛场近景', request['id'], '无需附图', '导入图片', '预览', '采用'):
            self.assertIn(word, readme)
        self.assertIn(f"http://127.0.0.1:8765/?player_key={self.key}&request_id={request['id']}", readme)
        self.assertIn('run.py --dev', readme)
        (folder / 'README.txt').write_text('玩家备注', encoding='utf-8')
        self.assertEqual(export_request(self.store, request), folder)
        self.assertEqual((folder / 'README.txt').read_text(encoding='utf-8'), '玩家备注')
        (folder / 'prompt.txt').unlink()
        with self.assertRaisesRegex(ValueError, '已有素材包'):
            export_request(self.store, request)
        self.assertEqual(photo.read_bytes(), b'original')
        self.assertEqual(self.store.state()['requests'], [request])

    def test_manual_attachments_are_published_together_and_have_safe_names(self):
        encoded = io.BytesIO()
        Image.new('RGB', (20, 16), 'navy').save(encoded, 'PNG')
        self.store.set_team_kit(self.key, content=encoded.getvalue())
        self.store.save_original_portrait(self.key, 'newgen_940123', encoded.getvalue())
        request = self.store.prompt(self.key, 'studio', use_original_portrait=True)
        original, kit = request['references']
        target = self.store.root / 'manual_exports' / request['id']
        with self.assertRaisesRegex(ValueError, '文件名'):
            export_request(self.store, {**request, 'references': [{**kit, 'filename': '../kit.png'}]})
        with self.assertRaisesRegex(ValueError, 'kit.png.*缺失'):
            export_request(self.store, {**request, 'references': [original, {**kit, 'path': 'missing.png'}]})
        self.assertEqual(list(target.parent.iterdir()), [])
        self.assertEqual(export_request(self.store, request), target)
        self.assertEqual({p.name for p in target.iterdir()}, {'prompt.txt', 'README.txt', 'kit.png', 'game-portrait.png'})
        for ref in request['references']:
            self.assertEqual((target / ref['filename']).read_bytes(), (self.store.root / ref['path']).read_bytes())
        notes = (target / 'README.txt').read_text(encoding='utf-8')
        self.assertIn('游戏原始 3D', notes)
        self.assertIn('仅参考球衣', notes)

    def test_bundle_contains_two_persisted_requests_range_and_field_sources(self):
        self.store.select("demo-a")
        folder = export_player_brief(self.store, self.key)
        self.assertTrue(folder.is_relative_to(self.store.root / "player_briefs"))
        self.assertFalse((self.store.root / "manual_exports").exists())
        self.assertFalse((self.store.root / "exports").exists())
        snapshot = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        saved = Store(self.store.root).state()
        self.assertEqual(saved["selected_key"], "demo-a")
        self.assertEqual(saved["accepted"], {})
        self.assertEqual(saved["candidates"], [])
        self.assertEqual(len(saved["requests"]), 2)
        requests = json.loads((folder / "requests.json").read_text(encoding="utf-8"))
        readme = (folder / "README.md").read_text(encoding="utf-8")
        self.assertIn('run.py --dev', readme)
        table = (folder / "sources.md").read_text(encoding="utf-8")
        self.assertIn("游戏画面核对", table)
        self.assertIn("模拟可见区间", table)
        self.assertIn("人工补充", table)
        self.assertIn("| 发型 | 未知 | 未知 |", table)
        self.assertIn("摄影与造型判断", table)
        for style in ("studio", "match"):
            request = requests[style]
            self.assertIn(request, saved["requests"])
            self.assertEqual(request["player_snapshot"], snapshot)
            self.assertEqual(request["player_key"], self.key)
            self.assertEqual(request["identity_mode"], "redesign")
            self.assertEqual(request["provider_id"], "manual")
            self.assertIsNone(request["reference_id"])
            text = (folder / (style + ".txt")).read_text(encoding="utf-8")
            self.assertEqual(text, request["text"])
            self.assertEqual(request['facts']['足球属性 · 速度'], '10-12')
            self.assertEqual(request['facts']['足球属性 · 镇定'], '14–17')
            self.assertNotIn('10-12', text)
            self.assertNotIn('〔', text)
            self.assertIn("年龄（岁）：18", text)
            self.assertIn(request['portrayal']['text'], text)
            self.assertIn("出生日期：游戏画面核对", request["fact_sources"]["存档年龄（岁）"])
            self.assertIn("存档日期：游戏自动读取", request["fact_sources"]["存档年龄（岁）"])
            self.assertNotIn("肤色", request["facts"])
            self.assertNotIn(self.raw["save_context"], text)
            self.assertIn(f"http://127.0.0.1:8765/?player_key={self.key}&request_id={request['id']}", readme)

    def test_reject_sample_unverified_or_existing_destination_without_creating_requests(self):
        unverified = self.store.bind_game_player({**self.raw, "player_id": "940124"})["key"]
        manual_r_uid = self.store.add_player({**self.raw, "player_id": "r-940125"})["selected_key"]
        for key in ("demo-a", unverified, manual_r_uid):
            with self.subTest(key=key), self.assertRaises(ValueError):
                export_player_brief(self.store, key)
        with self.assertRaises(FileExistsError):
            export_player_brief(self.store, self.key, self.root)
        self.assertFalse(self.store.state()["requests"])

    def test_draft_preserves_screen_facts_without_claiming_a_newgen_or_applying(self):
        key = self.store.bind_game_player({**self.raw, "player_id": "940126"})["key"]
        self.store.supplement_player(key, {"football_profile": {"position": "中场", "attributes": {"速度": "10–12"}}},
                                     source="game_screen", evidence="临时资料页截图")
        with self.assertRaises(ValueError):
            export_player_brief(self.store, key)
        with self.assertRaises(ValueError):
            export_player_brief(self.store, "demo-a", draft=True)
        before = self.store.state()
        folder = export_player_brief(self.store, key, draft=True)
        self.assertTrue(folder.name.startswith("draft-"))
        player = next(p for p in before["players"] if p["key"] == key)
        snapshot = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        # kit_role belongs to the web projection, not the persisted player snapshot.
        self.assertEqual(snapshot, {k: v for k, v in player.items() if k != 'kit_role'})
        self.assertIsNone(snapshot.get("is_newgen"))
        self.assertIsNone(snapshot.get("portrait_target_id"))
        self.assertEqual(snapshot["provenance"]["fields"]["football_profile.position"]["source"], "game_screen")
        for name in ("README.md", "sources.md"):
            first_paragraph = (folder / name).read_text(encoding="utf-8").split("\n\n")[1]
            self.assertIn("资料草稿", first_paragraph)
            self.assertIn("随机人资源标记与 r- 映射待实机确认", first_paragraph)
        saved = Store(self.store.root).state()
        self.assertEqual(saved["players"], before["players"])
        self.assertEqual(saved["accepted"], before["accepted"])
        self.assertEqual(saved.get("game_applied"), before.get("game_applied"))
        self.assertEqual(saved["candidates"], before["candidates"])
        self.assertEqual(len(saved["requests"]), 2)
        for brief in saved["requests"]:
            self.assertEqual(brief["provider_id"], "manual")
            self.assertEqual(brief["identity_mode"], "redesign")
            self.assertEqual(brief['facts']['足球属性 · 速度'], '10–12')
            self.assertNotIn('10–12', brief['text'])
            self.assertEqual((folder / (brief["style"] + ".txt")).read_text(encoding="utf-8"), brief["text"])

    def test_export_with_accepted_face_fixes_match_reference_and_preserves_history(self):
        initial = self.store.prompt(self.key, 'studio', identity_mode='redesign')
        encoded = io.BytesIO()
        Image.new('RGB', (16, 16), 'blue').save(encoded, 'PNG')
        self.store.import_candidate(initial['id'], 'reference-fixture.png', encoded.getvalue())
        candidate = self.store.state()['candidates'][-1]
        self.store.accept(self.key, candidate['id'])
        before = self.store.state()
        old_record = (self.store.root / 'candidates' / candidate['id'] / 'record.json').read_bytes()
        folder = export_player_brief(self.store, self.key)
        requests = json.loads((folder / 'requests.json').read_text(encoding='utf-8'))
        self.assertEqual(requests['studio']['identity_mode'], 'redesign')
        self.assertIsNone(requests['studio']['reference_id'])
        self.assertEqual(requests['match']['identity_mode'], 'preserve')
        self.assertEqual(requests['match']['reference_id'], candidate['id'])
        self.assertEqual((folder / 'reference.png').read_bytes(), self.store.image_path(candidate['id']).read_bytes())
        self.assertIn('同一名球员', (folder / 'match.txt').read_text(encoding='utf-8'))
        self.assertEqual(self.store.state()['requests'][:len(before['requests'])], before['requests'])
        self.assertEqual(self.store.state()['accepted'], before['accepted'])
        self.assertEqual(self.store.state()['candidates'], before['candidates'])
        self.assertEqual((self.store.root / 'candidates' / candidate['id'] / 'record.json').read_bytes(), old_record)
        self.assertEqual(json.loads((folder / 'trial_log.json').read_text(encoding='utf-8'))['photos'], [])

    def test_offline_script_honors_service_lock_then_exports(self):
        target = self.root / "out"
        script = [sys.executable, str(ROOT / "scripts" / "export_player_brief.py"), self.key,
                  "--data-dir", str(self.store.root), "--destination", str(target)]
        lock = DataLock(self.store.root)
        try:
            blocked = subprocess.run(script, capture_output=True, timeout=10)
        finally:
            lock.close()
        self.assertNotEqual(blocked.returncode, 0)
        self.assertFalse(target.exists())
        result = subprocess.run(script, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((target / "studio.txt").is_file())
        self.assertTrue((target / "match.txt").is_file())
