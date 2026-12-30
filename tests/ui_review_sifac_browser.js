/* Real Chromium test of the SIFAC tools on a 390 px Korean phone, for the interface review (tests/test_ui_review_sifac.py).
 *
 * The panel, its server and the SIFAC tools are the real ones, on the synthetic databases and kit of
 * tests/sifac_fixture.py and a chart package of tests/test_sifac_charts.py. No game data is used, and no process is
 * stopped: the fixture replaces the stopping of the game server.
 */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const fixture = fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-sifac-review-'));
const code = String.raw`
import os, sys
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
folder = Path(sys.argv[2]).resolve()
os.environ["SUKUSTA_DIR"] = str(folder / "sukusta")  # Added files go here, not into a real library.
from adminui.server import Handler
from adminui.tools import sifac
import mv_studio_manage as manage
import sifac_install, sifac_region, sifac_units
from tests.sifac_fixture import JAPANESE_PACKS, FakeConverter, FakeKit, make_root
from tests.test_sifac_install import Report
from tests import test_sifac_charts as packages
from tests.test_mv_studio_manage import closing_db
root, kit = make_root(folder / "server"), FakeKit(folder / "hosted")
sifac_region.JAPANESE_PACKS.update(JAPANESE_PACKS)
packages.setUpModule()
codes = ["0001", "0101", "st002"]
here = sifac_region.regional(kit, root, "gl", codes)
work = sifac_units.Preparation(root, here, here.catalog.with_stages(codes), android=False,
                               packs=sifac_install.known_packs(root, "gl"), converter=FakeConverter())
work.run(Report(), folders=[kit.folder], download=False)
sifac_install.install(root, work)
for region in manage.REGIONS:
    with closing_db(root / "assets/db" / region / "masterdata.db") as db:
        db.executescript(packages.TEMPLATES)
packages.make_package(folder / "sifac-charts.zip", ["0001"], archive=True)

@contextmanager
def server(log, *, stop, restart):
    log("  stopped the elichika server")  # as serverctl says it
    yield SimpleNamespace(restarted=False, restart_pending=False)
sifac._root, sifac._kit = lambda: root, lambda _: kit
sifac.installation_server, sifac._require_server_stopped = server, lambda: None
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
`;
const report = { status: 'RUNNING', cases: [], errors: [] };

async function open(page, tool) {
  await page.locator(`#tool-list button[data-id="${tool}"]`).evaluate(button => button.click());
  await page.waitForFunction(() => !document.querySelector('#tool-form [data-options-loading]'));
}
const finished = page => page.waitForFunction(() => /✓|✗/.test(document.querySelector('#console-title').textContent), null, { timeout: 15000 });

