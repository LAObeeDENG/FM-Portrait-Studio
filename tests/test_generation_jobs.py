"""A simulated adapter exercises durable generation jobs without network calls."""

from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from mymod.generation_jobs import GenerationJobs
from mymod.brief_export import export_request
from mymod.image_api import ApiError, SubmissionUnknown
from mymod.locking import DataLock
from mymod.server import make_server
from mymod.store import Store, write_json


def png(colour, size):
    with Image.new('RGB', size, colour) as image, BytesIO() as stream:
        image.save(stream, 'PNG')
        return stream.getvalue()


class GenerationJobTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = Store(self.root)
        self.config = {'schema_version': 1, 'default_provider': 'first', 'default_model': 'fixture',
                       'providers': [{'id': 'first', 'protocol': 'openai_images', 'base_url': 'https://first.invalid/v1',
                                      'api_key': 'first-fixture-key', 'models': [
                                          {'id': 'fixture', 'generation_defaults': {'size': '1024x1024'},
                                           'capabilities': {'text_to_image': True, 'reference_images': True,
                                                            'max_reference_images': 2}}]}]}
        self.config_path = self.root / 'providers.json'
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.a, self.b = [self.store.bind_game_player({
            'game_version': 'FM27', 'save_context': 'isolated', 'player_id': uid, 'name': '夹具' + uid,
            'profile': {'club': '测试队'}})['key'] for uid in ('101', '102')]
        self.adapter = Mock()
        self.factory = Mock(return_value=self.adapter)
        self.jobs = self.make_jobs()

    def make_jobs(self):
        jobs = GenerationJobs(self.store, adapter_factory=self.factory, poll_seconds=0.01)
        self.addCleanup(jobs.close)
        return jobs

    def finished_worker(self):
        self.jobs.worker.join(timeout=5)
        self.assertFalse(self.jobs.worker.is_alive())
        return self.jobs.latest(self.a)

    def restart(self):
        self.jobs.close()
        self.store = Store(self.root)
        self.jobs = self.make_jobs()

    def test_only_changed_polling_receipts_are_written(self):
        job = {'id': 'fixture', 'status': 'submitting', 'phase': 'submit', 'remote': {}}
        pending = {'status': 'pending', 'task_id': 'receipt-1'}
        record = self.jobs.root / job['id'] / 'job.json'
        with patch('mymod.generation_jobs.write_json', wraps=write_json) as write:
            for _ in range(20):
                self.jobs._record_remote(job, pending)
            self.assertEqual(write.call_count, 1)
            self.assertEqual(json.loads(record.read_text('utf-8'))['remote'], pending)
            self.jobs._record_remote(job, {'status': 'succeeded', 'images': [{'url': 'https://test.invalid'}]})
            self.assertEqual(write.call_count, 2)
        saved = json.loads(record.read_text('utf-8'))
        self.assertEqual((saved['phase'], saved['remote']['task_id']), ('download', 'receipt-1'))

    def test_catalog_records_completed_outputs_without_guessing_support(self):
        def verified():
            return self.jobs.catalog()['providers'][1]['models'][0]['verified_capabilities']

        self.assertEqual(verified(), {})
        self.adapter.submit.return_value = {'status': 'succeeded', 'images': [{'b64_json': 'fixture'}]}
        self.adapter.download.return_value = png('gray', (48, 48))
        brief = self.store.prompt(self.a, 'studio')
        self.jobs.start(brief['id'], self.a)
        self.assertEqual(self.finished_worker()['status'], 'completed')
        self.assertEqual(verified(), {'text_to_image': True})

        self.store.set_team_kit(self.a, content=png('blue', (16, 16)))
        config_before = self.config_path.read_bytes()
        for error in (ApiError('参考图不支持。'), SubmissionUnknown('结果未确认。'), None):
            self.adapter.submit.side_effect = error
            brief = self.store.prompt(self.a, 'studio')
            self.jobs.start(brief['id'], self.a)
            status = self.finished_worker()['status']
            self.assertEqual(status, 'uncertain' if isinstance(error, SubmissionUnknown) else 'failed' if error else 'completed')
            expected = {'text_to_image': True}
            if error is None:
                expected['reference_image_counts'] = [1]
            self.assertEqual(verified(), expected)
        self.assertEqual(self.config_path.read_bytes(), config_before)
        self.restart()
        self.assertEqual(verified(), {'text_to_image': True, 'reference_image_counts': [1]})
        public = json.dumps(self.jobs.catalog()) + json.dumps(self.jobs.latest(self.a))
        self.assertNotIn('first-fixture-key', public)
        self.assertNotIn('first.invalid', public)

        # A renamed label / replaced credential doesn't erase a channel's past output.
        provider = self.config['providers'][0]
        provider.update(label='新显示名称', api_key='another-fixture-key')
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.store.providers.get()
        self.assertEqual(verified()['reference_image_counts'], [1])
        for field, value in (('base_url', 'https://another.invalid/v1'), ('protocol', 'modelscope_images')):
            previous = provider[field]
            provider[field] = value
            self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
            self.store.providers.get()
            self.assertEqual(verified(), {})
            provider[field] = previous
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.store.providers.get()

        # Legacy receipts remain intact but cannot be attributed to the current endpoint.
        for folder in self.jobs.root.iterdir():
            path = folder / 'job.json'
            record = json.loads(path.read_text('utf-8'))
            record.pop('service')
            write_json(path, record)
        self.restart()
        self.assertEqual(verified(), {})

    def test_background_parameters_follow_frozen_request_not_current_template(self):
        model = 'gpt-image-2.6-flare'
        self.config['default_model'] = model
        self.config['providers'][0]['models'][0]['id'] = model
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.adapter.submit.return_value = {'status': 'succeeded', 'images': [{'b64_json': 'fixture'}]}
        self.adapter.download.return_value = png('green', (64, 64))
        for style, background in (('studio', 'opaque'), ('match', 'scene'), ('studio', 'transparent'), ('studio', None)):
            with self.subTest(style=style, background=background):
                request = self.store.prompt(self.a, style, provider_id='first', model_id=model)
                saved = next(r for r in self.store.data['requests'] if r['id'] == request['id'])
                if background == 'transparent':
                    saved['output_background'] = background  # Existing v18 request.
                elif background is None:
                    saved.pop('output_background')
                else:
                    self.assertEqual(saved['output_background'], background)
                self.jobs.start(request['id'], self.a)
                job = self.finished_worker()
                expected = {'size': '1024x1024'}
                if background == 'transparent':
                    expected.update(background='transparent', output_format='png')
                self.assertEqual(job['parameters'], expected)
                self.assertEqual(self.adapter.submit.call_args.kwargs['parameters'], expected)

    def test_deleted_result_recovers_as_completed_without_recreating_candidate(self):
        brief = self.store.prompt(self.a, 'studio')
        job_id = brief['id']
        self.adapter.submit.return_value = {'status': 'succeeded', 'images': [{'url': 'https://test.invalid'}]}
        image = png('gray', (48, 48))
        self.adapter.download.return_value = image
        self.jobs.start(job_id, self.a)
        cid = self.finished_worker()['candidate_id']
        self.store.delete_candidate(self.a, cid)
        # A crash could have left the pre-completion job receipt on disk.
        path = self.jobs.root / job_id / 'job.json'
        job = json.loads(path.read_text('utf-8'))
        job.update(status='downloading', phase='download')
        job.pop('candidate_id')
        path.write_text(json.dumps(job), encoding='utf-8')
        self.restart()
        result = self.jobs.start(job_id, self.a)
        self.assertEqual(result['status'], 'completed')
        self.assertFalse(result['can_resume'])
        self.assertNotIn('candidate_id', result)
        self.assertIn('已删除', result['message'])
        self.assertEqual(self.store.save_candidate(job_id, 'retry', image, generation={'job_id': job_id}), cid)
        self.assertEqual(self.store.state()['candidates'], [])
        self.adapter.submit.assert_called_once()
        self.adapter.download.assert_called_once()

    def test_removed_reference_blocks_old_generation_and_new_export_even_if_file_is_busy(self):
        first = self.store.prompt(self.a, 'studio')
        old = self.store.save_candidate(first['id'], 'old.png', png('red', (45, 45)))
        self.store.accept(self.a, old)
        saved = self.store.prompt(self.a, 'studio', identity_mode='preserve')
        bundle = export_request(self.store, saved)
        stale = self.store.prompt(self.a, 'match', identity_mode='preserve')
        new = self.store.save_candidate(first['id'], 'new.png', png('blue', (45, 45)))
        self.store.accept(self.a, new)
        unlink = Path.unlink
        def busy(file, *args, **kwargs):
            if file.name == 'original.bin':
                raise PermissionError('busy')
            return unlink(file, *args, **kwargs)
        with patch.object(Path, 'unlink', busy), self.assertRaisesRegex(OSError, '重试'):
            self.store.delete_candidate(self.a, old)
        self.assertEqual(export_request(self.store, saved), bundle)
        with self.assertRaisesRegex(ValueError, '重新准备'):
            export_request(self.store, stale)
        with self.assertRaisesRegex(ValueError, '重新准备'):
            self.jobs.start(stale['id'], self.a)
        self.assertFalse((self.jobs.root / stale['id']).exists())
        self.factory.assert_not_called()

    def test_saved_receipt_resumes_with_original_player_connection_and_files(self):
        face = png('red', (900, 1000))
        approved_brief = self.store.prompt(self.a, 'studio', provider_id='manual', model_id='manual')
        approved = self.store.save_candidate(approved_brief['id'], 'face.png', face)
        self.store.accept(self.a, approved)
        self.store.set_team_kit(self.a, label='蓝色旧球衣', content=png('blue', (24, 24)))
        brief = self.store.prompt(self.a, 'match', identity_mode='preserve')
        job_id = brief['id']
        first_kit = (self.root / brief['references'][1]['path']).read_bytes()
        entered, release = Event(), Event()
        inputs = {}

        def submit(request, *, reference_images, model_id, parameters):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test did not release submit')
            inputs.update(text=request['text'], key=request['player_key'], model=model_id, parameters=parameters,
                          roles=[r['purpose'] for r in request['references']],
                          attachments=[file.read_bytes() for file in reference_images])
            return {'status': 'pending', 'task_id': 'receipt-1'}

        self.adapter.submit.side_effect = submit
        self.jobs.start(job_id, self.a)
        try:
            self.assertTrue(entered.wait(5))
            self.assertEqual(self.jobs.start(job_id, self.a)['id'], job_id)
            replacement = self.store.save_candidate(approved_brief['id'], 'new.png', png('blue', (48, 48)))
            self.store.accept(self.a, replacement)
            self.store.delete_candidate(self.a, approved)
            with self.assertRaises(ValueError):
                self.jobs.start(job_id, self.b)
            self.store.select(self.b)
            self.store.set_team_kit(self.a, label='新的球衣', content=png('green', (32, 32)))
            self.config['providers'][0].update(api_key='changed-fixture-key', base_url='https://changed.invalid/v1')
            self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
            self.store.providers.get()
            self.config_path.write_text('{"secret": invalid-config-value}', encoding='utf-8')
            self.assertTrue(self.store.providers.get()['errors'])
            self.jobs.stop(job_id, self.a)
        finally:
            release.set()
        self.assertEqual(self.finished_worker()['status'], 'paused')
        self.assertEqual(inputs['roles'], ['identity', 'kit'])
        self.assertEqual((inputs['key'], inputs['text'], inputs['model']), (self.a, brief['text'], 'fixture'))
        self.assertEqual(inputs['attachments'], [face, first_kit])
        self.assertEqual(inputs['parameters'], {'size': '1024x1024'})
        self.restart()
        self.assertIsNone(self.jobs.latest(self.b))
        self.assertTrue(self.jobs.latest(self.a)['can_resume'])
        self.adapter.poll.return_value = {'status': 'succeeded', 'images': [{'url': 'https://private-result.invalid'}]}
        original = png('yellow', (1024, 768))
        self.adapter.download.side_effect = [ApiError('模拟下载超时。'), original]
        self.jobs.resume(job_id, self.a)
        self.assertEqual(self.finished_worker()['status'], 'paused')
        self.jobs.resume(job_id, self.a)
        completed = self.finished_worker()
        self.assertEqual(completed['status'], 'completed')
        self.assertEqual(self.adapter.submit.call_count, 1)
        self.adapter.poll.assert_called_once_with('receipt-1')
        self.assertEqual(self.adapter.download.call_count, 2)
        for call in self.factory.call_args_list:
            connection = call.args[0]
            self.assertEqual((connection['api_key'], connection['base_url']), ('first-fixture-key', 'https://first.invalid/v1'))
        candidate = next(c for c in self.store.data['candidates'] if c['id'] == completed['candidate_id'])
        self.assertEqual((candidate['player_key'], candidate['provider'], candidate['model'], candidate['request_id']),
                         (self.a, 'first', 'fixture', job_id))
        saved_inputs = candidate['generation']['reference_inputs']
        self.assertEqual([r['purpose'] for r in saved_inputs], ['identity', 'kit'])
        self.assertEqual(Path(saved_inputs[0]['source_path']), Path('candidates') / approved / 'original.bin')
        self.assertEqual(self.store.data['accepted'], {self.a: replacement})
        self.assertFalse(self.store.data.get('game_applied'))
        image = self.store.image_path(candidate['id'])
        self.assertEqual((image.parent / 'original.bin').read_bytes(), original)
        with Image.open(image) as output:
            self.assertEqual((output.format, output.size), ('PNG', (512, 512)))
        self.assertFalse((self.jobs.root / job_id / 'connection.json').exists())
        for private in ('first-fixture-key', 'changed-fixture-key', 'private-result.invalid', 'invalid-config-value'):
            self.assertNotIn(private, json.dumps(completed) + self.store.path.read_text('utf-8'))
        record = self.jobs.root / job_id / 'job.json'
        saved = record.read_bytes()
        self.restart()
        self.assertEqual(record.read_bytes(), saved)
        self.assertEqual(self.store.image_path(self.jobs.latest(self.a)['candidate_id']), image)
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.store.providers.get()
        self.assertEqual(self.jobs.catalog()['providers'][1]['models'][0]['verified_capabilities'], {})
        self.config['providers'][0]['base_url'] = 'https://first.invalid/v1'
        self.config_path.write_text(json.dumps(self.config), encoding='utf-8')
        self.store.providers.get()
        self.assertEqual(self.jobs.catalog()['providers'][1]['models'][0]['verified_capabilities'],
                         {'reference_image_counts': [2]})

    def test_unknown_submission_and_interrupted_post_never_resubmit_on_reopen(self):
        brief = self.store.prompt(self.a, 'studio')
        job_id = brief['id']
        self.adapter.submit.side_effect = SubmissionUnknown('未收到任务凭据。')
        self.jobs.start(job_id, self.a)
        self.assertEqual(self.finished_worker()['status'], 'uncertain')
        self.assertFalse(self.jobs.latest(self.a)['can_resume'])
        self.restart()
        self.assertEqual(self.jobs.start(job_id, self.a)['status'], 'uncertain')
        with self.assertRaises(ValueError):
            self.jobs.resume(job_id, self.a)
        # Simulate process loss after issuing the POST, before the exception or receipt was recorded.
        path = self.jobs.root / job_id / 'job.json'
        job = json.loads(path.read_text('utf-8'))
        job['status'] = 'submitting'
        path.write_text(json.dumps(job), encoding='utf-8')
        self.restart()
        self.assertEqual(self.jobs.start(job_id, self.a)['status'], 'uncertain')
        self.adapter.submit.assert_called_once()
        self.assertEqual(self.store.data['candidates'], [])

    def test_incomplete_preparation_can_be_rebuilt_but_queued_restart_does_not_submit(self):
        self.store.set_team_kit(self.a, content=png('blue', (16, 16)))
        brief = self.store.prompt(self.a, 'studio')
        job_id = brief['id']
        folder = self.jobs.root / job_id
        folder.mkdir()
        connection = folder / 'connection.json'
        connection.write_text('{"api_key":"stale-fixture"}', encoding='utf-8')
        partial = folder / ('connection.json.' + 'a' * 32 + '.tmp')
        partial.write_text('interrupted fixture', encoding='utf-8')
        (folder / 'kit.png').write_bytes(b'interrupted attachment')
        (folder / 'connection.json.notes.tmp').write_bytes(b'keep')
        unknown_folder = self.jobs.root / ('f' * 32)
        unknown_folder.mkdir()
        (unknown_folder / 'connection.json').write_bytes(b'keep')
        self.restart()
        self.assertEqual({p.name for p in folder.iterdir()}, {'connection.json.notes.tmp'})
        self.assertEqual((unknown_folder / 'connection.json').read_bytes(), b'keep')
        self.assertIsNone(self.jobs.latest(self.a))
        self.adapter.submit.assert_not_called()
        # Interrupt immediately after the durable queue record, before any worker starts.
        with patch.object(self.jobs, '_launch'):
            self.assertEqual(self.jobs.start(job_id, self.a)['status'], 'queued')
        self.assertEqual(json.loads(connection.read_text('utf-8'))['api_key'], 'first-fixture-key')
        self.restart()
        self.assertEqual(self.jobs.start(job_id, self.a)['status'], 'failed')
        self.assertFalse(connection.exists())
        with self.assertRaises(ValueError):
            self.jobs.resume(job_id, self.a)
        self.adapter.submit.assert_not_called()

    def test_corrupt_download_can_be_replaced_without_submitting_or_polling_again(self):
        brief = self.store.prompt(self.a, 'studio')
        self.adapter.submit.return_value = {'status': 'succeeded', 'images': [{'url': 'https://test.invalid'}]}
        self.adapter.download.side_effect = [b'incomplete-image', png('red', (640, 640))]
        self.jobs.start(brief['id'], self.a)
        self.assertEqual(self.finished_worker()['status'], 'paused')
        self.assertEqual(self.jobs.catalog()['providers'][1]['models'][0]['verified_capabilities'], {})
        self.jobs.resume(brief['id'], self.a)
        self.assertEqual(self.finished_worker()['status'], 'completed')
        self.assertEqual(self.jobs.catalog()['providers'][1]['models'][0]['verified_capabilities'], {'text_to_image': True})
        self.adapter.submit.assert_called_once()
        self.adapter.poll.assert_not_called()
        self.assertEqual(self.adapter.download.call_count, 2)

    def test_close_waits_for_receipt_before_allowing_store_reopen(self):
        brief = self.store.prompt(self.a, 'studio')
        entered, release, closed = Event(), Event(), Event()
        self.jobs.close()
        with patch('http.server.HTTPServer.server_bind'), patch('socketserver.TCPServer.server_activate'):
            server = make_server(data_dir=self.root)
        self.addCleanup(server.server_close)
        self.jobs = server.jobs
        self.jobs.adapter_factory = self.factory

        def slow_submit(*args, **kwargs):
            entered.set()
            if not release.wait(8):
                raise RuntimeError('test did not release submit')
            return {'status': 'pending', 'task_id': 'late-receipt'}

        def close_jobs():
            server.server_close()
            closed.set()

        self.adapter.submit.side_effect = slow_submit
        self.jobs.start(brief['id'], self.a)
        self.assertTrue(entered.wait(5))
        closer = Thread(target=close_jobs)
        closer.start()
        try:
            self.assertTrue(self.jobs.stop_event.wait(5))
            self.assertFalse(closed.wait(0.05))
            with self.assertRaises(RuntimeError):
                DataLock(self.root)
        finally:
            release.set()
            closer.join(timeout=5)
        self.assertTrue(closed.is_set())
        self.restart()
        recovered = self.jobs.latest(self.a)
        self.assertEqual((recovered['status'], recovered['can_resume']), ('paused', True))
        self.adapter.poll.return_value = {'status': 'succeeded', 'images': [{'url': 'https://test.invalid'}]}
        self.adapter.download.return_value = png('green', (256, 256))
        self.jobs.resume(brief['id'], self.a)
        self.assertEqual(self.finished_worker()['status'], 'completed')
        self.adapter.poll.assert_called_once_with('late-receipt')
        self.adapter.submit.assert_called_once()
