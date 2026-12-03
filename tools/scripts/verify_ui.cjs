// Optional web check. Prepare synthetic cards with python tools/scripts/verify.py --cards-only.
// Requires Node, Playwright and Microsoft Edge. Install Playwright locally or use NODE_PATH.
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');

const root = path.resolve(__dirname, '../../src');
const cards = path.join(root, 'local', 'test_cards');

function serverAddress(server) {
  return new Promise((resolve, reject) => {
    const lines = readline.createInterface({ input: server.stdout });
    const timer = setTimeout(() => reject(new Error('本机测试服务在 15 秒内未就绪。')), 15000);
    server.once('error', reject);
    server.once('exit', (code) => {
      clearTimeout(timer);
      reject(new Error('本机测试服务已退出，状态码 ' + code));
    });
    lines.on('line', (line) => {
      const match = line.match(/127\.0\.0\.1:\d+/);
      if (match) {
        clearTimeout(timer);
        resolve('http://' + match[0]);
      }
    });
  });
}

async function upload(page, image) {
  const pending = page.waitForEvent('filechooser');
  await page.click('#pick-file');
  const chooser = await pending;
  await chooser.setFiles(image);
}

async function checkGameReadSupplement(page, origin, dataDir) {
  const fixture = {
    view_id: 'isolated-ui-profile', game_version: 'FM27', player_id: '91003456',
    name: '资料补充测试球员', save_context: '隔离测试存档',
    profile: { club: '测试队', appearance: { height_cm: 179, hair_colour: '黑色' },
      football_profile: { position: '边锋', attributes: { '速度': '10–12' } } }
  };
  const bound = await page.request.post(origin + '/api/native/context', { data: fixture });
  assert.equal(bound.status(), 200);
  const { player_key: key } = await bound.json();
  await page.reload();
  await page.selectOption('#player-select', key);
  await page.locator('#player-name').filter({ hasText: fixture.name }).waitFor();
  assert.equal(await page.locator('#source-badge').innerText(), '游戏读取');

  const promptResponse = page.waitForResponse(origin + '/api/prompt');
  await page.click('#make-prompt');
  const initialRequest = await (await promptResponse).json();
  assert.equal(initialRequest.player_key, key);
  const before = initialRequest.player_snapshot;
  assert.equal(before.provenance.fields['appearance.hair_colour'].source, 'game_read');
  const imported = page.waitForResponse(origin + '/api/import');
  await upload(page, path.join(cards, '01_demo_a_studio.png'));
  const importedState = await (await imported).json();
  const candidate = importedState.candidates.find((c) => c.player_key === key && c.request_id === initialRequest.id);
  assert.ok(candidate);
  const recordPath = path.join(dataDir, 'candidates', candidate.id, 'record.json');
  const oldRecord = await fs.readFile(recordPath, 'utf8');
  assert.deepEqual(JSON.parse(oldRecord).request.player_snapshot, before);

  await page.click('#edit-player');
  for (const [field, value] of Object.entries({
    name: fixture.name, game_version: fixture.game_version, save_context: fixture.save_context, player_id: fixture.player_id
  })) {
    const input = page.locator('#player-form [name="' + field + '"]');
    assert.equal(await input.inputValue(), value);
    assert.equal(await input.getAttribute('readonly'), '');
  }
  await page.click('.extra-form summary');
  await page.fill('[name=hair_colour]', '深棕色');
  const submitted = page.waitForResponse((res) => res.request().method() === 'POST' &&
    res.url().startsWith(origin + '/api/players/'));
  await page.click('#player-form button[type=submit]');
  const response = await submitted;
  assert.equal(response.url(), origin + '/api/players/supplement');
  assert.equal(response.status(), 200);
  const state = await response.json();
  await page.locator('#facts').filter({ hasText: '深棕色' }).waitFor();
  assert.equal(await page.locator('#source-badge').innerText(), '游戏读取');
  const updated = state.players.find((p) => p.key === key);
  assert.equal(updated.source, 'game_read');
  assert.deepEqual(updated.appearance, { ...before.appearance, hair_colour: '深棕色' });
  assert.deepEqual(updated.football_profile, before.football_profile);
  const changedFields = { ...updated.provenance.fields };
  const originalFields = { ...before.provenance.fields };
  assert.equal(changedFields['appearance.hair_colour'].source, 'user_provided');
  delete changedFields['appearance.hair_colour'];
  delete originalFields['appearance.hair_colour'];
  assert.deepEqual(changedFields, originalFields);
  assert.deepEqual(state.requests.find((r) => r.id === initialRequest.id), initialRequest);
  assert.deepEqual(state.candidates.find((c) => c.id === candidate.id), candidate);
  assert.equal(await fs.readFile(recordPath, 'utf8'), oldRecord);
}

