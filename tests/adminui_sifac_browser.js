/* Real Chromium test of the SIFAC forms: the lists that follow the game region and the song.
 *
 * The panel, its server and the SIFAC tools are the real ones, on the synthetic databases and kit of
 * tests/sifac_fixture.py. The Global game has two songs, the Japanese one has one. No game data is used.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE = process.env.EVIDENCE_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-sifac-ui-'));
fs.mkdirSync(EVIDENCE, { recursive: true });
const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-sifac-ui-data-'));
const code = String.raw`
import base64, sys, zipfile
from contextlib import nullcontext
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from adminui.server import Handler
from adminui.tools import sifac
# No real server is involved. A fixture must never stop processes by name.
sifac.installation_server = lambda *a, **kw: nullcontext(SimpleNamespace(restarted=False, restart_pending=False))
sifac._require_server_stopped = lambda: None
import sifac_install, sifac_region, sifac_units
from tests.sifac_fixture import JAPANESE_PACKS, FakeConverter, FakeKit, make_root
from tests.test_sifac_install import Report
folder = Path(sys.argv[2]).resolve()
root, kit = make_root(folder / "server"), FakeKit(folder / "hosted")
sifac_region.JAPANESE_PACKS.update(JAPANESE_PACKS)
for region, codes in (("gl", ["0001", "0101", "st002"]), ("jp", ["0001", "st002"])):
    here = sifac_region.regional(kit, root, region, codes)
    work = sifac_units.Preparation(root, here, here.catalog.with_stages(codes), android=False,
                                   packs=sifac_install.known_packs(root, region), converter=FakeConverter())
    work.run(Report(), folders=[kit.folder], download=False)
    sifac_install.install(root, work)
dot = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
with zipfile.ZipFile(kit.folder / "sifac-stages.zip", "w") as pictures:
    for name in ("st001", "st002"):
        pictures.writestr(name + ".png", dot)
sifac._root, sifac._kit, sifac._candidate_dirs = lambda: root, lambda _: kit, lambda _: [str(kit.folder)]
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
`;
const report = { status: 'RUNNING', cases: [], errors: [] };
const STAGES = ['st001', 'st002'];

async function lists(page, names) {
  await page.waitForFunction(() => !document.querySelector('#tool-form [data-options-loading]'));
  return page.evaluate(wanted => wanted.map(name => Array.from(
    document.querySelector(`#tool-form [data-name="${name}"]`).options).map(option => option.value)), names);
}
async function settled(page, names, expected, message) {
  const deadline = Date.now() + 5000;
  let seen;
  do {
    seen = await lists(page, names);
    if (JSON.stringify(seen) === JSON.stringify(expected)) break;
    await page.waitForTimeout(50);
  } while (Date.now() < deadline);
  assert.deepEqual(seen, expected, message);
  report.cases.push(message);
}

(async () => {
  const server = spawn(process.env.PYTHON || 'python3', ['-B', '-c', code, ROOT, fixture], { cwd: ROOT, stdio: ['ignore', 'pipe', 'inherit'] });
  let browser;
  try {
    const port = await new Promise((resolve, reject) => {
      server.stdout.once('data', data => resolve(Number(data)));
      server.once('exit', status => reject(Error('The fixture ended: ' + status)));
    });
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE || undefined, args: ['--no-sandbox'] });
    const context = await browser.newContext();
    await context.addInitScript(() => localStorage.setItem('sifas_lang', 'ko'));
    const page = await context.newPage();
    page.on('pageerror', error => report.errors.push(String(error)));
    // The songs come late, as with real databases.
    await page.route('**/api/options/sifac_stage*', async route => {
      if (!new URL(route.request().url()).searchParams.has('song')) await new Promise(resolve => setTimeout(resolve, 150));
      await route.continue();
    });
    await page.goto('http://127.0.0.1:' + port);

    await page.locator('#tool-list button[data-id="sifac_stage"]').click();
    const both = ['song', 'stage'];
    await settled(page, both, [['0001', '0101'], STAGES], 'the stages of the first song are there at once');
    const cards = () => page.$$eval('#f_stage_choices .choice', rows => rows.map(row => [row.querySelector('input').value,
      row.querySelector('input').checked, Boolean(row.querySelector('img')), Array.from(row.querySelectorAll('.choice-badge'), n => n.textContent)]));
    assert.deepEqual(await cards(), [['st001', true, true, ['지금 무대', '이 곡의 원래 무대']], ['st002', false, true, []]]);
    await page.waitForFunction(() => Array.from(document.images).every(image => image.complete && image.naturalWidth === 1));
    report.cases.push('every stage has its picture, and the current one is chosen and named');
    await page.locator('#f_stage_choices .choice').nth(1).click();
    assert.equal(await page.locator('#f_stage').inputValue(), 'st002');
    assert.match(await page.locator('#choice-summary').textContent(), /^First → .+/);
    await page.locator('.run-btn').click();
    await page.waitForFunction(() => document.querySelector('#f_stage_choices .choice.current input')?.value === 'st002');
    assert.deepEqual((await cards()).map(row => row[3]), [['이 곡의 원래 무대'], ['지금 무대']]);
    report.cases.push('after the change the lists show the new stage');
    await page.locator('.field-advanced summary').click();
    await page.selectOption('#f_slot', 'hall');
    await page.locator('#f_stage_choices .choice').nth(0).click();
    await page.locator('.run-btn').click();
    await page.waitForFunction(() => document.querySelectorAll('#f_stage_choices .choice.current').length === 2);
    assert.deepEqual((await cards()).map(row => row[3]), [['지금 무대: 홀', '이 곡의 원래 무대'], ['지금 무대: 야외, 특별']]);
    assert.match(await page.locator('#f_song_choices .choice .choice-note').first().textContent(), /^홀: .+ · 야외: .+ · 특별: .+/);
    report.cases.push('one slot can have a stage of its own');
    await page.check('#stage-separate');
    const assignments = () => page.$$eval('#stage-assignments select', rows => rows.map(row => row.value));
    assert.deepEqual(await assignments(), ['st001', 'st002', 'st002']);
    await page.selectOption('#stage-hall', 'st002');
    await page.selectOption('#stage-outdoor', 'st001');
    await page.selectOption('#stage-special', 'st001');
    const desired = ['st002', 'st001', 'st001'];
    assert.match(await page.locator('#choice-summary').textContent(), /홀 st002 · 야외 st001 · 특별 st001/);
    await page.evaluate(() => window.ElichikaOpenSifacStage('0101','special'));
    assert.equal(await page.inputValue('#f_song'), '0001');
    assert.deepEqual(await assignments(), desired);
    const sent = page.waitForRequest(request => request.url().includes('/api/run/sifac_stage'));
    await page.locator('.run-btn').click();
    const params = (await sent).postDataJSON();
    assert.deepEqual(params.assignments, { hall:'st002', outdoor:'st001', special:'st001' });
    assert.deepEqual(params.previous_slots, { hall:'st001', outdoor:'st002', special:'st002' });
    assert(!('stage' in params) && !('slot' in params));
    await page.waitForFunction(() => document.querySelector('#f_stage_choices .choice-badge')?.parentElement.textContent.includes('야외, 특별'));
    await settled(page, both, [['0001','0101'], STAGES], 'three assignments commit in a single request');
    assert.deepEqual(await assignments(), desired);
    await page.evaluate(() => window.ElichikaOpenSifacStage('0101','outdoor'));
    await settled(page, both, [['0001','0101'], ['st101']], 'saved edits do not pin the previous song');
    await page.evaluate(() => window.ElichikaOpenSifacStage('0001','special'));
    await settled(page, both, [['0001','0101'], STAGES], 'return to saved assignments');
    report.cases.push('returning to a busy form preserves current edits');
    await page.fill('#f_song_search', 'sec');
    assert.deepEqual(await page.$$eval('#f_song_choices .choice', rows => rows.map(row => row.hidden)), [true, false]);
    await page.fill('#f_song_search', '');
    report.cases.push('the search leaves the songs that match');
    await page.screenshot({ path: path.join(EVIDENCE, 'stages-gl.png') });
    let releaseStage, notify;
    const pending = new Promise(resolve => { notify = resolve; });
    const resumeStage = new Promise(resolve => { releaseStage = resolve; });
    await page.route('**/api/options/sifac_stage*song=0101*', async route => {
      const response = await route.fetch();
      notify();
      await resumeStage;
      await route.fulfill({ response });
    }, { times: 1 });
    await page.locator('#f_song_choices input[value="0101"]').check({ force: true });
    await pending;
    assert(await page.isDisabled('.run-btn'));
    await page.selectOption('#f_region', 'jp');
    await settled(page, both, [['0001'], STAGES], 'after a change of the region the stage list has stages, not songs');
    await page.check('#stage-separate');
    await page.selectOption('#stage-hall', 'st002');
    const late = page.waitForResponse(response => response.url().includes('song=0101'));
    releaseStage();
    await (await late).finished();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    assert.equal(await page.inputValue('#stage-hall'), 'st002');
    assert.equal(await page.inputValue('#f_song'), '0001');
    await settled(page, both, [['0001'], STAGES], 'a late GL stage response cannot replace a JP edit');
    await page.uncheck('#stage-separate');
    await page.screenshot({ path: path.join(EVIDENCE, 'stages-jp.png') });
    await page.selectOption('#f_region', 'gl');
    await page.selectOption('#f_region', 'jp');
    await page.selectOption('#f_region', 'gl');
    await settled(page, both, [['0001', '0101'], STAGES], 'only the last of several quick changes counts');
    await page.locator('#f_song_choices input[value="0101"]').check({ force: true });
    await settled(page, both, [['0001', '0101'], ['st101']], 'another song has its own stages');

    await page.locator('#tool-list button[data-id="install_sifac"]').click();
    await page.evaluate(() => window.ElichikaOpenSifacStage('0001','special'));
    await settled(page, both, [['0001','0101'], STAGES], 'integrated menu opens the active slot');
    assert.equal(await page.inputValue('#f_slot'), 'special');
    assert.equal(await page.inputValue('#f_stage'), 'st001');
    assert(await page.isVisible('#f_slot'));
    await page.evaluate(() => window.ElichikaOpenSifacStage('0101','outdoor'));
    await settled(page, both, [['0001','0101'], ['st101']], 'opening a different deck selects its own song');
    assert.equal(await page.inputValue('#f_song'), '0101');
    assert.equal(await page.inputValue('#f_slot'), 'outdoor');
    await page.evaluate(() => window.ElichikaOpenSifacStage('0999','hall'));
    await settled(page, both, [['0001','0101'], ['']], 'a missing deck song cannot silently select another');
    assert.equal(await page.inputValue('#f_song'), '');
    assert(await page.isDisabled('.run-btn'));
    await page.locator('#tool-list button[data-id="install_sifac"]').click();
    const phone = await context.newPage();
    phone.on('pageerror', error => report.errors.push(String(error)));
    await phone.setViewportSize({width: 375, height: 690});
    let resume;
    const gate = new Promise(resolve => { resume = resolve; });
    await phone.route('**/api/tools*', async route => { await gate; await route.continue(); });
    await phone.goto('http://127.0.0.1:' + port, {waitUntil: 'domcontentloaded'});
    assert.equal(await phone.evaluate(() => window.ElichikaOpenSifacStage('0101','special')), false);
    resume();
    await settled(phone, both, [['0001','0101'], ['st101']], 'menu request before tools load picks the right song');
    assert.equal(await phone.inputValue('#f_slot'), 'special');
    await phone.check('#stage-separate');

    assert(await phone.$$eval('#stage-assignments select', rows => rows.length === 3 && rows.every(row =>
      row.offsetWidth > 0 && row.getBoundingClientRect().right <= window.innerWidth &&
      row.getBoundingClientRect().top >= document.querySelector('header').getBoundingClientRect().bottom &&
      row.getBoundingClientRect().bottom <= document.querySelector('.run-bar').getBoundingClientRect().top)));
    await phone.screenshot({ path: path.join(EVIDENCE, 'stages-phone.png') });
    await phone.close();
    const units = ['all', 'installed', '0001', '0101', 'st001', 'st002', 'st101'];
    await settled(page, ['units'], [units], 'the songs and stages are listed');
    await page.locator('.dyn-row button').first().click();
    await settled(page, ['units', 'addon'], [units, ['']], 'without a selection there is no list of files');
    await page.locator('#f_units_choices input[value="0001"]').check();
    await settled(page, ['units', 'addon'], [units, ['song_0001.zip']], 'the files of the selected song are listed');
    assert.deepEqual(report.errors, []);
    report.status = 'PASS';
  } catch (error) {
    report.status = 'FAIL';
    report.errors.push(String(error.stack || error));
    process.exitCode = 1;
  } finally {
    if (browser) await browser.close();
    server.kill();
    fs.rmSync(fixture, { recursive: true, force: true });
    fs.writeFileSync(path.join(EVIDENCE, 'report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
  }
})();
