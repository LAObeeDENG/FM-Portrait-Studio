'use strict';

const byId = (id) => document.getElementById(id);
const styleNames = {studio: '定妆半身照', match: '赛场近景照'};
const sourceNames = {synthetic: '虚构示例', user_provided: '玩家提供', game_read: '游戏读取'};
const integrationNames = {data: '球员资料', portrait: '头像映射', entry: '游戏内入口'};
const appearanceDetails = {eye_colour: '眼色', facial_hair: '胡须', facial_hair_style: '胡须造型', facial_hair_colour: '胡须颜色', skin_details: '皮肤细节'};
let state = null;
let playerKey = null;
let request = null;
let fileRequest = null;
let previewId = null;
let loadedPreviewId = null;
let busy = false;
let editingKey = null;

const player = () => state?.players.find((p) => p.key === playerKey);
const candidates = () => (state?.candidates || []).filter((c) => c.player_key === playerKey);
const acceptedId = () => state?.accepted?.[playerKey];
const selectedStyle = () => document.querySelector('input[name="style"]:checked').value;
const ownRequests = () => (state?.requests || []).filter((r) => r.player_key === playerKey);
const missingFace = () => request?.reference_id && !candidates().some((c) => c.id === request.reference_id);
const canSetKit = (p) => Boolean(p?.club && p.game_version && p.save_context);
const kitFor = (p, kits) => canSetKit(p) && kits?.find((k) =>
  k.club === p.club && k.game_version === p.game_version && k.save_context === p.save_context &&
  (k.role || 'outfield') === (p.kit_role || 'outfield'));
const kitRoleName = (p) => p?.kit_role === 'keeper' ? '门将球衣' : '外场球衣';
const missingGameKit = '尚未读取游戏球衣样式，暂用素色。';
const needsDraft = (p) => !(p?.is_newgen && p.portrait_target_id && p.portrait_evidence);

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function notice(message = '', error = false) {
  byId('status').textContent = message;
  byId('status').classList.toggle('error', error);
}

async function api(path, data) {
  let response;
  try {
    response = await fetch('/api/' + path, data === undefined ? {cache: 'no-store'} : {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
    });
  } catch {
    throw new Error('无法连接本机服务。请确认 python run.py 仍在运行，然后重试。');
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '本机服务返回了错误，请重试。');
  return result;
}

function controls() {
  const unavailable = busy || !player();
  const hasRequest = Boolean(request && request.player_key === playerKey);
  const preview = candidates().find((c) => c.id === previewId);
  document.querySelectorAll('button, input, select, #styles, #kit-form textarea').forEach((el) => {
    el.disabled = busy || (!state && el.id !== 'retry');
  });
  byId('reference').disabled = unavailable || !acceptedId();
  byId('make-prompt').disabled = unavailable;
  byId('copy-prompt').disabled = unavailable || !hasRequest;
  byId('pick-file').disabled = unavailable || !hasRequest;
  byId('import-request').disabled = unavailable || !ownRequests().length;
  byId('edit-kit').disabled = unavailable || !canSetKit(player());
  byId('export-brief').disabled = unavailable || player()?.source === 'synthetic';
  byId('cancel-preview').disabled = unavailable || !preview;
  byId('accept').disabled = unavailable || !preview || previewId === acceptedId() || loadedPreviewId !== previewId;
  byId('redesign').disabled = unavailable;
  byId('player-select').disabled = unavailable;
}

async function operate(action, onError) {
  if (busy) return;
  busy = true;
  controls();
  try {
    await action();
  } catch (err) {
    if (onError) onError(err);
    else notice(err.message, true);
  } finally {
    busy = false;
    controls();
  }
}

function showFacts(id, entries) {
  byId(id).replaceChildren(...entries.map(([key, value]) => {
    const row = element('div');
    row.append(element('dt', key), element('dd', value === null || value === undefined || value === '' ? '未提供' : value));
    return row;
  }));
}

