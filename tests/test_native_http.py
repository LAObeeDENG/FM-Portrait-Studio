import json
from pathlib import Path
import tempfile
import threading
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from mymod.server import make_server
from mymod.generation import PROMPT_VERSION


def load_fixture_career(root, call, load_id='fixture-a'):
    """Use the real career lifecycle and a temporary graphics directory. Only the FM parser is mocked."""
    root = Path(root)
    graphics = root / 'Football Manager 27' / 'graphics'
    graphics.mkdir(parents=True, exist_ok=True)
    (root / 'native-settings.json').write_text(json.dumps({'enabled': True, 'graphics_dir': str(graphics)}), 'utf8')
    path = root / (load_id + '.fm')
    path.touch()
    token = {'session_id': 'game-a', 'load_id': load_id}
    probe = {'game_version': 'FM27', 'snapshot_id': load_id, 'save_path': str(path), 'witnesses': {}}
    call('/api/native/career/begin', {**token, 'game_version': 'FM27'})
    with patch('mymod.careers.probe_career', return_value=probe):
        result = call('/api/native/career/resolve', {**token, 'save_path': str(path), 'load_name': path.name})
        deadline = monotonic() + 5
        while result['status'] == 'resolving' and monotonic() < deadline:
            result = call('/api/native/career/status', token)
            if result['status'] == 'resolving':
                sleep(0.01)
        if result['status'] != 'ready':
            raise AssertionError(result)
    return token


class NativeHTTPTests(unittest.TestCase):
    def test_context_prepare_and_portraits_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            server = make_server(0, folder)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            url = f'http://127.0.0.1:{server.server_address[1]}'
            client = build_opener(ProxyHandler({}))
            def call(path, data=None):
                request = Request(url + path, data=json.dumps(data).encode() if data is not None else None,
                                  headers={'Content-Type': 'application/json'})
                with client.open(request, timeout=5) as response:
                    return json.load(response)
            try:
                token = load_fixture_career(folder, call)
                record = call('/api/native/context', {**token, 'view_id': 'panel-a', 'game_version': '27.1.1',
                    'name': 'Fixture player', 'player_id': '9001',
                    'profile': {'appearance': {'eye_colour': '琥珀色', 'facial_hair': '短胡茬',
                                              'facial_hair_colour': '深棕色', 'skin_details': '雀斑'},
                                'provenance': {'fields': {'appearance.eye_colour': {
                                    'evidence': 'newgen_9001 -> RequestedID=9001 -> EyeColour.Amber=0'}}},
                                'football_profile': {'position': '右前腰', 'attributes': {
                        'dribbling': 8, 'agility': 8, 'balance': 8,
                        'acceleration': 4, 'pace': 4, 'off_the_ball': 4,
                        'vision': 8, 'passing': 8, 'first_touch': 8,
                        'anticipation': 4, 'concentration': 4, 'decisions': 4}}}})
                brief = call('/api/native/prepare', {'view_id': 'panel-a', 'player_key': record['player_key'],
                    'style': 'match', 'use_reference': False})
                self.assertFalse(brief['api_configured'])
                self.assertEqual(brief['view_id'], 'panel-a')
                self.assertEqual(brief['prompt_version'], PROMPT_VERSION)
                self.assertEqual(brief['portrayal']['selected'], 'composed')
                self.assertEqual(brief['portrayal']['intensity'], 'restrained')
                self.assertEqual(brief['portrayal']['slots']['body']['selected'], 'turn')
                self.assertEqual(brief['portrayal']['slots']['attention']['selected'], 'outlet')
                self.assertEqual([s['slot'] for s in brief['portrayal']['segments']], ['context', 'body', 'attention'])
                self.assertIn(brief['portrayal']['text'], brief['text'])
                self.assertNotIn('acceleration', brief['text'])
                self.assertIn('眼色：琥珀色', brief['text'])
                self.assertIn('皮肤细节：雀斑', brief['text'])
                self.assertNotIn('RequestedID', brief['text'])
                self.assertEqual(brief['player_snapshot']['provenance']['fields']['appearance.eye_colour']['source'], 'game_read')
                other = call('/api/native/context', {**token, 'view_id': 'panel-b', 'game_version': '27.1.1',
                    'name': 'Other fixture', 'player_id': '9002',
                    'profile': {'appearance': {'eye_colour': '灰色'}}})
                with self.assertRaises(HTTPError) as mismatch:
                    call('/api/native/prepare', {'view_id': 'panel-a', 'player_key': other['player_key'], 'style': 'studio'})
                self.assertEqual(mismatch.exception.code, 400)
                self.assertEqual(len(call('/api/state')['requests']), 1)
                other_brief = call('/api/native/prepare', {'view_id': 'panel-b', 'player_key': other['player_key'], 'style': 'studio'})
                self.assertIn('眼色：灰色', other_brief['text'])
                self.assertNotIn('琥珀色', other_brief['text'])
                self.assertNotIn('雀斑', other_brief['text'])
                data = call('/api/native/portraits?player_key=' + record['player_key'] + '&view_id=panel-a')
                self.assertEqual(data['candidates'], [])
                self.assertIsNone(data['reference_url'])
                with self.assertRaises(HTTPError) as error:
                    call('/api/native/portraits?player_key=x&player_key=y&view_id=panel-a')
                self.assertEqual(error.exception.code, 400)
                self.assertEqual(call('/api/native/release', {'session_id': 'game-a', 'view_id': 'panel-a'}), {'released': 1})
                with self.assertRaises(HTTPError):
                    call('/api/native/portraits?player_key=' + record['player_key'] + '&view_id=panel-a')
                second = load_fixture_career(folder, call, 'fixture-b')
                with self.assertRaises(HTTPError):
                    call('/api/native/prepare', {'view_id': 'panel-b', 'player_key': other['player_key'], 'style': 'studio'})
                rebound = call('/api/native/context', {**second, 'view_id':'panel-c', 'game_version':'FM27',
                               'name':'Fixture player', 'player_id':'9001'})
                self.assertNotEqual(rebound['player_key'], record['player_key'])
            finally:
                server.shutdown()
                server.server_close()
                worker.join()
