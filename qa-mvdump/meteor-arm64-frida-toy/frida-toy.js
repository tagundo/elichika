'use strict';

function requireToy(condition) {
  if (!condition) throw new Error('owned toy precondition unavailable');
}

function exactCode(address) {
  return Array.from(new Uint8Array(address.readByteArray(16))).join(',');
}

rpc.exports = {
  run() {
    requireToy(Process.platform === 'linux' && Process.arch === 'arm64' && Process.pointerSize === 8);
    const modules = Process.enumerateModules().filter(module => module.name === 'meteor-owned-stack-toy');
    requireToy(modules.length === 1);
    const toy = modules[0];
    const resolve = name => {
      const address = Module.findExportByName(toy.name, name);
      requireToy(address !== null && address.compare(toy.base) >= 0 && address.compare(toy.base.add(toy.size - 16)) < 0);
      return address;
    };
    const cookie = new NativeFunction(resolve('meteor_toy_cookie'), 'uint', []);
    requireToy(cookie() === 0x41661b);
    const nativeParent = new NativeFunction(resolve('meteor_toy_parent'), 'uint', ['uint']);
    const early = resolve('meteor_toy_early');
    const late = resolve('meteor_toy_late');
    requireToy(early.readU32() === 0xd503201f && late.readU32() === 0x1e230117);
    const initial = [exactCode(early), exactCode(late)];
    const inputs = [0x123456, 0x654321];
    const same = (left, right) => left.length === right.length && left.every((value, i) => value === right[i]);
    function runTrial(site, observe) {
      const observations = [];
      let hook;
      try {
        if (site !== null) {
          hook = Interceptor.attach(site, function () {
            if (observations.length < inputs.length) observations.push(observe.call(this));
          });
          Interceptor.flush();
        }
        return {outputs: inputs.map(value => nativeParent(value)), observations};
      } finally {
        if (hook) hook.detach();
        Interceptor.flush();
        requireToy(same([exactCode(early), exactCode(late)], initial));
      }
    }
    const baseline = runTrial(null, null);
    const earlyTrial = runTrial(early, function () { return this.context.sp.sub(0xac).readU32(); });
    const lateTrial = runTrial(late, function () { return this.context.x8.toUInt32(); });
    const after = runTrial(null, null);
    return {
      schema: 1, scope: 'owned ARM64 stack toy',
      baselineExact: same(baseline.outputs, inputs),
      earlyCalls: earlyTrial.observations.length,
      earlyObservedDifferentStackBytes: !same(earlyTrial.observations, inputs),
      earlyChangedResult: !same(earlyTrial.outputs, inputs),
      lateCalls: lateTrial.observations.length,
      lateObservedOriginalRegister: same(lateTrial.observations, inputs),
      lateKeptResultExact: same(lateTrial.outputs, inputs),
      detachedResultExact: same(after.outputs, inputs),
    };
  }
};