function renderProfile() {
  const p = player();
  const selector = byId('player-select');
  selector.replaceChildren(...state.players.map((entry) => {
    const option = element('option', entry.name + ' · ' + (sourceNames[entry.source] || '资料来源待核对'));
    option.value = entry.key;
    return option;
  }));
  selector.value = playerKey;
  byId('source-badge').textContent = sourceNames[p.source] || '来源待核对';
  byId('edit-player').hidden = p.source === 'synthetic';
  byId('player-name').textContent = p.name;
  byId('player-line').textContent = [p.age != null ? p.age + ' 岁' : null, p.nationality, p.football_profile?.position].filter(Boolean).join(' · ') || '球员基础资料待补充';
  const look = p.appearance || {};
  const build = [look.height_cm ? look.height_cm + ' cm' : null, look.weight_kg ? look.weight_kg + ' kg' : null, look.body_type].filter(Boolean);
  const details = Object.entries(appearanceDetails).filter(([key]) => look[key]).map(([key, label]) => [label, look[key]]);
  showFacts('facts', [['俱乐部', p.club], ['肤色', look.skin_colour], ['头发', [look.hair_colour, look.hair_length, look.hair_style].filter(Boolean).join(' · ')], ...details, ['体格', build.join(' · ')], ['球风', p.football_profile?.style]]);
  showFacts('identity', [['游戏版本', p.game_version], ['存档标识', p.save_context], ['人物 ID', p.player_id], ['存档日期', p.save_date], ['出生日期', p.date_of_birth], ['年龄依据', p.age_basis], ['来源说明', p.provenance?.record || (p.source === 'synthetic' ? '项目提供的虚构示例资料' : sourceNames[p.source])]]);
  byId('integration').replaceChildren(...Object.entries(state.integration || {}).map(([key, value]) => {
    const item = element('div', undefined, 'integration-item');
    item.append(element('b', (integrationNames[key] || key) + (value?.status ? ' · ' + value.status : '')), element('p', value?.summary || (typeof value === 'string' ? value : '待核实')));
    return item;
  }));
  byId('trial-count').textContent = state.trial?.imported_count ?? state.candidates.length;
}

function renderRequest() {
  const history = ownRequests();
  const empty = element('option', history.length ? '选择对应的照片请求' : '暂无照片请求');
  empty.value = '';
  const options = history.reverse().map((entry) => {
    const mode = entry.identity_mode === 'preserve' || entry.reference_id ? '保留长相' : '重新设计';
    const option = element('option', (styleNames[entry.style] || '照片') + ' · ' + mode + ' · ' + entry.id);
    option.value = entry.id;
    return option;
  });
  byId('import-request').replaceChildren(empty, ...options);
  byId('import-request').value = request?.id || '';
  byId('prompt-block').hidden = !request;
  byId('prompt-text').value = request?.text || '';
  const attachments = request?.references || [];
  const face = attachments.find((item) => item.purpose === 'identity');
  const missing = missingFace();
  byId('ref-link-row').hidden = !request?.reference_url || missing;
  if (request?.reference_url && !missing) {
    byId('ref-link').href = request.reference_url;
    byId('ref-link').textContent = '打开身份参考图 · ' + (face?.filename || 'reference.png') + ' ↗';
  } else byId('ref-link').removeAttribute('href');
  const kit = request?.kit_selection || request?.kit_reference;
  const kitFile = attachments.find((item) => item.purpose === 'kit');
  const kitNotes = [];
  if (kit?.label || kit?.description) {
    kitNotes.push(element('p', '本次服装参考 · ' + [kit.label, kit.description].filter(Boolean).join(' · ')));
  }
  if (kitFile) {
    const row = element('p', '服装附图只供参考配色、领口与纹样。');
    const url = kitFile.image_url || kit?.image_url;
    if (url) {
      const link = element('a', '打开本次球衣图 ↗');
      link.href = url;
      link.target = '_blank';
      link.rel = 'noopener';
      row.append(' ', link);
    }
    if (kitFile.filename || kitFile.path) row.append(' ' + (kitFile.filename || kitFile.path));
    kitNotes.push(row);
  }
  if (missing) {
    kitNotes.push(element('p', '参考头像已删除。再次生成请重新准备描述。'));
  } else if (!request?.reference_url && face) {
    kitNotes.push(element('p', '身份附图只用于保留人脸 · ' + (face.filename || face.path || '见导出包')));
  }
  byId('request-kit').replaceChildren(...kitNotes);
  const notes = [];
  if (request) {
    const facts = Object.entries(request.facts || {}).map(([k, v]) => k + '：' + v);
    for (const [title, lines] of [['资料依据', facts], ['创作建议', request.creative_direction], ['缺失与提示', request.warnings]]) {
      if (lines?.length) {
        const note = element('p');
        note.append(element('b', title), document.createTextNode('\n' + lines.join('\n')));
        notes.push(note);
      }
    }
  }
  byId('prompt-notes').replaceChildren(...notes);
  byId('reference-help').textContent = acceptedId() ? '勾选后，可随描述打开参考图并一起交给生图工具。' : '该球员采用首张照片后，即可使用面孔参考。';
  byId('import-help').textContent = request ? '核对请求编号后选择生成的图片；使用试拍包时，编号请见包内导回说明。' : '请生成描述，或按试拍包的请求编号选择已有请求，再导入手动生成的照片。';
}

