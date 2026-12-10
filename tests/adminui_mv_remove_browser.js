/* Real Chromium test of the Server content "Remove MV" panel (adminui/web/ui/mv-remove.js).
 *
 * The real index/CSS/app/panel and the Korean translation table are served over localhost; only the
 * tool list, the installed-MV options and the job events are fixtures. The panel must review first,
 * show what is removed and kept, ask in an in-page dialog, send the reviewed token only after Remove,
 * and never offer removal for a blocked review or a changed selection. Leaving the panel while its job
 * runs (another tool, another language) must not leave the whole tab busy. No game database is touched.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE = process.env.EVIDENCE_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-mv-remove-ui-'));
fs.mkdirSync(EVIDENCE, { recursive: true });
const staticFiles = { '/': 'adminui/web/index.html', '/ui/app.js': 'adminui/web/ui/app.js', '/ui/style.css': 'adminui/web/ui/style.css',
  '/ui/mv-remove.js': 'adminui/web/ui/mv-remove.js' };
const files = new Map(Object.values(staticFiles).map(name => [name, fs.readFileSync(path.join(ROOT, name))]));
const translations = spawnSync(process.env.PYTHON || 'python3', ['-c',
  'import json; from adminui import i18n; print(json.dumps(i18n.all_strings("ko"), ensure_ascii=False))'],
{ cwd: ROOT, encoding: 'utf8' });
assert.equal(translations.status, 0, translations.stderr);
const strings = JSON.parse(translations.stdout);
const T = text => strings[text] || text;
const report = { status: 'RUNNING', cases: [], errors: [] };
const jobs = new Map(), requests = [];
let nextJob = 0, optionRequests = 0;
let installed = [
  { value: 'pack:93000', kind: 'pack', label: 'Nico 0540 · 93000 · R28.sifasmv · ' + T('installed from an MV file') },
  { value: 'pack:93004', kind: 'pack', label: 'Daring!! · 93004 · SIFAC-0510-Daring-R17.sifasmv · ' + T('installed from an MV file') },
  { value: 'studio:gl:93010', kind: 'studio', label: 'My MV · GL 93010 · ' + T('made in MV Studio') },
];
const TOKEN = 'c'.repeat(64);
const view = {
  title: 'Daring!!', liveId: 93004, region: 'gl', kind: 'pack', source: 'record', packFile: null,
  rows: { masterdata: { m_live: 1, m_live_difficulty: 3 }, asset_a_en: { live_timeline: 2, m_asset_pack: 9 } },
  files: ['assets/stages/93004301.json', 'native-stage-review/9300401/abc.json'],
  packs: { move: ['mvstudio_0123456789abcdef_0123456789ab'], kept: ['mvstudio_fedcba9876543210_ba9876543210'], unclaimed: [] },
  users: { u_live_difficulty: 1, u_suit: 1 },
  costumes: [{ table: 'u_member', from: 1000930041, to: 400063008, count: 1, fromName: 'Daring!! 衣装', toName: '虹ヶ咲学園制服' },
    { table: 'u_last_play_live_difficulty_deck', from: 1000930041, to: 400063008, count: 2 }],
  kept: ['stage:1900093004', 'suit:1000930042'], library: ['stage:1900093004'], versions: 2,
  rowKeys: { masterdata: { m_live: ['93004'], m_live_difficulty: ['93004301', '93004302', '93004303'] },
    asset_a_en: { m_asset_pack: ['mvstudio_0123456789abcdef_0123456789ab'] } },
};
const body = req => new Promise((resolve, reject) => {
  let value = '';
  req.on('data', part => { value += part; });
  req.on('end', () => { try { resolve(JSON.parse(value || '{}')); } catch (error) { reject(error); } });
});
const json = (res, value) => { res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)); };
const tools = () => [{ id: 'remove_mv_song', label: T('Remove MV'), run_label: T('Review removal'),
  description: T('Remove an installed MV and everything its installation added. Original game songs are not changed. A backup is kept.'),
  fields: [{ name: 'installation', label: T('Installed MV'), type: 'dynamic_select', required: true }] },
{ id: 'other_tool', label: 'Other tool', description: 'A plain tool', fields: [{ name: 'choice', label: 'Choice', type: 'select', options: ['a', 'b'], default: 'a' }] }];
const server = http.createServer(async (req, res) => {
  try {
    const url = new URL(req.url, 'http://fixture.invalid');
    if (staticFiles[url.pathname]) {
      res.writeHead(200, { 'Content-Type': url.pathname.endsWith('.js') ? 'text/javascript' : url.pathname.endsWith('.css') ? 'text/css' : 'text/html' });
      res.end(files.get(staticFiles[url.pathname]));
    } else if (url.pathname === '/api/i18n') json(res, { lang: 'ko', languages: [['ko', '한국어'], ['en', 'English']], strings });
    else if (url.pathname === '/api/tools') json(res, { tools: tools() });
    else if (url.pathname === '/api/options/remove_mv_song') { optionRequests += 1; json(res, { options: installed }); }
    else if (url.pathname.startsWith('/api/options/')) json(res, { options: [] });
    else if (req.method === 'POST' && url.pathname.startsWith('/api/run/')) {
      const params = await body(req), id = String(++nextJob);
      const item = { id, tool: url.pathname.split('/').at(-1), lang: url.searchParams.get('lang'), params, stream: null };
      requests.push(item); jobs.set(id, item); json(res, { job_id: id });
    } else if (/^\/api\/jobs\/\d+\/events$/.test(url.pathname)) {
      const job = jobs.get(url.pathname.split('/')[3]);
      res.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache', Connection: 'keep-alive' });
      res.write(': fixture connected\n\n'); job.stream = res;
      req.on('close', () => { if (job.stream === res) job.stream = null; });
    } else { res.writeHead(404); res.end(); }
  } catch (error) { res.writeHead(500); res.end(String(error)); }
});
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate, message) {
  const deadline = Date.now() + 5000;
  while (!predicate()) { assert.ok(Date.now() < deadline, message); await pause(10); }
}
function emit(job, event) { assert.ok(job.stream, 'SSE is connected'); job.stream.write('data: ' + JSON.stringify(event) + '\n\n'); }
async function job(page, click) {
  const before = requests.length;
  await click();
  await until(() => requests.length === before + 1, 'One explicit job request is sent');
  const item = requests.at(-1); await until(() => !!item.stream, 'SSE connects');
  return item;
}
function reviewed(item, blocked = [], summary = view) {
  emit(item, { type: 'log', line: '[+  0.1s] ' + JSON.stringify({ event: 'mv-remove-review', action_performed: false,
    installation: item.params.installation, kind: summary.kind, region: 'gl', live_id: summary.liveId, review_token: TOKEN, summary, blocked }) });
  emit(item, { type: 'done', status: 'done', summary: blocked.length ? T('Removal blocked: ') + blocked.join(' ') : T('Review complete. Nothing has been removed yet.') });
}
async function newPage(browser, viewport) {
  const context = await browser.newContext({ viewport });
  await context.addInitScript(() => localStorage.setItem('sifas_lang', 'ko'));
  const page = await context.newPage();
  page.on('pageerror', error => report.errors.push(String(error)));
  await page.goto('http://127.0.0.1:' + server.address().port);
  await page.locator('#tool-list button[data-id="remove_mv_song"]').click();
  await page.locator('#mv-remove-installation option').first().waitFor({ state: 'attached' });
  return { context, page };
}
async function test(name, callback) { await callback(); report.cases.push({ name, status: 'PASS' }); }

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const executablePath = process.env.CHROMIUM_EXECUTABLE || (fs.existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined);
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    await test('review-then-confirm-removes-with-the-reviewed-token', async () => {
      const { context, page } = await newPage(browser, { width: 1280, height: 900 });
      assert.deepEqual(await page.locator('#mv-remove-installation option').allTextContents(), installed.map(item => item.label));
      await page.selectOption('#mv-remove-installation', 'pack:93004');
      const review = await job(page, () => page.locator('#mv-remove-review').click());
      assert.equal(review.tool, 'remove_mv_song');
      assert.equal(review.lang, 'ko');
      assert.deepEqual(review.params, { installation: 'pack:93004', action: 'preview' });
      reviewed(review);
      const details = page.locator('#mv-remove-details');
      await page.locator('#mv-remove-confirm').waitFor();
      const text = await details.textContent();
      for (const expected of [T('What is removed'), T('Game data'), 'masterdata: m_live 1, m_live_difficulty 3',
        'assets/stages/93004301.json', 'static/mvstudio_0123456789abcdef_0123456789ab', T('Player data'), 'u_suit 1',
        T('Costume changes'), T("Member's own costume") + ': Daring!! 衣装 → 虹ヶ咲学園制服 (1)',
        T('Last played decks of other songs') + ': 1000930041 → 400063008 (2)',
        T('What is kept'), T('Kept because another MV uses it.'), 'suit:1000930042', 'static/mvstudio_fedcba9876543210_ba9876543210',
        T('SIFAC stage library files are shared, so they are not removed.'), T('Removed rows'),
        T('The game data and player data are backed up first. Nothing else is changed.')]) {
        assert.ok(text.includes(expected), 'the review shows: ' + expected);
      }
      // Which rows go is listed by key, folded away under the counts.
      assert.equal(await page.locator('.mv-remove-keys').getAttribute('open'), null);
      await page.locator('.mv-remove-keys summary').click();
      const keys = await page.locator('.mv-remove-keys').textContent();
      assert.ok(keys.includes('masterdata · m_live_difficulty: 93004301, 93004302, 93004303'), keys);
      assert.ok(keys.includes('asset_a_en · m_asset_pack: mvstudio_0123456789abcdef_0123456789ab'), keys);
      // The library stage is listed once, under the library, not as "another MV uses it".
      assert.equal(text.split('stage:1900093004').length - 1, 1);
      assert.equal(await page.locator('#mv-remove-confirm').isDisabled(), false);
      await page.screenshot({ path: path.join(EVIDENCE, 'mv-remove-review-ko-wide.png'), fullPage: true });

      // Cancel sends nothing.
      await page.locator('#mv-remove-confirm').click();
      const dialog = page.locator('#mv-remove-dialog');
      await dialog.waitFor();
      assert.equal((await dialog.locator('p').textContent()), T('Remove “{title}”? A backup is kept, so you can restore it later.').replace('{title}', 'Daring!!'));
      assert.equal(await page.evaluate(() => document.activeElement.id), 'mv-remove-dialog-cancel', 'Cancel has the focus');
      assert.equal(await page.locator('#mv-remove-dialog-remove').textContent(), T('Remove this MV'));
      await page.locator('#mv-remove-dialog-cancel').click();
      await pause(100);
      assert.equal(await page.locator('#mv-remove-dialog').count(), 0);
      assert.equal(requests.length, 1, 'Cancel sends nothing');

      // Remove sends the reviewed token for the reviewed MV.
      await page.locator('#mv-remove-confirm').click();
      const before = optionRequests;
      const removal = await job(page, () => page.locator('#mv-remove-dialog-remove').click());
      assert.deepEqual(removal.params, { installation: 'pack:93004', action: 'remove', review_token: TOKEN });
      installed = installed.filter(item => item.value !== 'pack:93004');
      emit(removal, { type: 'log', line: '[+  9.0s] ' + JSON.stringify({ event: 'mv-remove-complete', status: 'removed', action_performed: true,
        installation: 'pack:93004', kind: 'pack', region: 'gl', live_id: 93004, backup: '/backup_db/2026-12-10_00-00-00_mv-studio-packremove-93004',
        freed_bytes: 86400000, moved_packs: 9, warnings: [], restart_required: true }) });
      emit(removal, { type: 'done', status: 'done', summary: T('MV removed. Restart the server, then reconnect the game.') });
      await page.locator('#mv-remove-result').waitFor();
      const result = await page.locator('#mv-remove-result').textContent();
      assert.ok(result.includes(T('MV removed. Restart the server, then reconnect the game.')));
      assert.ok(result.includes(T('Backup: ') + '/backup_db/2026-12-10_00-00-00_mv-studio-packremove-93004'));
      assert.ok(result.includes(T('Space freed: ') + '82.4 MB'));
      await until(() => optionRequests > before, 'the list is loaded again');
      await page.waitForFunction(() => document.querySelectorAll('#mv-remove-installation option').length === 2);
      assert.equal(await page.locator('#mv-remove-confirm').count(), 0, 'a new removal needs a new review');
      await context.close();
    });
    await test('a-blocked-review-cannot-be-confirmed', async () => {
      const { context, page } = await newPage(browser, { width: 390, height: 844 });
      const before = requests.length;
      const review = await job(page, () => page.locator('#mv-remove-review').click());
      // A long review (many files) is shown whole on a phone; no list scrolls inside a small box.
      const files = Array.from({ length: 40 }, (_, index) => 'assets/stages/93004301-' + index + '.json');
      reviewed(review, [T('A live in progress uses this song. Finish the live in the game, then try again.')], { ...view, files });
      await page.locator('#mv-remove-confirm').waitFor();
      assert.equal(await page.locator('#mv-remove-confirm').isDisabled(), true);
      assert.ok((await page.locator('.mv-remove-blocked').textContent()).includes(T('A live in progress uses this song. Finish the live in the game, then try again.')));
      await page.screenshot({ path: path.join(EVIDENCE, 'mv-remove-blocked-ko-phone.png'), fullPage: true });
      const box = await page.locator('#mv-remove-details').boundingBox();
      assert.ok(box.x >= 0 && box.x + box.width <= 390, 'the review fits a phone');
      for (const list of await page.locator('.mv-remove-review ul').all()) {
        const clipped = await list.evaluate(element => element.scrollHeight > element.clientHeight + 1 || element.scrollWidth > element.clientWidth + 1);
        assert.equal(clipped, false, 'a review list is not cut off on a phone');
      }
      assert.equal(requests.length, before + 1);
      await context.close();
    });
    await test('an-unfinished-clean-up-is-finished-without-a-new-backup', async () => {
      const { context, page } = await newPage(browser, { width: 390, height: 844 });
      const cleanup = { ...view, kind: 'cleanup', source: 'cleanup', rows: {}, users: {}, costumes: [], rowKeys: {}, kept: [], library: [],
        files: ['assets/stages/93004301.json'], packs: { move: ['mvstudio_0123456789abcdef_0123456789ab'], kept: [], unclaimed: [] } };
      const review = await job(page, () => page.locator('#mv-remove-review').click());
      reviewed(review, [], cleanup);
      await page.locator('#mv-remove-confirm').waitFor();
      const text = await page.locator('#mv-remove-details').textContent();
      assert.ok(text.includes(T('This MV was already removed, but some of its files are still here. Finishing the clean-up deletes them and moves its MV files into its backup. Nothing else changes.')), text);
      assert.ok(!text.includes(T('The game data and player data are backed up first. Nothing else is changed.')), text);
      assert.equal(await page.locator('#mv-remove-confirm').textContent(), T('Finish the clean-up'));
      await page.locator('#mv-remove-confirm').click();
      assert.equal(await page.locator('#mv-remove-dialog p').textContent(), T('Delete the files “{title}” left behind?').replace('{title}', 'Daring!!'));
      assert.equal(await page.locator('#mv-remove-dialog-remove').textContent(), T('Finish the clean-up'));
      await page.screenshot({ path: path.join(EVIDENCE, 'mv-remove-cleanup-ko-phone.png'), fullPage: true });
      await page.locator('#mv-remove-dialog-cancel').click();
      await context.close();
    });
    await test('a-changed-selection-drops-the-review', async () => {
      const { context, page } = await newPage(browser, { width: 1280, height: 800 });
      const before = requests.length;
      const review = await job(page, () => page.locator('#mv-remove-review').click());
      reviewed(review);
      await page.locator('#mv-remove-confirm').waitFor();
      await page.selectOption('#mv-remove-installation', 'studio:gl:93010');
      assert.equal(await page.locator('#mv-remove-confirm').count(), 0);
      assert.equal(requests.length, before + 1, 'nothing is removed');
      // A review whose job failed offers nothing either.
      const failed = await job(page, () => page.locator('#mv-remove-review').click());
      assert.deepEqual(failed.params, { installation: 'studio:gl:93010', action: 'preview' });
      emit(failed, { type: 'done', status: 'error', summary: T('This MV is not installed. It may have been removed already.') });
      await page.waitForFunction(text => document.querySelector('#mv-remove-status').textContent === text,
        T('This MV is not installed. It may have been removed already.'));
      assert.equal(await page.locator('#mv-remove-confirm').count(), 0);
      await context.close();
    });
    await test('leaving-the-panel-while-its-job-runs-does-not-keep-the-tab-busy', async () => {
      for (const leave of ['another-tool', 'another-language']) {
        const { context, page } = await newPage(browser, { width: 1280, height: 800 });
        await page.selectOption('#mv-remove-installation', 'pack:93000');
        const review = await job(page, () => page.locator('#mv-remove-review').click());
        assert.equal(await page.evaluate(() => state.running), true);
        if (leave === 'another-tool') {
          await page.locator('#tool-list button[data-id="other_tool"]').click();
          await page.locator('#tool-form .run-btn').waitFor();
          assert.equal(await page.locator('#tool-form .run-btn').isDisabled(), true, 'no other job while the review runs');
        } else {
          await page.evaluate(() => changeLang('en'));
          await page.locator('#mv-remove-review').waitFor();
          assert.equal(await page.locator('#mv-remove-review').isDisabled(), true, 'the new panel waits for the job');
        }
        await pause(200);
        assert.ok(review.stream, 'the job stream stays open after the panel is left');
        reviewed(review);
        await page.waitForFunction(() => state.running === false);
        if (leave === 'another-tool') {
          await page.waitForFunction(() => !document.querySelector('#tool-form .run-btn').disabled);
          await page.locator('#tool-list button[data-id="remove_mv_song"]').click();
          await page.locator('#mv-remove-installation option').first().waitFor({ state: 'attached' });
        }
        await page.waitForFunction(() => !document.querySelector('#mv-remove-review').disabled
          && !document.querySelector('#mv-remove-installation').disabled);
        await context.close();
      }
    });
    await test('busy-and-small-results-read-in-the-panel-language', async () => {
      const { context, page } = await newPage(browser, { width: 1280, height: 800 });
      await page.selectOption('#mv-remove-installation', 'pack:93000');
      const busy = await job(page, () => page.locator('#mv-remove-review').click());
      emit(busy, { type: 'done', status: 'error', summary: 'Database maintenance is busy. Retry after the current operation finishes.' });
      const text = T('Database maintenance is busy. Retry after the current operation finishes.');
      assert.notEqual(text, 'Database maintenance is busy. Retry after the current operation finishes.');
      await page.waitForFunction(value => document.querySelector('#mv-remove-status').textContent === value, text);
      const review = await job(page, () => page.locator('#mv-remove-review').click());
      reviewed(review);
      await page.locator('#mv-remove-confirm').click();
      const removal = await job(page, () => page.locator('#mv-remove-dialog-remove').click());
      emit(removal, { type: 'log', line: '[+  1.0s] ' + JSON.stringify({ event: 'mv-remove-complete', status: 'removed', action_performed: true,
        installation: 'pack:93000', kind: 'pack', region: 'gl', live_id: 93000, backup: '/backup_db/b', freed_bytes: 30000,
        moved_packs: 0, warnings: [], restart_required: true }) });
      emit(removal, { type: 'done', status: 'done', summary: T('MV removed. Start the server, then connect the game.') });
      await page.locator('#mv-remove-result').waitFor();
      const result = await page.locator('#mv-remove-result').textContent();
      assert.ok(result.includes(T('Space freed: ') + '29 KB'), result);
      assert.ok(result.includes(T('MV removed. Start the server, then connect the game.')), result);
      await context.close();
    });
    for (const [name, buffer] of files) assert.ok(fs.readFileSync(path.join(ROOT, name)).equals(buffer), 'UI source changed during run: ' + name);
    assert.deepEqual(report.errors, []); report.status = 'PASS';
  } finally {
    report.requests = requests.map(({ id, tool, params }) => ({ id, tool, params }));
    fs.writeFileSync(path.join(EVIDENCE, 'report.json'), JSON.stringify(report, null, 2) + '\n');
    await browser.close(); server.close();
  }
  console.log(JSON.stringify({ status: report.status, cases: report.cases.length }));
})().catch(error => { console.error(error); process.exit(1); });
