from io import BytesIO
import base64
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mymod.native_bridge import NativeBridge
from mymod.profile_data import ATTRIBUTE_LABELS
from mymod.store import Store
from PIL import Image


class NativeBridgeTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.bridge = NativeBridge(self.store)
        # All runtime observations in this test suite are simulated fixtures.
        self.observed = {"view_id": "test-view-1", "game_version": "FM27", "save_context": "测试存档",
                         "name": "夹具球员 A", "player_id": "r-1001"}

    def add_photo(self, key, view):
        player = next(p for p in self.store.state()['players'] if p['key'] == key)
        self.bridge.context({'view_id': view, **{field: player[field]
                            for field in ('name', 'game_version', 'save_context', 'player_id')}})
        brief = self.bridge.prepare({"view_id": view, "player_key": key, "style": "studio"})
        with Image.new("RGB", (32, 32), "red") as image, BytesIO() as output:
            image.save(output, "PNG")
            state = self.store.import_candidate(brief["id"], "fixture.png", output.getvalue())
        return state["candidates"][-1]

    def test_release_targets_only_bound_session_and_preserves_request_and_export(self):
        bound = self.bridge.context({**self.observed, 'session_id': 'game-A'})
        key, view = bound['player_key'], bound['view_id']
        options = {'view_id': view, 'player_key': key, 'style': 'studio'}
        brief = self.bridge.prepare(options)
        self.assertNotIn('export_directory', brief)
        self.assertFalse((self.store.root / 'exports').exists())
        self.assertFalse((self.store.root / 'manual_exports').exists())
        self.bridge.export({**options, 'request_id': brief['id']})
        self.bridge.context({**self.observed, 'view_id': 'A-second', 'session_id': 'game-A'})
        self.bridge.context({**self.observed, 'view_id': 'B-first', 'session_id': 'game-B'})
        self.assertEqual(self.bridge.release({'session_id':'game-B', 'view_id':view}), {'released':0})
        self.assertEqual(self.bridge.release({'session_id':'game-A', 'view_id':view}), {'released':1})
        with self.assertRaises(ValueError):
            self.bridge.prepare(options)
        with self.assertRaises(ValueError):
            self.bridge.portraits(key, view)
        self.assertEqual(self.bridge.release({'session_id':'game-A'}), {'released':1})
        self.assertEqual(self.bridge.release({'session_id':'game-A'}), {'released':0})
        self.assertEqual(self.bridge.portraits(key, 'B-first')['player_key'], key)
        self.assertEqual(self.store.data['requests'][0]['id'], brief['id'])
        self.assertEqual((self.store.root/'manual_exports'/brief['id']/'prompt.txt').read_text('utf8'), brief['text'])

    def test_direct_import_without_export_and_explicit_export_checks_player(self):
        bound = self.bridge.context(self.observed)
        options = {key: bound[key] for key in ('view_id', 'player_key')}
        brief = self.bridge.prepare({**options, 'style': 'studio'})
        other = self.bridge.context({**self.observed, 'view_id': 'other', 'player_id': '1002', 'name': '夹具球员 B'})
        with self.assertRaises(ValueError):
            self.bridge.export({**other, 'request_id': brief['id']})
        with Image.new('RGB', (32, 32), 'blue') as image, BytesIO() as output:
            image.save(output, 'PNG')
            result = self.bridge.import_file({**options, 'request_id': brief['id'], 'filename': 'test.png',
                                             'image_base64': base64.b64encode(output.getvalue()).decode()})
        self.assertEqual(result['imported_count'], 1)
        self.assertIsNone(result['accepted_id'])
        self.assertFalse((self.store.root / 'exports').exists())
        self.assertFalse((self.store.root / 'manual_exports').exists())

    def test_prepare_refreshes_bound_player_and_kit_in_one_commit(self):
        first = self.bridge.context({**self.observed, 'profile': {'club':'甲队'}})
        key = first['player_key']
        options = {'view_id':first['view_id'], 'player_key':key, 'style':'studio'}
        old = self.bridge.prepare(options)
        fresh = {**self.observed, **options, 'profile':{
            'club':'乙队', 'save_date':'2032-03-31', 'football_profile':{'position':'门将', 'attributes':{'反应':'11–13'}},
            'appearance':{'hair_colour':'黑色'},
            'game_kit':{'club':'乙队', 'role':'keeper', 'description':'紫色门将服'}}}
        with patch.object(self.store, '_commit', wraps=self.store._commit) as commit:
            current = self.bridge.prepare(fresh)
            self.assertEqual(commit.call_count, 1)
        self.assertIn('紫色门将服', current['text'])
        self.assertEqual(current['player_snapshot']['save_date'], '2032-03-31')
        self.assertEqual(self.store.data['requests'][0]['player_snapshot']['club'], '甲队')
        self.assertEqual(self.store.data['requests'][0]['text'], old['text'])
        before = self.store.state()
        for field in ('name','player_id','save_context'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.bridge.prepare({**fresh, field:'不匹配'})
        with patch.object(self.store, '_commit', side_effect=OSError('test')), self.assertRaises(OSError):
            self.bridge.prepare({**fresh, 'profile':{'club':'丙队'}})
        self.assertEqual(self.store.state(), before)
        hidden = self.bridge.prepare({**fresh, 'profile':{}})
        snapshot = hidden['player_snapshot']
        self.assertEqual(snapshot['football_profile']['attributes'], {})
        self.assertIsNone(snapshot['football_profile']['position'])
        self.assertIsNone(snapshot['club'])
        self.assertIsNone(hidden['kit_selection'])
        self.assertIn('黑色', hidden['text'])
        saved = self.store._player(key)
        self.assertEqual(saved['club'], '乙队')
        self.assertEqual(saved['football_profile']['attributes'], {'反应':'11–13'})

    def test_full_visible_profile_can_be_prepared_repeatedly_with_all_evidence(self):
        attributes = {name: 12 for name in list(ATTRIBUTE_LABELS.values())[:36]}
        evidence = 'PlayerAttributesBlock/AttributeBadge: current visible score and matched row label. ' * 3
        fields = {'football_profile.attributes.' + name: {'source': 'game_read', 'evidence': evidence}
                  for name in attributes}
        profile = {'football_profile': {'position': '后卫', 'attributes': attributes},
                   'provenance': {'fields': fields}}
        observed = {**self.observed, 'profile': profile}
        bound = self.bridge.context(observed)
        self.assertGreater(len(json.dumps(self.store._player(bound['player_key']), ensure_ascii=False)), 20000)
        options = {**observed, 'player_key': bound['player_key'], 'style': 'studio'}
        first = self.bridge.prepare(options)
        profile['football_profile']['attributes']['爆发力'] = 15
        current = self.bridge.prepare({**options, 'style': 'match'})
        snapshot = current['player_snapshot']
        self.assertEqual(snapshot['football_profile']['attributes'], attributes)
        self.assertEqual(snapshot['provenance']['fields']['football_profile.attributes.爆发力']['evidence'], evidence)
        self.assertEqual(snapshot['provenance']['runtime_observation']['fields']['profile'], profile)
        self.assertEqual(first['player_snapshot']['football_profile']['attributes']['爆发力'], 12)
        with self.assertRaisesRegex(ValueError, '单名球员资料过长'):
            self.store.add_player({'source': 'user_provided', 'name': '手工球员', 'game_version': 'FM27',
                                   'save_context': '测试', 'player_id': '2002',
                                   'provenance': {'record': '补充说明' * 5001}})

    def test_actual_observed_fields_only_and_web_selection_independent(self):
        selected_key = self.store.state()["selected_key"]
        origin = self.bridge.context({**self.observed, "save_date": "2031-09-01"})
        reread = self.bridge.context({**self.observed, "view_id": "test-view-2"})
        self.assertEqual(origin["player_key"], reread["player_key"])
        self.assertEqual(origin["save_date"], "2031-09-01")
        self.assertIsNone(reread["save_date"])
        self.assertEqual(origin['generation_catalog']['default_provider'], 'manual')
        self.assertEqual(origin['generation_catalog']['providers'][0]['models'][0]['id'], 'manual')
        state = self.store.state()
        player = next(p for p in state["players"] if p["key"] == origin["player_key"])
        self.assertEqual(player["source"], "game_read")
        self.assertFalse(player["appearance"])
        self.assertEqual(state["selected_key"], selected_key)

    def test_missing_identity_and_unobserved_fields_do_not_create_players(self):
        before = self.store.state()["players"]
        for field in ("view_id", "game_version", "save_context", "name", "player_id"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.bridge.context({**self.observed, field: ""})
        with self.assertRaises(ValueError):
            self.bridge.context({**self.observed, "source": "game_read", "appearance": {"hair_colour": "黑"}})
        self.assertEqual(self.store.state()["players"], before)

    def test_manual_record_matches_runtime_alias_and_keeps_accepted_identity(self):
        manual = self.store.add_player({
            "name": self.observed["name"], "save_context": self.observed["save_context"],
            "game_version": "27.1.1", "player_id": "1001", "appearance": {"hair_colour": "深棕色"},
            "date_of_birth": "2010-09-01", "save_date": "2030-08-31",
        })
        key = manual["selected_key"]
        photo = self.add_photo(key, "earlier-view")
        self.store.accept(key, photo["id"])
        self.store.select("demo-a")

        result = self.bridge.context({**self.observed, "save_date": "2030-09-01"})
        self.assertEqual(result["player_key"], key)
        self.assertEqual(result["player_id"], "r-1001")
        brief = self.bridge.prepare({"view_id": result["view_id"], "player_key": key,
                                     "style": "match", "use_reference": True})
        self.assertEqual((brief["view_id"], brief["player_key"]), (result["view_id"], key))
        self.assertIsInstance(brief["text"], str)
        self.assertIn("深棕色", brief["text"])
        self.assertEqual(brief["reference_id"], photo["id"])
        player = brief["player_snapshot"]
        self.assertEqual(player["age"], 20)
        self.assertEqual(player["source"], "user_provided")
        observed = player["provenance"]["runtime_observation"]["fields"]
        self.assertEqual(observed["player_id"], "r-1001")
        self.assertNotIn("appearance", observed)
        state = self.store.state()
        self.assertEqual(state["selected_key"], "demo-a")
        self.assertEqual(len(state["players"]), len(manual["players"]))
        self.assertEqual(state["accepted"], {key: photo["id"]})

    def test_conflicting_runtime_name_preserves_previous_identity(self):
        self.bridge.context(self.observed)
        before = self.store.state()["players"]
        with self.assertRaisesRegex(ValueError, "姓名"):
            self.bridge.context({**self.observed, "name": "夹具球员 B", "view_id": "other-view"})
        self.assertEqual(self.store.state()["players"], before)

    def test_same_uid_across_saves_isolates_metadata_and_late_results(self):
        origin = self.bridge.context(self.observed)
        left = origin["player_key"]
        photo = self.add_photo(left, "test-view-1")
        self.store.accept(left, photo["id"])
        other = self.bridge.context({**self.observed, "view_id": "test-view-2", "save_context": "另一个测试存档"})
        right = other["player_key"]
        self.assertNotEqual(left, right)
        later = self.add_photo(right, "test-view-2")
        latest = self.bridge.portraits(right, "test-view-2")
        self.assertEqual([c["id"] for c in latest["candidates"]], [later["id"]])
        self.assertIsNone(latest["reference_url"])
        late = self.bridge.portraits(left, "test-view-1")
        self.assertEqual(late["view_id"], "test-view-1")
        self.assertEqual(late["player_key"], left)
        self.assertEqual([c["id"] for c in late["candidates"]], [photo["id"]])
        self.assertEqual(late["reference_url"], photo["image_url"])
        self.bridge.context({**self.observed, "view_id": "test-view-3"})
        reference = self.bridge.prepare({"view_id": "test-view-3", "player_key": left,
                                         "style": "match", "use_reference": True})
        self.assertEqual(reference["view_id"], "test-view-3")
        self.assertEqual(reference["reference_id"], photo["id"])
        self.assertFalse(reference["api_configured"])
        self.assertEqual(self.store.state()["accepted"], {left: photo["id"]})
        self.store.image_path(photo["id"]).unlink()
        self.assertIsNone(self.bridge.portraits(left, "test-view-3")["reference_url"])

    def test_missing_reference_and_sample_player_cannot_prepare_native_request(self):
        context = self.bridge.context(self.observed)
        with self.assertRaises(ValueError):
            self.bridge.prepare({**context, "style": "match", "use_reference": True})
        with self.assertRaises(ValueError):
            self.bridge.prepare({**context, "style": "match", "use_reference": "false"})
        with self.assertRaises(ValueError):
            self.bridge.prepare({"view_id": "test", "player_key": "demo-a", "style": "studio"})
        self.assertEqual(self.store.state()["requests"], [])
