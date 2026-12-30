"use strict";
const assert = require("assert"), fs = require("fs"), path = require("path"), vm = require("vm");
const web = path.join(__dirname, "../elichika_ios/web"), code = fs.readFileSync(path.join(web, "management.js"), "utf8"), html = fs.readFileSync(path.join(web, "management.html"), "utf8");
const ui = require(path.join(web, "management.js"));

class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.nodeType = tag === "#fragment" ? 11 : 1; this.childNodes = []; this.listeners = {}; this.attributes = {}; this.dataset = {}; this.value = ""; this.textContent = ""; this.checked = false; this.disabled = false; this.hidden = false; this.className = ""; this.scrollTop = 0; this.clientHeight = 100; this.type = ""; this.open = false; this.classes = new Set(); this.classList = { add: (...names) => names.forEach(name => this.classes.add(name)), remove: (...names) => names.forEach(name => this.classes.delete(name)), toggle: (name, enabled) => { if (enabled === undefined) enabled = !this.classes.has(name); enabled ? this.classes.add(name) : this.classes.delete(name); } }; }
  get firstChild() { return this.childNodes[0]; }
  get scrollHeight() { return Math.max(100, this.childNodes.length * 16); }
  appendChild(node) { if (node.nodeType === 11) { this.childNodes.push(...node.childNodes); node.childNodes = []; } else this.childNodes.push(node); return node; }
  removeChild(node) { this.childNodes.splice(this.childNodes.indexOf(node), 1); return node; }
  replaceChildren(...nodes) { this.childNodes = []; nodes.forEach(node => this.appendChild(node)); }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(name, callback) { (this.listeners[name] ||= []).push(callback); }
  emit(name, extras = {}) { const event = { preventDefault() {}, target: this, ...extras }; return Promise.all((this.listeners[name] || []).map(fn => fn.call(this, event))); }
  showModal() { this.open = true; }
  close() { this.open = false; this.emit("close"); }
  focus() { this.focused = true; }
}
const document = { hidden: false, listeners: {}, nodes: [], ids: {}, documentElement: { lang: "en" }, createElement: tag => new Element(tag), createDocumentFragment: () => new Element("#fragment"), getElementById(id) { assert(this.ids[id], "Unknown ID: " + id); return this.ids[id]; }, addEventListener(name, fn) { this.listeners[name] = fn; }, querySelectorAll(selector) { const selectors = selector.split(","); return this.nodes.filter(node => selectors.some(part => { part = part.trim(); if (part.startsWith("#")) return node.id === part.slice(1); if (part.startsWith(".")) return node.className.split(/\s+/).includes(part.slice(1)); const match = part.match(/^\[data-([a-z-]+)\]$/); return match && Object.hasOwn(node.dataset, match[1].replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())); })); } };
for (const match of html.matchAll(/<([a-z][a-z0-9-]*)([^>]*)>/gi)) {
  const node = new Element(match[1]);
  for (const attribute of match[2].matchAll(/([a-z][a-z0-9-]*)(?:="([^"]*)")?/gi)) { const [, key, value] = attribute; if (key.startsWith("data-")) node.dataset[key.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase())] = value; if (key === "id") { node.id = value; document.ids[value] = node; } if (key === "class") node.className = value; if (key === "type") node.type = value; if (key === "checked") node.checked = true; if (key === "disabled") node.disabled = true; if (key === "hidden") node.hidden = true; }
  document.nodes.push(node);
}
// Select defaults are parsed separately; option text/translation is exercised by the app.
for (const [id, value] of Object.entries({ "download-region": "gl", "download-platform": "ios", "download-source": "cdn", "download-language": "all", "app-language": "auto", "listen-address": "127.0.0.1:8080" })) document.ids[id].value = value;
const container = new Element("div");
ui.appendLogRows(container, [{ line: "one" }], document);
const first = container.firstChild;
ui.appendLogRows(container, [{ line: "<img src=x onerror=evil()>" }], document);
assert.strictEqual(container.firstChild, first, "Appending one line must retain the existing line node");
assert.strictEqual(container.childNodes[1].textContent, "<img src=x onerror=evil()>");
ui.appendLogRows(container, Array.from({ length: 500 }, (_, i) => ({ line: String(i) })), document);
assert.strictEqual(container.childNodes.length, 400);
assert.strictEqual(container.firstChild.textContent, "100");
assert.deepStrictEqual(ui.logPage({ logs: [{ cursor: 2, line: "old" }, { cursor: 3, line: "new" }, { cursor: 3, line: "duplicate" }], next_cursor: 3 }, 2), { rows: [{ cursor: 3, line: "new" }], next: 3, truncated: false });
assert.strictEqual(ui.logPage({ logs: [{ cursor: 1, line: "x".repeat(9000) }], next_cursor: -1 }, 0).rows[0].line.length, 8192);
assert.deepStrictEqual(ui.languageChoices("jp"), ["ja"]);
assert.deepStrictEqual(ui.downloadPayload("cdn", "gl", "ios", "ko", false), { action: "download_packs", region: "gl", platform: "ios", language: "ko" });
assert.deepStrictEqual(ui.downloadPayload("archive", "gl", "ios", "ko", false), { action: "download_archive", region: "gl", platform: "ios", language: "ko", missing_only: true });
assert.strictEqual(ui.downloadPayload("cdn", "both", "both", "all", true).action, "download_archive");
assert.throws(() => ui.downloadPayload("archive", "jp", "ios", "en", false));
assert.strictEqual(ui.configValue(1, "0", "example"), 0);
assert.strictEqual(ui.configValue(false, false, "example"), false);
assert.deepStrictEqual(ui.configValue({}, '{"custom":[1,"x"]}', "custom"), { custom: [1, "x"] });
assert.strictEqual(ui.configValue(null, "null", "nullable"), null);
assert.throws(() => ui.configValue(1, "NaN", "example"));
for (const [value, minutes] of [["0", 0], [" 90 ", 90], ["10080", 10080], ["10081", null], ["", null], ["-1", null], ["1.5", null], ["1e3", null]]) assert.strictEqual(ui.autoStopMinutes(value), minutes, value);
assert.throws(() => ui.configValue({}, "{invalid", "example"));
assert.strictEqual(ui.progressValue({ progress: { completed: 5, total: 10 } }), 0.5);
assert.strictEqual(ui.progressValue({ progress: { completed: 5, total: 0 } }), null);
// Actual Go/Archive download packets use *_files and *_bytes, not generic totals.
const actualProgress = { completed_files: 5, total_files: 10, completed_bytes: 500, total_bytes: 1000, transferred_bytes: 2000, percent: 99 };
assert.strictEqual(ui.progressValue({ progress: actualProgress }), 0.5);
assert.strictEqual(ui.progressValue({ progress: { ...actualProgress, completed_bytes: 250 } }), 0.25, "Prefer completed bytes; do not add transfer bytes or trust a separate percent");
assert.strictEqual(ui.progressValue({ progress: { completed_files: 5, total_files: 10, completed_bytes: 500 } }), 0.5, "Missing byte total falls back to valid file counts");
assert.strictEqual(ui.progressValue({ progress: { completed_files: 5, total_files: 10, completed_bytes: 0, total_bytes: 0 } }), 0.5);
assert.strictEqual(ui.progressValue({ progress: { completed_files: 0, total_files: 0, completed_bytes: 0, total_bytes: 0 } }), null);
assert.strictEqual(ui.progressValue({ progress: { completed_files: 5, completed_bytes: 500 } }), null, "Partial counters must not fabricate a denominator");
assert.strictEqual(ui.progressValue({ progress: { completed_files: 10, total_files: 10, completed_bytes: 1000, total_bytes: 1000 }, status: "done" }), 1);
assert.strictEqual(ui.progressValue({ progress: { completed_files: 0, total_files: 0 }, status: "done" }), null, "Completion status alone must not invent a percent");
assert.strictEqual(ui.progressValue({ progress: { completed_files: 5, total_files: 10, completed_bytes: -1, total_bytes: 1000 } }), 0.5);
assert.strictEqual(ui.progressDetails({ progress: actualProgress }, "en"), "5 / 10 files · 500 B / 1000 B");
assert.strictEqual(ui.progressDetails({ progress: { completed_files: 5, completed_bytes: 1024 } }, "en"), "5 / ? files · 1.0 KiB / ?");
assert.strictEqual(ui.progressDetails({ progress: actualProgress }, "ko").includes("개 파일"), true);

for (const key of [...html.matchAll(/data-t="([^"]+)"/g)].map(match => match[1])) assert(ui.WORDS[key], "Missing translation: " + key);
for (const [key, values] of Object.entries(ui.WORDS)) assert(values.length === 3 && values.every(value => typeof value === "string" && value.length), "Incomplete language: " + key);
[[/notice/i, /unused.account/i], [/공지/, /사용하지 않는 계정/], [/お知らせ/, /使われていないアカウント/]].forEach((wanted, index) => wanted.forEach(pattern => assert(pattern.test(ui.WORDS.legacyServerAdmin[index]), "The server administration link names the notices and the unused accounts: " + pattern)));
assert(html.includes('data-t="legacyServerAdmin">' + ui.WORDS.legacyServerAdmin[0] + "</a>"), "The server administration link starts with its English words");
assert(html.includes('id="elichika-releases" href="https://github.com/tagundo/elichika/releases" target="_blank" rel="noopener noreferrer" data-t="viewReleases"'));
assert(html.includes("https://gamebanana.com/games/20519"));
assert(html.includes("https://ayakamods.com/games/love-live-school-idol-festival-all-stars.217/"));

let failState = false, refuseAction = null;
let backend = { schema: 1, show_setup:true, server: { connection_help:{kind:"files",ko:"팩 확인"}, ready: true, state: "running", endpoint: "http://127.0.0.1:8080" }, job: null, logs: [{ cursor: 1, line: "initial" }], next_cursor: 1, archive: { available: false, error: "Archive publication is pending." }, preferences: { language: "auto", listen_address: "127.0.0.1:8080" }, confirmations: { rebuild_assets: "rebuild-token", reset_accounts: "reset-token", download_packs: "download-token", save_settings: "save-token" } };
const calls = [], timers = new Map(), nativeCalls = [], sizeCalls = [], languageCalls = []; let timerId = 0, settingsJobId = 11;
let nativeReply = { path: "/external/library", active_path: "/app/library", external: true, requires_restart: true, applied: false, access_lifetime:"until_reboot", persistence_warning:"native warning" };
let nativeUISize = "slightlySmall";
let nativeStatus = { asset_directory: "/app/library", next_asset_directory: "/app/library", restart_required: false };
const window = { document, ElichikaUnifiedNavigation: true, ElichikaIOSLanguage: "ko", navigator: { language: "en-US" }, localStorage: { getItem: () => null, setItem() {} }, setTimeout: fn => { timers.set(++timerId, fn); return timerId; }, clearTimeout: id => timers.delete(id), events: {}, addEventListener(name, fn) { this.events[name] = fn; }, ElichikaIOS: { async request(action, args) { if (action === "setUILanguage") { languageCalls.push(args.language); return { language: args.language }; } if (action === "appUISize") { if (args.size) { sizeCalls.push(args.size); if (args.size === "small") throw new Error("Cannot save UI size"); nativeUISize = args.size; } return {size: nativeUISize}; } nativeCalls.push(action); if(action === "status")return nativeStatus;if(nativeReply instanceof Error)throw nativeReply;return nativeReply; } }, async fetch(url, options) { calls.push({ url, options, body: options.body ? JSON.parse(options.body) : undefined }); const body = options.body ? JSON.parse(options.body) : null;
  if (url.startsWith("/ios/api/state") && failState) throw new Error("Fixture network failure");
  if (url.startsWith("/ios/api/state")) return { ok: true, status: 200, json: async () => backend };
  if (url === "/ios/api/settings" && options.method === "GET") { backend = { ...backend, job: { id: 10, action: "read_settings", status: "done", running: false, result: { config: { server_address: "127.0.0.1:8080", cdn_server: "https://cdn.example/", cdn_cache: true, timezone: "Asia/Tokyo", tap_bond_gain: 123, unknown_future_field: { preserve: [1, "yes"] } }, preferences: { language: "auto", listen_address: "127.0.0.1:8080" } } } }; return { ok: true, status: 202, json: async () => ({ job: backend.job }) }; }
  if (url === "/ios/api/settings") {
    if (body.config.server_address !== body.preferences.listen_address) return { ok: false, status: 400, json: async () => ({ code: "LISTEN_MISMATCH", error: "server_address must match the chosen app listen address." }) };
    backend = { ...backend, preferences: body.preferences, job: { id: settingsJobId++, action: "save_settings", running: false, status: "done", result: { config: body.config, preferences: body.preferences } } };
    return { ok: true, status: 202, json: async () => ({ job: backend.job }) };
  }
  if (url === "/ios/api/action" && refuseAction) return { ok: false, status: 409, json: async () => refuseAction };
  if (url === "/ios/api/action") { if (body.action === "setup_seen") backend.show_setup=false; if (body.action === "start") backend.server = { ready: true, state: "running" }; if (body.action === "stop") backend.server = { ready: false, state: "stopped" }; return { ok: true, status: 202, json: async () => ({ server: backend.server }) }; }
  throw new Error("Unexpected request: " + url);
} };
vm.runInNewContext(code, { window, module: { exports: {} }, console });
const tick = async () => { for (let i = 0; i < 8; ++i) await Promise.resolve(); };
(async () => {
  await tick();
  assert.strictEqual(document.documentElement.lang, "ko");
  assert.strictEqual(window.ElichikaManagementReady, true);
  assert.strictEqual(document.ids["elichika-releases"].textContent, "배포 목록 보기");
  assert.strictEqual(document.ids["initial-guide"].open,true);
  assert.strictEqual(document.ids["connection-tip"].textContent,"팩 확인");
  document.ids["connection-action"].onclick();
  assert.strictEqual(window.ElichikaManagementProof.page,"downloads");
  await document.ids["setup-seen"].emit("click"); await tick();
  assert.strictEqual(document.ids["initial-guide"].hidden,true);
  assert.strictEqual(document.ids["management-navigation"].hidden, true, "Native navigation replaces the second tab strip");
  assert.strictEqual(window.ElichikaManagementNavigate("server_settings"), true);
  assert.strictEqual(window.ElichikaManagementProof.page, "server");
  assert.strictEqual(window.ElichikaManagementNavigate("server"), true);
  assert.strictEqual(window.ElichikaManagementProof.page, "home");
  assert.strictEqual(window.ElichikaManagementNavigate("unknown"), false);
  window.ElichikaIOSLanguage = "ja";
  window.ElichikaManagementSetLanguage("ja");
  assert.strictEqual(document.ids["elichika-releases"].textContent, "リリース一覧");
  assert.strictEqual(document.documentElement.lang, "ja", "The native app can update the retained management page");
  assert.deepStrictEqual(languageCalls, []);
  document.ids["ui-language"].value = "ko";
  await document.ids["ui-language"].emit("change");
  assert.deepStrictEqual(languageCalls, ["ko"]);
  assert.strictEqual(window.ElichikaIOSLanguage, "ko");
  const uiSize = document.ids["app-ui-size"];
  assert.strictEqual(document.ids["app-ui-size-field"].hidden, false);
  assert.strictEqual(uiSize.value, "slightlySmall", "A saved native size is restored");
  uiSize.value = "large";
  await uiSize.emit("change");
  await tick();
  assert.deepStrictEqual(sizeCalls, ["large"]);
  assert.strictEqual(uiSize.value, "large");
  assert.strictEqual(uiSize.disabled, false);
  uiSize.value = "small";
  await uiSize.emit("change");
  await tick();
  assert.strictEqual(uiSize.value, "large", "Keep the last saved size when the bridge rejects an update");
  assert.strictEqual(uiSize.disabled, false);
  const proof = await window.ElichikaManagementProbe();
  assert(proof.javascript_ready && proof.state_fetch && proof.controls_present && proof.native_binding);
  assert.strictEqual(window.ElichikaManagementProof.server_ready, true);
  assert.strictEqual(document.ids.logs.childNodes.length, 1);
  assert.strictEqual(document.ids["download-all"].disabled, true, "Unpublished archive must be disabled");
  assert(document.ids["archive-state"].textContent.includes("pending"));
  const restart = document.ids["server-restart"];
  assert.strictEqual(restart.disabled, false);
  const beforeRestart = calls.length;
  await restart.emit("click"); await tick();
  assert.deepStrictEqual(calls.slice(beforeRestart).filter(c => c.url === "/ios/api/action").map(c => c.body.action), ["restart"]);
  backend.job = { id: 42, action: "download_packs", status: "running", running: true, cancellable: true, progress: actualProgress };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(restart.disabled, true);
  assert.strictEqual(document.ids["job-progress"].value, 0.5);
  assert(document.ids["job-counts"].textContent.includes("5 / 10"));
  assert(document.ids["job-counts"].textContent.includes("500 B / 1000 B"));
  backend.job = { ...backend.job, running: false, status: "done", progress: { completed_files: 10, total_files: 10, completed_bytes: 1000, total_bytes: 1000 } };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["job-progress"].value, 1);
  backend.job = { id: 43, action: "download_archive", running: false, status: "done", progress: { completed_files: 0, total_files: 0, completed_bytes: 0, total_bytes: 0 } };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["job-progress"].hidden, true, "A completed job with no usable total must not keep animating an indeterminate bar");
  backend.job = null;
  await document.ids["server-reload"].emit("click"); await tick();

  const count = calls.length;
  document.hidden = true; document.listeners.visibilitychange(); await tick();
  assert.strictEqual(timers.size, 0, "Hidden pages must stop the polling timer");
  assert.strictEqual(calls.length, count);
  document.hidden = false; document.listeners.visibilitychange(); await tick();
  assert(calls.length > count);
  assert.strictEqual(document.ids.logs.childNodes.length, 1, "Duplicate cursor must not redraw/add lines");
  assert.strictEqual(document.ids["auto-stop-form"].hidden, true, "A runtime without the timer shows no control for it");
  assert.strictEqual(document.ids["log-share"].hidden, true);
  assert.strictEqual(document.ids["legacy-server-admin"].href, "/ios/server/webui/admin/?l=ko");
  backend = { ...backend, auto_stop: { minutes: 30, minutes_left: 12 }, log_file: "/data/logs/elichika.log" };
  await document.ids["server-reload"].emit("click"); await tick();
  const minutes = document.ids["auto-stop-minutes"];
  assert.strictEqual(minutes.value, "30");
  assert.strictEqual(document.ids["auto-stop-left"].textContent, "12분 뒤 자동 종료합니다.");
  document.activeElement = minutes; minutes.value = "4x";
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(minutes.value, "4x", "Polling must not overwrite the typed value");
  await document.ids["auto-stop-form"].emit("submit"); await tick();
  assert.strictEqual(document.ids.error.textContent, ui.text("autoStopInvalid", "ko"));
  assert(!calls.some(call => call.body?.action === "auto_stop"));
  minutes.value = "45"; await document.ids["auto-stop-form"].emit("submit"); await tick();
  assert.deepStrictEqual(calls.find(call => call.body?.action === "auto_stop").body, { action: "auto_stop", minutes: 45 });
  document.activeElement = null;
  assert.strictEqual(document.ids["log-share"].hidden, false);
  await document.ids["log-share"].emit("click"); await tick();
  assert.strictEqual(nativeCalls.at(-1), "export");
  const rebuild = document.nodes.find(node => node.dataset.maintenance === "rebuild_assets");
  await rebuild.emit("click"); assert(document.ids["confirm-dialog"].open);
  assert(!calls.some(call => call.body?.action === "rebuild_assets"), "No maintenance before confirmation");
  await document.ids["confirm-continue"].emit("click"); await tick();
  const made = calls.find(call => call.body?.action === "rebuild_assets");
  assert.strictEqual(made.body.confirmation, "STOP_SERVER");assert.strictEqual(made.body.confirmation_token, "rebuild-token");
  const progressOnly = document.nodes.find(node => node.dataset.maintenance === "reset_progress");
  await progressOnly.emit("click"); await document.ids["confirm-continue"].emit("click"); await tick();
  assert.strictEqual(document.ids["reset-prompt"].textContent,ui.text("typeProgress","ko"));
  assert(!calls.some(call => call.body?.action === "reset_progress"));
  document.ids["reset-value"].value = "RESET"; await document.ids["confirm-continue"].emit("click"); await tick();
  assert.strictEqual(calls.find(call => call.body?.action === "reset_progress").body.reset_confirmation, "RESET_PROGRESS_ONLY");
  const reset = document.nodes.find(node => node.dataset.maintenance === "reset_accounts");
  await reset.emit("click"); await document.ids["confirm-continue"].emit("click"); await tick();
  assert.strictEqual(document.ids["reset-label"].hidden, false);
  await document.ids["confirm-continue"].emit("click"); await tick();
  assert(!calls.some(call => call.body?.action === "reset_accounts"), "Reset must require exact typed confirmation");
  document.ids["reset-value"].value = "RESET"; await document.ids["confirm-continue"].emit("click"); await tick();
  assert.strictEqual(calls.find(call => call.body?.action === "reset_accounts").body.reset_confirmation, "RESET_SERVER_AND_ACCOUNTS");
  const load = document.nodes.find(node => node.className.split(/\s+/).includes("load-settings"));
  await load.emit("click"); await tick();
  assert(!document.ids["server-settings-form"].hidden);
  assert.strictEqual(document.ids.notice.textContent, ui.text("loaded", "ko"));
  document.ids["ui-language"].value = "en"; await document.ids["ui-language"].emit("change");
  assert.strictEqual(document.ids.notice.textContent, ui.text("loaded", "en"), "Existing loaded notice must follow KO→EN display changes");
  document.ids["ui-language"].value = "ko"; await document.ids["ui-language"].emit("change");
  const cdn = document.ids["cdn-address"]; assert.strictEqual(cdn.value, "https://cdn.example/");
  cdn.value = "https://new.example/"; document.ids["listen-address"].value = "0.0.0.0:8080";
  const navigationCalls = calls.length;
  window.ElichikaManagementNavigate("downloads");window.ElichikaManagementNavigate("app_settings");
  assert.strictEqual(cdn.value, "https://new.example/", "Native navigation must retain the actual unsaved form controls");
  assert.strictEqual(calls.length, navigationCalls, "Changing a destination does not reload its document or fetch a new form");
  await document.ids["app-settings-form"].emit("submit"); await document.ids["confirm-continue"].emit("click"); await tick();
  const saved = calls.find(call => call.url === "/ios/api/settings" && call.options.method === "POST");
  assert.strictEqual(saved.body.config.cdn_server, "https://new.example/");
  assert.deepStrictEqual(saved.body.config.unknown_future_field, { preserve: [1, "yes"] });
  assert.strictEqual(saved.body.config.tap_bond_gain, 123);
  assert.strictEqual(saved.body.preferences.listen_address, "0.0.0.0:8080");
  assert.strictEqual(saved.body.config.server_address, "0.0.0.0:8080", "App LAN choice must update the full Go config as well as preferences");
  assert.strictEqual(saved.body.preferences.language, "auto");
  assert.strictEqual(saved.body.confirmation_token, "save-token");
  assert.strictEqual(document.ids.notice.textContent, ui.text("saved", "ko"));
  document.ids["ui-language"].value = "en"; await document.ids["ui-language"].emit("change");
  assert.strictEqual(document.ids.notice.textContent, ui.text("saved", "en"));
  document.ids["ui-language"].value = "ko"; await document.ids["ui-language"].emit("change");

  // Editing the corresponding server field must synchronize back to the App
  // listener preference and satisfy the same backend mismatch guard.
  assert.strictEqual(saved.body.config.disable_login_bonus, false);
  const bonus = document.ids["config-fields"].childNodes.find(label => label.childNodes.some(node => node.className === "key mono" && node.textContent === "disable_login_bonus")).childNodes.find(node => node.tagName === "INPUT");
  assert.strictEqual(bonus.type, "checkbox");
  assert.strictEqual(bonus.checked, false);
  bonus.checked = true;
  const addressControl = document.ids["config-fields"].childNodes.find(label => label.childNodes.some(node => node.className === "key mono" && node.textContent === "server_address")).childNodes.find(node => node.tagName === "SELECT");
  assert.strictEqual(addressControl.value, "0.0.0.0:8080");
  addressControl.value = "127.0.0.1:8080"; await addressControl.emit("change");
  assert.strictEqual(document.ids["listen-address"].value, "127.0.0.1:8080");
  await document.ids["server-settings-form"].emit("submit"); await document.ids["confirm-continue"].emit("click"); await tick();
  const localSaved = calls.filter(call => call.url === "/ios/api/settings" && call.options.method === "POST").at(-1);
  assert.strictEqual(localSaved.body.config.disable_login_bonus, true);
  assert.strictEqual(localSaved.body.config.server_address, "127.0.0.1:8080");
  assert.strictEqual(localSaved.body.preferences.listen_address, "127.0.0.1:8080");
  assert.deepStrictEqual(localSaved.body.config.unknown_future_field, { preserve: [1, "yes"] });
  assert(!document.ids.error.textContent.includes("LISTEN_MISMATCH"));

  await document.ids["choose-library"].emit("click"); await tick();
  assert(nativeCalls.includes("chooseAssetDirectory")); assert.strictEqual(document.ids["library-current"].textContent, "/app/library");
  assert.strictEqual(document.ids["library-next"].textContent, "/external/library");
  assert.strictEqual(document.ids["library-pending"].hidden, false, "A saved bookmark does not claim to switch active runtime paths");
  assert.strictEqual(document.ids["library-next-access"].hidden, false);
  assert.strictEqual(document.ids["library-next-access"].textContent, ui.text("temporaryFolderAccess", "ko"));
  assert(document.ids.notice.textContent.includes("다시"));
  document.ids["ui-language"].value = "en"; await document.ids["ui-language"].emit("change");
  assert.strictEqual(document.ids.notice.textContent, ui.text("restartLibrary", "en"));
  assert.strictEqual(document.ids["library-next-access"].textContent, ui.text("temporaryFolderAccess", "en"));

  nativeReply = new Error("Could not access /Volumes/Assets/packs: activate security scope first");
  await document.ids["choose-library"].emit("click");await tick();
  assert(document.ids.error.textContent.includes("/Volumes/Assets/packs"));
  assert.strictEqual(document.ids.notice.hidden, true, "A picker failure must remove the old success notice");
  assert.strictEqual(document.ids["library-current"].textContent, "/app/library");
  assert.strictEqual(document.ids["library-next"].textContent, "/external/library", "Failure keeps the previously saved pending folder");
  nativeReply = { cancelled:true };
  await document.ids["choose-library"].emit("click");await tick();
  assert.strictEqual(document.ids["library-next"].textContent, "/external/library");
  assert.strictEqual(document.ids.notice.hidden, true);
  nativeReply = { path:"/unconfirmed" };
  await document.ids["choose-library"].emit("click");await tick();
  assert.strictEqual(document.ids.error.textContent, ui.text("libraryReplyInvalid", "en"));
  assert.strictEqual(document.ids.notice.hidden, true);
  nativeReply = { path:"/app/library",active_path:"/app/library",requires_restart:false,applied:true,external:false };
  const nativeBefore = nativeCalls.length;
  await document.ids["default-library"].emit("click");await tick();
  assert.strictEqual(nativeCalls.length, nativeBefore, "Going back to the default folder must ask first");
  assert.strictEqual(document.ids["confirm-dialog"].open, true);
  assert.strictEqual(document.ids["confirm-message"].textContent, ui.text("defaultLibraryConfirm", "en"));
  await document.ids["confirm-continue"].emit("click");await tick();
  assert.strictEqual(nativeCalls.at(-1), "restoreDefaultAssetDirectory");
  assert.strictEqual(document.ids["library-pending"].hidden, true);
  assert.strictEqual(document.ids["library-next-access"].hidden, true);
  assert.strictEqual(document.ids["library-active-access"].hidden, true, "App-owned storage does not show an irrelevant permission warning");
  assert.strictEqual(document.ids.notice.textContent, ui.text("libraryApplied", "en"));

  // Interface review: sentences from management.py in the page language, and the next step after a job.
  assert.strictEqual(ui.jobMessageText("Waiting for the local server to drain.", "ko"), ui.text("jobWaiting", "ko"));
  assert.strictEqual(ui.jobMessageText("Running rebuild_assets…", "ja"), ui.text("jobRunning", "ja"));
  assert.strictEqual(ui.jobMessageText("A sentence this page does not know.", "ko"), "A sentence this page does not know.");
  assert.strictEqual(ui.jobMessageText("constructor", "ko"), "constructor");
  assert.strictEqual(ui.errorCodeText("toString", "ko"), null);
  assert.strictEqual(ui.scopeLabel({ region: "gl", platform: "ios", language: "all" }, "ko"), "GL · iOS · 모든 게임 언어");
  assert.strictEqual(ui.scopeLabel({ region: "both", platform: "both", language: "all" }, "en"), "GL + JP · Android + iOS · All game languages");
  assert.strictEqual(ui.text("quickGuide", "ko"), "사용 안내");
  assert.strictEqual(ui.text("resetFinal", "ko"), "전부 초기화");
  assert.strictEqual(ui.text("downloadMissing", "ko"), "누락 게임 파일 받기");
  document.ids["ui-language"].value = "ko"; await document.ids["ui-language"].emit("change");
  await document.ids["download-form"].emit("submit");
  assert.strictEqual(document.ids["confirm-scope"].textContent, "GL · iOS · 모든 게임 언어", "The question shows the words of the selects, not codes");
  await document.ids["confirm-cancel"].emit("click");
  backend.server = { ready: false, state: "stopped" };
  backend.job = { id: 77, action: "rebuild_assets", running: false, status: "done", message: "Completed; the local server remains stopped." };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["job-message"].textContent, ui.text("jobDoneStopped", "ko"));
  assert.strictEqual(document.ids.notice.hidden, false);
  assert.strictEqual(document.ids.notice.textContent, ui.text("doneStartServer", "ko"), "A finished job must say that the server is stopped and what to press");
  assert.strictEqual(document.ids["job-start"].hidden, false, "The job card offers Start server while the server is stopped");
  refuseAction = { code: "BUSY", error: "Wait for the current tool or management job before starting the server." };
  await document.ids["job-start"].emit("click"); await tick();
  assert.strictEqual(document.ids.error.textContent, ui.text("errBusy", "ko"), "A known refusal is shown as a plain sentence without its code");
  refuseAction = { code: "FUTURE_CODE", error: "Kept as sent." };
  await document.ids["job-start"].emit("click"); await tick();
  assert.strictEqual(document.ids.error.textContent, "FUTURE_CODE: Kept as sent.", "Unknown refusals keep the server text");
  refuseAction = null;
  await document.ids["job-start"].emit("click"); await tick();
  assert.strictEqual(document.ids["job-start"].hidden, true);
  assert.strictEqual(document.ids.notice.hidden, true, "The reminder goes away once the server runs again");
  backend.server = { ready: false, state: "stopped" };
  backend.job = { id: 78, action: "rebuild_assets", running: false, status: "done", message: "Completed; the local server remains stopped." };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids.notice.textContent, ui.text("doneStartServer", "ko"));
  backend.server = { ready: false, state: "starting" };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids.notice.hidden, true, "The reminder must not say the server is stopped while it is starting");
  assert.strictEqual(document.ids["job-message"].textContent, ui.text("jobDone", "ko"), "The job line must not say the server is stopped while it starts or runs");
  backend.job = { id: 79, action: "rebuild_assets", running: false, status: "done", message: "Completed; the local server remains stopped." };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids.notice.hidden, true, "A finished job seen while the server is starting does not raise the reminder");
  backend.server = { ready: false, state: "failed", error: { code: "GO_FAILED", message: "listen tcp 127.0.0.1:8080: bind: address already in use" } };
  backend.job = { id: 78, action: "rebuild_assets", running: false, status: "error", error: "open /x: no such file", message: "The operation failed; the local server remains stopped." };
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["server-error-help"].hidden, false, "A failed start says what to try next");
  assert(document.ids["job-message"].textContent.startsWith(ui.text("jobFailedStopped", "ko")));
  assert(document.ids["job-message"].textContent.includes("open /x: no such file"), "The real error stays visible");
  backend.server = { ready: true, state: "running", endpoint: "http://127.0.0.1:8080" }; backend.job = null;
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["server-error-help"].hidden, true);
  assert.strictEqual(document.ids["server-status"].textContent, ui.text("serverReady", "ko"));
  document.ids["ui-language"].value = "en"; await document.ids["ui-language"].emit("change");

  assert.strictEqual(document.ids["elichika-releases"].textContent, "View releases");
  failState = true;
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(window.ElichikaManagementReady, false, "Failed real state read must revoke the ready marker");
  const originalFailure = document.ids.error.textContent;
  assert(originalFailure.includes("Fixture network failure"));
  document.ids["ui-language"].value = "ko"; await document.ids["ui-language"].emit("change");
  assert.strictEqual(document.ids.error.textContent, originalFailure, "Actual failure details must not be translated or replaced as a UI notice");
  assert.strictEqual(document.ids["server-status"].textContent, ui.text("statusUnknown", "ko"), "A lost connection must not keep showing the server as running");
  assert.strictEqual(document.ids["server-dot"].classes.has("ready"), false);
  failState = false;
  await document.ids["server-reload"].emit("click"); await tick();
  assert.strictEqual(document.ids["server-status"].textContent, ui.text("serverReady", "ko"));
  assert.strictEqual(document.ids["server-dot"].classes.has("ready"), true);
  assert.strictEqual(document.ids.error.hidden, true);

  window.events.pagehide(); assert.strictEqual(timers.size, 0);
  console.log("PASS management UI: incremental capped logs, hidden-page polling, download scopes/Archive gate, maintenance/reset confirmation, complete config preservation, native external folder and 3-language labels");
})().catch(error => { console.error(error); process.exitCode = 1; });