function renderKit() {
  const p = player();
  const manual = kitFor(p, state.team_kits);
  const kit = manual || kitFor(p, state.game_kits);
  byId('kit-context').textContent = canSetKit(p) ? [p.game_version, p.save_context, p.club, kitRoleName(p)].join(' · ') : '登记游戏版本、存档与俱乐部后可设置球衣。';
  byId('kit-summary').textContent = kit ? [manual ? '手工球衣参考' : '游戏内样式', kit.label].filter(Boolean).join(' · ') : missingGameKit;
  byId('kit-description').textContent = kit?.description || '';
  byId('kit-source').textContent = kit?.source ? '来源 · ' + kit.source : '';
  const link = byId('kit-picture');
  link.hidden = !kit?.image_url;
  if (kit?.image_url) {
    link.href = kit.image_url;
    byId('kit-thumb').src = kit.image_url;
  } else {
    link.removeAttribute('href');
    byId('kit-thumb').removeAttribute('src');
  }
  byId('export-brief').textContent = p.source !== 'synthetic' && needsDraft(p) ? '导出试拍资料草稿' : '导出试拍包';
}

function photoFrame(candidate, size, watch = false) {
  const frame = element('div', undefined, 'photo-frame size-' + size + (candidate ? '' : ' empty'));
  if (candidate) {
    const img = element('img');
    img.alt = player().name + '的' + (styleNames[candidate.style] || '照片');
    if (watch) {
      img.addEventListener('load', () => {
        if (candidate.id !== previewId || !img.isConnected) return;
        loadedPreviewId = candidate.id;
        controls();
      });
      img.addEventListener('error', () => {
        if (candidate.id !== previewId || !img.isConnected) return;
        loadedPreviewId = null;
        byId('preview-note').textContent = '无法读取候选图片文件，请重新导入。';
        controls();
      });
    }
    img.src = candidate.image_url;
    frame.append(img);
  } else {
    frame.setAttribute('aria-label', '暂无照片');
    frame.setAttribute('role', 'img');
  }
  return frame;
}

function renderPhotos() {
  const own = candidates();
  const preview = own.find((c) => c.id === previewId);
  const accepted = own.find((c) => c.id === acceptedId());
  loadedPreviewId = null;
  byId('preview-sizes').replaceChildren(...[256, 128, 64].map((size) => {
    const figure = element('figure');
    figure.append(photoFrame(preview, size, size === 256), element('figcaption', size + ' × ' + size + ' px'));
    return figure;
  }));
  byId('preview-tag').textContent = preview ? (preview.id === acceptedId() ? '已采用' : '候选照片') : (own.length ? '待选择' : '等待导入');
  byId('preview-note').textContent = preview ? (preview.metadata?.crop_hint || preview.filename || '') : (own.length ? '从下方记录中选择要预览的照片。' : '导入候选照片后，可在这里检查头顶、下颌与五官。');
  byId('accepted-thumb').replaceChildren(photoFrame(accepted, 64));
  byId('accepted-note').textContent = accepted ? (styleNames[accepted.style] + ' · ' + accepted.filename) : '这名球员尚无项目内采用记录。';
  byId('gallery-title').textContent = '候选记录' + (own.length ? '（' + own.length + '）' : '');
  const items = own.map((candidate, index) => {
    const button = element('button');
    button.type = 'button';
    button.setAttribute('aria-pressed', String(candidate.id === previewId));
    button.title = candidate.filename;
    const img = element('img');
    img.alt = '';
    img.src = candidate.image_url;
    button.append(img, element('span', '候选 ' + (index + 1) + ' · ' + (candidate.id === acceptedId() ? '已采用' : styleNames[candidate.style])));
    button.addEventListener('click', () => {
      previewId = candidate.id;
      renderPhotos();
      controls();
      notice();
    });
    return button;
  });
  byId('gallery').replaceChildren(...(items.length ? items.reverse() : [element('p', '暂无候选照片。', 'small muted')]));
}

