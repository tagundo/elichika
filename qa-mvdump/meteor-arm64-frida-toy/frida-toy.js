'use strict';

const REJECTED = Object.freeze({});
class ToyFailure {
  constructor(stage, outcome) {
    this.stage = stage;
    this.outcome = outcome;
  }
}

function requireToy(condition) {
  if (!condition) throw REJECTED;
}

function checked(stage, action) {
  try {
    return action();
  } catch (error) {
    if (error instanceof ToyFailure) throw error;
    throw new ToyFailure(stage, error === REJECTED ? 'rejected' : 'runtime-unavailable');
  }
}

function exactCode(address) {
  return Array.from(new Uint8Array(address.readByteArray(16))).join(',');
}

function compareToy() {
  checked('guest-runtime', () => {
    requireToy(Process.platform === 'linux' && Process.arch === 'arm64' && Process.pointerSize === 8);
  });
  const toy = checked('guest-module', () => {
    const matches = Process.enumerateModules().filter(module => module.name === 'meteor-owned-stack-toy');
    requireToy(matches.length === 1);
    return matches[0];
  });
  function resolve(stage, name) {
    return checked(stage, () => {
      // glibc module-handle export lookup cannot open the main executable by its path.
      const address = Module.findGlobalExportByName(name);
      requireToy(address !== null && address.compare(toy.base) >= 0 &&
        address.add(16).compare(toy.base.add(toy.size)) <= 0);
      const owner = Process.findModuleByAddress(address);
      const range = Process.findRangeByAddress(address);
      requireToy(owner !== null && owner.path === toy.path && owner.base.compare(toy.base) === 0 &&
        range !== null && range.protection[0] === 'r' && range.protection[2] === 'x' &&
        address.add(16).compare(range.base.add(range.size)) <= 0);
      return address;
    });
  }
  const cookieAddress = resolve('guest-cookie-export', 'meteor_toy_cookie');
  checked('guest-cookie-call', () => {
    const cookie = new NativeFunction(cookieAddress, 'uint', []);
    requireToy(cookie() === 0x41661b);
  });
  const parentAddress = resolve('guest-parent-export', 'meteor_toy_parent');
  const nativeParent = checked('guest-parent-callable', () => new NativeFunction(parentAddress, 'uint', ['uint']));
  const early = resolve('guest-early-export', 'meteor_toy_early');
  const late = resolve('guest-late-export', 'meteor_toy_late');
  const initial = [
    checked('guest-early-opcode', () => {
      requireToy(early.readU32() === 0xd503201f);
      return exactCode(early);
    }),
    checked('guest-late-opcode', () => {
      requireToy(late.readU32() === 0x1e230117);
      return exactCode(late);
    }),
  ];
  const inputs = [0x123456, 0x654321];
  const same = (left, right) => left.length === right.length && left.every((value, i) => value === right[i]);
  const call = () => inputs.map(value => nativeParent(value));
  const baseline = checked('guest-baseline', () => {
    const output = call();
    requireToy(same(output, inputs));
    return output;
  });
  function runTrial(prefix, site, observe) {
    const observations = [];
    let listener;
    let observedCalls = 0;
    let callbackFailed = false;
    let primary = null;
    let output;
    try {
      listener = checked(prefix + '-attach', () => Interceptor.attach(site, function () {
        observedCalls++;
        if (observedCalls > inputs.length) return;
        try {
          observations.push(observe.call(this));
        } catch (_) {
          callbackFailed = true;
        }
      }));
      checked(prefix + '-flush', () => Interceptor.flush());
      output = checked(prefix + '-call', call);
      checked(prefix + '-callback', () => {
        requireToy(!callbackFailed && observedCalls === inputs.length);
      });
    } catch (error) {
      primary = error;
    } finally {
      // Cleanup is still required and visible if it is the only failure.
      try {
        if (listener) checked(prefix + '-detach', () => listener.detach());
        checked(prefix + '-restore', () => {
          Interceptor.flush();
          requireToy(same([exactCode(early), exactCode(late)], initial));
        });
      } catch (error) {
        if (primary === null) primary = error;
      }
    }
    if (primary !== null) throw primary;
    return {output, observations};
  }
  const earlyTrial = runTrial('early', early, function () { return this.context.sp.sub(0xac).readU32(); });
  const lateTrial = runTrial('late', late, function () { return this.context.x8.toUInt32(); });
  const after = checked('guest-detached-control', call);
  return {
    schema: 2, scope: 'owned ARM64 stack toy',
    baselineExact: same(baseline, inputs),
    earlyCalls: earlyTrial.observations.length,
    earlyObservedDifferentStackBytes: !same(earlyTrial.observations, inputs),
    earlyChangedResult: !same(earlyTrial.output, inputs),
    lateCalls: lateTrial.observations.length,
    lateObservedOriginalRegister: same(lateTrial.observations, inputs),
    lateKeptResultExact: same(lateTrial.output, inputs),
    detachedResultExact: same(after, inputs),
  };
}

rpc.exports = {
  run() {
    try {
      return compareToy();
    } catch (error) {
      const known = error instanceof ToyFailure;
      return {schema: 2, scope: 'owned ARM64 stack toy',
        stage: known ? error.stage : 'guest-unclassified',
        outcome: known ? error.outcome : 'runtime-unavailable'};
    }
  },
};