(async () => {
  const server = spawn(process.env.PYTHON || 'python3', ['-B', '-c', code, ROOT, fixture], { cwd: ROOT, stdio: ['ignore', 'pipe', 'inherit'] });
  let browser;
  try {
    const port = await new Promise((resolve, reject) => {
      server.stdout.once('data', data => resolve(Number(data)));
      server.once('exit', status => reject(Error('The fixture ended: ' + status)));
    });
    browser = await chromium.launch({ executablePath: process.env.CHROMIUM_EXECUTABLE || undefined, args: ['--no-sandbox'] });
    const context = await browser.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, locale: 'ko-KR' });
    await context.addInitScript(() => localStorage.setItem('sifas_lang', 'ko'));
    const page = await context.newPage();
    page.on('pageerror', error => report.errors.push(String(error)));
    page.on('dialog', dialog => { report.errors.push('native dialog: ' + dialog.message()); dialog.dismiss(); });
    await page.goto('http://127.0.0.1:' + port + '/?lang=ko');
    await page.waitForSelector('#tool-list button[data-id="install_sifac_charts"]', { state: 'attached' });

    const tools = await page.evaluate(async () => {
      const answer = await (await fetch('/api/tools?lang=ko')).json();
      return Object.fromEntries((Array.isArray(answer) ? answer : answer.tools).map(tool => [tool.id, tool]));
    });
    for (const name of ['remove_sifac', 'remove_sifac_charts']) {
      assert.deepEqual(Object.keys(tools[name].confirm).sort(), ['button', 'text', 'title'], name);
    }
    assert.match(tools.remove_sifac.confirm.text, /converted charts/);
    const words = await page.evaluate(async () => (await (await fetch('/api/i18n?lang=ko')).json()));
    const table = words.strings || words;
    assert.equal(table[tools.remove_sifac.confirm.title], '고른 SIFAC 곡·무대를 삭제할까요?');
    assert.match(table[tools.remove_sifac.confirm.text], /변환 채보도 함께 삭제됩니다/);
    report.cases.push('the page gets the question of the two removal tools, with Korean words for it');

    await open(page, 'install_sifac_charts');
    const text = await page.locator('#tool-panel').innerText();
    assert.match(text, /sifac-charts\.zip.*채보는 자동으로 받아지지 않습니다.*초급·중급·상급/);
    assert.match(text, /"파일 추가"로 넣거나 sukusta\/sifac 폴더에 넣은 뒤/);
    const add = page.locator('[data-addon-files-add="addon"]');
    assert.equal(await add.innerText(), '파일 추가');
    await page.locator('#f_units_choices input[value="0001"]').check({ force: true });
    await page.waitForFunction(() => !document.querySelector('#tool-form [data-options-loading]'));
    await page.locator('[data-addon-file-input="addon"]').setInputFiles(path.join(fixture, 'sifac-charts.zip'));
    await page.waitForFunction(() => document.querySelectorAll('.addon-file-list li .multi-rm').length === 1);
    assert.match(await page.locator('.addon-file-list li').first().innerText(), /^sifac-charts\.zip/);
    assert.ok(fs.existsSync(path.join(fixture, 'sukusta', 'addons', 'sifac-charts.zip')), 'the file is in the add-on folder');
    report.cases.push('the chart file is added from the page');
    await page.locator('#tool-form .run-btn').evaluate(button => button.click());
    await finished(page);
    const log = await page.locator('#log').innerText();
    assert.match(await page.locator('#console-title').innerText(), /완료 ✓/);
    assert.match(log, /GL · 변환 채보 설치: 0001/);
    assert.match(log, / {2}서버를 중지했습니다\n/, 'the line of stopping the server is Korean');
    assert.match(log, /SIFAC 변환 채보를 설치했습니다\. 서버를 시작한 뒤 게임에 접속하세요\./);
    report.cases.push('the added chart file is installed, and the log is Korean');

    await open(page, 'install_sifac');
    const rows = await page.$$eval('#f_units_choices .choice', list => list.map(row => row.innerText));
    assert.match(rows[0], /^모든 곡과 무대 \(곡 2개 · 무대 3개 · [0-9.]+ GB\)/);
    assert.match(await page.locator('#tool-panel').innerText(), /글로벌판과 일본판은 따로 설치됩니다/);
    assert.match(await page.locator('#tool-panel').innerText(), /"SIFAC 무대 선택"에서 무대를 바꾸고, "SIFAC 변환 채보 설치"에서/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0);
    report.cases.push('the installer counts in words, explains the region and names the next tools');

    await open(page, 'sifac_stage');
    await page.locator('#tool-form .run-btn').evaluate(button => button.click());
    await finished(page);
    await page.locator('#console-close').evaluate(button => button.click());
    assert.ok(await page.evaluate(() => {
      window.scrollTo(0, document.body.scrollHeight);
      return document.querySelector('#closed-log').getBoundingClientRect().top >= document.querySelector('.run-bar').getBoundingClientRect().bottom;
    }), 'the bar with the button of the stage form does not lie over "Show log"');
    report.cases.push('"Show log" stands clear of the bar of the stage form');

    await open(page, 'remove_sifac');
    assert.match(await page.locator('#tool-panel').innerText(), /삭제하는 곡의 변환 채보도 함께 삭제됩니다/);
    assert.match((await page.$$eval('#f_units_choices .choice', list => list.map(row => row.innerText)))[0], /^모든 곡과 무대 \(곡 2개 · 무대 3개\)/);
    report.cases.push('the removal says that the converted charts go too');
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
    console.log(JSON.stringify(report, null, 2));
  }
})();
