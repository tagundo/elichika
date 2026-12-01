/* ARM64 transparent sort capture ABI shared by the pinned Android and iOS images. */
(function (root) {
  "use strict";
  const DEFAULT_LAYOUT = Object.freeze({renderTag: null});
  const ITEM = 0x10, ENTRY = 0x38, NODE = 0x1a0;
  const MAX_ROWS = 32768, MAX_ITEMS = 2048;
  const ENTRY_FIELDS = [[0x08, 8], [0x10, 2], [0x1c, 2], [0x20, 4], [0x2c, 8]];
  const NODE_FIELDS = [[0xb8, 4], [0xe4, 4], [0x100, 4], [0x122, 2], [0x190, 4]];
  const digits = Array.from({length: 256}, (_, value) => value.toString(16).padStart(2, "0"));
  const top = 1n << 64n;

  function need(ok, message) {
    if (!ok) throw new Error(message);
  }
  function hex(bytes) {
    let out = "";
    for (const value of bytes) out += digits[value];
    return out;
  }
  function view(bytes) {
    return new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  }
  function address(value) {
    if (typeof value === "string") {
      need(/^0x[0-9a-fA-F]{1,16}$/.test(value), "invalid pointer spelling");
      value = BigInt(value);
    }
    need(typeof value === "bigint" && value > 0n && value < top, "invalid pointer");
    return value;
  }
  function boundedCopy(io, ptr, count, label) {
    need(Number.isInteger(count) && count > 0 && count <= ITEM * MAX_ITEMS, "read exceeds copy cap");
    ptr = address(ptr);
    need(ptr + BigInt(count) <= top, "pointer range wraps");
    const bytes = io.copy(ptr, count);
    if (!(bytes instanceof Uint8Array) || bytes.length !== count) {
      const detail=io.readFailure?.();
      throw Error(`unreadable or short native span${label ? ": "+label : ""}${detail ? " ("+detail+")" : ""}`);
    }
    return bytes;
  }
  function readJob(io, job, layout = DEFAULT_LAYOUT) {
    job = address(job);
    const header = view(boundedCopy(io, job, 0x28, "transparent-job-header"));
    const args = address(header.getBigUint64(0x18, true));
    const data = address(view(boundedCopy(io, args + 0x10n, 8, "submitted-camera-data")).getBigUint64(0, true));
    const camera = address(view(boundedCopy(io, data + 8n, 8, "camera-data-owner")).getBigUint64(0, true));
    return {job, begin: header.getBigUint64(0, true), end: header.getBigUint64(8, true),
      count: header.getBigUint64(0x10, true), contextByte: header.getUint8(0x20), args, data, camera,
      renderTag: layout.renderTag === null ? null : view(boundedCopy(io, data + BigInt(layout.renderTag), 4, "camera-data-render-tag")).getUint32(0, true),
      layout};
  }
  function activeStorage(io, header) {
    const entries = view(boundedCopy(io, header.args + 0x88n, 8, "draw-entry-base")).getBigUint64(0, true);
    const entryCount = view(boundedCopy(io, header.args + 0x98n, 8, "draw-entry-count")).getBigUint64(0, true);
    const holder = address(view(boundedCopy(io, header.data + 0x7d0n, 8, "camera-data-node-holder")).getBigUint64(0, true));
    const nodes = address(view(boundedCopy(io, holder, 8, "render-node-holder")).getBigUint64(0, true));
    const nodeCount = view(boundedCopy(io, holder + 0x10038n, 4, "render-node-count")).getUint32(0, true);
    need(entryCount > 0n && entryCount <= BigInt(MAX_ROWS) && nodeCount > 0 && nodeCount <= MAX_ROWS,
      "native entry or node count exceeds bounds");
    return {entries: address(entries), entryCount: Number(entryCount), holder, nodes, nodeCount};
  }
  function sortItems(io, header, length, phase) {
    return io.readSortItems ? io.readSortItems(header, length, phase) :
      boundedCopy(io, header.begin, length, phase + "-sort-items");
  }
  function before(io, header, limits = {}) {
    const maximum = limits.maxItems ?? MAX_ITEMS;
    need(Number.isInteger(maximum) && maximum > 1 && maximum <= MAX_ITEMS, "invalid item limit");
    const length = header.end - header.begin;
    need(header.begin % 8n === 0n && length > 0n && length % BigInt(ITEM) === 0n &&
      length <= BigInt(maximum * ITEM) && header.count === length / BigInt(ITEM), "invalid native sort bounds/count");
    const storage = activeStorage(io, header);
    io.pinDrawEntryVector?.(header, storage);
    io.pinRenderNodeVector?.(header, storage);
    return {header, storage, rawItems: sortItems(io, header, Number(length), "before").slice()};
  }
  function selector(spec) {
    need(spec && Number.isInteger(spec.rendererInstanceId) && (spec.rendererInstanceId|0) === spec.rendererInstanceId &&
      spec.rendererInstanceId !== 0 && Number.isInteger(spec.queue) && spec.queue >= 0 && spec.queue <= 0x7fff &&
      ((spec.allMatchingDraws === true && spec.expectedCount === undefined &&
        spec.passMask === undefined && spec.passValue === undefined) ||
       (spec.allMatchingDraws === undefined && Number.isInteger(spec.expectedCount) &&
        spec.expectedCount >= 1 && spec.expectedCount <= 32)), "invalid target selector");
    const optionalValue = spec.passValue ?? 0;
    const optionalMask = spec.passMask ?? 0;
    need(Number.isInteger(optionalMask) && optionalMask >= 0 && optionalMask <= 0xffffffff &&
      Number.isInteger(optionalValue) && optionalValue >= 0 && optionalValue <= 0xffffffff &&
      ((optionalValue & optionalMask) >>> 0) === optionalValue, "invalid target pass mask/value");
    return {rendererInstanceId: spec.rendererInstanceId, queue: spec.queue, expectedCount: spec.expectedCount,
      optionalMask, optionalValue};
  }
  function project(source, spans) {
    const target = new Uint8Array(source.length);
    for (const [offset, count] of spans) target.set(source.subarray(offset, offset + count), offset);
    return target;
  }
  function alias(table, pointer) {
    if (!pointer) return 0;
    if (!table.has(pointer)) table.set(pointer, table.size + 1);
    return table.get(pointer);
  }
  function after(io, ongoing, selection, diagnoseMissingRoles = false) {
    need(Array.isArray(selection) && selection.length > 0 && selection.length <= 32, "missing target selectors");
    const specs = selection.map(selector);
    // The source Material array counts authored slots. The native job may
    // submit a different number of actual draws for the same live renderer.
    const discoverDraws = specs.some(item => item.expectedCount === undefined);
    const minimum = specs.reduce((sum, item) => sum + (item.expectedCount ?? 1), 0);
    need((discoverDraws || minimum >= 2) && minimum <= 32, "invalid expected target total");
    const {header,storage,rawItems}=ongoing;
    const finished = readJob(io, header.job, header.layout);
    for (const key of ["job", "begin", "end", "count", "contextByte", "args", "data", "camera", "renderTag"])
      need(finished[key] === header[key], "sort job identity changed");
    const finalStorage = activeStorage(io, finished);
    for (const key of ["entries", "entryCount", "holder", "nodes", "nodeCount"])
      need(finalStorage[key] === storage[key], "sort storage changed");
    const afterBytes = sortItems(io, finished, rawItems.length, "after");
    const original = new Map(), passes = new Map(), shaders = new Map();
    const entries = new Map(), nodes = new Map(), entryFrequency = new Map();
    const shaderInstanceId = Object.create(null);
    const beforeSortHex = [], afterSortHex = [], targets = [], observed = specs.map(() => 0);
    for (let at = 0; at < rawItems.length; at += ITEM) {
      const source = rawItems.subarray(at, at + ITEM), read = view(source), key = hex(source);
      need(!original.has(key), "duplicate native sort item");
      const item = project(source, [[8, 8]]);
      view(item).setBigUint64(0, BigInt(alias(passes, read.getBigUint64(0, true))), true);
      const itemHex = hex(item);
      original.set(key, itemHex);
      beforeSortHex.push(itemHex);
      const entryId = read.getInt32(8, true), passFlags = read.getUint32(12, true);
      need(entryId >= 0 && entryId < storage.entryCount, "native DrawEntry index out of range");
      if (!entries.has(entryId)) {
        const bytes = io.readDrawEntry ? io.readDrawEntry(finished, storage, entryId) :
          boundedCopy(io, storage.entries + BigInt(entryId * ENTRY), ENTRY, "draw-entry");
        const row = view(bytes), nodeId = row.getUint32(0xc, true), shader = row.getBigUint64(0, true);
        need(nodeId < storage.nodeCount, "native RenderNode index out of range");
        if (!nodes.has(nodeId)) {
          const rawNode = io.readRenderNode ? io.readRenderNode(finished, storage, nodeId) :
            boundedCopy(io, storage.nodes + BigInt(nodeId * NODE), NODE, "render-node");
          nodes.set(nodeId, {iid: view(rawNode).getInt32(0x190, true), bytes: hex(project(rawNode, NODE_FIELDS))});
        }
        const shaderId = alias(shaders, shader);
        const shaderKey = "0x" + shaderId.toString(16);
        if (shaderId && !(shaderKey in shaderInstanceId))
          shaderInstanceId[shaderKey] = io.readShaderIdentity ? io.readShaderIdentity(finished, storage, entryId, bytes) :
            view(boundedCopy(io, shader + 8n, 4, "draw-shader-identity")).getInt32(0, true);
        const safeEntry = project(bytes, ENTRY_FIELDS);
        view(safeEntry).setBigUint64(0, BigInt(shaderId), true);
        entries.set(entryId, {iid: nodes.get(nodeId).iid, queue: row.getUint16(0x10, true), bytes: hex(safeEntry)});
      }
      const entry = entries.get(entryId);
      entryFrequency.set(entryId, (entryFrequency.get(entryId) ?? 0) + 1);
      let match = -1;
      for (const [i, spec] of specs.entries()) {
        if (entry.iid !== spec.rendererInstanceId || entry.queue !== spec.queue ||
            ((passFlags & spec.optionalMask) >>> 0) !== spec.optionalValue) continue;
        need(match < 0, "target selectors overlap");
        match = i;
      }
      if (match >= 0) {
        targets.push(entryId);
        observed[match]++;
      }
    }
    const used = new Set();
    for (let at = 0; at < afterBytes.length; at += ITEM) {
      const key = hex(afterBytes.subarray(at, at + ITEM));
      need(original.has(key) && !used.has(key), "native output is not a permutation of the input");
      used.add(key);
      afterSortHex.push(original.get(key));
    }
    const complete = observed.every((count, i) => specs[i].expectedCount === undefined ? count > 0 :
      count === specs[i].expectedCount);
    const uniqueTargets = targets.every(index => entryFrequency.get(index) === 1);
    const reportAbsence = !complete && diagnoseMissingRoles && specs.length === 2 &&
      specs[0].rendererInstanceId !== specs[1].rendererInstanceId &&
      specs.every(spec => spec.expectedCount === undefined && spec.queue === 2900) &&
      targets.length <= 32 && uniqueTargets && [io.closeShaderIdentities, io.closeDrawEntryVector,
        io.closeRenderNodeVector].every(close => typeof close === "function");
    if (!reportAbsence) {
      need(complete, "target pass count differs or a required renderer did not submit");
      need(targets.length >= 2 && targets.length <= 32, "captured target total exceeds replay bounds");
      need(uniqueTargets, "target DrawEntry occurs more than once in native items");
    }
    io.closeShaderIdentities?.(finished, storage);
    io.closeDrawEntryVector?.(finished, storage);
    io.closeRenderNodeVector?.(finished, storage);
    // Negative diagnostic only. A missing required role never completes the capture.
    if (reportAbsence) throw Error(`missing-target.roles-${observed[0]}-${observed[1]}`);
    return {beforeSortHex, afterSortHex, drawEntriesHex: Object.fromEntries(Array.from(entries, ([i, value]) => [i, value.bytes])),
      renderNodesHex: Object.fromEntries(Array.from(nodes, ([i, value]) => [i, value.bytes])), shaderInstanceId,
      comparatorContextByte8: header.contextByte, targetDrawEntryIndices: targets,
      ...(discoverDraws && {targetOccurrences: specs.map(({rendererInstanceId, queue}, index) =>
        ({rendererInstanceId, queue, count: observed[index]}))})};
  }

  const api = Object.freeze({DEFAULT_LAYOUT, MAX_ITEMS, address, boundedCopy, hex, readJob, before, after});
  if (typeof module !== "undefined") module.exports = api;
  else root.CameraOrderRaw = api;
})(globalThis);
