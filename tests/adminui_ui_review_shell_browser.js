'use strict';
// The page shell of the server-content panel, as a first-time user on a phone meets it: the question
// before a risky tool ("confirm" of a tool definition), a failed job without a traceback on screen,
// a console that does not bury the form, a list that could not be loaded, touch sizes.
// The server is a fixture; index.html, app.js and style.css are the product files.
const fs = require('fs'), path = require('path'), http = require('http'), os = require('os'), assert = require('assert/strict');
const { spawnSync } = require('child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT = process.env.EVIDENCE_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-ui-shell-'));
fs.mkdirSync(OUT, { recursive: true });

const table = spawnSync(process.env.PYTHON || 'python3', ['-B', '-c',
  'import json; from adminui import i18n; print(json.dumps({"ko": i18n.all_strings("ko"), "ja": i18n.all_strings("ja")}))'],
  { cwd: ROOT, encoding: 'utf8', env: Object.assign({}, process.env, { PYTHONPATH: ROOT, PYTHONDONTWRITEBYTECODE: '1' }) });
assert.equal(table.status, 0, table.stderr);
const STRINGS = JSON.parse(table.stdout);
const ko = (text) => STRINGS.ko[text] || text;

const files = new Map();
for (const name of ['index.html', 'ui/app.js', 'ui/style.css', 'ui/panel-settings.js']) files.set(name, fs.readFileSync(path.join(ROOT, 'adminui/web', name)));

// Fixture texts that no real tool uses, so that no translation of the panel replaces them.
const CONFIRM = { title: 'Run the fixture tool?', text: 'Fixture line one.\nFixture line two.', button: 'Run fixture' };
const tools = [
  { id: 'risky', label: 'Risky tool', description: 'Fixture', confirm: CONFIRM,
    fields: [{ name: 'stop', label: 'Stop the server first', type: 'checkbox', default: true }] },
  { id: 'plain', label: 'Plain tool', description: 'Fixture', fields: [
    { name: 'a', label: 'First option', type: 'checkbox', default: true },
    { name: 'b', label: 'Second option', type: 'checkbox', default: false },
    { name: 'c', label: 'Third option', type: 'checkbox', default: false },
    { name: 'd', label: 'Fourth option', type: 'checkbox', default: false },
    { name: 'e', label: 'Fifth option', type: 'checkbox', default: false },
    { name: 'f', label: 'Sixth option', type: 'checkbox', default: false },
    { name: 'g', label: 'Seventh option', type: 'checkbox', default: false },
    { name: 'h', label: 'Eighth option', type: 'checkbox', default: false }] },
  { id: 'broken_list', label: 'Broken list', description: 'Fixture', fields: [
    { name: 'costume', label: 'Costume', type: 'dynamic_select', required: true }] },
  { id: 'restore', label: 'Restore', description: 'Fixture', fields: [
    { name: 'backup', label: 'Backup to restore', type: 'dynamic_select', required: true }] },
  { id: 'rows', label: 'Rows', description: 'Fixture', fields: [
    { name: 'unit', label: 'Songs', type: 'dynamic_select', choices: 'rows', search: 'Find a song' }] },
  { id: 'files', label: 'Files', description: 'Fixture', fields: [
    { name: 'addon', label: 'File', type: 'dynamic_select', multi: true,
      file_add: { extensions: ['zip'], max_files: 8, max_bytes: 1048576, max_total_bytes: 8388608 } }] },
];
const INDEX_ERROR = 'The bundled official costume CDN index is missing. Update the app before restoring costumes.';

