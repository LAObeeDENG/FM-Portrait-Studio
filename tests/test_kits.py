import io
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mymod.brief_export import export_player_brief
from mymod.store import Store
from PIL import Image


def image_bytes(colour):
    output = io.BytesIO()
    Image.new('RGB', (120, 180), colour).save(output, 'PNG')
    return output.getvalue()


class TeamKitTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(Path(directory.name))
        self.players = []
        for index, (club, save) in enumerate((('测试甲队', '测试存档'), ('测试甲队', '测试存档'),
                                             ('测试乙队', '测试存档'), ('测试甲队', '另一个存档'))):
            self.players.append(self.store.bind_game_player({
                'name': f'开发夹具{index}', 'player_id': str(91000 + index), 'game_version': 'FM27',
                'save_context': save, 'profile': {'club': club}}))
        self.key = self.players[0]['key']

    def observe_game_kit(self, description, club='测试甲队'):
        return self.store.bind_game_player({
            'name': '开发夹具0', 'player_id': '91000', 'game_version': 'FM27',
            'save_context': '测试存档', 'profile': {
                'club': club, 'game_kit': None if description is None else
                    {'club': club, 'description': description}}})

    def test_game_style_is_text_shared_only_with_the_same_club_and_career(self):
        self.observe_game_kit('蓝色主体，白色竖条纹')
        first = self.store.prompt(self.key, 'studio')
        same_club = self.store.prompt(self.players[1]['key'], 'match')
        self.assertEqual(first['kit_reference'], same_club['kit_reference'])
        self.assertEqual(first['references'], [])
        self.assertIn('蓝色主体，白色竖条纹', first['text'])
        self.assertNotIn('kit.png', first['text'])
        for player in self.players[2:]:
            self.assertIsNone(self.store.prompt(player['key'], 'studio')['kit_reference'])
        self.observe_game_kit('白色主体，蓝色领边')
        self.assertIn('白色主体，蓝色领边', self.store.prompt(self.key, 'match')['text'])
        self.assertEqual(self.store.data['requests'][0], first)

    def test_keeper_and_outfield_select_change_and_remove_only_their_own_kit(self):
        self.observe_game_kit('外场游戏款')
        self.store.data['game_kits'][0].pop('role')  # Existing untagged kit.
        self.store.set_team_kit(self.key, description='外场上传款', content=image_bytes('blue'))
        self.store.data['team_kits'][0].pop('role')
        keeper = self.players[1]
        context = {field: keeper[field] for field in ('name', 'player_id', 'game_version', 'save_context')}
        profile = {'club': keeper['club'], 'football_profile': {'position': '门将'}}
        self.store.bind_game_player({**context, 'profile': profile})
        key = keeper['key']
        self.assertIsNone(self.store.assets(key)['kit_selection'])
        legacy = deepcopy(self.store._player(key))
        legacy['kit_reference'] = {'primary_colour': '过往外场颜色'}
        self.assertNotIn('过往外场颜色', self.store.prompt(key, 'studio', player_snapshot=legacy)['text'])
        self.store.bind_game_player({**context, 'profile': {**profile, 'game_kit': {
            'club': keeper['club'], 'role': 'keeper', 'description': '门将游戏款'}}})
        first = self.store.prompt(key, 'match')
        self.assertIn('门将游戏款', first['text'])
        self.store.set_team_kit(key, description='门将上传款', content=image_bytes('yellow'))
        self.assertEqual(self.store.assets(key)['kit_selection']['role'], 'keeper')
        self.assertEqual(self.store.assets(self.key)['kit_selection']['description'], '外场上传款')
        self.store.set_team_kit(key, source_mode='game')
        self.assertEqual(self.store.assets(key)['kit_selection']['description'], '门将游戏款')
        self.store.bind_game_player({**context, 'profile': {**profile, 'game_kit': None}})
        self.assertIsNone(self.store.assets(key)['kit_selection'])
        self.store.set_team_kit(self.key, source_mode='game')
        self.assertEqual(self.store.assets(self.key)['kit_selection']['description'], '外场游戏款')
        self.assertEqual(self.store.data['requests'][-1], first)

    def test_switch_back_to_game_style_keeps_historical_uploaded_image(self):
        self.observe_game_kit('游戏款为蓝色条纹')
        self.store.set_team_kit(self.key, description='上传款为红色主体', content=image_bytes('red'))
        uploaded = self.store.prompt(self.key, 'studio')
        self.assertIn('上传款为红色主体', uploaded['text'])
        self.assertEqual(uploaded['kit_reference']['source_mode'], 'reference')
        self.assertNotIn('游戏款为蓝色条纹', uploaded['text'])
        old_image = self.store.root / uploaded['references'][0]['path']
        self.store.set_team_kit(self.key, source_mode='game')
        game = self.store.prompt(self.key, 'match')
        self.assertEqual(game['kit_reference']['source_mode'], 'game')
        self.assertIn('球衣：游戏款为蓝色条纹', game['text'].splitlines())
        self.assertNotIn('上传款为红色主体', game['text'])
        self.assertEqual(game['references'], [])
        self.assertTrue(old_image.is_file())
        self.assertEqual(self.store.data['requests'][0], uploaded)

    def test_missing_observation_is_compatible_but_null_clears_the_game_style(self):
        self.observe_game_kit('开发蓝款')
        self.store.bind_game_player({'name': '开发夹具0', 'player_id': '91000', 'game_version': 'FM27',
                                     'save_context': '测试存档', 'profile': {'club': '测试甲队'}})
        self.assertIn('开发蓝款', self.store.prompt(self.key, 'studio')['text'])
        self.observe_game_kit(None)
        self.assertIsNone(self.store.prompt(self.key, 'studio')['kit_reference'])
        self.observe_game_kit('开发蓝款')
        self.observe_game_kit(None, club='转会新队')
        self.assertIsNone(self.store.prompt(self.key, 'studio')['kit_reference'])
        self.assertIn('开发蓝款', self.store.prompt(self.players[1]['key'], 'studio')['text'])

    def test_conflicting_club_or_missing_current_club_does_not_clear_another_teams_kit(self):
        self.observe_game_kit('开发蓝款')
        self.store.bind_game_player({'name': '开发夹具0', 'player_id': '91000', 'game_version': 'FM27',
                                     'save_context': '测试存档', 'profile': {'game_kit': None}})
        self.assertIn('开发蓝款', self.store.prompt(self.key, 'studio')['text'])
        self.store.supplement_player(self.key, {'club': '临时人工值'})
        self.store.supplement_player(self.key, {'club': '测试甲队'})
        self.observe_game_kit(None, club='实际游戏队')
        self.assertIn('开发蓝款', self.store.prompt(self.players[1]['key'], 'studio')['text'])
        self.observe_game_kit('其他游戏队白款', club='实际游戏队')
        self.assertEqual(self.store._player(self.key)['club'], '测试甲队')
        self.assertIn('开发蓝款', self.store.prompt(self.players[1]['key'], 'studio')['text'])

    def test_club_reuse_across_styles_and_replacement_keeps_old_request(self):
        self.store.set_team_kit(self.key, label='开发蓝款', description='蓝色主体，白色领边',
                                source='明确开发夹具', content=image_bytes('blue'))
        first = self.store.prompt(self.key, 'studio', identity_mode='redesign')
        second = self.store.prompt(self.players[1]['key'], 'match', identity_mode='redesign')
        self.assertEqual(first['kit_reference'], second['kit_reference'])
        self.assertIsNone(first['reference_id'])
        self.assertEqual([ref['purpose'] for ref in first['references']], ['kit'])
        self.assertIn('kit.png', first['text'])
        old_path = self.store.root / first['references'][0]['path']
        with Image.open(old_path) as image:
            self.assertEqual(image.size, (120, 180))  # Shirt is not square-cropped like a portrait.
        for player in self.players[2:]:
            self.assertIsNone(self.store.prompt(player['key'], 'studio')['kit_reference'])
        self.store.set_team_kit(self.key, label='开发红款', description='红色主体',
                                source='另一开发夹具', content=image_bytes('red'))
        current = self.store.prompt(self.key, 'studio')
        self.assertNotEqual(current['kit_reference']['id'], first['kit_reference']['id'])
        self.assertEqual(self.store.data['requests'][0], first)
        self.assertTrue(old_path.exists())

    def test_two_reference_roles_export_and_single_image_model_fallback(self):
        self.observe_game_kit('游戏红色条纹')
        request = self.store.prompt(self.key, 'studio')
        self.store.import_candidate(request['id'], 'face-fixture.png', image_bytes('grey'))
        candidate = self.store.data['candidates'][-1]
        self.store.accept(self.key, candidate['id'])
        self.store.set_team_kit(self.key, description='蓝色主体，白色领边', source='开发夹具',
                                content=image_bytes('blue'))
        folder = export_player_brief(self.store, self.key, draft=True)
        requests = json.loads((folder / 'requests.json').read_text(encoding='utf-8'))
        self.assertEqual([r['purpose'] for r in requests['studio']['references']], ['kit'])
        self.assertEqual([r['purpose'] for r in requests['match']['references']], ['identity', 'kit'])
        self.assertEqual((folder / 'reference.png').read_bytes(), self.store.image_path(candidate['id']).read_bytes())
        self.assertEqual((folder / 'kit.png').read_bytes(), (self.store.root / requests['studio']['references'][0]['path']).read_bytes())
        self.assertTrue(Path(str(folder) + '.zip').exists())
        self.assertIn('服装', (folder / 'attachments.md').read_text(encoding='utf-8'))
        config = {'schema_version': 1, 'providers': [{
            'id': 'single', 'models': [{'id': 'one', 'capabilities': {
                'text_to_image': True, 'reference_images': True, 'max_reference_images': 1}}]}]}
        (self.store.root / 'providers.json').write_text(json.dumps(config), encoding='utf-8')
        one = self.store.prompt(self.key, 'match', identity_mode='preserve', provider_id='single', model_id='one')
        self.assertEqual([r['purpose'] for r in one['references']], ['identity'])
        self.assertIn('蓝色主体', one['text'])
        self.assertNotIn('游戏红色条纹', one['text'])
        self.assertNotIn('kit.png', one['text'])
        self.assertTrue(one['kit_selection']['image_path'])
        self.assertIsNone(one['kit_reference']['image_path'])

    def test_description_only_and_explicit_snapshot_do_not_overwrite_player(self):
        self.store.set_team_kit(self.key, description='蓝色短袖、浅色领缘', source='开发画面说明')
        original = deepcopy(self.store._player(self.key))
        snapshot = deepcopy(original)
        snapshot['football_profile'] = {'position': '前腰', 'attributes': {'passing': 11, 'vision': 6, 'first_touch': 9}}
        folder = export_player_brief(self.store, self.key, draft=True, player_snapshot=snapshot)
        request = json.loads((folder / 'requests.json').read_text(encoding='utf-8'))['studio']
        self.assertEqual(request['references'], [])
        self.assertIn('蓝色短袖、浅色领缘', request['text'])
        self.assertEqual(request['player_snapshot'], snapshot)
        self.assertEqual(self.store._player(self.key), original)
        self.assertFalse((folder / 'kit.png').exists())
        bad = {**snapshot, 'player_id': '99123'}
        with self.assertRaises(ValueError):
            self.store.prompt(self.key, 'studio', player_snapshot=bad)