async function checkWorkflow(page, origin, dataDir) {
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.goto(origin);
  await page.locator('#player-name').filter({ hasText: '示例球员 A' }).waitFor();
  assert.equal(await page.locator('#pick-file').isDisabled(), true);
  // Hold the first response until the in-flight controls have actually been checked.
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  await page.route('**/api/prompt', async (route) => { await gate; await route.continue(); }, { times: 1 });
  await page.click('#make-prompt');
  try {
    assert.equal(await page.locator('#player-select').isDisabled(), true);
  } finally {
    release();
  }
  await page.waitForFunction(() => document.querySelector('#prompt-text').value.length > 0);
  await upload(page, path.join(cards, '01_demo_a_studio.png'));
  await page.waitForFunction(() => !document.querySelector('#accept').disabled);
  await page.click('#accept');
  await page.locator('#preview-tag').filter({ hasText: '已采用' }).waitFor();
  const accepted = await page.locator('#accepted-thumb img').getAttribute('src');

  await upload(page, { name: 'invalid.png', mimeType: 'image/png', buffer: Buffer.from('invalid') });
  await page.locator('#status.error').waitFor();
  assert.equal(await page.locator('#gallery button').count(), 1);
  await page.click('#redesign');
  await page.locator('label.style-choice').filter({ hasText: '赛场近景照' }).click();
  await page.check('#reference');
  await page.click('#make-prompt');
  await page.locator('#ref-link').waitFor();
  assert.equal(await page.locator('#ref-link').getAttribute('href'), accepted);
  await upload(page, path.join(cards, '02_demo_a_match.png'));
  await page.waitForFunction(() => !document.querySelector('#accept').disabled);
  await page.click('#cancel-preview');
  assert.equal(await page.locator('#accepted-thumb img').getAttribute('src'), accepted);

  await page.selectOption('#player-select', 'demo-b');
  await page.locator('#player-name').filter({ hasText: '示例球员 B' }).waitFor();
  assert.equal(await page.locator('#gallery button').count(), 0);
  assert.equal(await page.locator('#accepted-thumb img').count(), 0);
  await page.selectOption('#player-select', 'demo-a');
  await page.locator('#player-name').filter({ hasText: '示例球员 A' }).waitFor();
  assert.equal(await page.locator('#gallery button').count(), 2);
  assert.equal(await page.locator('#accepted-thumb img').getAttribute('src'), accepted);

  await page.click('#add-player');
  const record = {
    name: '隔离验证球员', game_version: 'FM26', save_context: '临时测试',
    player_id: '12345678', save_date: '2026-11-30', date_of_birth: '2000-12-01'
  };
  for (const [key, value] of Object.entries(record)) {
    await page.locator('[name="' + key + '"]').fill(value);
  }
  await page.click('#player-form button[type=submit]');
  await page.locator('#player-line').filter({ hasText: '25 岁' }).waitFor();
  await page.click('#edit-player');
  assert.equal(await page.locator('[name=player_id]').getAttribute('readonly'), '');
  await page.fill('[name=save_date]', '2026-12-01');
  await page.click('#player-form button[type=submit]');
  await page.locator('#player-line').filter({ hasText: '26 岁' }).waitFor();
  for (const width of [320, 390, 768, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    const sizes = await page.locator('#preview-sizes .photo-frame').evaluateAll(
      (nodes) => nodes.map((node) => node.getBoundingClientRect().width)
    );
    assert.deepEqual(sizes, [256, 128, 64]);
  }
  await checkGameReadSupplement(page, origin, dataDir);
  assert.deepEqual(errors, []);
}

async function main() {
  const { chromium } = require('playwright');
  await Promise.all(['01_demo_a_studio.png', '02_demo_a_match.png'].map((name) => fs.access(path.join(cards, name))));
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'fm-ui-'));
  const server = spawn('python', ['-B', '-X', 'utf8', '-u', 'run.py', '--dev', '--port', '0', '--data-dir', temp], {
    cwd: root, stdio: ['ignore', 'pipe', 'inherit'], windowsHide: true
  });
  let browser;
  try {
    const origin = await serverAddress(server);
    browser = await chromium.launch({ channel: 'msedge', headless: true });
    const page = await browser.newPage({ viewport: { width: 1280, height: 960 } });
    await checkWorkflow(page, origin, temp);
    await page.selectOption('#player-select', 'demo-a');
    await page.locator('#player-name').filter({ hasText: '示例球员 A' }).waitFor();
    await page.locator('#gallery button').filter({ hasText: '已采用' }).click();
    await page.setViewportSize({ width: 1280, height: 960 });
    const screenshotDir = path.join(root, 'local', 'reports', 'ui');
    await fs.mkdir(screenshotDir, { recursive: true });
    await page.screenshot({ path: path.join(screenshotDir, 'ui-preview.png'), fullPage: true });
    console.log('通过：导入、采用、重设计、旧脸参考、损坏图片、选人隔离、年龄更新、四种窗口宽度、游戏资料人工补充及候选快照保留。');
  } finally {
    if (browser) await browser.close();
    if (server.pid && server.exitCode === null && !server.signalCode) {
      const closed = once(server, 'close');
      server.kill();
      await closed;
    }
    // Only remove the fresh mkdtemp directory made by this invocation.
    if (path.dirname(path.resolve(temp)) === path.resolve(os.tmpdir()) && /^fm-ui-[\w-]+$/.test(path.basename(temp))) {
      await fs.rm(temp, { recursive: true, force: true });
    }
  }
}

main().catch((error) => { console.error(error.message); process.exitCode = 1; });
