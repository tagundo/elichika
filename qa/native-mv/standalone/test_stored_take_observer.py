"""The stored take probe of the QA observer (registered_observer.js) against a fake engine under Node.

The probe runs on a device only once (G6), so its graph walk, ring, drain and spec checks are exercised here: the
observer's stored take block runs with stand-ins for the mv_runtime_dump helpers it calls (the real DENY pattern,
listItems and timelineTracks are taken from qa-mvdump/mv_runtime_dump.js) and a fake playable graph behind the
engine internal calls.
"""

import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest


HERE = Path(__file__).resolve().parent
OBSERVER = HERE / "registered_observer.js"
DUMP = HERE.parents[2] / "qa-mvdump/mv_runtime_dump.js"
BLOCK = "  // ---------------------------------------------------------------- stored SIFAC stage takes"

HARNESS = r"""
const assert = require('node:assert/strict');
const NO_MIXER = __NO_MIXER__;
const view = new DataView(new ArrayBuffer(1 << 20));
let heapTop = 16, frameCount = 100, resolved = [], liveCalls = [];
class P {
  constructor(a) { this.a = a; }
  add(k) { return new P(this.a + k); }
  isNull() { return this.a === 0; }
  equals(o) { return !!o && o.a === this.a; }
  toString() { return '0x' + this.a.toString(16); }
  readPointer() { return new P(Number(view.getBigUint64(this.a, true))); }
  writePointer(p) { view.setBigUint64(this.a, BigInt(p.a), true); }
  readU32() { return view.getUint32(this.a, true); }
  writeU32(v) { view.setUint32(this.a, v, true); }
  readFloat() { return view.getFloat32(this.a, true); }
}
const Memory = {
  alloc(n) { const p = new P(heapTop); heapTop += Math.ceil(n / 16) * 16; return p; },
  allocUtf8String(s) { const p = Memory.alloc(16); p.text = s; return p; },
};
function ptr(text) { return new P(parseInt(text, 16)); }
function f32(values) {
  const p = Memory.alloc(4 * values.length);
  values.forEach((v, i) => view.setFloat32(p.a + 4 * i, v, true));
  return {handle: p, isNull: () => false};
}
let nextId = 1;
function object(name, extra) {
  const o = Object.assign({name, id: nextId++, handle: Memory.alloc(16), fields: {}, dead: false}, extra || {});
  objects.set(o.handle.a, o);
  return o;
}
const objects = new Map();
// --- the dump helpers the block calls
__DENY__
const CAPS = {timelineTracks: 256};
const Il2Cpp = {
  Array: class {},
  string: s => s,
  Object: function (p) { return objects.get(p.a); },
  api: {resolveInternalCall: p => { resolved.push(p.text); const f = icalls[p.text]; return f ? Object.assign(new P(1), {fn: f}) : new P(0); }},
};
function NativeFunction(handle, ret, args) {
  assert.ok(Array.isArray(args));
  return (...values) => { liveCalls.push(handle.fn.name); return handle.fn(...values); };
}
function isObj(v) { return !!v && !!v.handle && !v.handle.isNull(); }
function alive(v) { return isObj(v) && !v.dead; }
function refValue(v) { return isObj(v) ? v : null; }
function fv(o, name) { return isObj(o) ? o.fields[name] : undefined; }
function items(array, cap) { const out = (array.elements || []).slice(0, cap); out.total = (array.elements || []).length; return out; }
function iid(v) { return isObj(v) ? v.id : null; }
function nameOf(ctx, o) { return o.name; }
function trOf(ctx, o) { return o.transform || o; }
function isA(v, klass) { return !!klass && v.klass === klass.name; }
function enumInt(v) { return typeof v === 'number' ? v : null; }
function str(v) { return typeof v === 'string' ? v : null; }
function short(e) { return String(e && e.message || e).slice(0, 160); }
function clampInt(value, low, high, fallback) { const n = Number(value); return isFinite(n) ? Math.max(low, Math.min(high, Math.round(n))) : fallback; }
function requireReady() {}
function cls(ctx, key) { return key === 'LiveMusicMachine' ? {name: key} : null; }
function staticValue(klass, name) { return world.machine; }
function liveRef(v) { return alive(v) ? v : null; }
function synchronizerOf(machine) { return world.sync; }
function componentsOf(ctx, node, klass, cap) { return node.renderers || []; }
function Ctx() { this.calls = 0; this.errors = []; }
Ctx.prototype.err = function (at, error) { this.errors.push({at, error: short(error)}); };
const queue = [];
const H = {
  onMain(fn) { return new Promise((resolve, reject) => queue.push(() => { try { resolve(fn()); } catch (e) { reject(e); } })); },
  findClass(name) { return world.classes[name] || null; },
  fullType(o) { return o.klass; },
};
function inv(ctx, className, name, holder, args) {
  ctx.calls++;
  const key = className + '::' + name;
  switch (key) {
    case 'UnityEngine.Time::get_frameCount': return frameCount;
    case 'UnityEngine.Time::get_time': return frameCount / 60;
    case 'UnityEngine.Time::get_deltaTime': return 1 / 60;
    case 'UnityEngine.Time::get_realtimeSinceStartup': return frameCount / 60 + 3;
    case 'UnityEngine.Playables.PlayableDirector::get_time': return holder.time;
    case 'UnityEngine.Playables.PlayableDirector::get_playableAsset': return holder.asset;
    case 'UnityEngine.GameObject::Find': return world.gameObjects[args[0]] || null;
    case 'UnityEngine.Transform::Find': return holder.children[args[0]] || null;
    case 'UnityEngine.Transform::get_localPosition': return f32(holder.position);
    case 'UnityEngine.Transform::get_localRotation': return f32(holder.rotation);
    case 'UnityEngine.Transform::get_localScale': return f32(holder.scale);
    case 'UnityEngine.Component::get_gameObject': return holder.gameObject;
    case 'UnityEngine.GameObject::get_activeSelf': return holder.active;
    case 'UnityEngine.Shader::PropertyToID': return args[0] === '_TintColor' ? 7 : 8;
    case 'UnityEngine.Renderer::get_sharedMaterials': return {elements: holder.materials};
    case 'UnityEngine.Material::HasProperty': return args[0] in holder.properties;
    case 'UnityEngine.Material::GetFloat': return holder.properties[args[0]];
    case 'UnityEngine.Material::GetColor': return f32(holder.properties[args[0]]);
  }
  throw new Error('unexpected call ' + key);
}
function g(ctx, className, name, holder) { return inv(ctx, className, name, holder, []); }
__TIMELINE__
// --- a fake playable graph behind the engine internal calls
const nodes = new Map();
function node(type, inputs, weights) {
  const p = Memory.alloc(16);
  nodes.set(p.a, {version: 3, type, inputs, weights});
  return {pointer: p.toString(), version: 3};
}
function write(memory, handle) { memory.writePointer(ptr(handle.pointer)); memory.add(8).writeU32(handle.version); }
function read(memory) {
  const n = nodes.get(memory.readPointer().a);
  return n && n.version === memory.add(8).readU32() ? n : null;
}
const icalls = {};
function icall(name, fn) { Object.defineProperty(fn, 'name', {value: name.split('::')[1]}); icalls[name] = fn; }
icall('UnityEngine.Playables.PlayableDirector::GetGraphHandle_Injected', (self, out) => {
  assert.equal(objects.get(self.a), world.director); write(out, world.graph); });
icall('UnityEngine.Playables.PlayableGraph::IsValid_Injected', g => !!read(g));
icall('UnityEngine.Playables.PlayableGraph::GetOutputCount_Injected', g => world.outputs.length);
icall('UnityEngine.Playables.PlayableGraph::GetOutputInternal_Injected', (g, i, out) => {
  assert.ok(i >= 0 && i < world.outputs.length); write(out, world.outputs[i].handle); return true; });
icall('UnityEngine.Playables.PlayableOutputHandle::IsValid_Injected', h => !!read(h));
icall('UnityEngine.Playables.PlayableOutputHandle::GetPlayableOutputType_Injected', h => read(h).type);
icall('UnityEngine.Playables.PlayableOutputHandle::GetSourcePlayable_Injected', (h, out) => write(out, read(h).source));
icall('UnityEngine.Playables.PlayableOutputHandle::GetSourceOutputPort_Injected', h => read(h).port);
icall('UnityEngine.Playables.PlayableOutputHandle::GetWeight_Injected', h => read(h).weight);
icall('UnityEngine.Animations.AnimationPlayableOutput::InternalGetTarget', h => {
  const n = read(h); assert.ok(n.type.equals(world.types.output)); return n.target.handle; });
icall('UnityEngine.Playables.PlayableHandle::IsValid_Injected', h => !!read(h));
icall('UnityEngine.Playables.PlayableHandle::GetPlayableType_Injected', h => read(h).type);
icall('UnityEngine.Playables.PlayableHandle::GetInputCount_Injected', h => read(h).inputs.length);
icall('UnityEngine.Playables.PlayableHandle::GetInputHandle_Injected', (h, i, out) => {
  const n = read(h); assert.ok(n && i >= 0 && i < n.inputs.length); write(out, n.inputs[i]); });
icall('UnityEngine.Playables.PlayableHandle::GetInputWeightFromIndex_Injected', (h, i) => {
  const n = read(h); assert.ok(n && i >= 0 && i < n.inputs.length); return n.weights[i]; });
// --- the world: a rig with a stored joint and two probes, a Timeline asset with one child track, a graph
const world = {classes: {}, gameObjects: {}};
for (const name of ['UnityEngine.Playables.PlayableDirector', 'UnityEngine.Renderer',
                    'UnityEngine.Animations.AnimationPlayableOutput', 'UnityEngine.Animations.AnimationLayerMixerPlayable',
                    'UnityEngine.Playables.ScriptPlayableOutput']) {
  const typeObject = Memory.alloc(16);
  world.classes[name] = {name, type: {object: {handle: typeObject}}};
}
world.types = {output: world.classes['UnityEngine.Animations.AnimationPlayableOutput'].type.object.handle,
  layer: world.classes['UnityEngine.Animations.AnimationLayerMixerPlayable'].type.object.handle,
  script: world.classes['UnityEngine.Playables.ScriptPlayableOutput'].type.object.handle, other: Memory.alloc(16)};
const joint = object('flag', {position: [0, 1, 2], rotation: [0, 0, 0.6, 0.8], scale: [1, 1, 1], children: {}});
const laserGo = object('laser', {active: true});
const laser = object('laser', {gameObject: laserGo, children: {}});
const material = object('lampMaterial', {properties: {7: [0.25, 0.5, 1, 1]}});
const lamp = object('lamp', {renderers: [object('lampRenderer', {materials: [material]})], children: {}});
const rigTransform = object('ElichikaStageRig', {children: {'a/flag': joint, laser, lamp}});
world.gameObjects.ElichikaStageRig = object('ElichikaStageRig', {transform: rigTransform});
function list(values) { return object('List', {fields: {_items: Object.assign(new Il2Cpp.Array(), {elements: values}), _size: values.length}}); }
const clip = object('clip', {fields: {m_Start: 0.5, m_Duration: 2.25, m_ClipIn: 1.125, m_TimeScale: 1, m_PreExtrapolationMode: 1,
  m_PostExtrapolationMode: 1, m_PreExtrapolationTime: 0.5, m_PostExtrapolationTime: 1e6, m_EaseInDuration: 0,
  m_EaseOutDuration: 0, m_BlendInDuration: -1, m_BlendOutDuration: -1, m_DisplayName: 'balloon',
  m_Asset: object('AnimationPlayableAsset(Clone)', {fields: {m_Clip: object('ElichikaTake/015_balloon#0/balloon')}})}});
const child = object('ElichikaTake/015_balloon#0', {klass: 'UnityEngine.Timeline.AnimationTrack', fields: {m_Clips: list([clip]), m_Children: list([])}});
// As in the stock stage Timelines: the stage track is fx_stg_..._root under StageEffect/Expert/Control (depth 3), so
// its child override tracks are at depth 4.
const stageTrack = object('fx_stg_so2035_02_root', {klass: 'UnityEngine.Timeline.AnimationTrack', fields: {m_Clips: list([]), m_Children: list([child])}});
function group(name, children) { return object(name, {klass: 'UnityEngine.Timeline.GroupTrack', fields: {m_Clips: list([]), m_Children: list(children)}}); }
const camera = object('Camera', {klass: 'UnityEngine.Timeline.AnimationTrack', fields: {m_Clips: list([]), m_Children: list([])}});
const asset = object('timeline', {fields: {m_Tracks: list([camera, group('StageEffect', [group('Expert', [group('Control', [stageTrack])])])])}});
world.director = object('director', {klass: 'UnityEngine.Playables.PlayableDirector', asset, time: 0});
world.sync = object('sync', {fields: {timelineDirector: world.director}});
world.machine = object('machine');
function build(weights) {
  for (const old of nodes.values()) old.version++;  // a rebuilt graph destroys its nodes: old handles go stale
  // NO_MIXER: the layer mixer's type is not the one the probe looks for, so the stage output walk finds no mixer.
  const layer = node(NO_MIXER ? world.types.other : world.types.layer,
                     [node(world.types.other, [], []), node(world.types.other, [], []), node(world.types.other, [], [])], weights);
  const wrapper = node(world.types.other, [layer], [1]);
  const timeline = node(world.types.other, [node(world.types.other, [], []), wrapper], [1, 1]);
  world.layer = layer;
  world.graph = node(world.types.other, [], []);
  world.outputs = [
    {handle: node(world.types.script, [], [])},
    {handle: node(world.types.output, [], [])},
    {handle: node(world.types.output, [], [])},
  ];
  Object.assign(nodes.get(ptr(world.outputs[0].handle.pointer).a), {weight: 1});
  Object.assign(nodes.get(ptr(world.outputs[1].handle.pointer).a), {weight: 1, target: object('Camera'), source: timeline, port: 0});
  Object.assign(nodes.get(ptr(world.outputs[2].handle.pointer).a), {weight: 1, target: object('ElichikaStageRig'), source: timeline, port: 1});
}
build([1, 1, 1]);
function frame(advance) {
  if (advance !== false) { frameCount++; world.director.time = (frameCount - 100) / 60; joint.position = [frameCount / 64, 1, 2]; }
  queue.splice(0).forEach(callback => callback());
}
const rpc = {exports: {}};
__BLOCK__
async function call(options) { const result = rpc.exports.registeredstoredtakes(options); frame(false); return await result; }
(async () => {
  const spec = {rig: 'ElichikaStageRig', joints: [{name: 'balloon', path: 'a/flag'}, {name: 'bad', path: 'a\\flag'}],
    probes: [{name: 'laser', path: 'laser', kind: 'activeSelf'}, {name: 'tint', path: 'lamp', kind: 'materialColor', property: '_TintColor'},
             {name: 'bad', path: 'lamp', kind: 'setActive'}, {name: 'missing', path: 'lamp', kind: 'materialFloat', property: '_Glow'}],
    leaseMs: 60000, leaseFrames: 30};
  let drained = await call({lease: spec});
  assert.deepEqual(drained.joints, [{name: 'balloon', path: 'a/flag'}]);
  assert.deepEqual(drained.probes.map(p => p.name), ['laser', 'tint', 'missing']);
  for (let i = 0; i < 5; i++) frame();
  frame(false);  // a second tick in one frame is a duplicate
  laserGo.active = false;
  frame();
  drained = await call({lease: spec});
  const out = {first: drained, rounds: []};
  build([1, 0.5, 1]);  // the engine rebuilt its graph: the old handles are stale, the probe finds the new mixer
  for (let i = 0; i < 3; i++) frame();
  out.rounds.push(await call({lease: spec}));
  for (let i = 0; i < 40; i++) frame();  // past leaseFrames: the ring stops by itself
  out.rounds.push(await call({stop: true}));
  out.resolved = [...new Set(resolved)].sort();
  out.liveCalls = [...new Set(liveCalls)].sort();
  console.log(JSON.stringify(out));
})().catch(error => { console.error(error); process.exit(1); });
"""