function setState(result, key) {
  const nextKey = key || result.selected_key;
  const changed = playerKey !== nextKey;
  state = result;
  playerKey = nextKey;
  if (changed) {
    byId('export-result').hidden = true;
    request = null;
    fileRequest = null;
    previewId = acceptedId() || candidates().at(-1)?.id || null;
    byId('reference').checked = false;
    document.querySelector('input[value="studio"]').checked = true;
  }
  renderProfile();
  renderKit();
  renderRequest();
  renderPhotos();
}

function load() {
  return operate(async () => {
    const result = await api('state');
    byId('retry').hidden = true;
    const params = new URLSearchParams(location.search);
    if (params.has('player_key') || params.has('request_id')) {
      const key = params.get('player_key');
      const found = result.requests.find((r) => r.id === params.get('request_id') && r.player_key === key);
      if (found && result.players.some((p) => p.key === key)) {
        setState(result, key);
        selectExistingRequest(found);
        notice('已定位到' + player().name + '的试拍请求。核对风格和编号后，选择对应的生成图片。');
      } else {
        setState(result);
        notice('此试拍链接的球员与请求无法匹配。请核对包内链接和本机后台，再选择图片。', true);
      }
      return;
    }
    setState(result);
    notice();
  }, (err) => {
    byId('retry').hidden = false;
    notice(err.message, true);
  });
}

byId('retry').addEventListener('click', load);
byId('player-select').addEventListener('change', (e) => {
  const key = e.target.value;
  operate(async () => {
    setState(await api('select', {player_key: key}), key);
    notice();
  }, (err) => {
    byId('player-select').value = playerKey;
    notice(err.message, true);
  });
});

function invalidateRequest() {
  request = null;
  fileRequest = null;
  renderRequest();
  controls();
  notice();
}
byId('styles').addEventListener('change', invalidateRequest);
byId('reference').addEventListener('change', invalidateRequest);
function selectExistingRequest(brief) {
  request = brief;
  fileRequest = null;
  if (request) {
    const style = document.querySelector('input[name="style"][value="' + (request.style === 'match' ? 'match' : 'studio') + '"]');
    style.checked = true;
    byId('reference').checked = Boolean(request.reference_id || request.reference_url);
  }
  renderRequest();
  controls();
  notice();
}
byId('import-request').addEventListener('change', (e) => {
  selectExistingRequest(ownRequests().find((r) => r.id === e.target.value) || null);
});
byId('make-prompt').addEventListener('click', () => operate(async () => {
  const key = playerKey;
  const brief = await api('prompt', {player_key: key, style: selectedStyle(), use_reference: byId('reference').checked});
  if (brief.player_key !== key) throw new Error('描述所属球员与当前选择不符，请重新选择球员。');
  state.requests.push(brief);
  request = brief;
  fileRequest = null;
  renderRequest();
  notice('已为' + player().name + '准备' + styleNames[request.style] + '描述。');
}));
byId('copy-prompt').addEventListener('click', () => operate(async () => {
  if (!request) return;
  try {
    await navigator.clipboard.writeText(request.text);
  } catch {
    byId('prompt-text').focus();
    byId('prompt-text').select();
    if (!document.execCommand('copy')) {
      notice('描述已选中，请按 Ctrl+C 复制。');
      return;
    }
  }
  if (missingFace()) return notice('已复制历史描述。参考头像已删除，再次生成请重新准备描述。');
  const parts = [];
  if (request.reference_url || request.references?.some((item) => item.purpose === 'identity')) parts.push('身份参考图');
  if (request.references?.some((item) => item.purpose === 'kit')) parts.push('球衣参考图');
  notice('照片描述已复制。' + (parts.length ? '请同时附上' + parts.join('与') + '。' : '可将其粘贴到 ChatGPT 生成照片。'));
}));

