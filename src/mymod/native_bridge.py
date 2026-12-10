"""Player-scoped data for the FM portrait panel on the existing loopback server."""

from copy import deepcopy
from itertools import chain
from . import fm
from .store import Store
from .kits import preview_kit, kit_role, team_profile
from pathlib import Path
import base64
import hashlib
import json


_IDENTITY = ("game_version", "save_context", "name", "player_id")


def _panel_role(player, saved):
    raw = player['provenance']['runtime_observation']['fields'].get('profile', {})
    if saved and saved.get('position') and not raw.get('football_profile', {}).get('position'):
        return kit_role({'football_profile': saved})
    return kit_role(player)


def _identifier(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError(f"{label} 缺失或无效。")
    return value


def image_bytes(body):
    encoded = body.get('image_base64')
    if not isinstance(encoded, str) or not encoded:
        raise ValueError('图片数据缺失。')
    try:
        return base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError('图片编码无效，请重新选择图片文件。') from exc


def _single_kit_image(body):
    images = body.get('images')
    if not isinstance(images, list) or len(images) != 1 or not isinstance(images[0], dict):
        raise ValueError('请只选择一张球衣图片。')
    return image_bytes(images[0])


class NativeBridge:
    def __init__(self, store: Store, careers=None, jobs=None):
        self.store = store
        self.careers = careers
        self.jobs = jobs
        self.views = {}

    def context(self, body: dict) -> dict:
        view_id = _identifier(body.get("view_id"), "游戏面板视图编号")
        session_id = _identifier(body['session_id'], '游戏会话编号') if 'session_id' in body else None
        if set(body) - {*_IDENTITY, "view_id", "session_id", "load_id", "save_date", "profile"}:
            raise ValueError("游戏上下文只接受版本、存档、姓名、人物 ID 和可选的存档日期。")
        if self.careers:
            body = dict(body)
            from .fm import game_major
            with self.store.lock:
                body['save_context'] = self.careers.require_ready(session_id, body.get('load_id'), body.get('save_context') or None)
                if game_major(body.get('game_version')) != game_major(self.careers.current['game_version']):
                    raise ValueError('当前面板版本与实际载入游戏不一致。')
        for field, label in zip(_IDENTITY, ("游戏版本", "存档标识", "球员姓名", "人物 ID")):
            if body.get(field) is None or not str(body[field]).strip():
                raise ValueError(f"尚未从游戏取得{label}，面板可继续打开，人物资料暂未绑定。")
        identity = {field: body[field] for field in _IDENTITY}
        observed = identity.copy()
        if body.get("save_date") not in (None, ""):
            observed["save_date"] = body["save_date"]
        if 'profile' in body:
            observed['profile'] = body['profile']
        catalog = self.jobs.catalog() if self.jobs else self.store.providers.catalog()
        with self.store.lock:
            saved = None
            if self.careers:
                self.careers.require_ready(session_id, body.get('load_id'), identity['save_context'])
                observed['career_id'] = self.careers.current['career_id']
                profile = observed.get('profile')
                if isinstance(profile, dict):
                    saved = self.careers.cached_profile(identity['player_id'], profile.get('date_of_birth'))
            player = self.store.bind_game_player(observed, saved=saved)
            if self.careers:
                self.careers.observe_player(player)
            self.views[view_id] = {**identity, 'session_id': session_id, 'load_id': body.get('load_id'), 'player_key': player['key'], 'portrait_target_id': player.get('portrait_target_id'),
                                   'date_of_birth': player.get('date_of_birth'),
                                   'club': player.get('club'),
                                   'kit_role': _panel_role(player, saved)}
            while len(self.views) > 256:
                self.views.pop(next(iter(self.views)))
        # Preserve the identifiers the panel actually observed, even when the
        # store matched a pre-existing player key with a legacy spelling.
        return {**observed, "save_date": observed.get("save_date"), "player_id": str(observed["player_id"]),
                "view_id": view_id, "player_key": player["key"], 'portrait_target_id': player.get('portrait_target_id'),
                'generation_catalog': catalog}

    def release(self, body):
        session = _identifier(body.get('session_id'), '游戏会话编号')
        view_id = _identifier(body['view_id'], '游戏面板视图编号') if 'view_id' in body else None
        with self.store.lock:
            ids = [key for key, view in self.views.items()
                   if view['session_id'] == session and (view_id is None or key == view_id)]
            for key in ids:
                del self.views[key]
            if self.careers and view_id is None:
                self.careers.end(session)
        return {'released': len(ids)}

    def generation(self, body, action=None):
        with self.store.lock:
            _, view = self._view(body)
            key = view['player_key']
        if self.jobs is None:
            raise ValueError('图片任务组件尚未启动。')
        if action == 'start':
            result = self.jobs.start(_identifier(body.get('request_id'), '描述编号'), key)
        elif action in ('resume', 'stop'):
            result = getattr(self.jobs, action)(_identifier(body.get('job_id'), '任务编号'), key)
        else:
            result = self.jobs.latest(key)
        return {'job': result}

    def prepare(self, body: dict) -> dict:
        use_reference = body.get("use_reference")
        if use_reference is not None and not isinstance(use_reference, bool):
            raise ValueError("参考已采用头像选项必须为布尔值。")
        with self.store.lock:
            view_id, view = self._view(body)
            observed = None
            if 'profile' in body:
                if any(body.get(field) != view[field] for field in ('name', 'player_id', 'save_context')):
                    raise ValueError('当前资料页的姓名、ID或存档与面板不符，请重新打开。')
                if not isinstance(body['profile'], dict):
                    raise ValueError('人物资料快照必须为对象。')
                observed = {field: view[field] for field in _IDENTITY}
                if self.careers:
                    observed['career_id'] = self.careers.current['career_id']
                observed['profile'] = body['profile']
                if body.get('save_date') not in (None, ''):
                    observed['save_date'] = body['save_date']
        # Decode a saved roster outside the Store lock; subsequent players reuse it.
        reading = None
        if self.careers and observed is not None:
            reading = self.careers.player_attributes(view['session_id'], view['load_id'], view['player_id'],
                                                     observed['profile'].get('date_of_birth') or view.get('date_of_birth'))
        with self.store.lock:
            self._view(body)
            if reading and (reading['source']['read_revision'] != self.careers.read_revision or
                            any(reading['source'][field] != self.careers.current[field]
                                for field in ('career_id', 'snapshot_id'))):
                raise ValueError('读取属性期间存档已更新，请重新准备描述。')
            brief = self.store.prompt(view['player_key'], body.get("style"), use_reference, observed=observed,
                                      attribute_reading=reading,
                                      use_original_portrait=body.get('use_original_portrait', False),
                                      identity_mode=body.get('identity_mode'), provider_id=body.get('provider_id'), model_id=body.get('model_id'))
            if observed is not None:
                player = brief['player_snapshot']
                self.views[view_id].update(club=player.get('club'),
                                           kit_role=kit_role(player), portrait_target_id=player.get('portrait_target_id'))
        return {**brief, "view_id": view_id, "api_configured": brief['api_available']}

    def export(self, body):
        from .brief_export import export_request
        with self.store.lock:
            self._view(body)
            request = next((r for r in self.store.data['requests']
                            if r['id'] == body.get('request_id') and r['player_key'] == body['player_key']), None)
            if request is None:
                raise ValueError('请先为当前球员准备照片描述。')
            folder = export_request(self.store, request)
        return {'request_id': request['id'], 'export_directory': str(folder)}

    def portraits(self, player_key: str, view_id: str) -> dict:
        fields = ("id", "style", "image_url", "created_at", "request_id")
        with self.store.lock:
            _, view = self._view({'view_id': view_id, 'player_key': player_key})
            data = self.store.data
            candidates = [{field: candidate[field] for field in fields}
                          for candidate in data["candidates"] if candidate["player_key"] == player_key]
            accepted_id = data["accepted"].get(player_key)
            accepted = next((candidate for candidate in candidates if candidate["id"] == accepted_id), None)
            reference_url = accepted["image_url"] if accepted and self.store.image_path(accepted_id).is_file() else None
            applied = deepcopy(self.store.application(player_key, self.careers.graphics if self.careers else None))
            refreshed = bool(applied and applied['refresh_status'] == 'completed')
            original_active = refreshed and applied.get('mode') == 'original'
            current = refreshed and applied['portrait_target_id'] == view.get('portrait_target_id')
        return {"view_id": view_id, "player_key": player_key, "candidates": candidates,
                "accepted_id": accepted["id"] if accepted else None, "reference_url": reference_url,
                'applied_candidate_id': applied['candidate_id'] if current else None,
                'can_restore_original': bool(applied and not original_active), 'original_active': original_active,
                'application': applied}

    def delete_candidate(self, body):
        with self.store.lock:
            view_id, view = self._view(body)
            key = view['player_key']
            self.store.delete_candidate(key, _identifier(body.get('candidate_id'), '候选编号'))
            return self.portraits(key, view_id)

    def _view(self, body):
        view_id = _identifier(body.get('view_id'), '游戏面板视图编号')
        with self.store.lock:
            view = self.views.get(view_id)
            if not view or view['player_key'] != body.get('player_key'):
                raise ValueError('面板上下文已失效，请重新打开球员面板。')
            if self.careers:
                self.careers.require_ready(view['session_id'], view['load_id'], view['save_context'])
            return view_id, view.copy()

    def assets(self, player_key, view_id):
        with self.store.lock:
            _, view = self._view({'player_key': player_key, 'view_id': view_id})
            assets = self.store.assets(player_key, role=view['kit_role'])
            if assets['club'] != view['club']:
                assets.update(club=None, kit_selection=None, kit_source_mode=None)
            return {'view_id': view_id, 'player_key': player_key, **assets}

    def original_portrait(self, body):
        with self.store.lock:
            view_id, view = self._view(body)
            key = view['player_key']
            original = self.store.save_original_portrait(key, body.get('resource_id'), image_bytes(body))
            return {'view_id': view_id, 'player_key': key, 'available': True, 'image_url': original['image_url']}

    def preview_kit(self, body):
        view_id, view = self._view(body)
        encoded = base64.b64encode(preview_kit(_single_kit_image(body))).decode('ascii')
        return {'view_id': view_id, 'player_key': view['player_key'], 'image_base64': encoded}

    def team_kit(self, body):
        with self.store.lock:
            view_id, view = self._view(body)
            key = view['player_key']
            player = self.store._player(key)
            observed = player['provenance']['runtime_observation']['fields']
            raw = observed.get('profile', {})
            task = self.careers.attribute_future if self.careers else None
            if 'expected_club' in body and not raw.get('team_context') and task and not task.done():
                raise ValueError('正在核对球队，请稍后重试。')
            saved = self.careers.cached_profile(view['player_id'], view['date_of_birth']) if self.careers else None
            if ('expected_club' in body and not (saved or {}).get('position')
                    and not raw.get('football_profile', {}).get('position')):
                raise ValueError('请先准备描述，核对球队和位置。')
            profile = team_profile(raw, saved, observed.get('save_date'))
            role = view['kit_role']
            if (body.get('expected_club', view['club']) != view['club']
                    or view['club'] != player.get('club') or view['club'] != profile.get('club')
                    or role != _panel_role(player, saved)):
                raise ValueError('球队或位置已变化，请重新准备描述。')
            action = body.get('action')
            if action == 'upload':
                self.store.set_team_kit(key, role=role, label='玩家上传球衣', source='玩家上传图片', content=_single_kit_image(body))
            elif action == 'remove':
                self.store.set_team_kit(key, role=role, source_mode='game')
            else:
                raise ValueError('请选择上传或移除球衣。')
            return {'view_id': view_id, 'player_key': key, **self.store.assets(key, role=role)}

    def import_file(self, body):
        with self.store.lock:
            view_id, view = self._view(body)
            key = view['player_key']
            request_id = body.get('request_id')
            if not any(r['id'] == request_id and r['player_key'] == key for r in self.store.data['requests']):
                raise ValueError('请先为当前球员准备照片描述。')
            filename = _identifier(body.get('filename'), '图片文件名')
            content = image_bytes(body)
            digest = hashlib.sha256(content).hexdigest()
            duplicate = any(c['request_id'] == request_id and c.get('original_sha256') == digest
                            for c in self.store.data['candidates'])
            if not duplicate:
                self.store.save_candidate(request_id, filename, content)
            return {**self.portraits(key, view_id), 'imported_count': int(not duplicate), 'errors': []}

    def import_inbox(self, body):
        with self.store.lock:
            return self._import_inbox(body)

    def _import_inbox(self, body):
        view_id, view = self._view(body)
        key = view['player_key']
        state = self.store.data  # The caller holds the lock throughout this batch.
        request_id = body.get('request_id')
        request = next((r for r in state['requests'] if r['id'] == request_id and r['player_key'] == key), None)
        if not request:
            raise ValueError('请先为当前球员准备照片描述。')
        folder = self.store.root / 'exports' / request_id / 'incoming'
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError('本次请求的导图目录不存在或是链接。')
        imported, errors = [], []
        records = chain(state['candidates'], state.get('deleted_candidates', {}).values())
        known = {c.get('original_sha256') for c in records if c['request_id'] == request_id}
        for file in sorted(folder.iterdir()):
            if file.suffix.lower() not in ('.png', '.jpg', '.jpeg', '.webp'):
                continue
            if len(imported) >= 5:
                break
            try:
                if not file.is_file() or file.is_symlink() or file.stat().st_size > 16 * 1024 * 1024:
                    raise ValueError('不是普通图片文件或超过 16 MiB。')
                content = file.read_bytes()
                digest = hashlib.sha256(content).hexdigest()
                if digest in known:
                    continue
                imported.append(self.store.save_candidate(request_id, file.name, content))
                known.add(digest)
            except (ValueError, OSError) as error:
                errors.append(file.name + '：' + str(error))
        return {**self.portraits(key, view_id), 'imported_count': len(imported), 'errors': errors}

    def apply(self, body):
        return self._change_game_portrait(body, original=False)

    def restore(self, body):
        return self._change_game_portrait(body, original=True)

    def _change_game_portrait(self, body, *, original):
        view_id, view = self._view(body)
        for field in ('name', 'player_id', 'save_context'):
            if body.get(field) != view.get(field):
                raise ValueError('当前人物上下文变化，未更改头像。')
        try:
            config = json.loads((self.store.root / 'native-settings.json').read_text(encoding='utf-8-sig'))
        except FileNotFoundError as error:
            raise ValueError('尚未配置本机已核对的头像目录。') from error
        if not config.get('enabled'):
            raise ValueError('本机头像目录尚未启用。')
        with self.store.lock:
            _, view = self._view(body)
            if not self.careers and config.get('save_context') != view['save_context']:
                raise ValueError('当前存档未启用头像应用，请先核对存档配置。')
            default = Path(config['graphics_dir'])
            graphics = self.careers.graphics if self.careers else None
            if graphics is None:
                graphics = fm.validate_graphics(default, fm.game_major(view['game_version']))
            if original:
                result = self.store.restore_game(view['player_key'], view, graphics)
            else:
                if graphics != default:
                    fm.remember_graphics(self.store.root, graphics)
                result = self.store.apply_game(view['player_key'], body.get('candidate_id'), view, graphics)
        return {**result, 'view_id': view_id, 'player_key': view['player_key']}

    def career(self, action, body):
        session = _identifier(body.get('session_id'), '游戏会话编号')
        load = _identifier(body.get('load_id'), '存档载入编号')
        if action == 'begin':
            with self.store.lock:
                if not self.careers.current or (session, load) != self.careers._token():
                    self.views.clear()
                return self.careers.begin(session, load, body.get('game_version'))
        if action in ('resolve', 'verify-reload'):
            if not all(isinstance(body.get(key), str) and body[key].strip() for key in ('save_path', 'load_name')):
                raise ValueError('实际载入名称或存档路径缺失。')
            if action == 'verify-reload':
                return {'matches': self.careers.verify_reload(session, load, body['save_path'], body['load_name'])}
            return self.careers.resolve(session, load, body['save_path'], body['load_name'])
        if action == 'status':
            return self.careers.status(session, load)
        if action == 'saved':
            if not isinstance(body.get('save_path'), str) or not body['save_path'].strip():
                raise ValueError('实际保存路径缺失。')
            scan_rotations = body.get('scan_rotations', False)
            if not isinstance(scan_rotations, bool):
                raise ValueError('轮换存档扫描标记必须是布尔值。')
            length, ticks = body.get('output_length'), body.get('output_written_ticks')
            if 'output_length' in body or 'output_written_ticks' in body:
                if not scan_rotations or type(length) is not int or type(ticks) is not int or length <= 0 or ticks <= 0:
                    raise ValueError('自动轮换保存须同时提供有效文件长度和写入时间。')
            return self.careers.saved(session, load,
                                      _identifier(body.get('career_id'), '生涯编号'),
                                      _identifier(body.get('parent_snapshot_id'), '原始存档快照'),
                                      body['save_path'], _identifier(body.get('save_id'), '保存事件编号'),
                                      scan_rotations=scan_rotations, output_length=length, output_written_ticks=ticks)
        if action == 'refresh-result':
            if not isinstance(body.get('succeeded'), bool):
                raise ValueError('刷新状态必须为布尔值。')
            return self.careers.refreshed(session, load, body['succeeded'], str(body.get('message', '')))
        raise ValueError('未知生涯操作。')

    def refresh_result(self, body):
        if not isinstance(body.get('succeeded'), bool):
            raise ValueError('刷新状态必须为布尔值。')
        with self.store.lock:
            view_id, view = self._view(body)
            self.store.record_refresh(view['player_key'], body.get('candidate_id'), body['succeeded'],
                                      str(body.get('message', ''))[:1000], body.get('operation_id'))
        return {'view_id': view_id, 'player_key': view['player_key'], 'recorded': True}
