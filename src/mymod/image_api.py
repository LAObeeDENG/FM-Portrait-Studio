"""HTTP adapters for the Image APIs. Task persistence belongs to the caller."""

import base64
import binascii
import io
import json
import re
import ssl
import time
import uuid
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image

from .generation import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, MAX_IMAGE_SIDE, attached_reference_roles

PROTOCOLS = frozenset({'modelscope_images', 'openai_images'})
_MAX_JSON_BYTES = 4 * ((MAX_IMAGE_BYTES + 2) // 3) + 256 * 1024
_MAX_ERROR_BYTES = 64 * 1024
_MIME = {'PNG': ('image/png', 'png'), 'JPEG': ('image/jpeg', 'jpg'), 'WEBP': ('image/webp', 'webp')}


class ApiError(ValueError):
    """A safe message for the UI. Never include remote bodies, credentials or signed URLs."""


class SubmissionUnknown(ApiError):
    """The provider may have accepted this submission; do not post it again."""


def _rejection(body, status=None, *, modelscope=False):
    """Translate specific provider errors; remote text may contain credentials or input images."""
    if not isinstance(body, dict):
        body = {}
    detail = body.get('error') or body.get('errors') or body
    if isinstance(detail, list):
        detail = next(iter(detail), {})
    if not isinstance(detail, dict):
        detail = {'message': detail}
    codes = {v.lower() for row in (detail, body) for k in ('code', 'Code', 'type', 'error_code')
             if isinstance(v := row.get(k), str)}
    message = ' '.join(v[:1024].lower() for k in ('message', 'Message', 'error_message')
                       if isinstance(v := detail.get(k), str))
    if codes & {'insufficient_quota', 'quota_exceeded', 'insufficient_balance', 'billing_hard_limit_reached'} or any(
            term in message for term in ('insufficient quota', 'insufficient balance', 'quota exceeded', '余额不足', '额度不足')):
        return '服务额度或余额不足，请在服务商处核对。'
    if modelscope and any(term in message for term in ('via email verification', 'verify your email', '请先验证邮箱', '请先完成邮箱验证')):
        return '请先完成魔搭邮箱验证。'
    if status == 401 or codes & {'invalid_api_key', 'authentication_error'}:
        if modelscope:
            return '认证失败，请核对魔搭 API Key、邮箱验证和阿里云实名绑定。'
        return '认证失败，请检查 API Key 是否正确、有效。'
    if status == 403 or 'permission_denied' in codes:
        if modelscope:
            return '访问被拒绝，请检查魔搭邮箱验证、令牌和模型权限。'
        return '访问被拒绝，请检查 API Key 和模型访问权限。'
    if status == 429 or codes & {'rate_limit_exceeded', 'rate_limit_error', 'too_many_requests'}:
        return '服务请求过于频繁，请稍后再试。'
    if codes & {'too_many_images', 'too_many_reference_images', 'too_many_input_images'} or re.search(
            r'too many (?:input |reference )?images|(?:at most|maximum of) (?:\d+|one) (?:input |reference )images?\b|参考图(?:片)?数量超过', message):
        return '本次参考图超过模型允许的张数。请减少附件或选择容量更大的模型。'
    if status in (413, 415) or codes & {'invalid_image', 'invalid_image_format', 'unsupported_image_format',
            'invalid_image_size', 'invalid_image_dimensions', 'image_too_large', 'invalid_base64_image'} or any(
            term in message for term in ('unsupported image format', 'invalid image size', 'invalid image dimensions',
                                         'image is too large', '图片格式不支持', '图片尺寸不符合')):
        return '图片格式、大小或尺寸不符合接口要求，请核对图片及生成尺寸。'
    if (codes & {'image_input_not_supported', 'unsupported_image_input', 'reference_images_not_supported'}
            or (codes & {'unsupported_parameter', 'unknown_parameter'} and detail.get('param') in ('image_url', 'image', 'image[]'))
            or re.search(r'(?:does not support (?:reference images?|image inputs?)|不支持(?:参考图(?:片)?|图片输入)|'
                         r'(?:reference images?|image inputs?) (?:are|is) not supported(?: (?:by|for) this model)?)'
                         r'\s*(?:$|[.。!！;；])', message)):
        return '当前模型接口不接受参考图。请更换支持附图的模型，或改用纯文字重新设计。'
    return '服务未能处理本次请求，请在服务商处核对任务或模型设置。'


def _error_body(response):
    try:
        data = response.read(_MAX_ERROR_BYTES + 1)
        if len(data) <= _MAX_ERROR_BYTES:
            return json.loads(data)
    except (ValueError, RecursionError, OSError, HTTPException):
        pass
    return {}


def validate_parameters(protocol, model_id, parameters):
    if protocol not in PROTOCOLS or not isinstance(model_id, str) or not model_id.strip() or not isinstance(parameters, dict):
        raise ApiError('图片协议或生成参数格式无效。')
    allowed = {'size', 'quality', 'background', 'output_format'} if protocol == 'openai_images' else {'size'}
    if parameters.keys() - allowed:
        raise ApiError('该图片接口不支持指定的生成参数。')
    if 'background' in parameters and parameters['background'] not in ('transparent', 'opaque', 'auto'):
        raise ApiError('背景参数请选择transparent、opaque或auto。')
    if 'output_format' in parameters and parameters['output_format'] not in ('png', 'jpeg', 'webp'):
        raise ApiError('图片格式请选择png、jpeg或webp。')
    if parameters.get('background') == 'transparent' and parameters.get('output_format') == 'jpeg':
        raise ApiError('透明背景需要PNG或WebP，不能使用JPEG。')
    if 'size' in parameters and protocol == 'modelscope_images':
        size = parameters['size']
        if not isinstance(size, str) or not re.fullmatch(r'[1-9][0-9]{1,3}x[1-9][0-9]{1,3}', size):
            raise ApiError('图片尺寸请填写宽x高，例如1024x1024或1200x900。')
        width, height = map(int, size.split('x'))
        # Local decode limits; the hosted model may impose narrower limits.
        if min(width, height) < 64 or max(width, height) > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
            raise ApiError('请求尺寸超出本工具可接收的图片范围。')
    elif 'size' in parameters:
        sizes = ['1024x1024', '1536x1024', '1024x1536', 'auto']
        if model_id.startswith(('gpt-image-2.5-', 'gpt-image-2.6-')):
            sizes.append('2048x2048')
        if parameters['size'] not in sizes:
            raise ApiError('该适配器不支持指定的图片尺寸。')
    if 'quality' in parameters:
        qualities = ['auto', 'low', 'medium', 'high']
        if model_id.startswith(('gpt-image-2.5-', 'gpt-image-2.6-')):
            qualities.extend(['xhigh', 'max'])
        if parameters['quality'] not in qualities:
            raise ApiError('该模型不支持指定的图片质量。')
    return parameters.copy()


def _url(value, *, allow_local_http, endpoint=False):
    if not isinstance(value, str) or any(ord(c) <= 32 for c in value):
        raise ApiError('图片服务地址无效。')
    try:
        parts = urlsplit(value)
        local = parts.hostname in ('127.0.0.1', '::1', 'localhost')
        allowed = parts.scheme == 'https' or (allow_local_http and local and parts.scheme == 'http')
        if not allowed or not parts.hostname or parts.username is not None or parts.password is not None:
            raise ValueError
        if parts.fragment or (endpoint and parts.query):
            raise ValueError
        _ = parts.port
    except ValueError:
        raise ApiError('图片服务需要有效的 HTTPS 地址，本机测试可使用回环 HTTP。') from None
    return value


def validate_base_url(value):
    return _url(value, allow_local_http=True, endpoint=True).rstrip('/')


class _Redirects(HTTPRedirectHandler):
    def __init__(self, download=False, allow_local_http=False):
        self.download = download
        self.allow_local_http = allow_local_http

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not self.download:
            return None  # Authenticated API requests never redirect.
        _url(newurl, allow_local_http=self.allow_local_http)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _reference_files(brief, paths):
    paths = tuple(map(Path, paths))
    refs = brief.get('references', [])
    # A high-resolution accepted original can replace its own candidate's preview.
    names = tuple(p.with_name('portrait.png') if i < len(refs) and refs[i]['purpose'] == 'identity'
                  and p.name == 'original.bin' and p.parent.name == Path(refs[i]['path']).parent.name else p
                  for i, p in enumerate(paths))
    try:
        roles = attached_reference_roles(brief, names)
    except ValueError:
        raise ApiError('参考图与本次请求记录的用途不一致。') from None
    if roles is None:
        if brief.get('identity_mode') == 'preserve' and len(paths) != 1:
            raise ApiError('保留长相需要已采用的身份图。')
        if brief.get('identity_mode') != 'preserve' and paths:
            raise ApiError('旧请求没有可核对的参考图用途。')
    files = []
    for i, p in enumerate(paths):
        try:
            with p.open('rb') as stream:
                content = stream.read(MAX_IMAGE_BYTES + 1)
            if len(content) > MAX_IMAGE_BYTES:
                raise ApiError('参考图片超过大小限制。')
            with Image.open(io.BytesIO(content)) as frame:
                mime, ext = _MIME[frame.format]
        except (OSError, KeyError):
            raise ApiError('参考图片缺失或不是 PNG、JPEG、WebP。') from None
        name = Path(refs[i]['filename']).stem if refs else 'reference'
        files.append((name + '.' + ext, mime, content))
    return files


def _multipart(fields, files):
    boundary = uuid.uuid4().hex
    stream = io.BytesIO()
    for key, value in fields.items():
        stream.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    for name, mime, content in files:
        stream.write(f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="{name}"\r\n'
                     f'Content-Type: {mime}\r\n\r\n'.encode())
        stream.write(content)
        stream.write(b'\r\n')
    stream.write(f'--{boundary}--\r\n'.encode())
    return stream.getvalue(), 'multipart/form-data; boundary=' + boundary


class ImageAdapter:
    def __init__(self, connection):
        self.protocol = connection['protocol']
        if self.protocol not in PROTOCOLS:
            raise ApiError('尚未接入该图片协议。')
        self.base = validate_base_url(connection['base_url'])
        self.key = connection.get('api_key')
        if not isinstance(self.key, str) or not self.key.strip() or not self.key.isascii() or not self.key.isprintable():
            raise ApiError('图片服务凭据未配置或格式无效。')
        proxies = None if connection.get('use_system_proxy', True) else {}
        self.api_http = build_opener(_Redirects(), ProxyHandler(proxies))
        address = urlsplit(self.base)
        self.modelscope = address.hostname == 'api-inference.modelscope.cn'
        self.local_http = address.scheme == 'http'
        self.media_http = build_opener(_Redirects(download=True, allow_local_http=self.local_http), ProxyHandler(proxies))

    def _api(self, endpoint, *, data=None, headers=None):
        submitting = data is not None
        error = SubmissionUnknown if submitting else ApiError
        req = Request(self.base + '/' + endpoint, data=data,
                      headers={'Authorization': 'Bearer ' + self.key, **(headers or {})})
        try:
            with self.api_http.open(req, timeout=180 if submitting else 30) as response:
                body = response.read(_MAX_JSON_BYTES + 1)
            if len(body) > _MAX_JSON_BYTES:
                raise ValueError
            result = json.loads(body)
            if not isinstance(result, dict):
                raise ValueError
            return result
        except HTTPError as exc:
            code = exc.code
            with exc:
                if submitting and (code >= 500 or code == 408 or 300 <= code < 400):
                    raise SubmissionUnknown(f'图片提交结果未确认（HTTP {code}），请核对服务任务。') from None
                reason = _rejection(_error_body(exc), code, modelscope=self.modelscope)
                stage = '提交' if submitting else '查询'
                raise ApiError(f'{stage}（HTTP {code}）：{reason}') from None
        except (OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, ssl.SSLError):
                detail = 'TLS 安全连接失败'
            elif isinstance(reason, TimeoutError):
                detail = '网络请求超时'
            else:
                detail = '网络连接失败或中断'
        except (ValueError, RecursionError):
            detail = '响应格式无效或过大'
        message = f'图片提交结果未确认（{detail}），请核对服务任务。' if submitting else f'未取得任务状态（{detail}）。'
        raise error(message) from None

    def submit(self, brief, model_id, reference_images=(), parameters=None):
        params = validate_parameters(self.protocol, model_id, {} if parameters is None else parameters)
        if not isinstance(brief.get('text'), str) or not brief['text'].strip():
            raise ApiError('缺少已准备的图片描述。')
        files = _reference_files(brief, reference_images)
        fields = {'model': model_id, 'prompt': brief['text'], **params}
        headers = {'Content-Type': 'application/json'}
        endpoint = 'images/generations'
        if self.protocol == 'modelscope_images':
            headers['X-ModelScope-Async-Mode'] = 'true'
            if files:
                fields['image_url'] = [f'data:{mime};base64,' + base64.b64encode(content).decode('ascii')
                                       for _, mime, content in files]
        else:
            fields['n'] = 1
            if files:
                endpoint = 'images/edits'
        if endpoint == 'images/edits':
            data, headers['Content-Type'] = _multipart(fields, files)
        else:
            data = json.dumps(fields, ensure_ascii=False).encode('utf-8')
        result = self._api(endpoint, data=data, headers=headers)
        if self.protocol == 'modelscope_images':
            task = result.get('task_id')
            if isinstance(task, str) and re.fullmatch(r'[A-Za-z0-9_-]{1,256}', task):
                return {'status': 'pending', 'task_id': task}
        else:
            images = result.get('data')
            if isinstance(images, list) and images and isinstance(images[0], dict):
                for key in ('b64_json', 'url'):
                    value = images[0].get(key)
                    if isinstance(value, str) and value:
                        return {'status': 'succeeded', 'images': [{key: value}]}
        raise SubmissionUnknown('图片提交已送达，但没有可用的任务编号或结果，请先核对服务记录。')

    def poll(self, task_id):
        if self.protocol != 'modelscope_images' or not isinstance(task_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', task_id):
            raise ApiError('此接口或任务编号不能查询进度。')
        result = self._api('tasks/' + task_id, headers={'X-ModelScope-Task-Type': 'image_generation'})
        status = result.get('task_status')
        if status == 'SUCCEED':
            images = result.get('output_images')
            if isinstance(images, list) and images and isinstance(images[0], str) and images[0]:
                return {'status': 'succeeded', 'images': [{'url': images[0]}]}
            raise ApiError('图片任务已完成，但未返回可下载的结果。')
        if status == 'FAILED':
            return {'status': 'failed', 'error': _rejection(result, modelscope=self.modelscope)}
        if status in ('CANCELED', 'CANCELLED'):
            return {'status': 'failed', 'error': '服务商已取消本次图片任务。'}
        if not isinstance(status, str) or not status.strip():
            raise ApiError('任务状态响应缺少有效状态。')
        return {'status': 'pending', 'task_id': task_id}

    def download(self, image):
        if not isinstance(image, dict):
            raise ApiError('未收到图片结果。')
        if 'b64_json' in image:
            value = image['b64_json']
            try:
                if not isinstance(value, str) or len(value) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
                    raise ValueError
                content = base64.b64decode(value, validate=True)
            except (ValueError, binascii.Error):
                raise ApiError('服务商返回的图片编码无效或过大。') from None
        else:
            url = _url(image.get('url'), allow_local_http=self.local_http)
            try:
                with self.media_http.open(Request(url), timeout=60) as response:
                    content = response.read(MAX_IMAGE_BYTES + 1)
            except HTTPError as exc:
                exc.close()
                raise ApiError('暂时无法下载服务商返回的图片。') from None
            except (OSError, HTTPException, ValueError):
                raise ApiError('暂时无法下载服务商返回的图片。') from None
        if not content or len(content) > MAX_IMAGE_BYTES:
            raise ApiError('服务商返回的图片为空或超过大小限制。')
        return content

    def generate(self, brief, *, model_id, reference_images=()):
        """Synchronous protocol for existing callers. Never resubmit a timed-out task."""
        result = self.submit(brief, model_id, reference_images, brief.get('generation_parameters', {}))
        deadline = time.monotonic() + 300
        while result['status'] == 'pending':
            if time.monotonic() >= deadline:
                raise ApiError('等待图片任务超时，请从服务任务记录继续查看。')
            time.sleep(5)
            result = self.poll(result['task_id'])
        if result['status'] == 'failed':
            raise ApiError(result['error'])
        return self.download(result['images'][0])


def create_adapter(connection):
    return ImageAdapter(connection)
