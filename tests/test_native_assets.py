import base64
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from mymod.server import make_server
from tests.test_native_http import load_fixture_career
from PIL import Image


def picture(color, fmt='PNG'):
    with Image.new('RGB', (600, 300), color) as image, BytesIO() as stream:
        image.save(stream, fmt)
        return base64.b64encode(stream.getvalue()).decode('ascii')


class NativeAssetsTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        server = make_server(0, folder.name)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f'http://127.0.0.1:{server.server_address[1]}'
        self.client = build_opener(ProxyHandler({}))
        self.token = load_fixture_career(self.root, self.call)
        self.a = self.context('1001')
        self.b = self.context('1002')

    def call(self, path, body=None):
        req = Request(self.url + path, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type': 'application/json'})
        with self.client.open(req, timeout=5) as resp:
            return resp.read() if resp.headers.get_content_type() == 'image/png' else json.load(resp)

    def context(self, uid):
        p = self.call('/api/native/context', {**self.token, 'view_id': uid, 'player_id': uid, 'name': 'Fixture ' + uid,
                      'game_version': 'FM27', 'profile': {
                          'club': 'Fixture club', 'is_newgen': True, 'portrait_target_id': 'r-' + uid,
                          'portrait_evidence': 'PersonPicture.PersonImage.m_imageAddressableID=newgen_' + uid,
                          'game_kit': {'club': 'Fixture club', 'description': '夹具红色球衣'}}})
        return {key: p[key] for key in ('view_id', 'player_key')}

    def prepare(self, **options):
        return self.call('/api/native/prepare', {**self.a, 'style': 'studio', **options})

    def assets(self):
        return self.call('/api/native/assets?player_key=' + self.a['player_key'] + '&view_id=' + self.a['view_id'])

    def test_delete_unwanted_candidate_returns_current_list_and_rejects_other_views(self):
        route = '/api/native/delete-candidate'
        brief = self.prepare()
        item = {**self.a, 'request_id': brief['id'], 'filename': 'face.png', 'image_base64': picture('gray')}
        candidate = self.call('/api/native/import-file', item)['candidates'][0]
        args = {**self.a, 'candidate_id': candidate['id']}
        for view in (self.b, {**self.a, 'view_id': self.b['view_id']}):
            with self.assertRaises(HTTPError):
                self.call(route, {**args, **view})
        folder = self.root / 'candidates' / candidate['id']
        self.assertTrue((folder / 'original.bin').is_file())
        deleted = self.call(route, args)
        self.assertEqual((deleted['candidates'], deleted['player_key'], deleted['view_id']),
                         ([], self.a['player_key'], self.a['view_id']))
        self.assertEqual({p.name for p in folder.iterdir()}, {'record.json'})
        self.assertEqual(self.call(route, args), deleted)
        with self.assertRaises(HTTPError):
            self.call(candidate['image_url'])
        inbox = self.root / 'exports' / brief['id'] / 'incoming'
        inbox.mkdir(parents=True)
        (inbox / 'face.png').write_bytes(base64.b64decode(item['image_base64']))
        self.assertEqual(self.call('/api/native/import', {**self.a, 'request_id': brief['id']})['imported_count'], 0)
        reimported = self.call('/api/native/import-file', item)
        self.assertEqual(reimported['imported_count'], 1)
        self.assertNotEqual(reimported['candidates'][0]['id'], candidate['id'])

    def test_kit_preview_cancel_replace_and_remove(self):
        route = '/api/native/team-kit'
        item = {'filename': 'kit.jpg', 'image_base64': picture('blue', 'JPEG')}
        original = self.assets()
        preview = self.call('/api/native/preview-kit', {**self.a, 'images': [item]})
        with Image.open(BytesIO(base64.b64decode(preview['image_base64']))) as image:
            self.assertEqual((image.format, image.size), ('PNG', (512, 256)))
        self.assertEqual(self.assets(), original)
        self.assertFalse((self.root / 'team_kits').exists())
        uploaded = self.call(route, {**self.a, 'action': 'upload', 'images': [item]})
        self.assertEqual((uploaded['club'], uploaded['kit_source_mode']), ('Fixture club', 'reference'))
        for invalid in ([], [item, item], [{'image_base64': 'eA=='}]):
            with self.assertRaises(HTTPError):
                self.call(route, {**self.a, 'action': 'upload', 'images': invalid})
            self.assertEqual(self.assets(), uploaded)
        before = self.prepare()
        bundle = self.call('/api/native/export', {**self.a, 'request_id': before['id']})
        other = {'filename': 'kit.png', 'image_base64': picture('green')}
        changed = self.call(route, {**self.a, 'action': 'upload', 'images': [other]})
        self.assertNotEqual(changed['kit_selection']['image_url'], uploaded['kit_selection']['image_url'])
        self.assertEqual(self.call(uploaded['kit_selection']['image_url']),
                         (Path(bundle['export_directory']) / 'kit.png').read_bytes())
        removed = self.call(route, {**self.a, 'action': 'remove'})
        self.assertEqual(removed['kit_source_mode'], 'game')
        self.assertEqual(removed['kit_selection']['description'], '夹具红色球衣')

    def test_original_attachment_and_candidate_belong_to_current_player_and_request(self):
        options = {'identity_mode': 'redesign', 'use_original_portrait': True}
        with self.assertRaises(HTTPError):
            self.prepare(**options)
        origin = {**self.a, 'image_base64': picture('gray'), 'resource_id': 'newgen_1001'}
        with self.assertRaises(HTTPError):
            self.call('/api/native/original-portrait', {**origin, 'resource_id': 'newgen_1002'})
        with self.assertRaises(HTTPError):
            self.call('/api/native/original-portrait', {**origin, 'player_key': self.b['player_key']})
        first = self.call('/api/native/original-portrait', origin)
        self.assertEqual(first, self.call('/api/native/original-portrait', origin))
        self.assertEqual(self.assets()['original_portrait']['source'], 'game_rendered')
        other_url = '/api/native/assets?player_key=' + self.b['player_key'] + '&view_id='
        self.assertIsNone(self.call(other_url + self.b['view_id'])['original_portrait'])
        with self.assertRaises(HTTPError):
            self.call(other_url + self.a['view_id'])
        self.assertEqual(self.prepare()['references'], [])
        self.call('/api/native/team-kit', {**self.a, 'action': 'upload', 'images': [
            {'filename': 'shirt.png', 'image_base64': picture('blue')}]})
        brief = self.prepare(**options)
        self.assertEqual([r['purpose'] for r in brief['references']], ['game_portrait', 'kit'])
        self.assertIsNone(brief['reference_id'])
        self.assertIn('game-portrait.png', brief['text'])
        exported = self.call('/api/native/export', {**self.a, 'request_id': brief['id']})
        bundle = Path(exported['export_directory'])
        self.assertIn('原始 3D', (bundle / 'README.txt').read_text(encoding='utf8'))
        self.call('/api/native/original-portrait', {**origin, 'image_base64': picture('brown')})
        self.assertEqual(self.call(first['image_url']), (bundle / 'game-portrait.png').read_bytes())
        item = {'filename': 'candidate.png', 'image_base64': picture('red'), 'request_id': brief['id']}
        with self.assertRaises(HTTPError):
            self.call('/api/native/import-file', {**self.b, **item})
        imported = self.call('/api/native/import-file', {**self.a, **item})
        self.assertEqual(imported['imported_count'], 1)
        self.assertIsNone(imported['accepted_id'])
        self.assertEqual(self.call('/api/native/import-file', {**self.a, **item})['imported_count'], 0)
        self.call('/api/accept', {**self.a, 'candidate_id': imported['candidates'][0]['id']})
        with self.assertRaises(HTTPError):
            self.prepare(identity_mode='preserve', use_original_portrait=True)
        preserve = self.prepare(identity_mode='preserve')
        self.assertEqual([r['purpose'] for r in preserve['references']], ['identity', 'kit'])
        self.assertNotIn('game-portrait.png', preserve['text'])