const seen = { i18n: [], run: [], options: {}, uploads: 0 };
const jobs = new Map();
let nextJob = 0, backups = ['2026-12-01', '2026-12-02'], releaseUpload = null;
const json = (res, value) => { res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(value)); };
const body = (req) => new Promise((resolve) => { const parts = []; req.on('data', (part) => parts.push(part)); req.on('end', () => resolve(Buffer.concat(parts))); });
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://fixture.invalid'), lang = url.searchParams.get('lang') || 'en';
  if (url.pathname === '/api/i18n') {
    seen.i18n.push(lang);
    return json(res, { lang, strings: STRINGS[lang] || {}, languages: [['en', 'English'], ['ko', '한국어'], ['ja', '日本語']] });
  }
  if (url.pathname === '/api/tools') return json(res, { tools });
  if (url.pathname.startsWith('/api/options/')) {
    const id = url.pathname.split('/')[3];
    seen.options[id] = (seen.options[id] || 0) + 1;
    if (id === 'broken_list') return json(res, { options: [], error: INDEX_ERROR });
    if (id === 'restore') return json(res, { options: backups.map((value) => ({ value, label: value })) });
    if (id === 'rows') return json(res, { options: [{ value: 'st001', label: 'st001 · School gym' }, { value: 'st002', label: 'st002 · Rooftop' }] });
    return json(res, { options: [] });
  }
  if (url.pathname.endsWith('/batch')) { await body(req); return json(res, { token: 'a'.repeat(32) }); }
  if (url.pathname.startsWith('/api/addon-files/')) {
    await body(req);
    seen.uploads += 1;
    await new Promise((resolve) => { releaseUpload = resolve; });
    const name = url.searchParams.get('name');
    return json(res, { file: { value: 'stored-' + name, label: name } });
  }
  if (url.pathname.startsWith('/api/run/')) {
    const params = JSON.parse((await body(req)).toString('utf8') || '{}'), id = String(++nextJob);
    seen.run.push({ tool: url.pathname.split('/')[3], params });
    jobs.set(id, { stream: null });
    return json(res, { job_id: id });
  }
  if (/^\/api\/jobs\/\d+\/events$/.test(url.pathname)) {
    const job = jobs.get(url.pathname.split('/')[3]);
    res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' });
    res.write(': connected\n\n');
    job.stream = res;
    req.on('close', () => { job.stream = null; });
    return;
  }
  const name = url.pathname === '/' ? 'index.html' : url.pathname.replace(/^\//, '');
  if (files.has(name)) {
    res.setHeader('Content-Type', name.endsWith('.js') ? 'text/javascript' : name.endsWith('.css') ? 'text/css' : 'text/html');
    return res.end(files.get(name));
  }
  res.writeHead(404); res.end();
});

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(check, what) {
  const end = Date.now() + 5000;
  while (!(await check())) { assert.ok(Date.now() < end, 'timed out: ' + what); await sleep(10); }
}
const emit = (job, event) => { assert.ok(job.stream, 'job stream is open'); job.stream.write('data: ' + JSON.stringify(event) + '\n\n'); };
const checks = [];
const passed = (name) => checks.push(name);

