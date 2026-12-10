"""Internal loopback API; browser assets and development routes are opt-in."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import traceback
from urllib.parse import urlsplit, parse_qs

from . import PROJECT_ROOT
from .store import Store
from .locking import DataLock
from .native_bridge import NativeBridge, image_bytes
from .career_runtime import CareerRuntime
from .career_cleanup import CareerCleanup
from .generation_jobs import GenerationJobs

MAX_BODY = 23 * 1024 * 1024


def make_server(port=8765, data_dir=None, *, development=True, owner_pid=None, initialize_providers=False,
                preference=None):
    data_lock = DataLock(data_dir or PROJECT_ROOT / 'local')
    try:
        store = Store(data_dir, initialize_providers=initialize_providers)
        store.retry_candidate_deletions()
    except Exception:
        data_lock.close()
        raise
    try:
        careers = CareerRuntime(store, preference)
        jobs = GenerationJobs(store)
        cleanup = CareerCleanup(store, careers, jobs)
    except Exception:
        data_lock.close()
        raise
    native = NativeBridge(store, careers, jobs)

    class Handler(BaseHTTPRequestHandler):
        server_version = 'MymodLocal/0.1'

        def _send(self, status, body, content_type='application/json; charset=utf-8'):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _local_request(self):
            actual_port = self.server.server_address[1]
            hosts = {f'127.0.0.1:{actual_port}', f'localhost:{actual_port}'}
            if self.headers.get('Host') not in hosts:
                self._send(403, {'error': '仅允许从本机地址访问。'})
                return False
            origin = self.headers.get('Origin')
            if origin and origin not in {f'http://{host}' for host in hosts}:
                self._send(403, {'error': '拒绝跨站请求；请使用本机页面。'})
                return False
            return True

        def do_GET(self):
            if not self._local_request():
                return
            path = urlsplit(self.path).path
            try:
                if path == '/api/health':
                    return self._send(200, {'service': 'mymod', 'pid': os.getpid(), 'owner_pid': owner_pid,
                        'project_root': str(PROJECT_ROOT), 'mode': 'development' if development else 'native'})
                if path == '/api/state' and development:
                    return self._send(200, store.state())
                if path == '/api/providers':
                    return self._send(200, jobs.catalog())
                if path == '/api/native/career-cleanup':
                    return self._send(200, cleanup.pending())
                if path in ('/api/native/portraits', '/api/native/assets', '/api/native/generation'):
                    query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(query) != {'player_key', 'view_id'} or any(len(values) != 1 for values in query.values()):
                        return self._send(400, {'error': '人物与视图编号必须各提供一次。'})
                    if path.endswith('/generation'):
                        return self._send(200, native.generation({key: values[0] for key, values in query.items()}))
                    fetch = native.assets if path.endswith('/assets') else native.portraits
                    return self._send(200, fetch(query['player_key'][0], query['view_id'][0]))
                if path == '/api/environment' and development:
                    env = store.root / 'environment.json'
                    return self._send(200, json.loads(env.read_text(encoding='utf-8')) if env.exists() else {'status': '请运行 python scripts/probe_fm.py'})
                match = re.fullmatch(r'/images/([a-f0-9]{32})\.png', path)
                if match:
                    return self._send(200, store.image_path(match[1]).read_bytes(), 'image/png')
                kit_match = re.fullmatch(r'/kit-images/([a-f0-9]{32})\.png', path)
                if kit_match:
                    return self._send(200, (store.root / 'team_kits' / (kit_match[1] + '.png')).read_bytes(), 'image/png')
                original = re.fullmatch(r'/original-portraits/([a-f0-9]{32})\.png', path)
                if original:
                    return self._send(200, (store.root / 'original_portraits' / (original[1] + '.png')).read_bytes(), 'image/png')
                assets = {'/': ('index.html', 'text/html; charset=utf-8'),
                          '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
                          '/style.css': ('style.css', 'text/css; charset=utf-8')}
                if development and path in assets:
                    name, mime = assets[path]
                    return self._send(200, (PROJECT_ROOT / 'web' / name).read_bytes(), mime)
                self._send(404, {'error': '找不到该资源。'})
            except (ValueError, OSError) as exc:
                self._send(404, {'error': str(exc)})

        def do_POST(self):
            if not self._local_request():
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_BODY:
                    return self._send(413, {'error': '请求为空或超过 23 MiB；图片最大 16 MiB。'})
                if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
                    return self._send(415, {'error': '仅接受 JSON 请求。'})
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError('请求必须是 JSON 对象。')
                path = urlsplit(self.path).path
                if not development and not path.startswith('/api/native/'):
                    return self._send(404, {'error': '开发接口未启用。'})
                if path.startswith('/api/native/career/'):
                    result = native.career(path.rsplit('/', 1)[1], body)
                elif path == '/api/native/career-cleanup':
                    result = cleanup.decide(body['career_id'], body['action'])
                elif path == '/api/native/context':
                    result = native.context(body)
                elif path == '/api/native/release':
                    result = native.release(body)
                elif path == '/api/native/prepare':
                    result = native.prepare(body)
                elif path == '/api/native/export':
                    result = native.export(body)
                elif path == '/api/native/generate':
                    result = native.generation(body, 'start')
                elif path in ('/api/native/generation/resume', '/api/native/generation/stop'):
                    result = native.generation(body, path.rsplit('/', 1)[1])
                elif path == '/api/native/import':
                    result = native.import_inbox(body)
                elif path == '/api/native/import-file':
                    result = native.import_file(body)
                elif path == '/api/native/delete-candidate':
                    result = native.delete_candidate(body)
                elif path == '/api/native/team-kit':
                    result = native.team_kit(body)
                elif path == '/api/native/preview-kit':
                    result = native.preview_kit(body)
                elif path == '/api/native/original-portrait':
                    result = native.original_portrait(body)
                elif path == '/api/native/apply':
                    result = native.apply(body)
                elif path == '/api/native/restore':
                    result = native.restore(body)
                elif path == '/api/native/refresh-result':
                    result = native.refresh_result(body)
                elif path == '/api/select':
                    result = store.select(body.get('player_key'))
                elif path == '/api/team-kit':
                    content = image_bytes(body) if body.get('image_base64') else None
                    result = store.set_team_kit(body.get('player_key'), label=body.get('label', ''),
                                               description=body.get('description', ''), source=body.get('source', ''),
                                               content=content, remove_image=body.get('remove_image', False),
                                               source_mode=body.get('source_mode', 'reference'))
                elif path == '/api/players':
                    result = store.add_player(body.get('player'))
                elif path == '/api/players/update':
                    result = store.update_player(body.get('player_key'), body.get('player'))
                elif path == '/api/players/supplement':
                    result = store.supplement_player(body.get('player_key'), body.get('player'),
                                                     source=body.get('source', 'user_provided'), evidence=body.get('evidence'))
                elif path == '/api/players/export-brief':
                    from .brief_export import export_player_brief
                    result = {'directory': str(export_player_brief(store, body.get('player_key'), draft=body.get('draft', False)))}
                elif path == '/api/prompt':
                    if body.get('use_reference') is not None and not isinstance(body.get('use_reference'), bool):
                        raise ValueError('旧图参考选项必须是布尔值。')
                    result = store.prompt(body.get('player_key'), body.get('style'), body.get('use_reference'),
                                          use_original_portrait=body.get('use_original_portrait', False),
                                          identity_mode=body.get('identity_mode'), provider_id=body.get('provider_id'), model_id=body.get('model_id'))
                elif path == '/api/import':
                    result = store.import_candidate(body.get('request_id'), body.get('filename'), image_bytes(body))
                elif path == '/api/accept':
                    result = store.accept(body.get('player_key'), body.get('candidate_id'))
                else:
                    return self._send(404, {'error': '未知操作。'})
                self._send(200, result)
            except (ValueError, TypeError, KeyError) as exc:
                self._send(400, {'error': str(exc)})
            except OSError as exc:
                self._send(500, {'error': f'本地文件操作失败；未确认的变更不会替换已采用头像：{exc}'})
            except Exception:
                traceback.print_exc()
                self._send(500, {'error': '操作失败；请查看 local/runtime/helper.log 并保留本地记录。'})

    class LocalServer(ThreadingHTTPServer):
        game_exited = False

        def owner_exited(self):
            self.game_exited = True
            self.shutdown()

        def server_close(self):
            try:
                super().server_close()
            finally:
                jobs.close()
                careers.close()
                try:
                    if self.game_exited:
                        cleanup.prune_empty_folders()
                except (OSError, ValueError, KeyError) as error:
                    print(f'跳过空头像目录清理：{error}', flush=True)
                finally:
                    data_lock.close()

    try:
        server = LocalServer(('127.0.0.1', port), Handler)
    except Exception:
        jobs.close()
        careers.close()
        data_lock.close()
        raise
    server.daemon_threads = True
    server.store = store
    server.jobs = jobs
    server.native = native
    return server
