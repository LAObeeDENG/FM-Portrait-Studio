"""Exercise the player-facing internal API without a browser or an image service."""

from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from mymod.server import make_server
from PIL import Image
from test_native_http import load_fixture_career


class NativeImageRuntimeTests(unittest.TestCase):
    def test_native_only_config_generation_and_candidate_flow(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = {'schema_version': 1, 'default_provider': 'fixture', 'default_model': 'test-image',
                'providers': [{'id': 'fixture', 'protocol': 'openai_images', 'base_url': 'https://fixture.invalid/v1',
                    'api_key': 'local-test-only', 'models': [{'id': 'test-image',
                        'capabilities': {'text_to_image': True, 'reference_images': True, 'max_reference_images': 2},
                        'generation_defaults': {'size': '1024x1024'}}]}]}
            (root / 'providers.json').write_text(json.dumps(config), encoding='utf-8')
            server = make_server(0, root, development=False)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            base = f'http://127.0.0.1:{server.server_port}'
            client = build_opener(ProxyHandler({}))

            def call(path, data=None):
                request = Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                                  headers={'Content-Type': 'application/json'})
                with client.open(request, timeout=5) as response:
                    return json.load(response)

            try:
                self.assertEqual(call('/api/health')['mode'], 'native')
                for path, data in (('/', None), ('/api/state', None), ('/api/prompt', {})):
                    with self.assertRaises(HTTPError) as failure:
                        call(path, data)
                    self.assertEqual(failure.exception.code, 404)
                catalog = call('/api/providers')
                self.assertNotIn('local-test-only', json.dumps(catalog))
                self.assertTrue(catalog['providers'][1]['models'][0]['ready'])
                self.assertEqual(catalog['providers'][1]['models'][0]['verified_capabilities'], {})
                token = load_fixture_career(root, call)
                bound = call('/api/native/context', {**token, 'view_id': 'first', 'game_version': 'FM27',
                    'name': '接口测试人物', 'player_id': '9001', 'profile': {'football_profile': {'position': '门将'}}})
                context = {'view_id': 'first', 'player_key': bound['player_key']}
                request = call('/api/native/prepare', {**context, 'style': 'studio', 'identity_mode': 'redesign'})
                self.assertTrue(request['api_configured'])
                self.assertIn('近正面自然站立，双肩放松，平视镜头。', request['text'])
                adapter = Mock()
                adapter.submit.return_value = {'status': 'succeeded', 'images': [{'b64_json': 'fixture'}]}
                with Image.new('RGB', (768, 1024), 'gray') as picture, BytesIO() as output:
                    picture.save(output, 'PNG')
                    adapter.download.return_value = output.getvalue()
                server.jobs.adapter_factory = lambda _: adapter
                body = {**context, 'request_id': request['id']}
                call('/api/native/generate', body)
                server.jobs.worker.join(timeout=5)
                self.assertFalse(server.jobs.worker.is_alive())
                completed = call('/api/native/generate', body)['job']
                self.assertEqual(completed['status'], 'completed')
                self.assertEqual(call('/api/providers')['providers'][1]['models'][0]['verified_capabilities'],
                                 {'text_to_image': True})
                adapter.submit.assert_called_once()
                portraits = call('/api/native/portraits?view_id=first&player_key=' + bound['player_key'])
                self.assertEqual(portraits['candidates'][0]['id'], completed['candidate_id'])
                self.assertIsNone(portraits['accepted_id'])
                self.assertEqual(server.store.data['candidates'][0]['metadata']['original_height'], 1024)
                call('/api/native/release', {'session_id': token['session_id'], 'view_id': 'first'})
                reopened = call('/api/native/context', {**token, 'view_id': 'reopened', 'game_version': 'FM27',
                    'name': '接口测试人物', 'player_id': '9001'})
                self.assertEqual(reopened['generation_catalog']['providers'][1]['models'][0]['verified_capabilities'],
                                 {'text_to_image': True})
                job = call('/api/native/generation?view_id=reopened&player_key=' + reopened['player_key'])['job']
                self.assertEqual(job['candidate_id'], completed['candidate_id'])
                other = call('/api/native/context', {**token, 'view_id': 'other', 'game_version': 'FM27',
                    'name': '另一个测试人物', 'player_id': '9002'})
                self.assertIsNone(call('/api/native/generation?view_id=other&player_key=' + other['player_key'])['job'])
                with self.assertRaises(HTTPError):
                    call('/api/native/generate', {'view_id': 'other', 'player_key': other['player_key'], 'request_id': request['id']})
                self.assertNotIn('local-test-only', (root / 'state.json').read_text('utf-8'))
                self.assertFalse((root / 'exports').exists())
                self.assertFalse((root / 'manual_exports').exists())
                exported = call('/api/native/export', {'view_id': 'reopened', 'player_key': reopened['player_key'],
                                                       'request_id': request['id']})
                folder = Path(exported['export_directory'])
                self.assertEqual(folder, root / 'manual_exports' / request['id'])
                self.assertEqual({f.name for f in folder.iterdir()}, {'prompt.txt', 'README.txt'})
                self.assertEqual((folder / 'prompt.txt').read_text('utf-8'), request['text'])
                self.assertIn(request['id'], (folder / 'README.txt').read_text('utf-8'))
                for f in folder.iterdir():
                    self.assertNotIn('local-test-only', f.read_text('utf-8'))
            finally:
                server.shutdown()
                server.server_close()
                worker.join()
