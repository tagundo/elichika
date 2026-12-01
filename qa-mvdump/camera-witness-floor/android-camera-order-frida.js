/* Opt-in observer for Android GL 3.12.0 ordinary Camera1 transparent sort. */
(function (root) {
  "use strict";
  const raw = typeof module !== "undefined" ? require("./camera-order-raw.js") : root.CameraOrderRaw;
  const UNITY_SHA = "ed307e29ccb15b857749334da2b23e04021c6299849050d9f81d0cc7af6602e4";
  const BUILD_ID = "e8c9d46cd7c5a461c723007e4714c3318ed9553c";
  const SORT = 0x2523b0, SORTED = 0x2523c8, SUBMIT = 0x24d178;
  const LAYOUT = Object.freeze({renderTag: 0x7bc});
  const WINDOWS = Object.freeze([
    [0, "7f454c460201010000000000000000000300b700"],
    [0x1c8, "040000001400000003000000474e5500" + BUILD_ID],
    [0x24d150,"210000b0e80300aa21c00e91155900a9176501a9147d02a9e0830491e3030991e20308aae4031f2a12250794"],
    [SORT,"f37bbfa9f30300aa600640a9620e41a9641240f905000094e1031f32e00313aaf37bc1a8e5530914ff0302d1fc6f02a9fa6703a9f85f04a9f65705a9f44f06a9fd7b07a9f80301aaf30300aa1b0313cbf70302aa7fc307f1f40304aae8d79f1aff0600f1f50303aaab0b00547fc707f16b0b00541a4300d176ff44d3"],
    [0x252440,"e40314aaf55300a9"], [0x252638,"7f0216ebf55300a9"],
    [0x2526f0,"f30301aa5f0001f11403088b8c040054e0030091e10314aae20318aaf75b00a9be000094"],
    [0x25eb84,"880240f915a103f929ad44f9290140f9298943b909bd07b9"],
    [0x24c5ec,"e88340f9e10317aae20316aa004540f9194d00f9f90308aa"],
  ]);
  const MAX_TAGS = 3;
  const sha = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
  const bounded = (value, low, high) => Number.isInteger(value) && low <= value && value <= high;
  function need(ok, reason) { if (!ok) throw new Error(reason); }

  function authenticate(io, base, arch, pointerSize, imageSHA) {
    need(arch === "arm64" && pointerSize === 8 && imageSHA === UNITY_SHA, "unsupported Android engine architecture/build");
    base = raw.address(base);
    for (const [rva, expected] of WINDOWS) {
      const span = raw.boundedCopy(io, base + BigInt(rva), expected.length / 2);
      need(raw.hex(span) === expected, "original Android loaded window does not match the build pin");
    }
  }
  function iid(io, camera) {
    const bytes = raw.boundedCopy(io, camera + 8n, 4);
    return new DataView(bytes.buffer, bytes.byteOffset, 4).getInt32(0, true);
  }
  function trustedShape(options) {
    need(options && typeof options.loadEpoch === "string" && options.loadEpoch.length >= 1 && options.loadEpoch.length <= 128 &&
      sha(options.timelineSHA256) && sha(options.stageModelSHA256) && sha(options.stageEffectSHA256) &&
      bounded(options.cameraInstanceId, -0x80000000, 0x7fffffff) && options.cameraInstanceId !== 0 &&
      options.cameraOwnerPath === options.verifiedOwnerPath && typeof options.cameraOwnerPath === "string" &&
      options.cameraOwnerPath.includes("/MainCamera/") && options.cameraOwnerPath.length <= 512,
      "missing exact Camera1 owner/load/source provenance");
    need(Array.isArray(options.renderTags) && options.renderTags.length > 0 && options.renderTags.length <= MAX_TAGS &&
      options.renderTags.every(tag => bounded(tag, 0, 0xffffffff)) &&
      new Set(options.renderTags).size === options.renderTags.length, "missing or repeated native render tags");
    need(bounded(options.maxItems ?? raw.MAX_ITEMS, 2, raw.MAX_ITEMS), "unsupported capture item cap");
    if (options.pendingRoles === true) {
      need(options.targets === undefined && [options.sessionId, options.observationId].every(value =>
        typeof value === "string" && /^[a-zA-Z0-9_-]{1,128}$/.test(value)), "early camera capture lacks an exact episode");
    } else {
      need(Array.isArray(options.targets) && options.targets.length >= 1 && options.targets.length <= 32,
        "supply live target renderer identities");
    }
  }
  function createSession(io, options) {
    trustedShape(options);
    const camera = raw.address(options.cameraPointer), base = raw.address(options.moduleBase);
    const instanceId = options.cameraInstanceId, tags = new Set(options.renderTags);
    const pendingRoles = options.pendingRoles === true, floor4774 = options.floor4774 === true;
    need(!floor4774 || pendingRoles && options.renderTags.length===1,"floor q3000 capture lacks exact early role scope");
    const selectors = pendingRoles ? null : options.targets.map(target => ({...target}));
    need(iid(io, camera) === instanceId, "native Camera Object IID differs from the observer selection");
    const pending = new Map(), batches = new Map(), failures = new Map(), seen = new Set();
    let closed = false, skipped = 0;
    const expectedCallee = base + BigInt(SORT);
    function reject(tag, error) {
      batches.delete(tag);
      failures.set(tag, String(error?.message ?? error).slice(0, 140));
    }
    function submitted(callee, job) {
      if (closed || raw.address(callee) !== expectedCallee) return;
      let header;
      try {
        header = raw.readJob(io, job, LAYOUT);
      } catch (_) { skipped++; return; }
      if (header.camera !== camera || !tags.has(header.renderTag)) return;
      const tag = header.renderTag;
      try {
        need(iid(io, camera) === instanceId, "Camera pointer reused by another native Object IID");
        need(!seen.has(tag) && !pending.has(header.job), "more than one ordinary Camera1 sort submitted for one render tag");
        seen.add(tag);
        pending.set(header.job,{header, before: null, thread: null});
      } catch (error) { reject(tag,error); }
    }
    function enter(job, thread) {
      if (closed) return;
      job = raw.address(job);
      const pendingJob = pending.get(job);
      if (!pendingJob || failures.has(pendingJob.header.renderTag)) return;
      const initial = pendingJob.header;
      try {
        need(!pendingJob.before, "re-entered the same native job");
        const live = raw.readJob(io, job, LAYOUT);
        for (const key of ["job", "begin", "end", "count", "contextByte", "args", "data", "camera", "renderTag"])
          need(initial[key] === live[key], "sort job identity differs from its submission");
        need(iid(io, camera) === instanceId, "Camera pointer reused before sort");
        pendingJob.before = raw.before(io,live,{maxItems:options.maxItems});
        pendingJob.thread = thread;
      } catch (error) { reject(initial.renderTag,error); }
    }
    function leave(job, thread) {
      if (closed) return;
      job = raw.address(job);
      const pendingJob = pending.get(job);
      if (!pendingJob) return;
      pending.delete(job);
      const {header,before} = pendingJob, tag = header.renderTag;
      if (failures.has(tag)) return;
      try {
        need(before && pendingJob.thread === thread, "missing input or changed sort worker");
        need(iid(io,camera) === instanceId, "Camera pointer reused before sort completed");
        batches.set(tag,pendingRoles ? raw.unboundAfter(io,before,floor4774) : raw.after(io,before,selectors));
      } catch (error) { reject(tag,error); }
    }
    function status() {
      return {requested:[...tags], matched:[...batches.keys()], rejected:Object.fromEntries(failures),
        inFlight:pending.size, unreadableUnidentifiedJobs:skipped};
    }
    function finish(envelopes) {
      closed = true;
      pending.clear();
      need(Array.isArray(envelopes) && envelopes.length === tags.size, "need one exact frame envelope for each requested tag");
      const frameNumbers = new Set(), ticks = new Set();
      const frames = envelopes.map(row => {
        need(row && tags.has(row.renderTag) && batches.has(row.renderTag) && !failures.has(row.renderTag),
          "missing exact successful native Camera1 tag");
        need(row.clockJoin === "observed-same-camera-submission" && row.loadEpoch === options.loadEpoch &&
          row.cameraInstanceId === instanceId && (row.fps === 30 || row.fps === 60) &&
          bounded(row.tick, 0, 1000000) && bounded(row.nativeFrameCount, 0, 0x7fffffff) &&
          typeof row.directorTimeLE === "string" && /^[0-9a-f]{16}$/.test(row.directorTimeLE), "insufficient same-frame Camera1 provenance");
        need(!ticks.has(row.tick) && !frameNumbers.has(row.nativeFrameCount), "ambiguous frame envelope join");
        ticks.add(row.tick); frameNumbers.add(row.nativeFrameCount);
        function matrix(values) {
          return Array.isArray(values) && values.length === 16 && values.every(Number.isFinite);
        }
        need(matrix(row.worldToCamera) && matrix(row.projection), "missing source Camera1 matrices");
        const directorBytes=Uint8Array.from(row.directorTimeLE.match(/../g), value=>parseInt(value,16));
        need(Number.isFinite(new DataView(directorBytes.buffer).getFloat64(0,true)), "invalid native director time bits");
        const result = {tick:row.tick, fps:row.fps, nativeFrameCount:row.nativeFrameCount, renderTag:row.renderTag,
          directorTimeLE:row.directorTimeLE, worldToCamera:[...row.worldToCamera],projection:[...row.projection],
          [pendingRoles ? "unboundMainCameraBatch" : "transparentMainCameraBatch"]:batches.get(row.renderTag)};
        batches.delete(row.renderTag);
        return result;
      });
      const schema = pendingRoles ? "unity-camera-order-pending-roles/1" : "unity-camera-order-comparator-projection/1";
      return {schema,platform:"android",unitySha256:UNITY_SHA,unityBuildId:BUILD_ID,
        loadEpoch:options.loadEpoch,cameraInstanceId:instanceId,cameraOwnerPath:options.cameraOwnerPath,
        timelineSHA256:options.timelineSHA256,stageModelSHA256:options.stageModelSHA256,stageEffectSHA256:options.stageEffectSHA256,
        ...(pendingRoles && {sessionId:options.sessionId,observationId:options.observationId}),
        frames:frames.sort((a,b)=>a.nativeFrameCount-b.nativeFrameCount)};
    }
    function cancel() { closed = true; pending.clear(); batches.clear(); }
    return {submitted,enter,leave,status,finish,cancel};
  }

  function install(options) {
    need(Process.platform === "linux" && Process.arch === "arm64" && Process.pointerSize === 8,
      "Android ARM64 only");
    const modules = Process.enumerateModules().filter(row=>row.name === "libunity.so");
    need(modules.length === 1, "expected one loaded original libunity.so");
    const image = modules[0], base = raw.address(image.base.toString());
    function asPointer(value) { return raw.address(value.toString()); }
    const io={copy(address,count) {
      const start=ptr("0x"+address.toString(16));
      const range=Process.findRangeByAddress(start);
      if (!range || range.protection[0]!=="r" || address+BigInt(count)>asPointer(range.base)+BigInt(range.size)) return null;
      const buffer=start.readVolatile(count);
      return buffer ? new Uint8Array(buffer) : null;
    }};
    authenticate(io,base,Process.arch,Process.pointerSize,options.unitySha256);
    const session = createSession(io,{...options,moduleBase:base});
    const hooks = [];
    function detach() { while(hooks.length) hooks.pop().detach(); }
    try {
      hooks.push(Interceptor.attach(image.base.add(SORTED), function () {
        session.leave(asPointer(this.context.x19), this.threadId);
      }));
      hooks.push(Interceptor.attach(image.base.add(SORT), function () {
        session.enter(asPointer(this.context.x0), this.threadId);
      }));
      hooks.push(Interceptor.attach(image.base.add(SUBMIT), function () {
        session.submitted(asPointer(this.context.x1),asPointer(this.context.x2));
      }));
    } catch (error) { detach(); session.cancel(); throw error; }
    return {status:session.status,
      finish(envelopes) { detach(); return session.finish(envelopes); },
      cancel() { detach(); session.cancel(); }};
  }
  const api = {UNITY_SHA,BUILD_ID,SORT,SORTED,SUBMIT,WINDOWS,LAYOUT,authenticate,createSession,install};
  if (typeof module !== "undefined") module.exports = api;
  else root.AndroidCameraOrder = Object.freeze(api);
})(globalThis);
