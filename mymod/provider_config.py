"""The local provider file and its credential-free catalog."""

from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import re
from threading import RLock
from time import monotonic

from . import PROJECT_ROOT
from .image_api import PROTOCOLS, validate_base_url, validate_parameters


_TEMPLATE = PROJECT_ROOT / 'examples/providers.example.json'
_MANUAL = {'id': 'manual', 'label': '手动导入', 'kind': 'manual', 'protocol': 'manual', 'enabled': True,
           'models': [{'id': 'manual', 'label': '手动生成并导入', 'enabled': True, 'verified_capabilities': {},
                       'capabilities': {'text_to_image': True, 'reference_images': True, 'max_reference_images': 2}}]}


def _manual_config():
    return {'providers': [deepcopy(_MANUAL)], 'default_provider': 'manual', 'default_model': 'manual',
            'default_invalid': False, 'errors': []}


def _text(item, key, default=None, *, empty=False):
    value = item.get(key, default)
    if not isinstance(value, str) or any(ord(c) < 32 for c in value) or (not empty and not value.strip()):
        raise ValueError(f'{key} 需要填写有效文本。')
    return value.strip()


def _enabled(item):
    value = item.get('enabled', True)
    if not isinstance(value, bool):
        raise ValueError('enabled 应为布尔值。')
    return value


def _entries(items, label, errors):
    if not isinstance(items, list):
        raise ValueError(f'{label}需要使用列表。')
    counts = Counter(i['id'].strip() for i in items if isinstance(i, dict) and isinstance(i.get('id'), str))
    for index, item in enumerate(items, 1):
        position = f'{label}第 {index} 项'
        try:
            if not isinstance(item, dict):
                raise ValueError('需要使用 JSON 对象。')
            identifier = _text(item, 'id')
            if counts[identifier] != 1:
                raise ValueError('ID 重复。')
        except ValueError as error:
            errors.append(f'{position}：{error}')
            continue
        yield item, identifier, position


def _connection(item):
    protocol = _text(item, 'protocol', 'custom')
    url = _text(item, 'base_url', '', empty=True)
    if url:
        url = validate_base_url(url)
    elif protocol in PROTOCOLS:
        raise ValueError('已支持的图片协议需要设置 base_url。')
    key = _text(item, 'api_key', '', empty=True)
    env = _text(item, 'api_key_env', '', empty=True)
    if key and env:
        raise ValueError('api_key 与 api_key_env 只能选择一种非空来源。')
    if env and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', env):
        raise ValueError('api_key_env 需要有效的环境变量名。')
    use_system_proxy = item.get('use_system_proxy', True)
    if not isinstance(use_system_proxy, bool):
        raise ValueError('use_system_proxy 应为布尔值。')
    return {'protocol': protocol, 'base_url': url.rstrip('/'), 'api_key': key, 'api_key_env': env,
            'use_system_proxy': use_system_proxy}


def _model(item, identifier, protocol):
    cap = item.get('capabilities')
    if not isinstance(cap, dict) or not all(isinstance(cap.get(k), bool) for k in ('text_to_image', 'reference_images')):
        raise ValueError('模型能力 text_to_image 与 reference_images 需要布尔值。')
    limit = cap.get('max_reference_images')
    if type(limit) is not int or limit < 0 or cap['reference_images'] != (limit > 0):
        raise ValueError('允许参考图时 max_reference_images 至少为 1，禁用时为 0。')
    if not cap['text_to_image'] and not limit:
        raise ValueError('模型需要至少一种生图能力。')
    defaults = item.get('generation_defaults', {})
    if not isinstance(defaults, dict):
        raise ValueError('generation_defaults 需要使用 JSON 对象。')
    if protocol in PROTOCOLS:
        defaults = validate_parameters(protocol, identifier, defaults)
    return {'id': identifier, 'label': _text(item, 'label', identifier), 'enabled': _enabled(item),
            'capabilities': {k: cap[k] for k in ('text_to_image', 'reference_images', 'max_reference_images')},
            'generation_defaults': defaults, 'verified_capabilities': {}}