(async () => {
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const base = 'http://127.0.0.1:' + server.address().port;
  const browser = await chromium.launch({
    ...(process.env.CHROMIUM_EXECUTABLE ? { executablePath: process.env.CHROMIUM_EXECUTABLE }
      : fs.existsSync('/usr/bin/chromium') ? { executablePath: '/usr/bin/chromium' } : {}),
    headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  const errors = [];
  try {
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 1, locale: 'ko-KR' });
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('dialog', (dialog) => { errors.push('native dialog: ' + dialog.message()); dialog.dismiss(); });
    const run = '#tool-form button[type="submit"]';
    const startedJob = async (before) => { await until(() => nextJob === before + 1, 'a job starts'); const job = jobs.get(String(nextJob)); await until(() => !!job.stream, 'the job stream opens'); return job; };
    const box = (selector) => page.locator(selector).first().evaluate((node) => { const r = node.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, width: r.width, height: r.height }; });

    // --- the language in the address is used for this visit and not stored
    await page.goto(base + '/?lang=ko');
    await page.locator('[data-id="risky"]').waitFor();
    assert.equal(seen.i18n[0], 'ko');
    assert.equal(await page.evaluate(() => localStorage.getItem('sifas_lang')), null);
    passed('lang-in-address');

    // --- one name for the screen, and named controls
    assert.equal(await page.locator('header h1').textContent(), 'Elichika · 서버 콘텐츠');
    assert.equal(await page.title(), 'Elichika · 서버 콘텐츠');
    assert.equal(await page.locator('#console-close').getAttribute('aria-label'), '닫기');
    assert.equal(await page.locator('#lang-select').getAttribute('aria-label'), '언어');
    const hint = await page.locator('#tool-panel .hint').textContent();
    assert.ok(hint.startsWith('목록에서 할 일을 고르세요.') && !hint.includes('왼쪽'), hint);
    passed('heading-and-names');

    // Make the list taller than the viewport. Check visibility before
    // clicking so Playwright cannot hide a layout bug by scrolling the button.
    await page.evaluate(() => {
      const list = document.getElementById('tool-list');
      for (let i = 0; i < 24; i++) {
        const item = document.createElement('button');
        item.dataset.id = ['costume_clone', 'clone_delete', 'costume_delete'][i] || 'extra-' + i;
        item.textContent = 'Extra tool ' + i;
        list.appendChild(item);
      }
    });
    await page.locator('#tools-panel-settings').click();
    const settings = page.locator('#tools-panel-settings-dialog[open]');
    await settings.waitFor();
    for (const id of ['costume_clone', 'clone_delete', 'costume_delete']) {
      assert.equal(await settings.locator('[data-panel-id="' + id + '"] input').isChecked(), id === 'costume_delete');
    }
    const clone = settings.locator('[data-panel-id="costume_clone"] input');
    await clone.check();
    assert.equal(await page.locator('#tool-list [data-id="costume_clone"]').isVisible(), true);
    await settings.locator('.panel-settings-actions button').first().click();
    assert.equal(await clone.isChecked(), false);
    for (const fraction of [0, 0.5, 1]) {
      const metrics = await settings.evaluate((dialog, at) => {
        const range = dialog.scrollHeight - dialog.clientHeight;
        dialog.scrollTop = at * range;
        const rect = dialog.querySelector('.panel-settings-actions button:last-child').getBoundingClientRect();
        const bounds = dialog.getBoundingClientRect();
        return { range, visible: rect.top >= Math.max(0, bounds.top) &&
          rect.top < bounds.top + 106 && rect.bottom <= Math.min(innerHeight, bounds.bottom) + 1, top: rect.top, bottom: rect.bottom };
      }, fraction);
      assert.ok(metrics.range > 0 && metrics.visible, JSON.stringify(metrics));
    }
    await settings.locator('.panel-settings-actions button').last().click();
    await settings.waitFor({state: 'hidden'});
    await page.locator('#tool-list :is([data-id^="extra-"],[data-id="costume_clone"],[data-id="clone_delete"],[data-id="costume_delete"])').evaluateAll(nodes => nodes.forEach(node => node.remove()));
    passed('panel-close-stays-visible');

    // --- "confirm": the panel's own question first; the tool runs only after the red button
    await page.locator('[data-id="risky"]').click();
    await page.locator(run).click();
    const dialog = page.locator('dialog.tool-confirm');
    await dialog.waitFor();
    assert.equal(await dialog.locator('h3').textContent(), CONFIRM.title);
    assert.deepEqual(await dialog.locator('p').allTextContents(), CONFIRM.text.split('\n'));
    assert.equal(await page.evaluate(() => document.activeElement.textContent), ko('Cancel'));
    const accept = dialog.locator('button.danger');
    assert.equal(await accept.textContent(), CONFIRM.button);
    for (const button of [await box('dialog.tool-confirm button.danger'), await box('dialog.tool-confirm button:not(.danger)')]) assert.ok(button.height >= 44, 'question buttons are 44px high');
    const fits = await dialog.evaluate((node) => { const r = node.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight; });
    assert.ok(fits, 'the question fits a 390px phone');
    await page.screenshot({ path: path.join(OUT, 'confirm-phone.png') });
    await dialog.locator('button:not(.danger)').click();
    await dialog.waitFor({ state: 'detached' });
    await sleep(100);
    assert.equal(seen.run.length, 0, 'Cancel runs nothing');
    await page.locator(run).click();
    await dialog.waitFor();
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'detached' });
    await sleep(100);
    assert.equal(seen.run.length, 0, 'Escape runs nothing');
    assert.ok(await page.locator('#console').evaluate((node) => node.classList.contains('hidden')), 'no console before the answer');
    await page.locator(run).click();
    await dialog.waitFor();
    await accept.click();
    let job = await startedJob(0);
    assert.deepEqual(seen.run, [{ tool: 'risky', params: { stop: true } }]);
    emit(job, { type: 'done', status: 'done', summary: 'Restored.' });
    await until(() => page.locator('#cancel-btn').evaluate((node) => node.disabled), 'the job ends');
    passed('confirm-modal');

    // A web view without <dialog>.showModal still asks, and can still run the tool.
    await page.evaluate(() => { window.__showModal = HTMLDialogElement.prototype.showModal; HTMLDialogElement.prototype.showModal = undefined; });
    await page.locator(run).click();
    await page.locator('.tool-confirm-backdrop').waitFor();
    assert.ok(await dialog.isVisible());
    await page.locator('.tool-confirm-backdrop').click({ position: { x: 5, y: 5 } });
    await dialog.waitFor({ state: 'detached' });
    await sleep(100);
    assert.equal(seen.run.length, 1, 'a tap beside the question runs nothing');
    await page.locator(run).click();
    await dialog.locator('button.danger').click();
    job = await startedJob(1);
    emit(job, { type: 'done', status: 'done', summary: 'Restored.' });
    await until(() => page.locator('#cancel-btn').evaluate((node) => node.disabled), 'the job ends');
    await page.evaluate(() => { HTMLDialogElement.prototype.showModal = window.__showModal; });
    passed('confirm-without-dialog-element');

    // --- a tool without "confirm" runs at once; a finished job leaves no greyed Cancel and no empty bar
    await page.locator('[data-id="plain"]').click();
    await page.locator(run).click();
    job = await startedJob(2);
    assert.equal(await page.locator('dialog:not(#tools-panel-settings-dialog), dialog[open]').count(), 0);
    assert.equal(await page.locator('#progress-text').textContent(), '');
    assert.ok(await page.locator('#cancel-btn').isVisible(), 'Cancel is offered while the job runs');
    for (let i = 0; i < 30; i++) emit(job, { type: 'log', line: '[+  0.' + (i % 10) + 's] step ' + i });
    emit(job, { type: 'done', status: 'done', summary: 'All done.' });
    await until(() => page.locator('#cancel-btn').evaluate((node) => node.disabled && node.hidden), 'Cancel is put away');
    assert.deepEqual(await page.locator('#progress').evaluate((node) => [node.value, node.max]), [1, 1]);
    passed('finished-console');

    // --- the open console leaves the whole form reachable by scrolling
    assert.ok(await page.evaluate(() => document.body.classList.contains('console-open')));
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await sleep(50);
    const consoleBox = await box('#console'), runBox = await box(run);
    assert.ok(consoleBox.height > 200, 'the fixture console is tall enough to cover a form');
    assert.ok(runBox.bottom <= consoleBox.top + 1, 'run button ' + runBox.bottom + ' is above the console ' + consoleBox.top);
    for (const [name, selector] of [['close', '#console-close'], ['checkbox row', '.field.checkbox label']]) {
      const target = await box(selector);
      assert.ok(target.width >= 44 && target.height >= 44, name + ' is 44px: ' + JSON.stringify(target));
    }
    await page.screenshot({ path: path.join(OUT, 'console-phone.png') });
    // ✕ puts the console away, gives the room back and leaves a way to read the result again
    await page.locator('#console-close').click();
    assert.ok(!(await page.evaluate(() => document.body.classList.contains('console-open'))));
    const reopen = page.locator('#tool-panel > #closed-log');
    assert.equal(await reopen.textContent(), ko('Show log'));
    assert.equal(await reopen.getAttribute('type'), 'button');
    assert.ok((await box('#closed-log')).height >= 44);
    await reopen.click();
    assert.ok(await page.locator('#console').isVisible());
    assert.ok((await page.locator('#log').textContent()).includes('All done.'));
    assert.equal(await page.locator('#closed-log').count(), 0);
    passed('console-room-and-reopen');

    // --- a failed job: one plain line and the message once; the traceback is folded away
    const trace = 'Traceback (most recent call last):\n  File "/data/app/adminui/tools/reset.py", line 368, in run\n    raise KeyError("x")\nKeyError: \'x\'\n';
    await page.locator(run).click();
    job = await startedJob(3);
    emit(job, { type: 'log', line: '[+  0.1s] working' });
    emit(job, { type: 'log', line: ko('This did not finish. The reason is on the next line.') });
    emit(job, { type: 'log', line: 'ERROR: the file is not a costume' });
    emit(job, { type: 'log', line: ko('Technical details (send these when you ask for help):') + '\n' + trace, detail: true });
    emit(job, { type: 'log', line: trace });  // an older server sends it bare
    emit(job, { type: 'done', status: 'error', summary: 'the file is not a costume' });
    await until(() => page.locator('#cancel-btn').evaluate((node) => node.disabled), 'the failed job ends');
    const logText = await page.locator('#log').textContent();
    assert.ok(!logText.includes('Traceback') && !logText.includes('File "'), logText);
    assert.equal(logText.split('the file is not a costume').length - 1, 1, 'the message is shown once: ' + logText);
    assert.ok(logText.includes('작업을 끝내지 못했습니다.'), logText);
    const detail = page.locator('#console > #log + #log-detail');
    assert.equal(await detail.count(), 1);
    assert.equal(await detail.evaluate((node) => node.open), false);
    assert.equal(await detail.locator('summary').textContent(), '기술 정보 보기');
    assert.ok(!(await detail.locator('pre').isVisible()));
    assert.equal((await detail.locator('pre').textContent()).split('Traceback (most recent call last):').length - 1, 2);
    assert.ok((await page.locator('#console-title').textContent()).endsWith(ko('error ✗')));
    await page.screenshot({ path: path.join(OUT, 'failed-job-phone.png') });
    await detail.locator('summary').click();
    assert.ok(await detail.locator('pre').isVisible());
    const consoleOpen = await box('#console');
    assert.ok(consoleOpen.top >= 844 * 0.44, 'the console stays within its share of the screen: ' + consoleOpen.top);
    // the next job starts with a clean console
    await page.locator(run).click();
    job = await startedJob(4);
    assert.equal(await page.locator('#log-detail').count(), 0);
    emit(job, { type: 'done', status: 'error', summary: 'Something else' });
    await until(() => page.locator('#cancel-btn').evaluate((node) => node.disabled), 'the job ends');
    assert.ok((await page.locator('#log').textContent()).includes('Something else'));
    await page.locator('#console-close').click();
    passed('failed-job-without-traceback');

    // --- a list that could not be loaded says so under the field, in Korean, with a way to try again
    await page.locator('[data-id="broken_list"]').click();
    const problem = page.locator('#tool-form .options-error');
    await problem.waitFor();
    const options = await page.locator('#f_costume option').allTextContents();
    assert.ok(options.every((text) => !/error/i.test(text)), options.join(' | '));
    assert.equal(await problem.locator('span').textContent(), '목록을 불러오지 못했습니다: ' + STRINGS.ko[INDEX_ERROR]);
    assert.ok(STRINGS.ko[INDEX_ERROR] && STRINGS.ja[INDEX_ERROR]);
    assert.equal(await problem.getAttribute('role'), 'status');
    const again = seen.options.broken_list;
    assert.ok((await box('#tool-form .options-error button')).height >= 44);
    await problem.locator('button').click();
    await until(() => seen.options.broken_list === again + 1, 'Try again asks for the list');
    await problem.waitFor();
    assert.equal(await page.locator('#tool-form .options-error').count(), 1);
    const refresh = page.locator('#tool-form .dyn-row button');
    assert.equal(await refresh.getAttribute('aria-label'), ko('Load options'));
    assert.ok((await box('#tool-form .dyn-row button')).width >= 44, '↻ is 44px wide');
    await page.screenshot({ path: path.join(OUT, 'list-error-phone.png') });
    passed('list-error');

    // --- after a restore the list shows the backup the restore itself made
    await page.locator('[data-id="restore"]').click();
    await until(() => page.locator('#f_backup option').count().then((count) => count === 2), 'the backups load');
    await page.locator('#f_backup').selectOption('2026-12-02');
    const asked = seen.options.restore;
    await page.locator(run).click();
    job = await startedJob(5);
    backups = ['2026-12-01', '2026-12-02', '2026-12-23_pre_restore'];
    emit(job, { type: 'done', status: 'done', summary: 'Restored.' });
    await until(() => page.locator('#f_backup option').count().then((count) => count === 3), 'the new backup is listed');
    assert.equal(seen.options.restore, asked + 1);
    assert.equal(await page.locator('#f_backup').inputValue(), '2026-12-02');
    await page.locator('#console-close').click();
    passed('restore-list-reloaded');

    // --- a search that matches nothing says so
    await page.locator('[data-id="rows"]').click();
    await until(() => page.locator('#f_unit_choices .choice').count().then((count) => count === 2), 'the rows load');
    assert.equal(await page.locator('#f_unit_choices .choice-none').count(), 0);
    await page.locator('#f_unit_search').fill('zzzz');
    const none = page.locator('#f_unit_choices .choice-none');
    await none.waitFor();
    assert.equal(await none.textContent(), '맞는 항목이 없습니다.');
    assert.equal(await page.locator('#f_unit_choices .choice').count(), 2);
    await page.locator('#f_unit_search').fill('gym');
    assert.ok(!(await none.isVisible()));
    assert.equal(await page.locator('#f_unit_choices .choice:not([hidden])').count(), 1);
    passed('search-without-match');

    // --- adding files tells which file is on its way
    await page.locator('[data-id="files"]').click();
    const add = page.locator('[data-addon-files-add="addon"]');
    await add.waitFor();
    await until(() => add.evaluate((node) => !node.disabled), 'the picker is ready');
    assert.ok((await box('[data-addon-files-add="addon"]')).height >= 44, 'Add files is 44px high');
    await page.locator('[data-addon-file-input="addon"]').setInputFiles([
      { name: 'first.zip', mimeType: 'application/zip', buffer: Buffer.from('one') },
      { name: 'second.zip', mimeType: 'application/zip', buffer: Buffer.from('two') }]);
    await until(() => seen.uploads === 1, 'the first file is sent');
    const adding = page.locator('#tool-form .field [role="status"]').first();
    assert.equal(await adding.textContent(), '파일을 추가하는 중… (1/2) first.zip');
    assert.ok(await page.locator('#tool-form progress.addon-file-progress').isVisible());
    releaseUpload();
    await until(() => seen.uploads === 2, 'the second file is sent');
    assert.equal(await adding.textContent(), '파일을 추가하는 중… (2/2) second.zip');
    releaseUpload();
    await until(() => page.locator('#tool-form .addon-file-list .multi-rm').count().then((count) => count === 2), 'both files are listed');
    assert.ok(!(await page.locator('#tool-form progress.addon-file-progress').isVisible()));
    const remove = await box('#tool-form .multi-rm');
    assert.ok(remove.width >= 44 && remove.height >= 44, 'the remove button is 44px');
    passed('upload-progress');

    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 390, 'no sideways scrolling on a phone');
    assert.deepEqual(errors, []);
    console.log(JSON.stringify({ status: 'PASS_UI_REVIEW_SHELL', checks }));
  } finally {
    await browser.close();
    for (const job of jobs.values()) if (job.stream) job.stream.end();
    if (releaseUpload) releaseUpload();
    await new Promise((resolve) => server.close(resolve));
  }
})().catch((error) => { console.error(error); console.error(JSON.stringify({ status: 'FAILED', checks })); process.exitCode = 1; });
