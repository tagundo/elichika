// Use the actual registry, form, and localizations. Mock both mutation and event stream.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
const web = path.join(root, "adminui/web");

async function exercise(browser, lang) {
  const [tool, recovery, strings, ordinary] = JSON.parse(execFileSync(process.env.PYTHON || "python3", ["-c",
    "import json,sys; from adminui import i18n; from adminui.tools.registry import public_tools; " +
    "lang=sys.argv[1]; print(json.dumps([next(t for t in public_tools(lang) if t['id']=='remove_addon'),next(t for t in public_tools(lang) if t['id']=='recover_live_record'),i18n.all_strings(lang),[t for t in public_tools(lang) if t['id'] in ('recover_live_zip','recover_card_zip')]]))", lang
  ], { cwd: root, encoding: "utf8" }));
  const page = await browser.newPage({viewport: {width: 390, height: 844}});
  page.setDefaultTimeout(5000);
  const errors = [], requests = [], recovered = [];
  const backup = "2026-12-01_12-00-00";
  assert.equal(ordinary.length, 2);
  const snapshot = "2026-12-01_12-00-00_mv-studio-reuse-94001";
  page.on("pageerror", e => errors.push(e.message));
  let options = [{label: "Card (9991)", value: "1".repeat(64)}, {label: "Song <test> (9992)", value: "2".repeat(64)}];
  await page.route("**/*", route => {
    const name = new URL(route.request().url()).pathname;
    const json = obj => route.fulfill({json: obj});
    if (name === "/") return route.fulfill({path: path.join(web, "index.html")});
    if (name.startsWith("/ui/") && fs.existsSync(path.join(web, name))) return route.fulfill({path: path.join(web, name)});
    if (name === "/api/i18n") return json({lang, languages: [[lang, lang]], strings});
    if (name === "/api/tools") return json({tools: [tool, recovery, ...ordinary]});
    if (ordinary.some(t => name === "/api/options/" + t.id)) {
      const selected = new URL(route.request().url()).searchParams.get("snapshot");
      const value = selected === backup ? "older.zip" : backup;
      return json({options: [{label:value, value}]});
    }
    if (name === "/api/options/recover_live_record") {
      const selected = new URL(route.request().url()).searchParams.get("snapshot");
      return json({options: selected === snapshot ? [{label:"older.zip",value:"older.zip"}] :
        [{label:"GL · 94001",value:snapshot}]});
    }
    if ([recovery, ...ordinary].some(t => name === `/api/addon-files/${t.id}/batch`)) return json({token: "a".repeat(32)});
    if ([recovery, ...ordinary].some(t => name === `/api/addon-files/${t.id}`)) return json({file:{value:"chosen.zip",label:"chosen.zip"}});
    if ([recovery, ...ordinary].some(t => name === `/api/run/${t.id}`)) {
      recovered.push(route.request().postDataJSON());
      return json({job_id: 1});
    }
    if (name === "/api/options/remove_addon") return json({options});
    if (name === "/api/run/remove_addon") {
      requests.push(route.request().postDataJSON());
      options = options.slice(0, 1);
      return json({job_id: 1});
    }
    if (name === "/api/jobs/1/events") return route.fulfill({contentType: "text/event-stream",
      body: 'data: {"type":"done","status":"done","summary":"OK"}\n\n'});
    return route.fulfill({status: 404});
  });
  await page.goto("http://fixture.invalid/");
  await page.locator('#tool-list button[data-id="remove_addon"]').click();
  await page.locator(".choice").nth(1).click();
  const run = page.locator("#tool-form .run-btn");
  await run.click();
  const dialog = page.locator(".tool-confirm");
  assert.ok((await dialog.textContent()).includes("Song <test> (9992)"));
  assert.equal(await dialog.locator("h3").textContent(), strings[tool.confirm.title]);
  await page.keyboard.press("Escape");
  assert.equal(requests.length, 0);
  await run.click();
  await dialog.locator(".tool-confirm-accept").click();
  await page.locator(".choice").nth(1).waitFor({state: "detached"});
  assert.equal(requests.length, 1);
  assert.equal(requests[0].installation, "2".repeat(64));
  assert.equal(requests[0].backup, true);
  assert.deepEqual(await page.locator(".choice-title").allTextContents(), ["Card (9991)"]);
  await page.locator('#tool-list button[data-id="recover_live_record"]').click();
  await page.locator('[data-name="addon"] option[value="older.zip"]').waitFor({state:"attached"});
  await page.locator('[data-addon-file-input="addon"]').setInputFiles({
    name:"chosen.zip", mimeType:"application/zip", buffer:Buffer.from("fixture")});
  await page.locator(".addon-file-list").getByText("chosen.zip").first().waitFor();
  await page.locator('[data-name="base_live_id"]').fill("21");
  await Promise.all([page.waitForResponse(r => r.url().includes("/api/run/recover_live_record")), run.click()]);
  assert.equal(recovered.length, 1);
  assert.equal(recovered[0].snapshot, snapshot);
  assert.equal(recovered[0].base_live_id, "21");
  assert.deepEqual(recovered[0].addon, ["chosen.zip"]);
  for (const entry of ordinary) {
    await page.locator(`#tool-list button[data-id="${entry.id}"]`).click();
    await page.locator('[data-name="addon"] option[value="older.zip"]').waitFor({state:"attached"});
    await page.locator('[data-addon-file-input="addon"]').setInputFiles({
      name:"chosen.zip", mimeType:"application/zip", buffer:Buffer.from("fixture")});
    await page.locator(".addon-file-list").getByText("chosen.zip").first().waitFor();
    await Promise.all([page.waitForResponse(r => r.url().includes("/api/run/" + entry.id)), run.click()]);
    assert.equal(recovered.at(-1).snapshot, backup);
    assert.deepEqual(recovered.at(-1).addon, ["chosen.zip"]);
  }
  assert.equal(recovered.length, 3);
  assert.equal(requests.length, 1, "Recovery must not submit another removal");
  assert.deepEqual(errors, []);
  await page.close();
  console.log("PASS", lang, "selection, translated confirmation, cancel, request, refresh, clone, live and card recovery with snapshot and manual ZIP");
}

(async () => {
  const browser = await chromium.launch({executablePath: process.env.CHROMIUM || undefined, headless: true});
  try {
    for (const lang of ["ko", "ja"]) await exercise(browser, lang);
  } finally { await browser.close(); }
})().catch(e => {console.error(e); process.exitCode = 1;});
