import base64
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mymod.models import normalize_player
from mymod.store import Store
from mymod.server import make_server
from mymod.locking import DataLock
from PIL import Image


def image_bytes(color='red'):
    output = BytesIO()
    Image.new('RGB', (600, 800), color).save(output, format='PNG')
    return output.getvalue()


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def candidate(self, key='demo-a', color='red'):
        request = self.store.prompt(key, 'studio')
        state = self.store.import_candidate(request['id'], 'test.png', image_bytes(color))
        return state['candidates'][-1]['id']

    def test_regeneration_failure_and_switch_keep_accepted(self):
        first = self.candidate()
        self.store.accept('demo-a', first)
        second = self.candidate(color='blue')
        self.assertEqual(self.store.state()['accepted']['demo-a'], first)
        self.store.select('demo-b')
        with self.assertRaisesRegex(ValueError, '不属于'):
            self.store.accept('demo-b', second)
        request = self.store.prompt('demo-a', 'match', True)
        self.assertEqual(request['reference_id'], first)
        self.assertEqual(request['player_key'], 'demo-a')
        with self.assertRaises((ValueError, OSError)):
            self.store.import_candidate(request['id'], 'bad.png', b'not an image')
        reloaded = Store(self.temp.name)
        self.assertEqual(reloaded.state()['accepted'], {'demo-a': first})
        self.assertEqual(len(reloaded.state()['candidates']), 2)
        self.store.accept('demo-a', second)
        self.assertTrue(self.store.image_path(first).exists())

    def test_request_keeps_original_person_when_selection_changes(self):
        request = self.store.prompt('demo-a', 'match')
        self.store.select('demo-b')
        state = self.store.import_candidate(request['id'], 'old-request.png', image_bytes())
        self.assertEqual(state['candidates'][-1]['player_key'], 'demo-a')
        self.assertEqual(state['selected_key'], 'demo-b')

    def test_failed_state_commit_leaves_previous_accept(self):
        first, second = self.candidate(), self.candidate(color='blue')
        self.store.accept('demo-a', first)
        with patch('mymod.store.write_json', side_effect=OSError('simulated disk error')):
            with self.assertRaises(OSError):
                self.store.accept('demo-a', second)
        self.assertEqual(self.store.state()['accepted']['demo-a'], first)
        self.assertEqual(Store(self.temp.name).state()['accepted']['demo-a'], first)

    def test_age_uses_save_date_and_identity_uses_save(self):
        raw = {'name': '测试人物', 'source': 'user_provided', 'game_version': 'FM27',
               'save_context': 'save A', 'player_id': '2000001234', 'age': 99,
               'save_date': '2030-02-03', 'date_of_birth': '2010-05-01'}
        a = normalize_player(raw)
        self.assertEqual(a['age'], 19)
        b = normalize_player({**raw, 'save_context': 'save B'})
        self.assertNotEqual(a['key'], b['key'])
        with self.assertRaises(ValueError):
            normalize_player({**raw, 'source': 'game_read'})
        self.store.add_player(raw)
        with self.assertRaisesRegex(ValueError, '已登记'):
            self.store.add_player(raw)

    def test_no_reference_and_unknown_path_rejected(self):
        with self.assertRaisesRegex(ValueError, '还没有'):
            self.store.prompt('demo-a', 'studio', True)
        with self.assertRaises(ValueError):
            self.store.image_path('../../state.json')

    def test_update_age_preserves_identity_and_old_request(self):
        raw = {'name': '测试人物', 'game_version': 'FM27', 'save_context': 'save A',
               'player_id': 'r-2000001234', 'source': 'user_provided',
               'date_of_birth': '2010-05-01', 'save_date': '2030-04-30'}
        key = self.store.add_player(raw)['selected_key']
        old = self.store.prompt(key, 'studio')
        candidate = self.store.import_candidate(old['id'], 'test.png', image_bytes())['candidates'][-1]['id']
        self.store.accept(key, candidate)
        self.store.update_player(key, {'save_date': '2030-05-01'})
        new = self.store.prompt(key, 'match', True)
        self.assertEqual(new['player_snapshot']['age'], 20)
        self.assertEqual(old['player_snapshot']['age'], 19)
        self.assertEqual(new['reference_id'], candidate)
        with self.assertRaises(ValueError):
            self.store.update_player(key, {'player_id': 'r-222'})
        self.store.update_player(key, {'appearance': {'skin_colour': '棕色', 'hair_colour': '黑色'}})
        state = self.store.update_player(key, {'appearance': {'hair_colour': '深棕色'}})
        player = next(p for p in state['players'] if p['key'] == key)
        self.assertEqual(player['appearance'], {'skin_colour': '棕色', 'hair_colour': '深棕色'})

    def test_directory_lock_prevents_concurrent_servers(self):
        first = DataLock(self.temp.name)
        try:
            with self.assertRaises(RuntimeError):
                DataLock(self.temp.name)
        finally:
            first.close()
        second = DataLock(self.temp.name)
        second.close()


class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.server = make_server(0, cls.temp.name)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f'http://127.0.0.1:{cls.server.server_address[1]}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def call(self, path, body=None, origin=None):
        headers = {'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        request = Request(self.url + path, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urlopen(request, timeout=5) as response:
            return response.status, response.headers, response.read()

    def test_browser_api_roundtrip(self):
        _, _, body = self.call('/api/state')
        self.assertEqual(json.loads(body)['players'][0]['source'], 'synthetic')
        _, _, body = self.call('/api/prompt', {'player_key': 'demo-a', 'style': 'studio'})
        request = json.loads(body)
        _, _, body = self.call('/api/import', {'request_id': request['id'], 'filename': 'x.png',
                                              'image_base64': base64.b64encode(image_bytes()).decode()})
        candidate = json.loads(body)['candidates'][-1]
        self.call('/api/accept', {'player_key': 'demo-a', 'candidate_id': candidate['id']})
        status, headers, picture = self.call(candidate['image_url'])
        self.assertEqual(status, 200)
        self.assertEqual(headers['Content-Type'], 'image/png')
        self.assertEqual(Image.open(BytesIO(picture)).size, (512, 512))

    def test_cross_origin_mutation_rejected(self):
        with self.assertRaises(HTTPError) as error:
            self.call('/api/select', {'player_key': 'demo-b'}, 'https://untrusted.example')
        self.assertEqual(error.exception.code, 403)

    def test_bad_upload_and_path_not_served(self):
        with self.assertRaises(HTTPError) as error:
            self.call('/api/import', {'image_base64': '%%%bad'})
        self.assertEqual(error.exception.code, 400)
        with self.assertRaises(HTTPError) as error:
            self.call('/../local/state.json')
        self.assertEqual(error.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
