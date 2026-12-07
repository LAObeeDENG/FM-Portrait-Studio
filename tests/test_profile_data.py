from tempfile import TemporaryDirectory
import unittest

from mymod.store import Store
from mymod.profile_data import attribute_key


class RuntimeProfileDataTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.identity = {"name": "资料读取夹具", "game_version": "27.1.1",
                         "save_context": "测试职业生涯", "player_id": "5101"}
        self.evidence = "PersonPicture.PersonImage.m_imageAddressableID=newgen_5101"

    def bind(self, profile):
        return self.store.bind_game_player({**self.identity, "profile": profile})

    def test_portrait_evidence_survives_skin_changes_only_for_exact_player(self):
        from mymod.brief_export import _confirmed_newgen
        from mymod.careers import confirmed_witness

        current = "SI.UI.Image.m_imageAddressableID=newgen_5101"
        profile = {"is_newgen": True, "portrait_target_id": "r-5101", "date_of_birth": "2007-05-21"}
        for evidence in (self.evidence, current):
            player = self.bind({**profile, "portrait_evidence": evidence})
            self.assertEqual(player["portrait_evidence"], evidence)
            self.assertTrue(_confirmed_newgen(player))
            self.assertEqual(confirmed_witness(player), ("5101", "2007-05-21"))
        for invalid in (current + "0", current + " ", current.replace("SI.UI.Image", "Other")):
            with self.assertRaises(ValueError):
                self.bind({**profile, "portrait_evidence": invalid})
            wrong = {**player, "portrait_evidence": invalid}
            self.assertFalse(_confirmed_newgen(wrong))
            self.assertIsNone(confirmed_witness(wrong))

    def test_regenerated_false_requires_exact_person_and_cannot_override_newgen(self):
        evidence = 'Person.UniqueId=5101;Person.Regenerated=false'
        profile = {'portrait_target_id': '5101', 'is_newgen': False, 'portrait_evidence': evidence}
        for invalid in (evidence.replace('5101', '51010'), evidence.replace('false', 'true'),
                        evidence.replace('false', '0'), evidence.replace('false', 'False'), evidence + ' '):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.bind({**profile, 'portrait_evidence': invalid})
        for flag in ('false', 0, None):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                self.bind({**profile, 'is_newgen': flag})
        with self.assertRaises(ValueError):
            self.bind({**profile, 'portrait_target_id': 'r-5101', 'is_newgen': True})
        player = self.bind(profile)
        self.assertEqual(player['portrait_target_id'], '5101')
        self.assertIs(player['is_newgen'], False)
        self.assertEqual(player['provenance']['fields']['portrait_target_id']['evidence'], evidence)
        self.bind({'portrait_target_id': 'r-5101', 'is_newgen': True, 'portrait_evidence': self.evidence})
        known = self.bind(profile)
        self.assertEqual(known['portrait_target_id'], 'r-5101')
        self.assertIs(known['is_newgen'], True)
        self.assertEqual(known['portrait_evidence'], self.evidence)

    def test_legacy_schema_one_empty_containers_survive_the_next_read(self):
        key = self.bind({})['key']
        previous = self.store._player(key)
        previous.pop('provenance')
        previous.update(appearance=None, football_profile=None, kit_reference=None)
        player = self.bind({'appearance': {'hair_colour': '黑色'}, 'football_profile': {'attributes': {'盘带': 10}}})
        self.assertEqual(player['key'], key)
        self.assertEqual(player['appearance']['hair_colour'], '黑色')
        self.assertEqual(player['football_profile']['attributes'], {'盘带': 10})
        self.assertEqual(player['provenance']['fields']['appearance.hair_colour']['source'], 'game_read')

    def test_bound_hair_prefab_in_both_bridge_versions_and_photo_styles(self):
        guid = '8d712d716da290c4c9bc0b11323d5682'
        binding = ('PersonImage=newgen_5101; cache.RequestedID=5101; '
                   'OnDressed -> same portrait callback and displayed texture; '
                   'registry=PlayerPortraitRenderMale_HairRegistry/Update1; HairIndex=10; '
                   f'model=Short_11; GUID={guid}')
        structured = {'source': 'derived', 'model': 'Short_11', 'guid': guid,
                      'resource_id': 'newgen_5101', 'evidence': binding}
        legacy = {'source': 'derived', 'evidence': 'hair-model-v1 (docs/HAIR_MODELS.md); ' + binding}

        def read(meta):
            return self.bind({'is_newgen': True, 'portrait_target_id': 'r-5101', 'portrait_evidence': portrait_evidence,
                              'appearance': {'hair_style': None, 'hair_length': '短发'},
                              'provenance': {'fields': {'appearance.hair_style': meta}}})

        generic_binding = binding.replace('PersonImage=', 'SI.UI.Image=')
        for metadata, portrait_evidence, expected_binding in (
            (legacy, self.evidence, binding),
            (structured, self.evidence, binding),
            ({**structured, 'evidence': generic_binding}, 'SI.UI.Image.m_imageAddressableID=newgen_5101', generic_binding),
        ):
            player = read(metadata)
            expected = '顶部发束微微起伏，额前的短发向前翘起，两侧较贴头。'
            self.assertEqual(player['appearance']['hair_style'], expected)
            source = player['provenance']['fields']['appearance.hair_style']
            self.assertEqual(source['source'], 'derived')
            self.assertEqual(source['evidence'], 'hair-model-v2; ' + expected_binding)
            for style in ('studio', 'match'):
                self.assertEqual(self.store.prompt(player['key'], style)['facts']['发型'], expected)
            for wrong in ({**structured, 'resource_id': 'newgen_5102'},
                          {**legacy, 'evidence': legacy['evidence'].replace('RequestedID=5101', 'RequestedID=5102')}):
                self.assertEqual(read(wrong)['appearance']['hair_style'], expected)
            self.assertIsNone(read({**structured, 'guid': '0' * 32})['appearance'].get('hair_style'))
            self.assertNotIn('发型', self.store.prompt(player['key'], 'match')['facts'])
            self.assertIsNone(read({**structured, 'model': 'Short_13'})['appearance'].get('hair_style'))

    def test_native_hair_mapping_supplies_style_only_when_identified(self):
        player = self.bind({'appearance': {'hair_length': '中等长度'}})
        first = self.store.prompt(player['key'], 'studio')
        self.assertNotIn('发型', first['facts'])
        evidence = '夹具：人物与原头像纹理已绑定，模型资源经固定映射解释'
        updated = self.bind({'appearance': {'hair_style': '夹具发型', 'hair_length': '中等长度'},
                             'provenance': {'fields': {
                                 'appearance.hair_style': {'source': 'derived', 'evidence': evidence},
                                 'appearance.hair_length': {'source': 'derived'}}}})
        fields = updated['provenance']['fields']
        self.assertEqual(fields['appearance.hair_style']['source'], 'derived')
        self.assertEqual(fields['appearance.hair_style']['evidence'], evidence)
        self.assertEqual(fields['appearance.hair_length']['source'], 'game_read')
        second = self.store.prompt(player['key'], 'studio')
        self.assertIn('发型：夹具发型', second['text'])
        self.assertEqual(second['fact_sources']['发型'], '由已知资料计算')
        self.assertNotIn(evidence, second['text'])
        self.assertEqual(self.bind({})['appearance']['hair_style'], '夹具发型')
        unknown = {'appearance': {'hair_style': None}, 'provenance': {'fields': {
            'appearance.hair_style': {'source': 'derived', 'evidence': '夹具：已绑定到另一未映射模型'}}}}
        self.assertIsNone(self.bind(unknown)['appearance'].get('hair_style'))
        self.assertNotIn('发型', self.store.prompt(player['key'], 'studio')['facts'])
        for source in ('game_screen', 'user_provided'):
            with self.subTest(source=source):
                value = '人工记录 ' + source
                self.store.supplement_player(player['key'], {'appearance': {'hair_style': value}}, source=source)
                protected = self.bind(unknown)
                self.assertEqual(protected['appearance']['hair_style'], value)
                self.assertEqual(protected['provenance']['fields']['appearance.hair_style']['source'], source)

    def test_numeric_binding_and_confirmed_portrait_resource_remain_separate(self):
        original = self.bind({"club": "测试队"})
        self.assertIsNone(original.get("is_newgen"))
        self.assertIsNone(original.get("portrait_target_id"))
        confirmed = self.bind({"is_newgen": True, "portrait_target_id": "r-5101", "portrait_evidence": self.evidence})
        self.assertEqual(original["key"], confirmed["key"])
        self.assertEqual(confirmed["player_id"], "5101")
        self.assertIs(confirmed["is_newgen"], True)
        self.assertEqual(confirmed["portrait_target_id"], "r-5101")
        fields = confirmed["provenance"]["fields"]
        self.assertEqual(fields["player_id"]["source"], "game_read")
        self.assertEqual(fields["save_context"]["source"], "game_screen")
        self.assertEqual(fields["portrait_target_id"]["evidence"], self.evidence)
        reread = self.bind({})
        self.assertEqual(reread["portrait_target_id"], "r-5101")
        self.assertEqual(reread["portrait_evidence"], self.evidence)

    def test_beard_style_requires_same_person_and_reviewed_asset(self):
        from mymod.beard_models import BEARD_STYLES
        model, guid = 'Goatee', 'f8a07ba58c70ae94c9f122501b5a523c'
        description = BEARD_STYLES[model, guid]
        field = 'appearance.facial_hair_style'
        binding = {'source': 'derived', 'resource_id': 'newgen_5101', 'model': model, 'guid': guid,
                   'evidence': '当前球员、回调纹理、胡须注册表资源匹配'}

        def read(metadata, value=None):
            return self.bind({'is_newgen': True, 'portrait_target_id': 'r-5101', 'portrait_evidence': self.evidence,
                              'appearance': {'facial_hair_style': value},
                              'provenance': {'fields': {field: metadata}}})

        player = read(binding, '不能拿载荷中的自由文字当资源描述')
        self.assertEqual(player['appearance']['facial_hair_style'], description)
        self.assertEqual(player['provenance']['fields'][field]['source'], 'derived')
        for style in ('studio', 'match'):
            brief = self.store.prompt(player['key'], style)
            self.assertIn('胡须造型：' + description, brief['text'])
            self.assertNotIn(binding['evidence'], brief['text'])
            self.assertNotIn(guid, brief['text'])
        for different in ({**binding, 'resource_id': 'newgen_5102'}, {'source':'derived'}, {'source':'game_read'}):
            self.assertEqual(read(different, '无资源依据')['appearance']['facial_hair_style'], description)
        self.assertEqual(self.bind({})['appearance']['facial_hair_style'], description)
        self.assertIsNone(read({**binding, 'guid': '0'*32})['appearance']['facial_hair_style'])
        self.store.supplement_player(player['key'], {'appearance':{'facial_hair_style':'玩家补录的造型'}})
        self.assertEqual(read(binding)['appearance']['facial_hair_style'], '玩家补录的造型')
        self.assertNotIn('玩家补录的造型', self.store.prompt(player['key'], 'studio')['text'])

    def test_appearance_details_keep_manual_sources_when_runtime_changes_or_is_missing(self):
        proof = 'newgen_5101 -> RequestedID=5101 -> SI.Match.EyeColour.Blue=2'
        current = self.bind({'appearance': {'eye_colour': '蓝色', 'facial_hair': '短胡茬'},
                             'provenance': {'fields': {'appearance.eye_colour': {'evidence': proof}}}})
        key = current['key']
        self.assertEqual(current['provenance']['fields']['appearance.eye_colour']['evidence'], proof)
        old = self.store.prompt(key, 'studio')
        self.store.supplement_player(key, {'appearance': {'eye_colour': '绿色'}}, evidence='玩家确认')
        self.store.supplement_player(key, {'appearance': {'skin_details': '雀斑'}}, source='game_screen', evidence='旧头像')
        refreshed = self.bind({'appearance': {'eye_colour': '棕色', 'skin_details': '痣',
                                             'facial_hair': None, 'facial_hair_colour': '深棕色'}})
        self.assertEqual(refreshed['appearance'], {'eye_colour': '绿色', 'skin_details': '雀斑',
                                                   'facial_hair': '短胡茬', 'facial_hair_colour': '深棕色'})
        self.assertEqual(refreshed['provenance']['fields']['appearance.eye_colour']['source'], 'user_provided')
        self.assertEqual(refreshed['provenance']['fields']['appearance.skin_details']['source'], 'game_screen')
        self.assertEqual(self.bind({})['appearance'], refreshed['appearance'])
        latest = self.store.prompt(key, 'match')
        self.assertEqual(latest['player_snapshot']['appearance']['eye_colour'], '绿色')
        self.assertNotIn('眼色：绿色', latest['text'])
        self.assertNotIn(proof, latest['text'])
        self.assertEqual(self.store.state()['requests'][0], old)

    def test_appearance_unknown_codes_and_invalid_structures_cannot_create_facts(self):
        current = self.bind({'appearance': {'eye_colour': ' Unknown ', 'facial_hair': '-',
                                           'facial_hair_colour': '255', 'skin_details': None}})
        self.assertEqual(current['appearance'], {})
        before = self.store.state()
        for appearance in ({'eye_colour': 2}, {'skin_details': ['雀斑']}, {'facial_hair': True},
                           {'eye_shape': '细长眼'}, {'face_shape': '圆脸'}):
            with self.subTest(appearance=appearance), self.assertRaises(ValueError):
                self.bind({'club': '失败不能提交此值', 'appearance': appearance})
        self.assertEqual(self.store.state(), before)

    def test_save_birthday_age_and_input_sources_survive_partial_observations(self):
        player = self.bind({"save_date": "2030-08-19", "date_of_birth": "2010-08-20", "age": "77",
                            "provenance": {"fields": {"date_of_birth": {"evidence": "模拟年龄栏及生日"}}}})
        self.assertEqual(player["age"], 19)
        fields = player["provenance"]["fields"]
        self.assertEqual(fields["age"]["source"], "derived")
        self.assertEqual(fields["age"]["inputs"], ["date_of_birth", "save_date"])
        self.assertEqual(fields["date_of_birth"]["evidence"], "模拟年龄栏及生日")
        updated = self.bind({"save_date": "2030-08-20"})
        self.assertEqual(updated["age"], 20)
        self.assertEqual(updated["date_of_birth"], "2010-08-20")
        self.assertEqual(updated["provenance"]["fields"]["date_of_birth"], fields["date_of_birth"])

    def test_manual_and_screen_values_survive_another_runtime_read(self):
        player = self.bind({"nationality": "中国", "appearance": {"height_cm": "179.0"},
                            "football_profile": {"position": "边锋", "attributes": {"速度": "10-12"}}})
        key = player["key"]
        self.assertEqual(player["appearance"]["height_cm"], 179)
        self.store.supplement_player(key, {"appearance": {"hair_style": "短卷发"}},
                                     source="user_provided", evidence="玩家描述")
        self.store.supplement_player(key, {"appearance": {"weight_kg": "71"}, "date_of_birth": "2012-01-09"},
                                     source="game_screen", evidence="测试资料页截图")
        reread = self.bind({"save_date": "2030-01-08", "appearance": {"height_cm": 180, "weight_kg": 68,
                                                                     "hair_style": "直发"},
                            "date_of_birth": "2009-01-01", "football_profile": {"attributes": {"速度": "11–13"}}})
        self.assertEqual(reread["appearance"], {"height_cm": 180, "weight_kg": 71, "hair_style": "短卷发"})
        self.assertEqual(reread["football_profile"]["position"], "边锋")
        self.assertEqual(reread["football_profile"]["attributes"]["速度"], "11–13")
        self.assertEqual(reread["nationality"], "中国")
        self.assertEqual(reread["date_of_birth"], "2012-01-09")
        self.assertEqual(reread["age"], 17)
        fields = reread["provenance"]["fields"]
        self.assertEqual(fields["appearance.hair_style"]["source"], "user_provided")
        self.assertEqual(fields["appearance.weight_kg"]["source"], "game_screen")
        self.assertEqual(fields["appearance.height_cm"]["source"], "game_read")
        self.assertEqual(fields["date_of_birth"]["evidence"], "测试资料页截图")
        age_source = self.store.prompt(key, "match")["fact_sources"]["存档年龄（岁）"]
        self.assertIn("出生日期：游戏画面核对", age_source)
        self.assertIn("存档日期：游戏自动读取", age_source)

    def test_localized_attribute_ranges_reach_prompt_without_rounding(self):
        player = self.bind({"football_profile": {"attributes": {"镇定": "15–17", "领导力": "8-11"}}})
        first = self.store.prompt(player["key"], "match")
        self.assertEqual(first["facts"]["足球属性 · 镇定"], "15–17")
        self.assertEqual(first["fact_sources"]["足球属性 · 镇定"], "游戏自动读取")
        self.assertEqual(first["player_snapshot"]["football_profile"]["attributes"]["领导力"], "8-11")
        self.assertNotIn("15–17", first["text"])
        self.assertNotIn("〔游戏自动读取〕", first["text"])
        self.assertEqual(first["portrayal"]["selected"], "neutral")
        self.assertEqual(first["portrayal"]["evidence"], [])

    def test_bilingual_observation_preserves_manual_fields_and_confirms_screen_range(self):
        key = self.bind({})["key"]
        self.store.supplement_player(key, {"football_profile": {
            "role": "策应型前锋", "traits": ["背身拿球", "回撤接球"], "preferred_foot": "左脚",
            "attributes": {"dribbling": 12}}}, source="user_provided", evidence="玩家补充")
        self.store.supplement_player(key, {"football_profile": {"attributes": {"First Touch": "14–16"}}},
                                     source="game_screen", evidence="资料页记录")
        refreshed = self.bind({"football_profile": {"attributes": {"盘带": 18, "停球": "14-16"}},
                               "provenance": {"fields": {"football_profile.attributes.停球": {
                                   "evidence": "PlayerAttributesBlock: 停球 14-16"}}}})
        football = refreshed["football_profile"]
        self.assertEqual(football["attributes"], {"dribbling": 12, "First Touch": "14-16"})
        self.assertEqual(football["traits"], ["背身拿球", "回撤接球"])
        self.assertEqual(football["role"], "策应型前锋")
        self.assertEqual(football["preferred_foot"], "左脚")
        sources = refreshed["provenance"]["fields"]
        self.assertEqual(sources["football_profile.traits"]["source"], "user_provided")
        self.assertEqual(sources["football_profile.attributes.dribbling"]["source"], "user_provided")
        self.assertEqual(sources["football_profile.attributes.First Touch"]["evidence"], "PlayerAttributesBlock: 停球 14-16")
        self.assertEqual(attribute_key("FIRST-TOUCH"), attribute_key("停球"))
        self.assertNotEqual(attribute_key("爆发力"), attribute_key("速度"))
        self.store.supplement_player(key, {"football_profile": {"attributes": {"盘带": 14}}},
                                     source="user_provided", evidence="玩家订正")
        corrected = self.bind({})
        self.assertEqual(corrected["football_profile"]["attributes"], {"dribbling": 14, "First Touch": "14-16"})
        self.assertEqual(corrected["provenance"]["fields"]["football_profile.attributes.dribbling"]["evidence"],
                         "玩家订正")

    def test_unknown_scores_and_rejected_observations_do_not_create_ability(self):
        player = self.bind({"football_profile": {"attributes": {"速度": 12, "灵活": "—"}}})
        self.assertEqual(player["football_profile"]["attributes"], {"速度": 12})
        # An omitted field is not a new observation. An explicitly unscouted one is.
        self.assertEqual(self.bind({})["football_profile"]["attributes"]["速度"], 12)
        self.assertIsNone(self.bind({"football_profile": {"attributes": {"Pace": "-"}}})
                          ["football_profile"]["attributes"]["速度"])
        before = self.store.state()
        for attributes in ({"速度": "18–12"}, {"速度": 21}, {"速度": True}, {"速度": {"value": 18}},
                           {"停球": 17, "First Touch": 8}):
            with self.subTest(attributes=attributes), self.assertRaises(ValueError):
                self.bind({"club": "不应提交", "football_profile": {"attributes": attributes}})
        self.assertEqual(self.store.state(), before)

    def test_legacy_manual_facts_survive_first_runtime_binding(self):
        self.store.add_player({**self.identity, "source": "user_provided",
                               "football_profile": {"position": "中场", "attributes": {"pace": 11}}})
        current = self.bind({"football_profile": {"position": "前锋", "attributes": {"速度": 18, "灵活": "11–13"}}})
        self.assertEqual(current["football_profile"], {"position": "中场", "attributes": {"pace": 11, "灵活": "11–13"}})

    def test_matching_runtime_read_confirms_screen_transcription(self):
        key = self.bind({})["key"]
        self.store.supplement_player(key, {"appearance": {"height_cm": 168}}, source="game_screen", evidence="旧截图")
        confirmed = self.bind({"appearance": {"height_cm": 168}, "provenance": {"fields": {
            "appearance.height_cm": {"evidence": "当前资料页: 168厘米"}}}})
        self.assertEqual(confirmed["provenance"]["fields"]["appearance.height_cm"]["source"], "game_read")
        self.assertEqual(confirmed["provenance"]["fields"]["appearance.height_cm"]["evidence"], "当前资料页: 168厘米")

    def test_manual_cannot_change_portrait_target_identity_or_field_source(self):
        key = self.bind({})["key"]
        before = self.store.state()
        for patch, source in (({"portrait_target_id": "r-5101"}, "user_provided"), ({"is_newgen": True}, "game_screen"),
                              ({"portrait_evidence": self.evidence}, "user_provided"),
                              ({"club": "伪造自动读取"}, "game_read"), ({"player_id": "5102"}, "game_screen"),
                              ({"provenance": {"fields": {}}}, "game_screen")):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.store.supplement_player(key, patch, source=source)
        self.assertEqual(self.store.state(), before)

    def test_regular_manual_forms_cannot_introduce_native_identity_evidence(self):
        manual = {**self.identity, "source": "user_provided"}
        key = self.store.add_player(manual)["selected_key"]
        before = self.store.state()
        for protected in ({"is_newgen": True, "portrait_target_id": "r-5101", "portrait_evidence": self.evidence},
                          {"provenance": {"fields": {"is_newgen": {"source": "game_read"}}}},
                          {"provenance": {"runtime_observation": {"fields": {"player_id": "5101"}}}}):
            with self.subTest(protected=protected):
                with self.assertRaises(ValueError):
                    self.store.add_player({**manual, "player_id": "5102", **protected})
                with self.assertRaises(ValueError):
                    self.store.update_player(key, protected)
        self.assertEqual(self.store.state(), before)

    def test_contradictory_portrait_resource_does_not_commit_partial_fields(self):
        self.bind({"club": "原测试队"})
        before = self.store.state()
        for target, flag, evidence in (("5101", False, None),
                                       ("5101", False, "Person.UniqueId=51010;PersonPicture.PersonImage=person_default"),
                                       ("5101", False, "PersonPicture.PersonImage=person_default"),
                                       ("5101", False, "Person.UniqueId=5101;PersonPicture.PersonImage=person_default "),
                                       ("5101", False, "Person.UniqueId=5101"),
                                       ("5101", False, "SI.UI.Image.m_imageAddressableID=person_9999"),
                                       ("5101", False, "person_5101"), ("5101", False, self.evidence),
                                       ("r-5102", True, self.evidence), ("r-5101", False, self.evidence),
                                       ("r-5101", True, ""), ("r-5101", True,
                                       "PersonPicture.PersonImage.m_imageAddressableID=newgen_9999")):
            with self.subTest(target=target, flag=flag, evidence=evidence), self.assertRaises(ValueError):
                self.bind({"club": "不应提交", "is_newgen": flag, "portrait_target_id": target,
                           "portrait_evidence": evidence})
            self.assertEqual(self.store.state(), before)
