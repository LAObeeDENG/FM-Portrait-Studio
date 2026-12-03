import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from mymod.generation import ManualProvider
from mymod.providers import (ProviderConfig, generate_candidate_bytes, load_provider_config,
                             public_provider_catalog, resolve_connection, select_model)


EXAMPLE = Path(__file__).resolve().parents[1] / 'tools' / "examples" / "providers.example.json"


def legacy_config():
    def model(identifier, text, references):
        return {'id': identifier, 'capabilities': {'text_to_image': text, 'reference_images': bool(references),
                                                  'max_reference_images': references}}
    return {'schema_version': 1, 'default_provider': 'manual', 'default_model': 'manual', 'providers': [
        {'id': 'example-a', 'protocol': 'example-protocol-a', 'base_url': 'https://service-a.example.invalid/v1',
         'api_key_env': 'MYMOD_SERVICE_A_KEY', 'models': [model('example-text-model', True, 0),
                                                        model('example-reference-model', True, 1)]},
        {'id': 'example-b', 'models': [model('example-edit-model', False, 2)]}]}


class ProviderTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.file = Path(work.name) / "providers.json"
        self.example = legacy_config()

    def load(self):
        self.file.write_text(json.dumps(self.example), encoding="utf-8")
        return load_provider_config(self.file)

    def test_missing_configuration_uses_manual_workflow(self):
        config = load_provider_config(self.file)
        for mode, count in (("redesign", 0), ("preserve", 1)):
            picked = select_model(config, identity_mode=mode, reference_count=count)
            self.assertEqual(picked["provider_id"], "manual")
            self.assertEqual(picked["model_id"], "manual")
            self.assertEqual(picked["execution_mode"], "manual")
        content = generate_candidate_bytes(config, "manual", "manual", {"identity_mode": "redesign"}, (),
                                           adapter=ManualProvider(b"manual input"))
        self.assertEqual(content, b"manual input")

    def test_preset_models_share_reference_capability_rules(self):
        for pid, mid in (('modelscope', 'MiniMax/MiniMax-H3-Image'), ('modelscope', 'Qwen/Qwen-Image-2.1'),
                         ('openai', 'gpt-image-2.6-flare')):
            with self.subTest(model=mid):
                self.example = json.loads(EXAMPLE.read_text('utf-8'))
                provider = next(p for p in self.example['providers'] if p['id'] == pid)
                model = next(m for m in provider['models'] if m['id'] == mid)
                self.assertEqual(model['capabilities'],
                                 {'text_to_image': True, 'reference_images': True, 'max_reference_images': 2})
                config = self.load()
                for mode, roles in (('redesign', ['game_portrait', 'kit']), ('preserve', ['identity']),
                                    ('preserve', ['identity', 'kit'])):
                    choice = select_model(config, pid, mid, identity_mode=mode, reference_roles=roles)
                    self.assertEqual(choice['reference_roles'], roles)
                    self.assertEqual(choice['verified_capabilities'], {})
                model['capabilities'].update(reference_images=False, max_reference_images=0)
                config = self.load()
                for mode, roles in (('redesign', ['game_portrait']), ('preserve', ['identity'])):
                    with self.assertRaises(ValueError):
                        select_model(config, pid, mid, identity_mode=mode, reference_roles=roles)

    def test_configured_default_is_selected_and_private_connection_details_stay_local(self):
        self.example.update(default_provider="example-a", default_model="example-reference-model")
        with patch.dict("os.environ", {"MYMOD_SERVICE_A_KEY": "dummy-test-secret"}):
            config = self.load()
            catalog = public_provider_catalog(config)
            serialized = json.dumps(catalog)
            for private in ("dummy-test-secret", "MYMOD_SERVICE_A_KEY", "service-a.example.invalid", "api_key_env", "base_url"):
                self.assertNotIn(private, serialized)
            self.assertEqual(len(catalog["providers"]), 3)
            self.assertEqual(catalog["default_provider"], "example-a")
            self.assertEqual(catalog["providers"][1]["protocol"], "example-protocol-a")
            picked = select_model(config, identity_mode="preserve", reference_count=1)
            self.assertEqual(picked["model_id"], "example-reference-model")
            self.assertEqual(picked["execution_mode"], "adapter_required")
            self.assertEqual(picked["verified_capabilities"], {})
            self.assertFalse(picked["api_available"])
        catalog["providers"][0]["models"][0]["capabilities"]["reference_images"] = False
        self.assertTrue(config["providers"][0]["models"][0]["capabilities"]["reference_images"])

    def test_incompatible_requests_are_rejected_before_adapter_invocation(self):
        config = self.load()
        fake = Mock()
        cases = (
            ("example-a", "example-text-model", "preserve", 1),
            ("example-b", "example-edit-model", "redesign", 0),
            ("example-a", "example-reference-model", "preserve", 0),
            ("example-a", "example-reference-model", "preserve", 2),
            ("example-a", "example-reference-model", "redesign", 1),
            ("example-b", "example-reference-model", "preserve", 1),
        )
        ref = self.file.parent / "accepted.png"
        ref.write_bytes(b"reference fixture")
        for provider, model, mode, count in cases:
            with self.subTest(provider=provider, model=model, mode=mode, count=count), self.assertRaises(ValueError):
                generate_candidate_bytes(config, provider, model, {"identity_mode": mode}, (ref,) * count, adapter=fake)
        fake.generate.assert_not_called()
        result = select_model(config, "example-b", "example-edit-model", identity_mode="preserve", reference_count=2)
        self.assertEqual(result["capabilities"]["max_reference_images"], 2)

    def test_pluggable_adapter_receives_brief_model_and_exact_accepted_reference(self):
        config = self.load()
        fake = Mock()
        fake.generate.return_value = b"image bytes for candidate import"
        ref = self.file.parent / "accepted.png"
        brief = {"identity_mode": "preserve", "player_key": "local-test", "text": "本次测试描述", "style": "match"}
        with self.assertRaisesRegex(ValueError, "参考图文件缺失"):
            generate_candidate_bytes(config, "example-a", "example-reference-model", brief, (ref,), adapter=fake)
        fake.generate.assert_not_called()
        ref.write_bytes(b"reference fixture")
        with self.assertRaisesRegex(ValueError, "描述记录不一致"):
            generate_candidate_bytes(config, "example-a", "example-reference-model",
                                     {**brief, "provider_id": "example-b"}, (ref,), adapter=fake)
        fake.generate.assert_not_called()
        returned = generate_candidate_bytes(config, "example-a", "example-reference-model", brief, (ref,), adapter=fake)
        fake.generate.assert_called_once_with(brief, model_id="example-reference-model", reference_images=(ref,))
        self.assertEqual(returned, fake.generate.return_value)
        fake.generate.return_value = None
        with self.assertRaisesRegex(ValueError, "图片字节"):
            generate_candidate_bytes(config, "example-a", "example-reference-model", brief, (ref,), adapter=fake)

    def test_selection_keeps_identity_first_and_allows_kit_only_redesign(self):
        config = self.load()
        for provider, model, mode, roles, selected in (
            ("manual", "manual", "preserve", ["kit", "identity"], ["identity", "kit"]),
            ("example-a", "example-reference-model", "preserve", ["kit", "identity"], ["identity"]),
            ("example-a", "example-text-model", "redesign", ["kit"], []),
            ("example-b", "example-edit-model", "redesign", ["kit"], ["kit"]),
            ("manual", "manual", "redesign", ["kit", "game_portrait"], ["game_portrait", "kit"]),
            ("example-a", "example-reference-model", "redesign", ["kit", "game_portrait"], ["game_portrait"]),
        ):
            with self.subTest(model=model):
                choice = select_model(config, provider, model, identity_mode=mode, reference_roles=roles)
                self.assertEqual(choice["reference_roles"], selected)
        for model, mode, roles in (("example-reference-model", "preserve", ["kit"]),
                                   ("example-text-model", "preserve", ["identity", "kit"]),
                                   ("example-reference-model", "redesign", ["identity"]),
                                   ("example-text-model", "redesign", ["game_portrait"]),
                                   ("example-reference-model", "preserve", ["identity", "game_portrait"])):
            with self.assertRaises(ValueError):
                select_model(config, "example-a", model, identity_mode=mode, reference_roles=roles)

    def test_manual_adapter_accepts_clothing_without_identity_and_rejects_swapped_attachments(self):
        config = self.load()
        kit = {"purpose": "kit", "path": "team_kits/fixture.png", "filename": "kit.png"}
        identity = {"purpose": "identity", "path": "candidates/fixture/portrait.png", "filename": "identity.png"}
        kit_path = self.file.parent / "kit.png"
        identity_path = self.file.parent / "identity.png"
        for path in (kit_path, identity_path):
            path.write_bytes(b"test-only reference")
        adapter = ManualProvider(b"test-only output")
        redesign = {"identity_mode": "redesign", "references": [kit]}
        self.assertEqual(generate_candidate_bytes(config, "manual", "manual", redesign, (kit_path,), adapter=adapter),
                         b"test-only output")
        preserve = {"identity_mode": "preserve", "references": [identity, kit]}
        self.assertEqual(generate_candidate_bytes(config, "manual", "manual", preserve, (identity_path, kit_path), adapter=adapter),
                         b"test-only output")
        with self.assertRaisesRegex(ValueError, "用途不一致"):
            generate_candidate_bytes(config, "manual", "manual", preserve, (kit_path, identity_path), adapter=adapter)
        with self.assertRaisesRegex(ValueError, "已认可"):
            adapter.generate({**redesign, "identity_mode": "preserve"}, reference_images=(kit_path,))

    def test_partial_edits_keep_valid_models_and_do_not_disclose_private_values(self):
        raw = json.loads(EXAMPLE.read_text(encoding='utf-8'))
        p = raw['providers'][0]
        p['api_key'] = 'local-only-test-key'
        p['player_extra'] = {'private_setting': 'user-only-note'}
        p['models'][1]['generation_defaults'] = {'prompt': 'blocked-value'}
        p['models'][0]['capabilities']['private_setting'] = 'user-only-note'
        raw['providers'][1]['base_url'] = 'https://user:blocked-value@host.invalid/'
        raw.update(default_provider='modelscope', default_model=p['models'][1]['id'])
        self.file.write_text(json.dumps(raw), encoding='utf-8')
        config = load_provider_config(self.file)
        catalog = public_provider_catalog(config)
        self.assertEqual(len(catalog['errors']), 3)
        self.assertTrue(catalog['default_invalid'])
        self.assertNotIn('openai', [row['id'] for row in catalog['providers']])
        ms = next(row for row in catalog['providers'] if row['id'] == 'modelscope')
        self.assertEqual([m['id'] for m in ms['models']], [p['models'][0]['id']])
        self.assertTrue(ms['models'][0]['ready'])
        with self.assertRaisesRegex(ValueError, '默认'):
            select_model(config, identity_mode='redesign', reference_count=0)
        disabled = raw['providers'][2]
        with self.assertRaisesRegex(ValueError, '禁用'):
            resolve_connection(config, disabled['id'], disabled['models'][0]['id'])
        for hidden in ('local-only-test-key', 'blocked-value', 'user-only-note', p['base_url'], 'api_key', 'base_url'):
            self.assertNotIn(hidden, json.dumps(catalog))
        self.assertEqual(json.loads(self.file.read_text('utf-8')), raw)

    def test_catalog_refresh_retains_last_valid_json_then_recovers(self):
        holder = ProviderConfig(self.file)
        raw = json.loads(self.file.read_text('utf-8'))
        raw['providers'][0]['api_key'] = 'local-only-test-key'
        self.file.write_text(json.dumps(raw), encoding='utf-8')
        config = holder.get()
        old = resolve_connection(config, config['default_provider'], config['default_model'])
        self.assertEqual(old['api_key'], 'local-only-test-key')
        self.assertTrue(old['use_system_proxy'])
        self.file.write_text('{\n"providers": ?}', encoding='utf-8')
        bad = holder.get()
        self.assertRegex(bad['errors'][-1], r'第 2 行，第 \d+ 列')
        self.assertEqual(resolve_connection(bad, config['default_provider'], config['default_model']), old)
        raw['providers'] = [raw['providers'][1]]
        raw['providers'][0].update(api_key_env='TEST_IMAGE_SERVICE', api_key='', use_system_proxy=False)
        raw.update(default_provider='openai', default_model=raw['providers'][0]['models'][0]['id'])
        self.file.write_text(json.dumps(raw), encoding='utf-8')
        with patch.dict('os.environ', TEST_IMAGE_SERVICE='different-test-key'):
            new = holder.get()
            catalog = holder.catalog()
            self.assertEqual(catalog['errors'], [])
            self.assertEqual([p['id'] for p in catalog['providers']], ['manual', 'openai'])
            model = catalog['providers'][1]['models'][0]
            self.assertTrue(model['credential_configured'] and model['adapter_available'] and model['ready'])
            connection = resolve_connection(new, 'openai', new['default_model'])
            self.assertEqual(connection['api_key'], 'different-test-key')
            self.assertFalse(connection['use_system_proxy'])
            self.assertTrue(old['use_system_proxy'])
            self.assertNotIn('use_system_proxy', json.dumps(catalog))
            self.assertEqual(old['api_key'], 'local-only-test-key')
            self.assertTrue(select_model(new, identity_mode='redesign', reference_count=0)['api_available'])
            self.assertNotIn('TEST_IMAGE_SERVICE', json.dumps(catalog))

    def test_deleted_file_or_removed_service_is_not_reseeded(self):
        holder = ProviderConfig(self.file)
        initial = holder.catalog()
        self.assertEqual(initial['default_provider'], 'modelscope')
        self.assertFalse(initial['providers'][1]['ready'])
        raw = json.loads(self.file.read_text('utf-8'))
        raw['providers'] = []
        self.file.write_text(json.dumps(raw), encoding='utf-8')
        self.assertTrue(ProviderConfig(self.file).catalog()['default_invalid'])
        self.file.unlink()
        self.assertEqual(holder.get()['default_provider'], 'manual')
        self.assertEqual(ProviderConfig(self.file).catalog()['default_provider'], 'manual')
        self.assertFalse(self.file.exists())

    def test_bad_entries_are_isolated_and_errors_do_not_echo_secrets(self):
        changes = [
            {'use_system_proxy': 'private-test-value'},
            {'api_key': 'private-test-value'},
            {'api_key_env': 'invalid-env!private-test-value'},
            {'base_url': 'https://host.invalid/?key=private-test-value'},
            {'models': [{'id': 'm', 'capabilities': {'text_to_image': True, 'reference_images': True,
                                                      'max_reference_images': 0}}]},
        ]
        for change in changes:
            with self.subTest(keys=list(change)):
                self.example = legacy_config()
                self.example['providers'][0].update(change)
                catalog = public_provider_catalog(self.load())
                self.assertTrue(catalog['errors'])
                self.assertNotIn('private-test-value', json.dumps(catalog))
                self.assertEqual([p['id'] for p in catalog['providers']], ['manual', 'example-b'])
        self.example = legacy_config()
        self.example['providers'][0]['models'].append(deepcopy(self.example['providers'][0]['models'][0]))
        config = self.load()
        self.assertEqual([m['id'] for m in config['providers'][1]['models']], ['example-reference-model'])
        self.assertTrue(any('ID 重复' in e for e in config['errors']))