byId('export-brief').addEventListener('click', () => operate(async () => {
  const key = playerKey;
  const draft = needsDraft(player());
  const result = await api('players/export-brief', {player_key: key, draft});
  const note = byId('export-result');
  note.textContent = (draft ? '试拍资料草稿' : '试拍包') + '已保存到 ' + result.directory;
  note.hidden = false;
  setState(await api('state'), key);
  notice('已导出两种照片描述。按包内请求编号选择对应请求后即可导回图片。');
}));

byId('pick-file').addEventListener('click', () => {
  fileRequest = request;
  byId('file-input').value = '';
  byId('file-input').click();
});
function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.substring(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(new Error('读取失败，请确认本机图片文件可访问。'));
    reader.readAsDataURL(file);
  });
}

const kitDialog = byId('kit-dialog');
const kitForm = byId('kit-form');
let kitPlayerKey = null;
function showKitMode() {
  const useGame = kitForm.elements.namedItem('source_mode').value === 'game';
  byId('kit-game-note').hidden = !useGame;
  byId('kit-reference-fields').hidden = useGame;
}
kitForm.querySelectorAll('[name="source_mode"]').forEach((radio) => radio.addEventListener('change', showKitMode));
byId('edit-kit').addEventListener('click', () => {
  const p = player();
  if (!canSetKit(p)) return;
  kitPlayerKey = p.key;
  const kit = kitFor(p, state.team_kits);
  const gameKit = kitFor(p, state.game_kits);
  kitForm.reset();
  kitForm.elements.namedItem('source_mode').value = kit ? 'reference' : 'game';
  byId('kit-game-note').textContent = gameKit ? [gameKit.label, gameKit.description, gameKit.source].filter(Boolean).join(' · ') : missingGameKit;
  showKitMode();
  for (const field of ['label', 'description', 'source']) kitForm.elements.namedItem(field).value = kit?.[field] || '';
  byId('kit-form-team').textContent = [p.game_version, p.save_context, p.club, kitRoleName(p)].join(' · ');
  byId('remove-kit-row').hidden = !(kit?.image_url || kit?.image_path);
  byId('kit-error').textContent = '';
  kitDialog.showModal();
});
byId('close-kit').addEventListener('click', () => kitDialog.close());
kitDialog.addEventListener('cancel', (event) => { if (busy) event.preventDefault(); });
byId('kit-file').addEventListener('change', () => {
  if (byId('kit-file').files.length) byId('remove-kit-image').checked = false;
});
byId('remove-kit-image').addEventListener('change', (event) => {
  if (event.target.checked) byId('kit-file').value = '';
});
kitForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const key = kitPlayerKey;
  const fields = new FormData(kitForm);
  const file = byId('kit-file').files[0];
  const remove = byId('remove-kit-image').checked;
  operate(async () => {
    if (!key || key !== playerKey || !canSetKit(player())) throw new Error('球员或球队已变化，请重新打开球衣设置。');
    const payload = {player_key: key, source_mode: fields.get('source_mode')};
    if (payload.source_mode === 'reference') {
      for (const field of ['label', 'description', 'source']) payload[field] = fields.get(field).trim();
      if (file) {
        if (file.size > 16 * 1024 * 1024) throw new Error('球衣图超过 16 MiB，请先缩小图片。');
        payload.filename = file.name;
        payload.image_base64 = await readBase64(file);
      } else if (remove) {
        payload.remove_image = true;
      }
    }
    setState(await api('team-kit', payload), key);
    kitDialog.close();
    notice('已保存' + player().club + '的球衣。下次生成的定妆照和赛场照描述都会沿用。');
  }, (err) => { byId('kit-error').textContent = err.message; });
});