def harness(no_mixer=False):
    observer = OBSERVER.read_text(encoding="utf-8")
    dump = DUMP.read_text(encoding="utf-8")
    deny = re.search(r"^  var DENY = .*;$", dump, re.M).group(0)
    begin = dump.index("  function listItems(value, cap) {")
    end = dump.index("  function partTimeline(")
    return (HARNESS.replace("__NO_MIXER__", "true" if no_mixer else "false").replace("__DENY__", deny)
            .replace("__TIMELINE__", dump[begin:end])
            .replace("__BLOCK__", observer[observer.index(BLOCK):]))


@unittest.skipUnless(shutil.which("node"), "Node is needed to run the observer")
class StoredTakeObserverTest(unittest.TestCase):
    @staticmethod
    def run_harness(no_mixer=False):
        with TemporaryDirectory() as directory:
            script = Path(directory) / "harness.js"
            script.write_text(harness(no_mixer), encoding="utf-8")
            result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise AssertionError(result.stderr)
        return json.loads(result.stdout)

    @classmethod
    def setUpClass(cls):
        cls.out = cls.run_harness()
        cls.no_mixer = cls.run_harness(no_mixer=True)

    def test_rows_hold_the_frame_clock_raw_joint_floats_probes_and_layer_weights(self):
        first = self.out["first"]
        self.assertEqual(first["fields"], ["frame", "directorTime", "unityTime", "deltaTime", "realtime", "joints",
                                           "probes", "weights"])
        rows = first["rows"]
        self.assertEqual([row[0] for row in rows], list(range(101, 107)))
        self.assertEqual(first["duplicates"], 2)  # the extra tick in frame 105 and the tick queued with the drain
        self.assertEqual(first["errors"], 0)
        row = rows[3]
        self.assertEqual(row[1], 4 / 60)
        self.assertEqual(row[5], [[104 / 64, 1, 2, 0, 0, 0.6000000238418579, 0.800000011920929, 1, 1, 1]])
        self.assertEqual(row[6], [True, [0.25, 0.5, 1, 1], None])
        self.assertEqual(rows[-1][6][0], False)
        self.assertEqual(row[7], {"output": 1, "track": 1, "layerCount": 3, "layers": [1, 1, 1]})

    def test_load_reads_the_stage_output_mixer_chain_and_child_track_rows(self):
        load, = self.out["first"]["loads"]
        graph = load["graph"]
        self.assertEqual((graph["outputCount"], [row.get("target") for row in graph["outputs"]]),
                         (3, [None, "Camera", "ElichikaStageRig"]))
        self.assertEqual([row["animation"] for row in graph["outputs"]], [False, True, True])
        self.assertEqual(graph["types"], {"animationOutput": True, "layerMixer": True})
        stage = graph["stage"]
        self.assertEqual((stage["outputIndex"], stage["port"], stage["mixerBy"]), (2, 1, "type"))
        self.assertEqual(stage["chain"], [{"inputs": 1, "layerMixer": False}, {"inputs": 3, "layerMixer": True}])
        track, = load["tracks"]["tracks"]
        self.assertEqual((track["name"], track["depth"], track["parent"], track["parentChildren"], track["clipCount"]),
                         ("ElichikaTake/015_balloon#0", 4, "fx_stg_so2035_02_root", 1, 1))
        self.assertEqual(load["tracks"]["walked"], 6)  # Camera, StageEffect, Expert, Control, the stage track, the child
        self.assertEqual(track["clips"], [{
            "start": 0.5, "duration": 2.25, "clipIn": 1.125, "timeScale": 1, "preExtrapolationMode": 1,
            "postExtrapolationMode": 1, "preExtrapolationTime": 0.5, "postExtrapolationTime": 1e6, "easeIn": 0,
            "easeOut": 0, "blendIn": -1, "blendOut": -1, "name": "balloon",
            "animation": "ElichikaTake/015_balloon#0/balloon"}])

    def test_the_readback_does_not_wait_for_the_layer_mixer_walk(self):
        """Without a stage layer mixer the weights stay unknown, but the child tracks are still read back once per
        graph (fields only), so the readback criteria keep their evidence."""
        loads = self.no_mixer["first"]["loads"]
        self.assertGreater(len(loads), 1)  # the mixer search goes on every frame
        self.assertEqual(loads[0]["graph"]["stage"]["mixer"], None)
        track, = loads[0]["tracks"]["tracks"]
        self.assertEqual((track["name"], track["depth"], track["clipCount"]), ("ElichikaTake/015_balloon#0", 4, 1))
        self.assertTrue(all("tracks" not in load for load in loads[1:]))  # read once for this graph
        self.assertEqual({row[7] is None for row in self.no_mixer["first"]["rows"]}, {True})
        self.assertEqual(loads[0]["realtime"], loads[0]["frame"] / 60 + 3)

    def test_a_rebuilt_graph_is_found_again_and_the_lease_ends_the_ring(self):
        rebuilt, stopped = self.out["rounds"]
        self.assertEqual(len(rebuilt["loads"]), 1)
        self.assertEqual(len(rebuilt["loads"][0]["tracks"]["tracks"]), 1)  # the rebuilt graph is read back again
        self.assertEqual([row[7]["layers"] for row in rebuilt["rows"]], [[1, 0.5, 1]] * len(rebuilt["rows"]))
        self.assertFalse(stopped["running"])
        self.assertTrue(stopped["stopped"])
        self.assertLessEqual(stopped["rows"][-1][0], 110 + 3 + 30)

    def test_only_read_only_engine_calls_resolve(self):
        self.assertTrue(self.out["resolved"])
        for name in self.out["resolved"]:
            method = name.split("::")[1]
            self.assertNotRegex(method, r"^(Set|set_|Create|Destroy|Evaluate|Play[A-Z_]|Stop|Pause)")
        self.assertNotIn("SetInputWeight", " ".join(self.out["liveCalls"]))


if __name__ == "__main__":
    unittest.main()
