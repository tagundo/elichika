// Execute the shared server-content handlers and the native account refresh
// script without loading a real account or replacing the user's preferences.
"use strict";
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const path = require("node:path");
const source = file => fs.readFileSync(path.join(__dirname, "..", file), "utf8");

function accountRefresh() {
  const native = source("ios/native/ElichikaHost.mm");
  const js = native.split('@"(()=>{const code=%@,u=new URL(location.href);"')[1]
    .split(",ELJSON(_pendingAccountLanguage)")[0].trim().split("\n").map(line => JSON.parse(line.trim())).join("");
  const run = (pathname, inputs = [], chosen = null, busy = false) => {
    let target = null;
    const location = { href: "http://127.0.0.1:8772" + pathname + "?l=en&filter=two#top", replace: url => { target = url; } };
    const document = { body: { hasAttribute: () => busy }, querySelectorAll: () => inputs };
    vm.runInNewContext('(()=>{const code="ko",u=new URL(location.href);'+js,
      { URL, document, location, localStorage: { getItem: () => chosen } });
    return target;
  };
  for (const page of ["/webui/user/transfer", "/ios/server/webui/user/transfer"]) {
    assert.equal(run(page), "http://127.0.0.1:8772"+page+"?l=ko&filter=two#top");
    assert.equal(run(page, [], "1"), null);
    assert.equal(run(page, [], null, true), null);
    assert.equal(run(page, [{ type: "file", files: [1] }]), null);
    assert.equal(run(page, [{ type: "text", value: "draft", defaultValue: "" }]), null);
    assert.equal(run(page, [{ type: "checkbox", checked: true, defaultChecked: false }]), null);
    assert.equal(run(page, [{ tagName: "SELECT", options: [{ selected: false, defaultSelected: true }] }]), null);
  }
  assert.equal(run("/webui/admin/"), null);
  assert.equal(run("/webui/user-other/"), null);
  console.log("PASS online/offline account routes, manual language, drafts, file selection and pending requests");
}

async function contentRefresh() {
  let saved = null;
  const events = {}, calls = [];
  const window = { addEventListener() {} };
  const document = { addEventListener: (event, fn) => { events[event] = fn; } };
  const ctx = vm.createContext({ URLSearchParams, window, document, location: { search: "" },
    localStorage: { getItem: () => saved, setItem: () => assert.fail("overwrote the saved language") },
    fetch: async url => {
      calls.push(url);
      const lang = url.split("=")[1];
      return { ok: true, json: async () => ({lang, strings: {}, tools: [{id: "test", label: lang}]}) };
    }
  });
  vm.runInContext(source("adminui/web/ui/app.js")+ `
    state.currentTool = {id:"test", label:"en"}; state.lang = "en";
    initialToolsReady = true;
    applyStaticI18n = buildLangSelect = renderToolList = renderForm = () => {};
    document.querySelectorAll = () => [];
    window.state = state;`,ctx);
  const set = window.ElichikaContentSetLanguage;
  await set("ko");
  assert.equal(window.state.currentTool.label, "ko");
  saved = "ko"; await set("ja"); saved = null;
  ctx.location.search = "?lang=ko"; await set("ja"); ctx.location.search = "";
  window.state.running = true; await set("ja"); window.state.running = false;
  vm.runInContext("formEdited=true",ctx); await set("ja");
  assert.equal(calls.length,2);
  vm.runInContext("formEdited=false",ctx);
  await Promise.all([set("ja"), set("en")]);
  assert.equal(window.state.currentTool.label, "en");
  assert.equal(window.state.lang, "en");
  console.log("PASS translated form, explicit language, running jobs, pending edits and delayed responses");
}

accountRefresh();
contentRefresh().catch(error => {console.error(error); process.exitCode=1;});