byId('file-input').addEventListener('change', (event) => {
  const file = event.target.files[0];
  const brief = fileRequest;
  if (!file) return;
  operate(async () => {
    if (!brief || brief !== request || brief.player_key !== playerKey) throw new Error('目标描述已变更。请重新选择图片。');
    if (file.size > 16 * 1024 * 1024) throw new Error('图片超过 16 MiB，请缩小后重新选择。');
    const previousIds = new Set(candidates().map((c) => c.id));
    const content = await readBase64(file);
    const result = await api('import', {request_id: brief.id, filename: file.name, image_base64: content});
    const added = result.candidates.findLast((c) => c.player_key === brief.player_key && c.request_id === brief.id && !previousIds.has(c.id));
    if (!added) throw new Error('未找到与本次描述匹配的新候选，请刷新并核对候选记录。');
    previewId = added.id;
    setState(result, brief.player_key);
    notice('已导入' + player().name + '的候选照片。请确认裁切后采用。');
    byId('preview-section').scrollIntoView({block: 'start'});
  });
});
byId('accept').addEventListener('click', () => operate(async () => {
  const key = playerKey;
  const candidate = candidates().find((c) => c.id === previewId);
  if (!candidate || loadedPreviewId !== candidate.id) throw new Error('请先选中并预览该球员的候选照片。');
  const result = await api('accept', {player_key: key, candidate_id: candidate.id});
  setState(result, key);
  notice('已在项目内采用' + player().name + '的照片。');
}));
byId('cancel-preview').addEventListener('click', () => {
  previewId = null;
  renderPhotos();
  controls();
  notice('已关闭本次预览。照片可从候选记录重新打开。');
});
byId('redesign').addEventListener('click', () => {
  previewId = null;
  invalidateRequest();
  renderPhotos();
  controls();
  notice('请选择风格并生成新的照片描述。');
  byId('make-prompt').focus();
});

const dialog = byId('player-dialog');
const playerForm = byId('player-form');
function openPlayerForm(editing) {
  playerForm.reset();
  const p = editing ? player() : null;
  editingKey = p?.key || null;
  byId('form-title').textContent = editing ? '编辑球员资料' : '录入球员资料';
  byId('form-intro').textContent = p?.source === 'game_read' ? '补充缺失资料或外貌。仅修改的字段标记为人工补充，游戏原始读取记录仍保留；未知项可以留空。' : editing ? '可更新存档日期、年龄与外貌。已有候选和采用记录沿用同一人物身份。' : '资料将标记为「玩家提供」。按存档填写身份信息，其余未知项可留空。';
  const fields = p ? {...p, ...p.appearance, position: p.football_profile?.position, playing_style: p.football_profile?.style} : {};
  for (const input of playerForm.querySelectorAll('input[name]')) {
    const key = input.name;
    input.readOnly = editing && (['game_version', 'save_context', 'player_id'].includes(key) || (p.source === 'game_read' && key === 'name'));
    if (p) input.value = fields[key] ?? '';
  }
  byId('form-error').textContent = '';
  dialog.showModal();
}
byId('add-player').addEventListener('click', () => openPlayerForm(false));
byId('edit-player').addEventListener('click', () => openPlayerForm(true));
byId('close-dialog').addEventListener('click', () => dialog.close());
dialog.addEventListener('cancel', (e) => { if (busy) e.preventDefault(); });
byId('player-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const fields = new FormData(e.currentTarget);
  const value = (key) => fields.get(key)?.trim() || null;
  const current = editingKey ? player() : null;
  const draft = {source: current?.source || 'user_provided', appearance: {...current?.appearance}, football_profile: {...current?.football_profile, position: value('position'), style: value('playing_style')}};
  for (const key of ['name', 'player_id', 'game_version', 'save_context', 'date_of_birth', 'save_date', 'age', 'nationality', 'club']) draft[key] = value(key);
  for (const key of ['skin_colour', 'hair_colour', 'hair_length', 'hair_style', 'height_cm', 'weight_kg', 'body_type', ...Object.keys(appearanceDetails)]) draft.appearance[key] = value(key);
  operate(async () => {
    const result = editingKey ? await api(current.source === 'game_read' ? 'players/supplement' : 'players/update', {player_key: editingKey, player: draft}) : await api('players', {player: draft});
    if (editingKey) {
      request = null;
      fileRequest = null;
    }
    setState(result, editingKey);
    byId('player-form').reset();
    dialog.close();
    notice('已保存' + player().name + '的手工资料。');
  }, (err) => { byId('form-error').textContent = err.message; });
});

load();
