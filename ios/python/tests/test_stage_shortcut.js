"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

async function test() {
  const calls = [];
  const ctx = vm.createContext({
    window: { addEventListener() {} },
    fetch: async url => {
      assert.equal(url, "/api/tools");
      return { json: async () => ({ tools: [{id: "sifac_stage"}, {id: "game_quality"}] }) };
    },
    selected: id => calls.push(id)
  });
  vm.runInContext(fs.readFileSync(path.resolve(__dirname, "../../../adminui/web/ui/app.js"), "utf8"), ctx);
  vm.runInContext("renderToolList = () => {}; selectTool = id => { state.currentTool = {id}; selected(id); }", ctx);
  const open = ctx.window.ElichikaOpenSifacStage;
  assert.equal(open(), false);
  await ctx.loadTools();
  assert.deepEqual(calls, ["sifac_stage"]);
  assert.equal(open(), true);
  assert.equal(calls.length, 1);
  vm.runInContext("state.currentTool = null; state.running = true;", ctx);
  assert.equal(open(), false);
  vm.runInContext("state.running = false; state.tools = [{id: 'other'}]", ctx);
  assert.equal(open(), false);
  await ctx.loadTools();
  assert.equal(calls.length, 1);
  assert.equal(open(), true);
  assert.equal(calls.length, 2);
  const quality = ctx.window.ElichikaOpenGameQuality;
  vm.runInContext("state.tools = []", ctx);
  assert.equal(open(), false);
  assert.equal(quality(), false);
  await ctx.loadTools();
  assert.equal(quality(), true);
  assert.deepEqual(calls, ["sifac_stage", "sifac_stage", "game_quality"]);
  vm.runInContext("state.running = true", ctx);
  assert.equal(quality(), false);
  assert.equal(calls.length, 3);
}
test().catch(err => { console.error(err); process.exitCode = 1; });
