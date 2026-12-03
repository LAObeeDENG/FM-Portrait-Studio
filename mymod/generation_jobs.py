"""One image task at a time; durable remote receipts, independent of an open panel."""

from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import threading

from .image_api import ApiError, SubmissionUnknown, create_adapter, validate_parameters
from .providers import resolve_connection, select_model
from .store import timestamp, write_json


_MESSAGES = {
    'queued': '正在准备生成。', 'submitting': '正在提交，请勿重复点击。',
    'polling': '模型正在生成照片。', 'downloading': '正在下载并准备候选。',
    'completed': '候选已完成，预览满意后再采用。', 'paused': '已停止等待；远程生成未取消。',
    'uncertain': '提交结果待确认，请核对服务商记录；不会自动重复生成。',
}

_REFERENCE_FILES = ('reference.png', 'game-portrait.png', 'kit.png')


def _discard_preparation(folder, brief):
    # No worker submits until job.json is published. The original request remains in Store.
    attachments = {ref['filename'] for ref in brief.get('references', [])}
    for name in ('input.json', 'connection.json', 'job.json', *attachments.intersection(_REFERENCE_FILES)):
        (folder / name).unlink(missing_ok=True)
    for partial in folder.glob('*.json.*.tmp'):
        if re.fullmatch(r'(?:input|connection|job)\.json\.[0-9a-f]{32}\.tmp', partial.name):
            partial.unlink()
    if not any(folder.iterdir()):
        folder.rmdir()


