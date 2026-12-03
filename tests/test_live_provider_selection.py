"""A player can keep the same native view while editing the local model catalog."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mymod.native_bridge import NativeBridge
from mymod.store import Store


class LiveProviderSelectionTests(unittest.TestCase):
    def test_open_view_keeps_working_during_invalid_json_and_requires_reselection_for_deleted_model(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            config_path = root / 'providers.json'
            caps = {'text_to_image': True, 'reference_images': False, 'max_reference_images': 0}
            entry = {'id': 'fixture', 'base_url': 'https://fixture.invalid/v1', 'protocol': 'openai_images',
                     'api_key': 'private-test-only', 'models': [{'id': name, 'capabilities': caps}
                                                               for name in ('first', 'second')]}
            config = {'schema_version': 1, 'providers': [entry], 'default_provider': 'fixture', 'default_model': 'first'}
            config_path.write_text(json.dumps(config), encoding='utf-8')
            store = Store(root)
            bridge = NativeBridge(store)
            bound = bridge.context({'view_id': 'same', 'name': '临时球员', 'game_version': 'FM27',
                                    'save_context': 'fixture-save', 'player_id': '101'})
            options = {'view_id': 'same', 'player_key': bound['player_key'], 'style': 'studio'}
            config_path.write_text('{\n"private-test-only": invalid}', encoding='utf-8')
            old = bridge.prepare(options)
            self.assertEqual(old['model_id'], 'first')
            notices = store.providers.catalog()['errors']
            self.assertRegex(notices[-1], r'第 2 行，第 \d+ 列')
            self.assertNotIn('private-test-only', str(notices))

            entry['models'] = entry['models'][1:]  # The available model is not the configured default.
            config_path.write_text(json.dumps(config), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '重新选择'):
                bridge.prepare(options)
            with self.assertRaises(ValueError):
                bridge.prepare({**options, 'provider_id': 'fixture', 'model_id': 'first'})
            self.assertEqual([r['id'] for r in store.data['requests']], [old['id']])
            self.assertTrue(store.providers.catalog()['default_invalid'])

            selected = bridge.prepare({**options, 'provider_id': 'fixture', 'model_id': 'second'})
            self.assertEqual((selected['model_id'], selected['view_id'], selected['api_configured']), ('second', 'same', True))
            config['default_model'] = 'second'
            config_path.write_text(json.dumps(config), encoding='utf-8')
            self.assertEqual(bridge.prepare(options)['model_id'], 'second')
            self.assertEqual(store.providers.catalog()['errors'], [])
            recorded = json.loads(store.path.read_text('utf-8'))['requests']
            self.assertEqual([(r['model_id'], r['player_key']) for r in recorded],
                             [(m, options['player_key']) for m in ('first', 'second', 'second')])
            self.assertNotIn('private-test-only', json.dumps(recorded))
