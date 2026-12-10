"""Atomic local state; candidates never implicitly replace accepted portraits."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
import hashlib
import os
import threading
import uuid

from . import EXAMPLES, PROJECT_ROOT
from .models import normalize_player
from .generation import build_prompt, import_image, resolve_identity_mode
from .providers import ProviderConfig, select_model
from .kits import TEAM_FIELDS, kit_identity, kit_role, selected_kit, team_identity, team_profile, write_reference_png
from .profile_data import (current_prompt_player, merge_observed, mark_derived_age, profile_values,
                           leaves, get_path, set_path, existing_field_path, silhouette_evidence)


def timestamp():
    return datetime.now(timezone.utc).isoformat()


def check_manual_metadata(raw):
    if set(raw) & {'is_newgen', 'portrait_target_id', 'portrait_evidence'}:
        raise ValueError('手工录入不能确认随机人标记或头像映射，请从原生资料页读取。')
    provenance = raw.get('provenance') or {}
    if isinstance(provenance, dict) and set(provenance) & {'fields', 'runtime_observation'}:
        raise ValueError('手工录入不能覆盖逐字段的读取来源。')


def write_json(path, data, *, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('w', encoding='utf-8', newline='\n') as file:
            if compact:
                file.write(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
            else:
                json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Store:
    def __init__(self, root=None, *, initialize_providers=False):
        self.root = Path(root or PROJECT_ROOT / 'local').resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'state.json'
        self.lock = threading.RLock()
        self.providers = ProviderConfig(self.root / 'providers.json', ensure_template=initialize_providers)
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding='utf-8'))
                if self.data.get('schema_version') != 1:
                    raise ValueError('不支持的状态版本')
            except (ValueError, OSError) as exc:
                raise RuntimeError(f'不能读取 {self.path}，为保护现有资料没有覆盖它：{exc}') from exc
        else:
            examples = json.loads((EXAMPLES / 'player_examples.json').read_text(encoding='utf-8'))
            players = [normalize_player(p) for p in examples['players']]
            self.data = {'schema_version': 1, 'players': players, 'selected_key': players[0]['key'],
                         'requests': [], 'candidates': [], 'accepted': {}, 'events': []}
            write_json(self.path, self.data, compact=True)

    def _commit(self, new):
        write_json(self.path, new, compact=True)
        self.data = new

    def _player(self, key):
        for player in self.data['players']:
            if player['key'] == key:
                return player
        raise ValueError('找不到该球员，请重新选择。')

    def state(self):
        with self.lock:
            result = deepcopy({k: v for k, v in self.data.items() if k not in ('events', 'deleted_candidates')})
            result.setdefault('team_kits', [])
            result.setdefault('game_kits', [])
            for player in result['players']:
                player['kit_role'] = kit_role(player)
            result['trial'] = {'imported_count': len(result['candidates']), 'recommended_max': 5}
            installation_note = ''
            environment_path = self.root / 'environment.json'
            if environment_path.is_file():
                try:
                    environment = json.loads(environment_path.read_text(encoding='utf-8'))
                    names = sorted({i['name'] for i in environment.get('installations', []) if i.get('executable_exists')})
                    if names:
                        installation_note = '本机已找到 ' + '、'.join(names) + '。'
                except (OSError, ValueError, KeyError):
                    pass
            result['integration'] = {
                'data': {'status': 'FM27 原生资料桥接', 'summary': installation_note + '原生插件读取当前资料页姓名和 ID，程序根据实际载入记录关联生涯；未知外貌字段保持为空。'},
                'portrait': {'status': '网页仅保存选择', 'summary': '在网页采用照片只会更新项目记录。要替换游戏头像，请在游戏内面板预览并采用照片。'},
                'entry': {'status': 'FM27 游戏内面板', 'summary': '在游戏中打开球员资料页，即可通过面板准备描述、生成或导入照片。此网页供开发调试使用。'}}
            return result

    def select(self, key):
        with self.lock:
            self._player(key)
            new = deepcopy(self.data)
            new['selected_key'] = key
            self._commit(new)
            return self.state()

    def add_player(self, raw):
        with self.lock:
            if not isinstance(raw, dict) or raw.get('source', 'user_provided') != 'user_provided':
                raise ValueError('此入口仅接受用户提供的资料。')
            check_manual_metadata(raw)
            player = normalize_player(raw)
            if any(p['key'] == player['key'] for p in self.data['players']):
                raise ValueError('该版本、存档与 ID 已登记；请直接选择已有球员，避免覆盖资料。')
            new = deepcopy(self.data)
            new['players'].append(player)
            new['selected_key'] = player['key']
            self._commit(new)
            return self.state()

    def bind_game_player(self, observed, *, saved=None):
        """Bind only explicit runtime observations, without changing the web selection."""
        with self.lock:
            new, incoming, _, profile = self._stage_game_player(observed, saved)
            self._commit(new)
            bound = deepcopy(incoming)
            if 'club' in profile:
                bound['club'] = profile['club']
            return bound

    def _stage_game_player(self, observed, saved):
        """Stage one commit and keep this reading's scores for the prompt."""
        from .fm import game_major
        allowed = {'name', 'game_version', 'save_context', 'player_id', 'save_date', 'profile', 'career_id'}
        if not isinstance(observed, dict) or set(observed) - allowed:
            raise ValueError('游戏上下文包含未支持的字段。')
        major = game_major(observed.get('game_version'))
        version = 'FM' + major
        identity = {k: v for k, v in observed.items() if k not in ('profile', 'career_id')}
        incoming = normalize_player({**identity, 'game_version': version, 'source': 'game_read'}, allow_game_read=True)
        uid = incoming['player_id'].removeprefix('r-')
        previous = None
        for player in self.data['players']:
            if (player['source'] == 'synthetic' or player['save_context'] != incoming['save_context']
                    or str(player['player_id']).removeprefix('r-') != uid):
                continue
            try:
                if game_major(player['game_version']) != major:
                    continue
            except ValueError:
                continue
            if previous is not None:
                raise ValueError('此存档的人物 ID 存在重复记录，请先核对。')
            previous = player
        if previous:
            if previous['name'] != incoming['name']:
                raise ValueError('当前姓名与已登记的同存档人物 ID 不一致，未覆盖资料。')
            if any(not isinstance(previous.get(k), dict) for k in ('appearance', 'football_profile', 'kit_reference', 'provenance')):
                previous = {**normalize_player(previous, allow_game_read=True), 'key': previous['key']}
            # The merge takes its own copy. Replace the old raw reading only after validation.
            incoming = {**previous, 'save_date': incoming['save_date'] or previous.get('save_date'),
                        'provenance': {k: v for k, v in previous['provenance'].items() if k != 'runtime_observation'}}
        stable_key = incoming['key']
        profile = observed.get('profile', {})
        if not isinstance(profile, dict):
            raise ValueError('人物资料快照必须为对象。')
        runtime_profile = team_profile(profile, saved, observed.get('save_date'))
        has_game_kit = 'game_kit' in runtime_profile
        game_kit = runtime_profile.pop('game_kit', None)
        if observed.get('save_date'):
            runtime_profile.setdefault('save_date', observed['save_date'])
        # Existing applied mappings were already checked in a previous session.
        prior_application = self.data.get('game_applied', {}).get(stable_key)
        if not incoming.get('portrait_target_id') and prior_application:
            incoming['portrait_target_id'] = prior_application['portrait_target_id']
            incoming['portrait_evidence'] = '此前实机核对并成功应用的映射记录'
            incoming['is_newgen'] = incoming['portrait_target_id'].startswith('r-')
        incoming, scores = merge_observed(incoming, runtime_profile, timestamp(), include_scores=True)
        if runtime_profile.get('age') and not runtime_profile.get('save_date'):
            # A previous visit's date must not override the age on the current page.
            incoming['save_date'] = None
            incoming['provenance']['fields'].pop('save_date', None)
        # A default silhouette is only evidence for the page that showed it.
        if (not prior_application and not runtime_profile.get('portrait_target_id')
                and incoming.get('is_newgen') is False
                and incoming.get('portrait_evidence') == silhouette_evidence(incoming.get('portrait_target_id'))):
            for field in ('portrait_target_id', 'is_newgen', 'portrait_evidence'):
                incoming.pop(field, None)
                incoming['provenance']['fields'].pop(field, None)
        for field in ('name', 'player_id', 'game_version'):
            incoming['provenance'].setdefault('fields', {}).setdefault(field, {'source': 'game_read', 'evidence': '当前游戏资料页身份绑定'})
        incoming['provenance']['fields'].setdefault('save_context', {'source': 'game_screen', 'evidence': '读取存档时核对职业生涯后配置'})
        if observed.get('career_id'):
            incoming['provenance']['fields']['save_context'] = {'source': 'derived',
                'evidence': '实际载入事件与存档证据自动关联：' + observed['career_id']}
        incoming = mark_derived_age(normalize_player(incoming, allow_game_read=True))
        incoming['key'] = stable_key
        provenance = incoming.setdefault('provenance', {})
        provenance['runtime_observation'] = {
            'source': 'FM native bridge; name/ID from profile binding; career evidence recorded separately', 'observed_at': timestamp(),
            'fields': deepcopy(observed)}
        new = self.data.copy()
        if previous:
            new['players'] = [incoming if p['key'] == previous['key'] else p for p in new['players']]
        else:
            new['players'] = [*new['players'], incoming]
        if (has_game_kit and runtime_profile.get('club') == incoming.get('club')
                and all(team_identity(incoming))):
            role = kit_role(incoming)
            if game_kit is not None:
                if not isinstance(game_kit, dict) or set(game_kit) - {'club', 'description', 'role'}:
                    raise ValueError('游戏球衣应包含球队和已解释的款式说明。')
                # Older plugins could only read KitHome (outfield), including on a keeper's page.
                role = game_kit.get('role', 'outfield')
                if role not in ('keeper', 'outfield'):
                    raise ValueError('游戏球衣角色应为 keeper 或 outfield。')
                description = game_kit.get('description')
                if (game_kit.get('club') != incoming['club'] or not isinstance(description, str)
                        or not description.strip() or len(description) > 300):
                    raise ValueError('游戏球衣的球队或款式说明无效。')
                evidence = (runtime_profile.get('provenance') or {}).get('fields', {}).get('game_kit.description', {}).get('evidence', '')
                kit = dict(zip(TEAM_FIELDS, team_identity(incoming)))
                kit.update(id=uuid.uuid4().hex, role=role, label='游戏内球衣样式', description=description.strip(),
                           source='游戏读取' + ('：' + str(evidence)[:500] if evidence else ''),
                           image_path=None, image_url=None, updated_at=timestamp())
            identity = (*team_identity(incoming), role)
            kits = [item for item in new.get('game_kits', []) if kit_identity(item) != identity]
            if game_kit is not None:
                kits.append(kit)
            new['game_kits'] = kits
        return new, incoming, scores, runtime_profile

    def set_team_kit(self, key, *, label='', description='', source='', content=None, remove_image=False,
                     source_mode='reference', role=None):
        with self.lock:
            player = self._player(key)
            if not all(team_identity(player)):
                raise ValueError('请先补齐该球员的游戏版本、存档和球队。')
            role = role or kit_role(player)
            identity = (*team_identity(player), role)
            if source_mode not in ('reference', 'game'):
                raise ValueError('球衣来源请选择上传参考或游戏内样式。')
            if source_mode == 'game':
                new = self.data.copy()
                new['team_kits'] = [kit for kit in new.get('team_kits', [])
                                    if kit_identity(kit) != identity]
                self._commit(new)
                return self.state()
            values = {'label': label, 'description': description, 'source': source}
            if any(not isinstance(value, str) or len(value) > 2000 for value in values.values()):
                raise ValueError('球衣名称、说明和来源应为简短文字。')
            values = {field: value.strip() for field, value in values.items()}
            previous = selected_kit(self.data.get('team_kits', []), player, role) or {}
            image_path = None if remove_image else previous.get('image_path')
            identifier = uuid.uuid4().hex
            new_image = self.root / 'team_kits' / (identifier + '.png') if content is not None else None
            if not values['description'] and not image_path and new_image is None:
                raise ValueError('请指定球衣图片，或填写已确认的服装说明。')
            try:
                if new_image is not None:
                    write_reference_png(content, new_image)
                    image_path = new_image.relative_to(self.root).as_posix()
                kit = dict(zip(TEAM_FIELDS, team_identity(player)))
                kit.update(values, id=identifier, role=role, image_path=image_path,
                           image_url=f'/kit-images/{Path(image_path).stem}.png' if image_path else None,
                           updated_at=timestamp())
                kit['label'] = kit['label'] or '本次选定球衣'
                kit['source'] = kit['source'] or '用户手动指定'
                new = self.data.copy()
                new['team_kits'] = [item for item in new.get('team_kits', [])
                                    if kit_identity(item) != identity] + [kit]
                self._commit(new)
            except Exception:
                if new_image is not None:
                    new_image.unlink(missing_ok=True)
                raise
            return self.state()

    def assets(self, key, *, role=None):
        with self.lock:
            player = self._player(key)
            manual = selected_kit(self.data.get('team_kits', []), player, role)
            kit = manual or selected_kit(self.data.get('game_kits', []), player, role)
            original = self.data.get('original_portraits', {}).get(key)
            return {'club': player.get('club'), 'kit_selection': deepcopy(kit),
                    'kit_source_mode': 'reference' if manual else 'game' if kit else None,
                    'original_portrait': deepcopy(original) if original and (self.root / original['path']).is_file() else None}

    def save_original_portrait(self, key, resource_id, content):
        with self.lock:
            player = self._player(key)
            uid = str(player['player_id']).removeprefix('r-')
            if (player['source'] == 'synthetic' or player.get('is_newgen') is False
                    or not uid.isascii() or not uid.isdigit() or resource_id != 'newgen_' + uid):
                raise ValueError('游戏原头像资源编号与当前球员不符。')
            digest = hashlib.sha256(content).hexdigest()
            previous = self.data.get('original_portraits', {}).get(key)
            if previous and previous['sha256'] == digest and (self.root / previous['path']).is_file():
                return deepcopy(previous)
            identifier = uuid.uuid4().hex
            path = Path('original_portraits') / (identifier + '.png')
            record = {'player_key': key, 'resource_id': resource_id, 'source': 'game_rendered',
                      'path': path.as_posix(), 'image_url': f'/original-portraits/{identifier}.png', 'sha256': digest}
            try:
                write_reference_png(content, self.root / path, game_portrait=True)
                new = {**self.data, 'original_portraits': {**self.data.get('original_portraits', {}), key: record}}
                self._commit(new)
            except Exception:
                (self.root / path).unlink(missing_ok=True)
                raise
            return deepcopy(record)

    def prompt(self, key, style, use_reference=None, *, identity_mode=None, provider_id=None, model_id=None,
               player_snapshot=None, use_original_portrait=False, observed=None, attribute_reading=None):
        with self.lock:
            if observed is None:
                data, player = self.data, self._player(key)
            else:
                saved = (attribute_reading or {}).get('profile')
                data, player, scores, profile = self._stage_game_player(observed, saved)
                if player['key'] != key:
                    raise ValueError('更新的游戏资料与当前面板人物不符，请重新打开面板。')
                player = current_prompt_player(player, profile, scores, saved, observed.get('save_date'))
            if attribute_reading and attribute_reading['attributes'] is not None:
                attributes = attribute_reading['attributes'].copy()
                provenance = player['provenance']
                fields = {k: v for k, v in provenance['fields'].items()
                          if not k.startswith('football_profile.attributes.')}
                fields.update({'football_profile.attributes.' + key:
                               {'source': 'game_read', 'evidence': attribute_reading['evidence']}
                               for key in attributes})
                player = {**player, 'football_profile': {**player['football_profile'], 'attributes': attributes},
                          'provenance': {**provenance, 'fields': fields}}
            if player_snapshot is not None:
                identity_fields = ('key', 'name', 'game_version', 'save_context', 'player_id',
                                   'is_newgen', 'portrait_target_id', 'portrait_evidence')
                if any(player_snapshot.get(field) != player.get(field) for field in identity_fields):
                    raise ValueError('试拍资料快照与已登记人物身份不符。')
                player = player_snapshot
            if style not in ('studio', 'match'):
                raise ValueError('请选择定妆照或赛场近景照。')
            mode = resolve_identity_mode(use_reference, identity_mode, use_original_portrait=use_original_portrait)
            accepted_id = data['accepted'].get(key) if mode == 'preserve' else None
            if mode == 'preserve' and not accepted_id:
                raise ValueError('该球员还没有已采用头像，请先导入并采用一张。')
            if accepted_id and not self.image_path(accepted_id).is_file():
                raise ValueError('已采用头像的图片文件缺失，不能作为参考；请恢复该文件或重新采用。')
            kit = None
            if observed is None or player['football_profile'].get('position'):
                manual = selected_kit(data.get('team_kits', []), player)
                selected = manual or selected_kit(data.get('game_kits', []), player)
                if selected:
                    kit = {**selected, 'source_mode': 'reference' if manual else 'game'}
            references = []
            original = data.get('original_portraits', {}).get(key) if use_original_portrait else None
            if use_original_portrait:
                if not original or not (self.root / original['path']).is_file():
                    raise ValueError('尚未取得该球员的游戏原头像，请在游戏内重新读取。')
                references.append({'purpose': 'game_portrait', 'path': original['path'], 'filename': 'game-portrait.png'})
            if accepted_id:
                references.append({'purpose': 'identity', 'path': f'candidates/{accepted_id}/portrait.png',
                                   'filename': 'reference.png'})
            if kit and kit.get('image_path'):
                references.append({'purpose': 'kit', 'path': kit['image_path'], 'filename': 'kit.png'})
            choice = select_model(self.providers.get(), provider_id, model_id,
                                  identity_mode=mode, reference_roles=[ref['purpose'] for ref in references])
            references = [ref for ref in references if ref['purpose'] in choice['reference_roles']]
            usable_kit = deepcopy(kit)
            if usable_kit and 'kit' not in choice['reference_roles']:
                usable_kit['image_path'] = None
            prompt = build_prompt(player, style, identity_mode=mode, kit_reference=usable_kit,
                                  use_original_portrait=use_original_portrait)
            request = {**prompt, 'id': uuid.uuid4().hex, 'player_key': key,
                       'player_snapshot': deepcopy(player), 'created_at': timestamp(),
                       'references': references, 'kit_selection': kit, 'original_portrait': deepcopy(original),
                       'reference_id': accepted_id,
                       'reference_url': f'/images/{accepted_id}.png' if accepted_id else None,
                       'provider': choice['provider_id'], 'model': choice['model_id'], **choice}
            if attribute_reading:
                request['attribute_source'] = deepcopy(attribute_reading['source'])
                if attribute_reading['attributes'] is None:
                    request['warnings'].append('本次属性使用页面读数：' + attribute_reading['source']['reason'])
            self._commit({**data, 'requests': [*data['requests'], request]})
            return deepcopy(request)

    def supplement_player(self, key, raw, *, source='user_provided', evidence=None):
        with self.lock:
            previous = self._player(key)
            if previous['source'] == 'synthetic' or not isinstance(raw, dict):
                raise ValueError('请先选择实际人物，再补充资料。')
            if source not in ('user_provided', 'game_screen'):
                raise ValueError('人工补充只能标记用户提供或游戏画面核对，不能标为自动读取。')
            if set(raw) & {'provenance', 'portrait_target_id', 'is_newgen', 'portrait_evidence'}:
                raise ValueError('人工补充不能修改随机人识别、头像映射或来源元数据。')
            for field in ('name', 'player_id', 'game_version', 'save_context', 'source'):
                if field in raw and raw[field] != previous[field]:
                    raise ValueError('补充资料不能修改人物身份或来源。')
            values = profile_values({k: v for k, v in raw.items() if k not in ('name', 'player_id', 'game_version', 'save_context', 'source')})
            new_player = deepcopy(previous)
            sources = new_player.setdefault('provenance', {}).setdefault('fields', {})
            for path, value in leaves(values):
                path = existing_field_path(new_player, path)
                if get_path(previous, path) == value:
                    continue
                set_path(new_player, path, value)
                sources[path] = {'source': source, 'evidence': str(evidence or '用户在补充资料表单中录入')[:500], 'observed_at': timestamp()}
            updated = mark_derived_age(normalize_player(new_player, allow_game_read=True))
            updated['key'] = key
            new = deepcopy(self.data)
            new['players'] = [updated if p['key'] == key else p for p in new['players']]
            new['events'].append({'action': 'supplement_player', 'player_key': key, 'previous': previous, 'created_at': timestamp()})
            self._commit(new)
            return self.state()

    def update_player(self, key, raw):
        with self.lock:
            previous = self._player(key)
            if previous['source'] != 'user_provided':
                raise ValueError('此入口只编辑用户提供的资料。')
            if not isinstance(raw, dict):
                raise ValueError('球员资料必须是 JSON 对象。')
            check_manual_metadata(raw)
            merged = {**previous, **raw}
            for field in ('appearance', 'football_profile', 'kit_reference', 'provenance'):
                if isinstance(raw.get(field), dict):
                    merged[field] = {**previous.get(field, {}), **raw[field]}
                    if field == 'football_profile' and isinstance(raw[field].get('attributes'), dict):
                        merged[field]['attributes'] = {**previous.get(field, {}).get('attributes', {}),
                                                       **raw[field]['attributes']}
            if merged.get('source') != 'user_provided':
                raise ValueError('不能更改资料来源。')
            updated = normalize_player(merged)
            if updated['key'] != key:
                raise ValueError('不能修改游戏版本、存档上下文或人物 ID；不同人物请另行录入。')
            new = deepcopy(self.data)
            new['players'] = [updated if p['key'] == key else p for p in new['players']]
            new['events'].append({'action': 'update_player', 'player_key': key,
                                  'previous': previous, 'created_at': timestamp()})
            self._commit(new)
            return self.state()

    def import_candidate(self, request_id, filename, content):
        """Import a photo and return the full state expected by the web client."""
        with self.lock:
            self.save_candidate(request_id, filename, content)
            return self.state()

    def save_candidate(self, request_id, filename, content, *, generation=None):
        """Commit one candidate and return its ID."""
        with self.lock:
            request = next((r for r in self.data['requests'] if r['id'] == request_id), None)
            if request is None:
                raise ValueError('请先为目标球员生成描述，再导入图片。')
            if generation:
                existing = next((c for c in self.data['candidates']
                                 if c.get('generation_job_id') == generation['job_id']), None)
                if existing:
                    return existing['id']
                for deleted_id, record in self.data.get('deleted_candidates', {}).items():
                    if record.get('generation_job_id') == generation['job_id']:
                        return deleted_id
            candidate_id = uuid.uuid4().hex
            folder = self.root / 'candidates' / candidate_id
            folder.mkdir(parents=True)
            destination = folder / 'portrait.png'
            try:
                metadata = import_image(content, destination)
                # Keep the exact input for future crop/identity work; never serve raw uploads.
                (folder / 'original.bin').write_bytes(content)
                candidate = {'id': candidate_id, 'player_key': request['player_key'],
                             'request_id': request_id, 'style': request['style'],
                             'created_at': timestamp(), 'image_url': f'/images/{candidate_id}.png',
                             'filename': str(filename or 'manual-image')[:240], 'provider': 'manual',
                             'prompt': request['text'], 'reference_id': request['reference_id'],
                             'identity_mode': request.get('identity_mode', 'preserve' if request.get('reference_id') else 'redesign'),
                             'original_sha256': hashlib.sha256(content).hexdigest(), 'metadata': metadata}
                if generation:
                    candidate.update(provider=generation['provider_id'], model=generation['model_id'],
                                     generation_job_id=generation['job_id'], generation=deepcopy(generation))
                write_json(folder / 'record.json', {**candidate, 'request': request})
                new = {**self.data, 'candidates': [*self.data['candidates'], candidate]}
                self._commit(new)
            except Exception:
                # This folder belongs solely to the uncommitted candidate.
                for path in folder.iterdir():
                    if path.is_file():
                        path.unlink()
                folder.rmdir()
                raise
            return candidate_id

    def finish_candidate_folder(self, folder):
        """Remove the redundant snapshot only after the deletion receipt is durable."""
        deleted = self.data.get('deleted_candidates', {}).get(folder.name)
        if not deleted or not folder.is_dir() or folder.resolve() != folder:
            return
        record = folder / 'record.json'
        if record.is_file() and record.resolve() == record:
            try:
                snapshot = json.loads(record.read_text(encoding='utf-8'))
            except ValueError:
                return  # An unrecognised file is not ours to remove.
            if (isinstance(snapshot, dict) and snapshot.get('id') == folder.name
                    and snapshot.get('player_key') == deleted['player_key']
                    and snapshot.get('request_id') == deleted['request_id']):
                record.unlink()
        if not any(folder.iterdir()):
            folder.rmdir()

    def reference_source(self, request, ref, *, prefer_original=False):
        """Caller holds the store lock through copying. Never substitute a newer face."""
        source = self.root / ref['path']
        if ref['purpose'] != 'identity':
            return source
        cid = request.get('reference_id')
        if not cid or not any(c['id'] == cid and c['player_key'] == request['player_key']
                              for c in self.data['candidates']):
            raise ValueError('这份描述的参考头像已删除，请重新准备描述。')
        portrait = self.root / 'candidates' / cid / 'portrait.png'
        if source != portrait:
            raise ValueError('参考头像与描述不匹配，请重新准备描述。')
        original = portrait.with_name('original.bin')
        return original if prefer_original and original.is_file() else portrait

    def delete_candidate(self, key, candidate_id):
        with self.lock:
            deleted = self.data.get('deleted_candidates', {})
            candidates = self.data['candidates']
            tombstone = deleted.get(candidate_id)
            candidate = tombstone or next((c for c in candidates if c['id'] == candidate_id), None)
            if not candidate or candidate['player_key'] != key:
                raise ValueError('候选图不属于当前球员。')
            if tombstone and not tombstone.get('cleanup_pending'):
                return
            parent = self.root / 'candidates'
            folder = parent / candidate_id
            if folder.parent != parent or folder.resolve() != folder:
                raise ValueError('候选目录不是原登记位置，已保留现场。')
            if not tombstone:
                if self.data['accepted'].get(key) == candidate_id:
                    raise ValueError('这张照片仍是认可人脸。请先认可另一张照片。')
                if any(candidate_id in (a.get('candidate_id'), a.get('previous_candidate_id'))
                       for a in self.applications(key)):
                    raise ValueError('游戏头像应用或恢复记录仍在使用这张照片，无法删除。')
                record = {k: candidate[k] for k in ('player_key', 'request_id', 'original_sha256', 'generation_job_id')
                          if k in candidate}
                record.update(deleted_at=timestamp(), cleanup_pending=True)
                self._commit({**self.data, 'candidates': [c for c in candidates if c['id'] != candidate_id],
                              'deleted_candidates': {**deleted, candidate_id: record}})
            try:
                for name in ('original.bin', 'portrait.png'):
                    (folder / name).unlink(missing_ok=True)
                self.finish_candidate_folder(folder)
            except OSError as exc:
                raise OSError('照片已从候选移除，文件暂时无法释放。请关闭占用图片的程序后重试。') from exc
            deleted = self.data['deleted_candidates'].copy()
            deleted[candidate_id] = {k: v for k, v in deleted[candidate_id].items() if k != 'cleanup_pending'}
            self._commit({**self.data, 'deleted_candidates': deleted})

    def retry_candidate_deletions(self):
        # Called once by the helper holding DataLock, before accepting requests.
        for candidate_id, record in self.data.get('deleted_candidates', {}).items():
            if record.get('cleanup_pending'):
                try:
                    self.delete_candidate(record['player_key'], candidate_id)
                except (OSError, ValueError) as exc:
                    print(f'候选 {candidate_id} 文件清理仍待重试：{exc}', flush=True)

    def accept(self, key, candidate_id):
        with self.lock:
            self._player(key)
            candidate = next((c for c in self.data['candidates'] if c['id'] == candidate_id), None)
            if candidate is None or candidate['player_key'] != key:
                raise ValueError('候选图不属于当前球员，未更改已采用头像。')
            if not self.image_path(candidate_id).is_file():
                raise ValueError('候选图片文件缺失，未更改已采用头像。')
            new = deepcopy(self.data)
            previous = new['accepted'].get(key)
            new['accepted'][key] = candidate_id
            new['events'].append({'action': 'accept_local', 'player_key': key,
                                  'previous_id': previous, 'candidate_id': candidate_id,
                                  'created_at': timestamp()})
            self._commit(new)
            return self.state()

    def _game_player(self, key, observed):
        from .fm import game_major
        player = self._player(key)
        if any(observed.get(field) != player[field] for field in ('name', 'save_context')):
            raise ValueError('当前人物与记录所属人物不一致，未更改头像。')
        if (game_major(observed.get('game_version')) != game_major(player['game_version']) or
                str(observed.get('player_id')).removeprefix('r-') != player['player_id'].removeprefix('r-')):
            raise ValueError('当前游戏版本或人物 ID 不匹配。')
        target = player.get('portrait_target_id')
        observed_target = observed.get('portrait_target_id')
        # Only legacy newgen callers may supply a target absent from the stored profile.
        if not target and observed_target == 'r-' + player['player_id'].removeprefix('r-'):
            target = observed_target
        if observed_target != target:
            raise ValueError('球员头像信息已变化，请重新打开面板。')
        return {**player, 'player_id': observed['player_id']}, target

    def applications(self, key):
        latest = self.data.get('game_applied', {}).get(key)
        if latest:
            yield latest
        yield from self.data.get('other_applications', {}).get(key, ())

    def application(self, key, graphics):
        return next((a for a in self.applications(key)
                     if graphics is None or Path(a['graphics_dir']) == graphics), None)

    def _remember_application(self, new, key, record):
        # Preserve the other directory's restore/refresh state when the user moves back.
        new['game_applied'] = {**self.data.get('game_applied', {}), key: record}
        others = [a for a in self.applications(key) if Path(a['graphics_dir']) != Path(record['graphics_dir'])]
        if others:
            new['other_applications'] = {**self.data.get('other_applications', {}), key: others}

    def apply_game(self, key, candidate_id, observed, graphics_dir):
        """Apply only an explicitly confirmed candidate; roll files back if state commit fails."""
        from .fm import apply_portrait, restore_portrait
        with self.lock:
            verified, target = self._game_player(key, observed)
            earlier = self.application(key, graphics_dir)
            if not target:
                raise ValueError('未识别头像类型，请重新打开球员资料页。')
            if earlier and earlier.get('mode') != 'original' and earlier['portrait_target_id'] != target:
                raise ValueError('头像类型已变，请先点击“恢复游戏原头像”撤下旧映射，再采用这张照片。')
            candidate = next((c for c in self.data['candidates'] if c['id'] == candidate_id and c['player_key'] == key), None)
            if candidate is None:
                raise ValueError('候选图不属于当前球员。')
            image = self.image_path(candidate_id)
            applied = apply_portrait(verified, image, graphics_dir, self.root / 'backups',
                                     portrait_target_id=target, expected_sha256=candidate['metadata']['sha256'])
            if (applied['status'] == 'already_applied' and earlier and earlier['candidate_id'] == candidate_id
                    and earlier['graphics_dir'] == str(graphics_dir)):
                applied['backup_dir'] = earlier.get('backup_dir')
            previous = self.data['accepted'].get(key)
            record = {**applied, 'candidate_id': candidate_id, 'graphics_dir': str(graphics_dir),
                      'portrait_target_id': target, 'refresh_status': 'pending', 'created_at': timestamp(),
                      'mode': 'candidate', 'operation_id': uuid.uuid4().hex}
            new = {**self.data, 'accepted': {**self.data['accepted'], key: candidate_id},
                   'events': [*self.data['events'],
                              {'action': 'accept_game', 'player_key': key, 'previous_id': previous, **record}]}
            self._remember_application(new, key, record)
            try:
                self._commit(new)
            except Exception as error:
                if applied['status'] != 'already_applied' and applied.get('backup_dir'):
                    try:
                        restore_portrait(applied['backup_dir'], graphics_dir)
                    except Exception as rollback:
                        raise OSError(f'状态保存失败且头像回滚失败，请从 {applied["backup_dir"]} 恢复：{rollback}') from error
                raise
            return deepcopy(record)

    def restore_game(self, key, observed, graphics_dir):
        """Remove this player's active project mapping, keeping recognised faces and candidates."""
        from .fm import remove_portrait, restore_portrait
        with self.lock:
            verified, target = self._game_player(key, observed)
            earlier = self.application(key, graphics_dir)
            if not earlier:
                raise ValueError('没有当前人物在此目录的项目头像应用记录。')
            target = earlier['portrait_target_id']
            candidate_id = earlier.get('candidate_id') or earlier.get('previous_candidate_id')
            candidate = next((c for c in self.data['candidates'] if c['id'] == candidate_id and c['player_key'] == key), None)
            if candidate is None:
                raise ValueError('原应用记录的候选资料缺失，未更改头像。')
            removed = remove_portrait(verified, graphics_dir, self.root / 'backups',
                                      portrait_target_id=target, expected_sha256=candidate['metadata']['sha256'])
            if removed['status'] == 'already_original' and earlier.get('mode') == 'original':
                removed['backup_dir'] = earlier.get('backup_dir')
            record = {**removed, 'candidate_id': None, 'previous_candidate_id': candidate_id,
                      'mode': 'original', 'operation_id': uuid.uuid4().hex,
                      'graphics_dir': str(graphics_dir), 'portrait_target_id': target,
                      'refresh_status': 'pending', 'created_at': timestamp()}
            new = self.data.copy()
            self._remember_application(new, key, record)
            new['events'] = [*self.data['events'], {'action': 'restore_game_original', 'player_key': key, **record}]
            try:
                self._commit(new)
            except Exception as error:
                if removed['status'] == 'original' and removed.get('backup_dir'):
                    try:
                        restore_portrait(removed['backup_dir'], graphics_dir)
                    except Exception as rollback:
                        raise OSError(f'状态保存失败且头像回滚失败，请从 {removed["backup_dir"]} 恢复：{rollback}') from error
                raise
            return deepcopy(record)

    def record_refresh(self, key, candidate_id, succeeded, message, operation_id=None):
        with self.lock:
            record = self.data.get('game_applied', {}).get(key)
            if (not record or record['candidate_id'] != candidate_id or
                    (record.get('operation_id') and record['operation_id'] != operation_id)):
                raise ValueError('此刷新结果已过期。')
            updated = {**record, 'refresh_status': 'completed' if succeeded else 'failed', 'refresh_message': message}
            self._commit({**self.data, 'game_applied': {**self.data['game_applied'], key: updated}})

    def image_path(self, candidate_id):
        with self.lock:
            if not any(c['id'] == candidate_id for c in self.data['candidates']):
                raise ValueError('图片不存在。')
            return self.root / 'candidates' / candidate_id / 'portrait.png'