class GenerationJobs:
    def __init__(self, store, *, adapter_factory=create_adapter, poll_seconds=3):
        self.store = store
        self.root = store.root / 'generation_jobs'
        self.root.mkdir(exist_ok=True)
        self.adapter_factory = adapter_factory
        self.poll_seconds = poll_seconds
        self.lock = threading.RLock()
        self.worker = None
        self.stop_event = threading.Event()
        self.closed = False
        self.jobs = {}
        self.verified = {}
        requests = {r['id']: r for r in store.data['requests']}
        outputs = {c['generation_job_id']: c['id'] for c in store.data['candidates'] if c.get('generation_job_id')}
        outputs.update({c['generation_job_id']: cid for cid, c in store.data.get('deleted_candidates', {}).items()
                        if c.get('generation_job_id')})
        for folder in self.root.iterdir():
            if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
                continue
            path = folder / 'job.json'
            if not path.exists():
                if folder.name in requests:
                    _discard_preparation(folder, requests[folder.name])
                continue
            job = json.loads(path.read_text(encoding='utf-8'))
            self.jobs[job['id']] = job
            candidate_id = outputs.get(job['id'])
            if candidate_id:
                if job['status'] != 'completed' or job.get('candidate_id') != candidate_id:
                    self._update(job, 'completed', candidate_id=candidate_id)
                self._retire_inputs(job)
            elif job['status'] == 'submitting':
                self._update(job, 'uncertain')
                self._retire_inputs(job)
            elif job['status'] == 'queued':
                self._update(job, 'failed', phase='done', message='上次未提交图片任务，请重新准备描述。')
                self._retire_inputs(job)
            elif job['status'] in ('polling', 'downloading'):
                self._update(job, 'paused', message='上次等待已中断；可继续原任务。')
            elif job['status'] in ('failed', 'uncertain'):
                self._retire_inputs(job)
            if job['status'] == 'completed':
                self._remember_success(job)

    def _remember_success(self, job):
        # Old receipts lack a service address; never assign them to today's connection.
        service = job.get('service')
        if not service:
            return
        key = (job['provider_id'], job['model_id'], service['protocol'], service['base_url'])
        evidence = self.verified.setdefault(key, {})
        count = len(job['reference_inputs'])
        if count:
            counts = evidence.setdefault('reference_image_counts', [])
            if count not in counts:
                counts.append(count)
                counts.sort()
        else:
            evidence['text_to_image'] = True

    def catalog(self):
        with self.lock:
            return self.store.providers.catalog(self.verified)

    def _update(self, job, status=None, **values):
        with self.lock:
            updated = {**job, **values, 'updated_at': timestamp()}
            if status:
                updated['status'] = status
                updated['message'] = values.get('message', _MESSAGES.get(status, '生成失败。'))
            write_json(self.root / job['id'] / 'job.json', updated)
            job.update(updated)
            if status == 'completed':
                self._remember_success(job)

    def _public(self, job):
        if job is None:
            return None
        fields = ('id', 'request_id', 'player_key', 'player_name', 'provider_id', 'model_id',
                  'status', 'message', 'candidate_id', 'created_at', 'updated_at', 'parameters')
        result = {key: deepcopy(job[key]) for key in fields if key in job}
        if result.get('candidate_id') in self.store.data.get('deleted_candidates', {}):
            del result['candidate_id']
            result['message'] = '生成已完成，候选照片已删除。'
        running = bool(self.worker and self.worker.is_alive())
        result['can_resume'] = job['status'] == 'paused' and job['phase'] in ('poll', 'download') and not running
        result['can_stop'] = job['status'] in ('queued', 'submitting', 'polling', 'downloading') and not job.get('stop_requested')
        return result

    def latest(self, player_key):
        with self.lock:
            jobs = [job for job in self.jobs.values() if job['player_key'] == player_key]
            return self._public(max(jobs, key=lambda j: j['created_at']) if jobs else None)

    def start(self, request_id, player_key):
        with self.lock:
            if request_id in self.jobs:
                job = self._job(request_id, player_key)
                return self._public(job)
            if any(c.get('generation_job_id') == request_id and c['player_key'] == player_key
                   for c in self.store.data.get('deleted_candidates', {}).values()):
                raise ValueError('此请求已经生成过照片，候选已删除。再次生成请重新准备描述。')
            if self.closed or (self.worker and self.worker.is_alive()):
                raise ValueError('已有照片任务正在处理，请等待完成。')
            pending = next((j for j in self.jobs.values() if j['status'] == 'paused' and j['phase'] == 'poll'
                            and j.get('remote', {}).get('task_id')), None)
            if pending:
                raise ValueError(f"{pending['player_name']}的远程任务已停止等待，请先回到该球员继续查询。")
            with self.store.lock:
                brief = deepcopy(next((r for r in self.store.data['requests'] if r['id'] == request_id), None))
            if not brief or brief['player_key'] != player_key:
                raise ValueError('描述不属于当前球员，请重新准备。')
            config = self.store.providers.get()
            provider_id, model_id = brief['provider_id'], brief['model_id']
            choice = select_model(config, provider_id, model_id, identity_mode=brief['identity_mode'],
                                  reference_roles=[r['purpose'] for r in brief['references']])
            if choice['reference_roles'] != [r['purpose'] for r in brief['references']]:
                raise ValueError('模型的参考图能力已改变，请重新准备描述。')
            connection = resolve_connection(config, provider_id, model_id)
            parameters = connection.get('generation_defaults', {}).copy()
            if (connection['protocol'] == 'openai_images' and model_id.startswith('gpt-image-')
                    and brief.get('output_background') == 'transparent'):
                parameters.update(background='transparent', output_format='png')
            parameters = validate_parameters(connection['protocol'], model_id, parameters)
            folder = self.root / request_id
            # No remote call occurs until job.json exists. An interrupted preparation can be rebuilt.
            folder.mkdir(exist_ok=True)
            try:
                # Snapshot attachments as well as text: replacing a kit later must not change this task.
                inputs = []
                for ref in brief['references']:
                    source = self.store.root / ref['path']
                    if ref['purpose'] == 'identity':
                        with self.store.lock:
                            accepted = next((c for c in self.store.data['candidates']
                                             if c['id'] == brief['reference_id'] and c['player_key'] == player_key), None)
                        if accepted:
                            original = self.store.root / 'candidates' / accepted['id'] / 'original.bin'
                            if original.is_file():
                                source = original
                    shutil.copyfile(source, folder / ref['filename'])
                    inputs.append({'purpose': ref['purpose'], 'filename': ref['filename'],
                                   'source_path': str(source.relative_to(self.store.root))})
                brief['reference_inputs'] = inputs
                write_json(folder / 'input.json', brief)
                write_json(folder / 'connection.json', connection)  # Private; never served or exported.
                job = {'id': request_id, 'request_id': request_id, 'player_key': player_key,
                       'player_name': brief['player_snapshot']['name'], 'provider_id': provider_id, 'model_id': model_id,
                       'service': {k: connection[k] for k in ('protocol', 'base_url')},
                       'parameters': parameters, 'reference_inputs': inputs,
                       'created_at': timestamp(), 'phase': 'submit', 'remote': {}}
                self._update(job, 'queued')
            except Exception:
                _discard_preparation(folder, brief)
                raise
            self.jobs[request_id] = job
            self._launch(job)
            return self._public(job)

    def _job(self, job_id, player_key):
        job = self.jobs.get(job_id)
        if not job or job['player_key'] != player_key:
            raise ValueError('任务不属于当前球员。')
        return job

    def stop(self, job_id, player_key):
        with self.lock:
            job = self._job(job_id, player_key)
            if self._public(job)['can_stop']:
                self._update(job, stop_requested=True, message='正在停止等待；远程任务不会取消。')
                self.stop_event.set()
            return self._public(job)

    def resume(self, job_id, player_key):
        with self.lock:
            job = self._job(job_id, player_key)
            if not self._public(job)['can_resume'] or self.closed:
                raise ValueError('此任务不能继续查询；提交结果不明时不会重新生成。')
            self._update(job, stop_requested=False)
            self._launch(job)
            return self._public(job)

    def _launch(self, job):
        self.stop_event.clear()
        self.worker = threading.Thread(target=self._run, args=(job,), daemon=True, name='portrait-image')
        self.worker.start()

    def _pause_requested(self, job):
        if self.stop_event.is_set():
            if job['phase'] == 'submit':
                self._update(job, 'failed', phase='done', message='图片尚未提交，已停止。再次生成请重新准备描述。')
                self._retire_inputs(job)
            else:
                self._update(job, 'paused')
            return True
        return False

    def _run(self, job):
        folder = self.root / job['id']
        try:
            connection = json.loads((folder / 'connection.json').read_text(encoding='utf-8'))
            adapter = self.adapter_factory(connection)
            if job['phase'] == 'submit':
                if self._pause_requested(job):
                    return
                brief = json.loads((folder / 'input.json').read_text(encoding='utf-8'))
                references = tuple(folder / ref['filename'] for ref in brief['references'])
                self._update(job, 'submitting')  # Receipt is durable before any remote call.
                remote = adapter.submit(brief, model_id=job['model_id'], reference_images=references,
                                        parameters=job['parameters'])
                self._record_remote(job, remote)
            while job['phase'] == 'poll':
                if self._pause_requested(job):
                    return
                self._record_remote(job, adapter.poll(job['remote']['task_id']))
                if job['phase'] == 'poll':
                    self.stop_event.wait(self.poll_seconds)
            if job['phase'] == 'download':
                if self._pause_requested(job):
                    return
                self._update(job, 'downloading')
                result = folder / 'result.bin'
                if result.exists():
                    content = result.read_bytes()
                else:
                    content = adapter.download(job['remote']['images'][0])
                    temporary = folder / 'result.tmp'
                    temporary.write_bytes(content)
                    temporary.replace(result)
                # Successful receipt/download is never submitted again if local import fails.
                try:
                    candidate_id = self.store.save_candidate(job['request_id'], 'api-image', content,
                        generation={'job_id': job['id'], 'provider_id': job['provider_id'], 'model_id': job['model_id'],
                                    'parameters': job['parameters'], 'reference_inputs': job.get('reference_inputs', []),
                                    'remote_task_id': job['remote'].get('task_id')})
                except ValueError:
                    result.unlink()  # Invalid response bytes may be downloaded again; no second generation.
                    raise ApiError('下载结果不是可用图片，请重试下载。') from None
                self._update(job, 'completed', candidate_id=candidate_id)
                self._retire_inputs(job)
        except SubmissionUnknown as exc:
            self._update(job, 'uncertain', message=str(exc))
            self._retire_inputs(job)
        except ApiError as exc:
            if job['phase'] in ('poll', 'download'):
                self._update(job, 'paused', message=str(exc) + ' 可继续查询/下载，不会重新提交。')
            else:
                self._update(job, 'failed', message=str(exc))
                self._retire_inputs(job)
        except Exception as exc:
            # Never print a request, credential, response payload, or arbitrary exception text.
            if job.get('status') == 'completed':
                return  # Optional cleanup cannot undo a durably saved candidate.
            status = 'uncertain' if job.get('status') == 'submitting' else 'paused' if job['phase'] != 'submit' else 'failed'
            self._update(job, status, message=f'本地任务处理失败（{type(exc).__name__}），保留记录供恢复。')
            if status in ('failed', 'uncertain'):
                self._retire_inputs(job)

    def _record_remote(self, job, remote):
        remote = {**job['remote'], **remote}
        if remote['status'] == 'failed':
            self._update(job, 'failed', remote=remote, phase='done', message=remote.get('error') or '服务商生成失败。')
            self._retire_inputs(job)
            return
        if remote['status'] == 'succeeded':
            if not remote.get('images'):
                raise ApiError('服务商未返回图片。')
            self._update(job, 'downloading', phase='download', remote=remote)
        elif job['status'] != 'polling' or job['remote'] != remote:
            self._update(job, 'polling', phase='poll', remote=remote)

    def _retire_inputs(self, job):
        folder = self.root / job['id']
        # Candidate owns the original result; the completed task no longer needs a plaintext key or copies.
        for name in ('connection.json', 'result.bin', 'result.tmp', *_REFERENCE_FILES):
            (folder / name).unlink(missing_ok=True)
        if job.get('remote', {}).get('images'):
            self._update(job, remote={k: v for k, v in job['remote'].items() if k != 'images'})

    def close(self):
        with self.lock:
            self.closed = True
            self.stop_event.set()
        if self.worker:
            # Keep DataLock until the bounded in-flight HTTP call has recorded its receipt.
            self.worker.join()
