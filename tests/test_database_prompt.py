"""A saved attribute reading changes only this request, never the observed page."""
from copy import deepcopy
from concurrent.futures import Future
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from mymod.career_runtime import CareerRuntime
from mymod.native_bridge import NativeBridge
from mymod.saved_attributes import index_players
from mymod.store import Store


class DatabasePromptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        self.runtime = CareerRuntime(self.store)
        self.addCleanup(self.runtime.close)
        self.runtime.current = {'session_id': 'session', 'load_id': 'load', 'game_version': 'FM27',
                                'status': 'ready', 'save_context': 'career', 'career_id': 'career',
                                'snapshot_id': 'snapshot', 'save_path': str(self.store.root / 'career.fm')}
        self.bridge = NativeBridge(self.store, self.runtime)
        self.profile = {'date_of_birth': '2001-01-02', 'save_date': '2026-07-30',
                        'football_profile': {'position': 'MC', 'attributes':
                            {'vision': '11–16', 'passing': '14–19', 'first_touch': '14–20'}}}
        self.context = self.bridge.context({'view_id': 'view', 'session_id': 'session', 'load_id': 'load',
                                           'game_version': 'FM27', 'name': '数据库测试人物', 'player_id': '101',
                                           'profile': self.profile})
        self.body = {key: self.context[key] for key in ('view_id', 'player_key', 'name', 'player_id', 'save_context')}
        self.body.update(style='match', profile=self.profile)
        self.reading = {'attributes': {'vision': 14, 'passing': 17, 'first_touch': 16},
                        'source': {'kind': 'save_file', 'career_id': 'career', 'snapshot_id': 'snapshot',
                                   'read_revision': self.runtime.read_revision,
                                   'player_id': '101', 'save_path': str(self.store.root / 'career.fm'),
                                   'save_date': '2026-07-29', 'build': 'test-build', 'known_build': False,
                                   'parser_version': 'test'},
                        'evidence': '已绑定存档；保存日期2026-07-29；测试读取器'}

    def loan_index(self, position='MC'):
        contract = SimpleNamespace(on_loan=True, loan_parent_club_uid=1, loan_parent_club_name='母队甲',
                                   loan_start=date(2026, 1, 1), loan_end=date(2026, 8, 30))
        player = SimpleNamespace(unique_id=101, birth_date=date(2001, 1, 2), club_uid=2, club_name='租借乙队',
                                 club_short_name='乙队', contract=contract, natural_positions=(position,),
                                 attributes=SimpleNamespace(pace=12))
        task = self.runtime.attribute_future = Future()
        task.set_result((index_players([player]), {**self.reading['source'], 'save_date':'2026-07-30'}))

    def test_loan_uses_registered_club_for_view_and_both_styles_without_changing_kit_owner(self):
        self.loan_index()
        for uid, club, shirt in [('102','母队甲','黄色母队款'), ('103','乙队','蓝色租借款')]:
            self.store.bind_game_player(dict(name=club, player_id=uid, game_version='FM27', save_context='career',
                profile={'club':club, 'game_kit':{'club':club,'description':shirt}}))
        raw = {**self.profile, 'club':'母队甲', 'game_kit':None}
        opened = self.bridge.context(dict(view_id='loan', session_id='session', load_id='load',
            game_version='FM27', name=self.body['name'], player_id='101', profile=raw))
        assets = self.bridge.assets(opened['player_key'], 'loan')
        self.assertEqual(assets['club'], '乙队')
        for style in ('studio','match'):
            result = self.bridge.prepare({**self.body, 'view_id':'loan', 'style':style, 'profile':raw})
            self.assertEqual(result['player_snapshot']['club'], '乙队')
            self.assertIn('蓝色租借款', result['text'])
            self.assertNotIn('母队甲', result['text'])
            self.assertEqual(result['player_snapshot']['provenance']['runtime_observation']['fields']['profile'], raw)
        self.assertEqual(len(self.store.data['game_kits']), 2)
        with self.assertRaisesRegex(ValueError,'球队'):
            self.bridge.team_kit(dict(view_id='loan',player_key=opened['player_key'],action='remove',expected_club='母队甲'))

    def test_live_loan_and_recall_override_old_save_and_do_not_relabel_shirts(self):
        self.loan_index()
        for direction, other, club, expected in [('to','新队','母队甲','新队'), ('current',None,'母队甲','母队甲'),
                                                  ('from','母队甲','新队','新队')]:
            profile = {**self.profile, 'club':club,'save_date':'2026-08-01',
                       'team_context':dict(direction=direction,playing_team=club,other_team=other),
                       'game_kit':{'club':club,'description':'原队款'}}
            result = self.bridge.prepare({**self.body,'profile':profile})
            self.assertEqual(result['player_snapshot']['club'],expected)
            if club != expected:
                self.assertNotIn('原队款',result['text'])
        for day,club in [('2026-09-01','母队甲'),('2026-07-30','新队'),('2026-08-02','母队甲')]:
            profile = {**self.profile,'club':club,'save_date':day}
            self.assertEqual(self.bridge.prepare({**self.body,'profile':profile})['player_snapshot']['club'],club)

    def test_late_index_does_not_allow_changing_parent_kit_and_recovers_hidden_keeper(self):
        self.runtime.attribute_future = Future()
        raw = {'club': '母队甲', 'save_date': '2026-07-30'}
        opened = self.bridge.context(dict(view_id='late', session_id='session', load_id='load',
            game_version='FM27', name=self.body['name'], player_id='101', profile=raw))
        key = opened['player_key']
        with self.assertRaisesRegex(ValueError, '球队'):
            self.bridge.team_kit(dict(view_id='late', player_key=key, action='remove', expected_club='母队甲'))
        self.bridge.context(dict(view_id='pending', session_id='session', load_id='load', game_version='FM27',
            name=self.body['name'], player_id='101', profile={**self.profile, 'club':'母队甲'}))
        with self.assertRaisesRegex(ValueError, '球队'):
            self.bridge.team_kit(dict(view_id='pending', player_key=key, action='remove', expected_club='母队甲'))
        self.loan_index('GK')
        with self.assertRaisesRegex(ValueError, '球队'):
            self.bridge.team_kit(dict(view_id='late', player_key=key, action='remove', expected_club='母队甲'))
        self.store.bind_game_player(dict(name='门将', player_id='104', game_version='FM27', save_context='career',
            profile={'club':'乙队', 'game_kit':{'club':'乙队', 'role':'keeper', 'description':'绿色门将款'}}))
        result = self.bridge.prepare({**self.body, 'view_id':'late', 'profile':raw})
        self.assertIn('绿色门将款', result['text'])
        self.assertEqual(self.bridge.assets(key, 'late')['kit_selection']['role'], 'keeper')
        self.assertEqual(self.bridge.team_kit(dict(view_id='late', player_key=key, action='remove',
            expected_club='乙队'))['kit_selection']['role'], 'keeper')

    def test_ambiguous_club_with_unrelated_or_expired_loan_does_not_reuse_old_kit(self):
        self.loan_index()
        reverse = {**self.profile, 'club':None, 'team_context':
            dict(direction='unknown', playing_team='乙队', other_team='母队甲')}
        self.assertEqual(self.bridge.prepare({**self.body, 'profile':reverse})['player_snapshot']['club'], '乙队')
        for day, other in [('2026-07-30', '无关球队'), ('2026-09-01', None)]:
            raw = {**self.profile, 'save_date':day, 'club':None, 'team_context':
                dict(direction='unknown', playing_team='母队甲', other_team=other)}
            result = self.bridge.prepare({**self.body, 'profile':raw})
            self.assertIsNone(result['player_snapshot']['club'])
            self.assertIsNone(result['kit_selection'])

    def test_database_request_keeps_page_evidence_and_fallback_does_not_reuse_exact_values(self):
        with patch.object(self.runtime, 'player_attributes', return_value=self.reading):
            result = self.bridge.prepare(self.body)
        snapshot = result['player_snapshot']
        self.assertEqual(snapshot['football_profile']['attributes'], self.reading['attributes'])
        self.assertEqual(result['attribute_source'], self.reading['source'])
        self.assertEqual(snapshot['save_date'], '2026-07-30')
        self.assertEqual(snapshot['provenance']['runtime_observation']['fields']['profile'], self.profile)
        stored = self.store._player(self.context['player_key'])
        self.assertEqual(stored['football_profile']['attributes'], self.profile['football_profile']['attributes'])
        for key in self.reading['attributes']:
            item = snapshot['provenance']['fields']['football_profile.attributes.' + key]
            self.assertEqual(item['evidence'], self.reading['evidence'])
        for private in ('test-build', '2026-07-29', 'career.fm'):
            self.assertNotIn(private, result['text'])
        saved = self.store.data['requests'][-1]
        self.assertEqual(saved['attribute_source']['save_date'], '2026-07-29')
        for folder in ('exports', 'manual_exports'):
            self.assertFalse((self.store.root / folder / result['id']).exists())

        old_request = deepcopy(self.store.data['requests'][-1])
        fallback = {'attributes': None, 'source': {**self.reading['source'],
                    'kind': 'visible_fallback', 'reason': '本次存档无法读取'}}
        with patch.object(self.runtime, 'player_attributes', return_value=fallback):
            result = self.bridge.prepare(self.body)
        self.assertEqual(result['player_snapshot']['football_profile']['attributes'], self.profile['football_profile']['attributes'])
        self.assertEqual(result['attribute_source']['kind'], 'visible_fallback')
        self.assertEqual(self.store.data['requests'][-2], old_request)

    def test_layout_hides_age_height_and_position(self):
        row = SimpleNamespace(unique_id=202, birth_date=date(2010, 10, 14), height_cm=166,
                              natural_positions=('AML', 'AMC'), attributes=SimpleNamespace(pace=14))
        metadata = dict(save_date='2031-05-25', known_build=False, build='test', parser_version='test')
        context = self.bridge.context(dict(view_id='other', session_id='session', load_id='load',
                                           game_version='FM27', name='布局测试', player_id='202', profile={}))
        body = {k: context[k] for k in self.body if k not in ('profile', 'style')}
        with patch('mymod.career_runtime.read_attribute_index', return_value=(index_players([row]), metadata)) as read:
            def prepare(profile):
                return self.bridge.prepare(dict(body, style='studio', profile=profile))

            first = prepare({})
            player = first['player_snapshot']
            self.assertEqual((player['age'], player['date_of_birth'], player['save_date']), (20, '2010-10-14', '2031-05-25'))
            self.assertIn('20岁', first['text'])
            self.assertEqual(player['appearance']['height_cm'], 166)
            self.assertEqual(player['football_profile']['position'], 'AML / AMC')
            self.assertEqual(player['provenance']['fields']['age']['source'], 'derived')
            self.assertEqual(player['provenance']['runtime_observation']['fields']['profile'], {})
            self.assertIsNone(self.store._player(body['player_key'])['date_of_birth'])
            live = prepare({'save_date': '2031-10-14', 'appearance': {'height_cm': 168},
                            'football_profile': {'position': '前腰'}})['player_snapshot']
            self.assertEqual((live['age'], live['appearance']['height_cm'], live['football_profile']['position']),
                             (21, 168, '前腰'))
            self.assertEqual(prepare({'age': 22})['player_snapshot']['age'], 22)
            self.assertEqual(read.call_count, 1)

    def test_current_age_is_not_recalculated_from_an_old_header_date(self):
        with patch.object(self.runtime, 'player_attributes', return_value=self.reading):
            result = self.bridge.prepare({**self.body, 'profile': {'age': 26}})
        self.assertEqual(result['player_snapshot']['age'], 26)
        self.assertIn('26岁', result['text'])

    def test_new_save_between_read_and_commit_does_not_create_a_stale_request(self):
        def saved_while_reading(*args):
            # A successful save need not change the small identifying-member digest.
            self.runtime.read_revision += 1
            return self.reading
        before = self.store.path.read_bytes()
        with patch.object(self.runtime, 'player_attributes', side_effect=saved_while_reading):
            with self.assertRaisesRegex(ValueError, '存档已更新'):
                self.bridge.prepare(self.body)
        self.assertEqual(self.store.path.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
