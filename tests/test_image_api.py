import base64
from contextlib import contextmanager
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from io import BytesIO
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler

from mymod.image_api import ApiError, SubmissionUnknown, create_adapter, validate_parameters
from PIL import Image


@contextmanager
def local_service():
    calls = []
    replies = []

    class Endpoint(BaseHTTPRequestHandler):
        def service(self):
            calls.append((self.command, self.path, self.headers, self.rfile.read(int(self.headers.get('Content-Length', 0)))))
            status, headers, body = replies.pop(0)
            if status is None:
                self.close_connection = True
                return
            if isinstance(body, dict):
                body = json.dumps(body).encode()
            self.send_response(status)
            for header, value in headers.items():
                self.send_header(header, value)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = service

        def log_message(self, *_):
            pass

    with HTTPServer(('127.0.0.1', 0), Endpoint) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        try:
            yield 'http://127.0.0.1:' + str(server.server_port), replies, calls
        finally:
            server.shutdown()
            thread.join()


def connection(protocol, address):
    return create_adapter({'protocol': protocol, 'base_url': address + '/v1/', 'api_key': 'example-private-token',
                           'use_system_proxy': False})


class ImageApiTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.refs = []
        self.paths = []
        for purpose, name, fmt in [('identity', 'reference.png', 'JPEG'), ('kit', 'kit.png', 'PNG')]:
            file = self.root / name
            Image.new('RGB', (4, 4)).save(file, fmt)
            self.paths.append(file)
            self.refs.append({'purpose': purpose, 'filename': name, 'path': 'frozen/' + name})
        self.prompt = '只使用已准备的原文。\n肩线和目光。'
        self.text = {'identity_mode': 'redesign', 'text': self.prompt, 'references': []}
        self.edit = {'identity_mode': 'preserve', 'text': self.prompt, 'references': self.refs}

    def test_route_applies_to_api_and_download_and_submit_errors_do_not_retry(self):
        cfg = {'protocol': 'modelscope_images', 'base_url': 'https://service.invalid', 'api_key': 'fixture-key'}
        with patch('urllib.request.getproxies', return_value={'https': 'http://proxy.invalid'}):
            for options, expected in (({}, True), ({'use_system_proxy': False}, False)):
                adapter = create_adapter({**cfg, **options})
                for opener in (adapter.api_http, adapter.media_http):
                    routed = any(isinstance(handler, ProxyHandler) for handler in opener.handle_open['https'])
                    self.assertEqual(routed, expected)
        for error, detail in ((URLError(ssl.SSLEOFError(8, 'private')), 'TLS'),
                              (URLError(TimeoutError('private')), '超时'),
                              (ConnectionResetError('private'), '网络连接'),
                              (None, '响应格式')):
            with self.subTest(detail=detail), patch.object(adapter.api_http, 'open', side_effect=error,
                                                           return_value=BytesIO(b'not-json/private')) as submit:
                with self.assertRaisesRegex(SubmissionUnknown, detail) as caught:
                    adapter.submit(self.text, 'MiniMax/MiniMax-H3-Image')
                self.assertNotIn('private', str(caught.exception))
                submit.assert_called_once()

    def test_modelscope_async_submit_poll_and_credential_free_cdn_redirect(self):
        with local_service() as (api, replies, calls), local_service() as (cdn, media, downloads):
            provider = connection('modelscope_images', api)
            replies.extend([(200, {}, {'task_id': 'job-10'}), (200, {}, {'task_status': 'RUNNING'}),
                            (200, {}, {'task_status': 'SUCCEED', 'output_images': [api + '/media?a=signed']}),
                            (302, {'Location': cdn + '/result?s=private'}, b'')])
            media.append((200, {}, b'provider-original'))
            result = provider.submit(self.text, 'MiniMax/MiniMax-H3-Image', (), {'size': '1024x1024'})
            self.assertEqual(result, {'status': 'pending', 'task_id': 'job-10'})
            self.assertEqual(provider.poll('job-10'), result)
            done = provider.poll('job-10')
            self.assertEqual(done['status'], 'succeeded')
            self.assertEqual(provider.download(done['images'][0]), b'provider-original')
            self.assertEqual(calls[0][:2], ('POST', '/v1/images/generations'))
            self.assertEqual(json.loads(calls[0][3]), {'model': 'MiniMax/MiniMax-H3-Image', 'prompt': self.prompt, 'size': '1024x1024'})
            self.assertEqual(calls[0][2]['X-ModelScope-Async-Mode'], 'true')
            for call in calls[1:3]:
                self.assertEqual(call[:2], ('GET', '/v1/tasks/job-10'))
                self.assertEqual(call[2]['X-ModelScope-Task-Type'], 'image_generation')
            self.assertTrue(all(c[2]['Authorization'] == 'Bearer example-private-token' for c in calls[:3]))
            self.assertNotIn('Authorization', calls[-1][2])
            self.assertNotIn('Authorization', downloads[0][2])

    def test_qwen_local_reference_order_mime_and_remote_failure(self):
        with local_service() as (url, replies, calls):
            provider = connection('modelscope_images', url)
            replies.extend([(200, {}, {'task_id': 'abc'}), (200, {}, {'task_status': 'FAILED', 'error': 'remote debug'})])
            provider.submit(self.edit, 'Qwen/Qwen-Image-2.1', self.paths, {'size': '1200x900'})
            payload = json.loads(calls[0][3])
            self.assertEqual(payload['prompt'], self.prompt)
            self.assertEqual(payload['size'], '1200x900')
            self.assertEqual(payload['image_url'], ['data:' + mime + ';base64,' + base64.b64encode(p.read_bytes()).decode()
                             for mime, p in zip(('image/jpeg', 'image/png'), self.paths)])
            self.assertEqual(provider.poll('abc')['status'], 'failed')

    def test_minimax_reference_requests_use_modelscope_contract(self):
        # Wire-format checks only: live hosted support is not established here.
        cases = [('game_portrait', 'redesign', 1), ('identity', 'preserve', 1), ('identity', 'preserve', 2)]
        for role, mode, count in cases:
            with self.subTest(role=role, count=count), local_service() as (url, replies, calls):
                provider = connection('modelscope_images', url)
                refs = [{**self.refs[0], 'purpose': role}, *self.refs[1:]][:count]
                brief = {**self.edit, 'identity_mode': mode, 'references': refs, 'use_original_portrait': role == 'game_portrait'}
                paths = self.paths[:count]
                replies.extend([(200, {}, {'task_id': 'minimax-reference'}),
                                (200, {}, {'task_status': 'SUCCEED', 'output_images': [url + '/result']}),
                                (200, {}, b'candidate-result')])
                pending = provider.submit(brief, 'MiniMax/MiniMax-H3-Image', paths, {'size': '1024x1024'})
                payload = json.loads(calls[0][3])
                self.assertEqual(calls[0][:2], ('POST', '/v1/images/generations'))
                self.assertEqual(calls[0][2]['X-ModelScope-Async-Mode'], 'true')
                self.assertEqual(payload, {'model': 'MiniMax/MiniMax-H3-Image', 'prompt': self.prompt,
                    'size': '1024x1024', 'image_url': ['data:' + mime + ';base64,' + base64.b64encode(p.read_bytes()).decode()
                                                   for mime, p in zip(('image/jpeg', 'image/png'), paths)]})
                done = provider.poll(pending['task_id'])
                self.assertEqual(provider.download(done['images'][0]), b'candidate-result')
                self.assertNotIn('Authorization', calls[-1][2])

    def test_openai_generation_and_multipart_edit(self):
        with local_service() as (url, replies, calls):
            provider = connection('openai_images', url)
            image = {'b64_json': base64.b64encode(b'native-original').decode()}
            replies.extend([(200, {}, {'data': [image]})] * 2)
            params = {'size': '1024x1024', 'quality': 'medium', 'background': 'transparent', 'output_format': 'png'}
            model = 'gpt-image-2.6-flare'
            self.assertEqual(provider.generate({**self.text, 'generation_parameters': params}, model_id=model), b'native-original')
            self.assertEqual(calls[0][:2], ('POST', '/v1/images/generations'))
            self.assertEqual(json.loads(calls[0][3]), {'n': 1, 'model': model, 'prompt': self.prompt, **params})
            result = provider.submit(self.edit, model, self.paths, params)
            self.assertEqual(result, {'status': 'succeeded', 'images': [image]})
            self.assertEqual(calls[1][:2], ('POST', '/v1/images/edits'))
            message = BytesParser(policy=policy.default).parsebytes(
                ('Content-Type: ' + calls[1][2]['Content-Type'] + '\r\n\r\n').encode() + calls[1][3])
            fields = [(p.get_param('name', header='Content-Disposition'), p) for p in message.iter_parts()]
            texts = {key: part.get_payload(decode=True).decode() for key, part in fields if key != 'image[]'}
            self.assertEqual(texts, {'n': '1', 'model': model, 'prompt': self.prompt, **params})
            uploads = [part for key, part in fields if key == 'image[]']
            self.assertEqual([p.get_content_type() for p in uploads], ['image/jpeg', 'image/png'])
            self.assertEqual([p.get_payload(decode=True) for p in uploads], [p.read_bytes() for p in self.paths])

    def test_rejected_vs_possibly_submitted_and_blocked_api_redirect(self):
        with local_service() as (url, replies, calls), local_service() as (other, _, other_calls):
            provider = connection('openai_images', url)
            secret_error = {'error': 'example-private-token with submitted photo data'}
            replies.extend([(401, {}, secret_error), (503, {}, secret_error), (None, {}, b''),
                            (200, {}, b'not-json'), (200, {}, {'unexpected': 'private'}),
                            (302, {'Location': other + '/steal?a=secret'}, b'')])
            for expected in (ApiError, SubmissionUnknown, SubmissionUnknown, SubmissionUnknown, SubmissionUnknown, SubmissionUnknown):
                with self.assertRaises(expected) as caught:
                    provider.submit(self.text, 'gpt-image-2.6-flare', (), {})
                self.assertIs(type(caught.exception), expected)
                self.assertNotIn('private', str(caught.exception))
                self.assertNotIn('secret', str(caught.exception))
            self.assertEqual(len(calls), 6)
            self.assertEqual(other_calls, [])
            replies.append((302, {'Location': 'http://cdn.example/downgrade?secret=YES'}, b''))
            with self.assertRaises(ApiError) as redirected:
                provider.download({'url': url + '/media'})
            self.assertNotIn('YES', str(redirected.exception))
            for image in ({'url': 'file:///C:/x'}, {'url': 'http://cdn.example/a?secret=YES'},
                          {'url': 'https://username:pass@cdn.example/a'}, {'b64_json': 'broken!!'}):
                with self.assertRaises(ApiError) as caught:
                    provider.download(image)
                self.assertNotIn('YES', str(caught.exception))

    def test_auth_messages_identify_stage_and_only_advise_modelscope_accounts_on_official_host(self):
        for protocol, host, official in (
            ('modelscope_images', 'api-inference.modelscope.cn', True),
            ('modelscope_images', 'api-inference.modelscope.cn.example.org', False),
            ('openai_images', 'api.openai.com', False),
        ):
            adapter = connection(protocol, 'https://' + host)
            for status in (401, 403):
                error = HTTPError('', status, '', {}, BytesIO(b'{"message":"private"}'))
                with self.subTest(host=host, status=status), patch.object(adapter.api_http, 'open', side_effect=error) as send:
                    query = status == 403 and protocol == 'modelscope_images'
                    with self.assertRaises(ApiError) as caught:
                        if query:
                            adapter.poll('job-1')
                        else:
                            adapter.submit(self.text, 'sample-model')
                    message = str(caught.exception)
                    self.assertIn('查询' if query else '提交', message)
                    self.assertIn('认证失败' if status == 401 else '访问被拒绝', message)
                    self.assertEqual('邮箱' in message, official)
                    self.assertEqual('实名' in message, official and status == 401)
                    self.assertNotIn('private', message)
                    send.assert_called_once()

    def test_modelscope_explicit_email_requirement(self):
        adapter = connection('modelscope_images', 'https://api-inference.modelscope.cn')
        body = b'{"message":"Please complete your profile via email verification. private"}'
        error = HTTPError('', 403, '', {}, BytesIO(body))
        with patch.object(adapter.api_http, 'open', side_effect=error), self.assertRaises(ApiError) as caught:
            adapter.submit(self.text, 'sample-model')
        self.assertIn('请先完成魔搭邮箱验证', str(caught.exception))
        self.assertNotIn('private', str(caught.exception))

    def test_safe_rejection_reasons_for_submit_and_remote_task(self):
        private = 'example-private-token https://private.invalid/a?key=secret'
        cases = [
            (401, {}, 'API Key'), (403, {}, '权限'), (429, {}, '频繁'),
            (403, {'code': 'insufficient_quota'}, '额度'),
            (429, {'code': 'insufficient_quota'}, '额度'),
            (400, {'message': 'This model does not support reference images.'}, '不接受参考图'),
            (422, {'code': 'unsupported_parameter', 'param': 'image_url'}, '不接受参考图'),
            (400, {'message': 'At most 1 reference image is allowed.'}, '张数'),
            (400, {'code': 'invalid_image_format'}, '图片格式'),
            (400, {'message': 'This model does not support image input in TIFF format.'}, '服务未能'),
            (400, {'message': 'invalid request'}, '服务未能'),
            (400, b'not json', '服务未能'),
            (400, json.dumps({'error': {'code': 'too_many_images', 'padding': 'x' * 65536}}).encode(), '服务未能'),
        ]
        with local_service() as (url, replies, calls):
            adapter = connection('modelscope_images', url)
            for status, reason, expected in cases:
                with self.subTest(status=status, expected=expected):
                    body = {'error': {**reason, 'message': (reason.get('message', '') + ' ' + private).strip()}} if isinstance(reason, dict) else reason
                    replies.append((status, {}, body))
                    with self.assertRaisesRegex(ApiError, expected) as caught:
                        adapter.submit(self.edit, 'sample-model', self.paths)
                    self.assertIs(type(caught.exception), ApiError)
                    self.assertNotIn('private', str(caught.exception))
                    self.assertNotIn('secret', str(caught.exception))
            replies.append((408, {}, {'error': {'code': 'unsupported_image_input'}}))
            with self.assertRaises(SubmissionUnknown):
                adapter.submit(self.edit, 'sample-model', self.paths)
            replies.append((200, {}, {'task_status': 'FAILED', 'errors': [{'code': 'too_many_images', 'message': private}]}))
            failed = adapter.poll('fixture-id')
            self.assertEqual(failed['status'], 'failed')
            self.assertIn('张数', failed['error'])
            self.assertNotIn('private', failed['error'])
            self.assertEqual(len(calls), len(cases) + 2)

    def test_parameter_whitelist_does_not_echo_input_or_override_request(self):
        for protocol in ('openai_images', 'modelscope_images'):
            for key in ('model', 'prompt', 'headers', 'api_key', 'n', 'image', 'image_url', 'aspect_ratio', 'width', 'height'):
                with self.subTest(protocol=protocol, key=key), self.assertRaises(ApiError) as caught:
                    validate_parameters(protocol, 'some-model', {key: 'hidden'})
                self.assertNotIn('hidden', str(caught.exception))
        for size in ('1024x1024', '1200x900'):
            self.assertEqual(validate_parameters('modelscope_images', 'Qwen/Qwen-Image-2.1', {'size': size}), {'size': size})
        for size in (None, 1024, '1200*900', '900x0', '32x1024', '8192x8192'):
            with self.subTest(size=size), self.assertRaises(ApiError):
                validate_parameters('modelscope_images', 'Qwen/Qwen-Image-2.1', {'size': size})
        self.assertEqual(validate_parameters('openai_images', 'gpt-image-2.6-flare', {'quality': 'xhigh'}), {'quality': 'xhigh'})
        with self.assertRaises(ApiError):
            validate_parameters('openai_images', 'gpt-image-2', {'quality': 'xhigh'})
        for protocol, values in (
                ('modelscope_images', {'background': 'transparent'}),
                ('modelscope_images', {'output_format': 'png'}),
                ('openai_images', {'background': 'green'}),
                ('openai_images', {'output_format': 'gif'}),
                ('openai_images', {'background': 'transparent', 'output_format': 'jpeg'})):
            with self.subTest(protocol=protocol, values=values), self.assertRaises(ApiError):
                validate_parameters(protocol, 'gpt-image-2.6-flare', values)