def _parse(raw):
    if (not isinstance(raw, dict) or type(raw.get('schema_version')) is not int or raw['schema_version'] != 1
            or not isinstance(raw.get('providers'), list)):
        raise ValueError('配置需要 schema_version 为 1，并提供 providers 列表。')
    config = _manual_config()
    errors = config['errors']
    for item, pid, position in _entries(raw['providers'], '服务商', errors):
        try:
            if pid == 'manual':
                raise ValueError('manual 是内置服务的保留名称。')
            provider = {'id': pid, 'label': _text(item, 'label', pid), 'kind': 'api', 'enabled': _enabled(item),
                        **_connection(item), 'models': []}
            for model, mid, where in _entries(item.get('models'), position + '的模型', errors):
                try:
                    provider['models'].append(_model(model, mid, provider['protocol']))
                except ValueError as error:
                    errors.append(f'{where}：{error}')
            if not provider['models']:
                raise ValueError('没有有效的模型。')
            config['providers'].append(provider)
        except ValueError as error:
            errors.append(f'{position}：{error}')
    if 'default_provider' in raw or 'default_model' in raw:
        pid, mid = raw.get('default_provider'), raw.get('default_model')
        config['default_provider'] = pid.strip() if isinstance(pid, str) else ''
        config['default_model'] = mid.strip() if isinstance(mid, str) else ''
        try:
            find_model(config, config['default_provider'], config['default_model'])
        except ValueError:
            config['default_invalid'] = True
            errors.append('默认服务商或模型无效或已禁用，请重新选择。')
    return config


def find_model(config, provider_id, model_id):
    provider = next((p for p in config['providers'] if p['id'] == provider_id), None)
    if provider is None or not provider.get('enabled', True):
        raise ValueError('所选服务商不存在或已禁用，请重新选择。')
    model = next((m for m in provider['models'] if m['id'] == model_id), None)
    if model is None or not model.get('enabled', True):
        raise ValueError('所选模型不存在或已禁用，请重新选择。')
    return provider, model


def credential(provider):
    return provider.get('api_key') or os.environ.get(provider.get('api_key_env', ''), '').strip()


def availability(provider, model):
    configured = bool(credential(provider))
    available = provider['protocol'] in PROTOCOLS
    ready = bool(provider.get('enabled', True) and model.get('enabled', True) and configured
                 and available and provider.get('base_url'))
    return {'credential_configured': configured, 'adapter_available': available, 'ready': ready}


def public_provider_catalog(config, verified=None):
    public = {k: deepcopy(config[k]) for k in ('default_provider', 'default_model', 'default_invalid', 'errors')}
    public['providers'] = []
    for p in config['providers']:
        models = [{**{k: deepcopy(m[k]) for k in ('id', 'label', 'capabilities', 'enabled')},
                   'verified_capabilities': deepcopy((verified or {}).get(
                       (p['id'], m['id'], p['protocol'], p.get('base_url', '')), {})),
                   **availability(p, m)} for m in p['models']]
        public['providers'].append({**{k: p[k] for k in ('id', 'label', 'kind', 'protocol', 'enabled')},
                                    **availability(p, {}), 'ready': any(m['ready'] for m in models), 'models': models})
    return public


class ProviderConfig:
    """Each request checks for edits; repeated catalog polls share the parsed configuration."""

    def __init__(self, path, *, ensure_template=True):
        self.path = Path(path)
        self._lock = RLock()
        self._signature = object()
        self._next_poll = 0
        self._valid = _manual_config()
        self._error = None
        if ensure_template:
            self._initialize()

    def _initialize(self):
        marker = self.path.with_name('.' + self.path.name + '.initialized')
        if marker.exists():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            content = _TEMPLATE.read_bytes()
            try:
                with self.path.open('xb') as output:
                    output.write(content)
            except FileExistsError:
                pass
        marker.touch(exist_ok=True)

    def _refresh(self):
        try:
            stat = self.path.stat()
            signature = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if signature == self._signature:
                return
            self._signature = signature
            raw = json.loads(self.path.read_text(encoding='utf-8-sig'))
            self._valid = _parse(raw)
            self._error = None
        except FileNotFoundError:
            self._signature, self._valid, self._error = None, _manual_config(), None
        except json.JSONDecodeError as error:
            self._error = f'providers.json JSON 语法错误，第 {error.lineno} 行，第 {error.colno} 列。'
        except UnicodeError:
            self._error = 'providers.json 编码无效，请使用 UTF-8。'
        except ValueError as error:
            self._error = str(error)
        except OSError:
            self._signature = object()
            self._error = '无法读取 providers.json，请检查文件和权限。'

    def get(self):
        with self._lock:
            self._refresh()
            self._next_poll = monotonic() + 0.75
            config = deepcopy(self._valid)
            if self._error:
                config['errors'].append(self._error)
            return config

    def catalog(self, verified=None):
        with self._lock:
            if monotonic() >= self._next_poll:
                self._refresh()
                self._next_poll = monotonic() + 0.75
            public = public_provider_catalog(self._valid, verified)
            if self._error:
                public['errors'].append(self._error)
            return public
