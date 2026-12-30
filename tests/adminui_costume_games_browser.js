/* The page of the admin panel in a real browser, with the real installers on a made-up server folder:
 * what it says about the two games after an installation, the buttons that make one of two
 * different models anew, and the line about costumes that work in one game only. No server
 * process is stopped and nothing is downloaded. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE = process.env.EVIDENCE_DIR || fs.mkdtempSync(path.join(os.tmpdir(), 'elichika-costume-games-'));
fs.mkdirSync(EVIDENCE, { recursive: true });
const SERVER = `
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/tests"]
from unittest.mock import patch
from test_costume_both_games import Costumes, IOS, costume_prepare, model
from adminui import jobs, serverctl
from adminui.server import Handler, ThreadingHTTPServer
serverctl._pkill, serverctl._proc_kill = lambda: False, lambda log: 0
folder = Costumes()
folder.setUp()
jobs.MANAGER.bind_runtime_root(folder.root)
with patch.object(costume_prepare.Session, "room", return_value=0):
    for name in ("Older", "Oldest"):
        folder.costume({"costume_file": (name.lower() + ".unity", model(name))}, costume_name_en=name, costume_name_ko=name, costume_name_ja=name)
        folder.install("costume")
folder.costume({"costume_file": ("a.unity", model("A"))}, "one.zip")
folder.costume({"costume_file": ("a.unity", model("B")), "costume_file_ios": ("i.unity", model("C", IOS))}, "two.zip")
server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_address[1], flush=True)
server.serve_forever()
`;

async function open(browser, port, viewport, language) {
  const context = await browser.newContext({ viewport });
  await context.addInitScript((lang) => localStorage.setItem('sifas_lang', lang), language);
  const page = await context.newPage();
  page.on('pageerror', (error) => assert.fail(String(error)));
  await page.goto('http://127.0.0.1:' + port);
  await page.locator('#tool-list button[data-id="install_costume"]').click();
  await page.locator('#f_addon option[value="two.zip"]').waitFor({ state: 'attached' });
  await page.locator('#f_auto_thumbnail').uncheck();
  await page.locator('#f_backup').uncheck();
  return page;
}

async function install(page, name) {
  if (await page.locator('#console').isVisible()) await page.locator('#console-close').click();
  await page.locator('#f_addon').selectOption(name);
  await page.locator('#tool-form button[type="submit"]').click();
  return finished(page);
}

async function finished(page) {
  await page.waitForFunction(() => /✓|✗/.test(document.querySelector('#console-title').textContent));
  assert.match(await page.locator('#console-title').textContent(), /✓/, await page.locator('#log').textContent());
  return page.locator('#log').textContent();
}

(async () => {
  const child = spawn(process.env.PYTHON || 'python3', ['-B', '-c', SERVER, ROOT], { stdio: ['ignore', 'pipe', 'inherit'] });
  const port = await new Promise((resolve, reject) => { child.stdout.once('data', (data) => resolve(Number(data))); child.once('exit', reject); });
  const executablePath = process.env.CHROMIUM_EXECUTABLE || (fs.existsSync('/usr/bin/chromium') ? '/usr/bin/chromium' : undefined);
  const browser = await chromium.launch({ executablePath, headless: true, args: ['--no-sandbox', '--disable-dev-shm-usage'] });
  try {
    const page = await open(browser, port, { width: 390, height: 844 }, 'ko');
    assert.match(await install(page, 'one.zip'), /Android와 iOS 게임에서 모두 쓸 수 있습니다\.\nAndroid용 파일로 iOS용도 만들었습니다/);
    assert.equal(await page.locator('#job-offers').isVisible(), false);
    assert.match(await install(page, 'two.zip'), /Android 모델과 iOS 모델이 서로 다릅니다/);
    const offers = page.locator('#job-offers button');
    assert.deepEqual(await offers.allTextContents(), ['Android 모델로 iOS용 만들기', 'iOS 모델로 Android용 만들기']);
    for (const box of await Promise.all((await offers.all()).map((offer) => offer.boundingBox()))) assert.ok(box.x >= 0 && box.x + box.width <= 390 && box.y + box.height <= 844);
    assert.ok(await page.locator('#log').evaluate((log) => log.scrollHeight - log.scrollTop - log.clientHeight <= 2), 'the result can be read');
    await page.screenshot({ path: path.join(EVIDENCE, 'two-models-ko.png') });
    await offers.first().click();
    assert.equal(await page.locator('#job-offers').isVisible(), false);  // not while it runs
    assert.match(await finished(page), /Android 모델로 iOS용을 다시 만들었습니다\./);
    assert.equal(await page.locator('#job-offers').isVisible(), false);
    // Another choice in the form is another question.
    await install(page, 'two.zip');
    await page.locator('#f_addon').selectOption('one.zip');
    await page.locator('#job-offers button').first().click();
    await page.waitForTimeout(200);
    assert.match(await page.locator('#console-title').textContent(), /✓/);
    // The line above the tools for costumes leads to the tool that completes them.
    await page.locator('#console-close').click();
    for (const tool of ['costume_clone', 'costume_delete', 'install_costume']) {
      await page.locator(`#tool-list button[data-id="${tool}"]`).click();
      await page.locator('#one-game-costumes button').waitFor();
      assert.equal(await page.locator('#one-game-costumes span').textContent(), '설치된 의상 2개는 한쪽 게임에서만 쓸 수 있습니다.');
    }
    const line = await page.locator('#one-game-costumes').boundingBox();
    assert.ok(line.x >= 0 && line.x + line.width <= 390, 'the line fits a phone');
    await page.screenshot({ path: path.join(EVIDENCE, 'one-game-ko.png') });
    await page.locator('#one-game-costumes button').click();
    await page.waitForFunction(() => document.querySelectorAll('#f_costumes option').length === 2);
    assert.deepEqual((await page.locator('#f_costumes option').allTextContents()).sort(), ['Honoka Kousaka · Older', 'Honoka Kousaka · Oldest']);
    await page.locator('#f_backup').uncheck();
    await page.locator('#tool-form button[type="submit"]').click();
    assert.match(await finished(page), /의상 2개 중 2개에 추가했습니다 — .*\nHonoka Kousaka · Olde.*: Android와 iOS 게임에서 모두 쓸 수 있습니다\./);
    await page.locator('#console-close').click();
    await page.locator('#tool-list button[data-id="install_costume"]').click();
    await page.waitForTimeout(500);
    assert.equal(await page.locator('#one-game-costumes').isVisible(), false);
    console.log('PASS', EVIDENCE);
  } finally {
    await browser.close();
    child.kill();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
