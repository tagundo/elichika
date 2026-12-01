"use strict";

const {sourceCase, planRequests} = require("./role-schema.js");
const {timeOf} = require("./capture-camera-witness.js");

const MAX_ROLE_DELAY_SECONDS = 0.25;
const MAX_ROLE_DELAY_FRAMES = 16;

function need(condition, message) {
  if (!condition) throw Error(message);
}

function decode(value, size) {
  need(typeof value === "string" && value.length === size * 2 && /^[a-f0-9]+$/.test(value),
    "invalid projected native row");
  return Buffer.from(value, "hex");
}

function bindBatch(batch, targets, roles) {
  const {beforeSortHex, afterSortHex, drawEntriesHex, renderNodesHex, shaderInstanceId} = batch || {};
  need(Array.isArray(beforeSortHex) && Array.isArray(afterSortHex) && beforeSortHex.length <= 2048 &&
    beforeSortHex.length >= targets.length && beforeSortHex.length === afterSortHex.length &&
    !Object.hasOwn(batch, "targetDrawEntryIndices") && !Object.hasOwn(batch, "targetOccurrences"),
    "invalid or already-bound camera batch");
  const originalItems = new Set(beforeSortHex);
  need(originalItems.size === beforeSortHex.length && new Set(afterSortHex).size === afterSortHex.length &&
    afterSortHex.every(item => originalItems.has(item)), "sort output does not match the captured inputs");

  const selectorByIID = new Map(targets.map(spec => [spec.rendererInstanceId, spec]));
  const shaders = new Map(roles.map(role => [role.rendererInstanceId, role.shaderIID]));
  const counts = new Map(targets.map(spec => [spec.rendererInstanceId, 0]));
  const selected = [];
  const frequency = new Map();
  for (const item of beforeSortHex) {
    const index = decode(item, 0x10).readInt32LE(8);
    need(index >= 0 && index < 32768, "draw entry is outside the capture scope");
    const entry = decode(drawEntriesHex?.[index], 0x38);
    const node = entry.readUInt32LE(0x0c);
    const iid = decode(renderNodesHex?.[node], 0x1a0).readInt32LE(0x190);
    frequency.set(index, (frequency.get(index) || 0) + 1);
    const spec = selectorByIID.get(iid);
    if (!spec || entry.readUInt16LE(0x10) !== spec.queue) continue;
    const alias = entry.readBigUInt64LE(0);
    need(alias > 0n && shaderInstanceId?.["0x" + alias.toString(16)] === shaders.get(iid),
      "captured draw shader does not match the observed role");
    selected.push(index);
    counts.set(iid, counts.get(iid) + 1);
  }
  need(selected.length >= targets.length && selected.length <= 32 && selected.every(index => frequency.get(index) === 1) &&
    [...counts.values()].every(count => count > 0), "a unique captured occurrence for each role is required");
  return {...batch, targetDrawEntryIndices: selected,
    targetOccurrences: targets.map(({rendererInstanceId, queue}) =>
      ({rendererInstanceId, queue, count: counts.get(rendererInstanceId)}))};
}

function bindEarlyCameraRoles({fixture, caseKey, capture, observation, episode}) {
  const source = sourceCase(fixture, caseKey);
  const {requests} = planRequests(fixture, caseKey, observation, episode);
  const request = requests.find(row => row.id === capture?.witness?.id);
  const {chartId, ...engineAndAssets} = source.pins;
  need(capture?.schema === "unity-camera-order-pending-roles/1" &&
    Object.entries(engineAndAssets).every(([key, value]) => capture[key] === value) &&
    ["sessionId", "loadEpoch", "observationId"].every(key => capture[key] === episode[key]) &&
    capture.cameraInstanceId === observation.source.cameraInstanceId &&
    capture.cameraOwnerPath === observation.source.cameraOwnerPath &&
    Array.isArray(capture.frames) && capture.frames.length === 1 && request, "unmatched early camera capture");

  const {witness, frames: [frame]} = capture;
  const time = timeOf(frame.directorTimeLE);
  const lineage = observation.lineage;
  need(witness.first === request.first && witness.last === request.last && witness.nominalTick === request.nominalTick &&
    witness.actualDirectorTime === time && frame.fps === request.fps && frame.tick === request.nominalTick &&
    Math.floor(time * request.fps) === request.nominalTick && time >= request.first && time < request.last,
    "capture was outside the requested source tick");
  need(frame.directorInstanceId === lineage.directorIID && Number.isInteger(frame.nativeFrameCount) &&
    frame.nativeFrameCount >= 0 && frame.nativeFrameCount <= lineage.frame &&
    lineage.frame - frame.nativeFrameCount <= MAX_ROLE_DELAY_FRAMES && lineage.time >= time &&
    lineage.time - time <= MAX_ROLE_DELAY_SECONDS, "role discovery is outside the captured director epoch");
  const {unboundMainCameraBatch, ...observedFrame} = frame;
  need(!Object.hasOwn(frame, "transparentMainCameraBatch"), "already-bound camera capture");
  const batch = bindBatch(unboundMainCameraBatch, request.targets, observation.roles);
  return {...capture, schema: "unity-camera-order-comparator-projection/1",
    frames: [{...observedFrame, transparentMainCameraBatch: batch}],
    postCaptureRoleBinding: {chartId, eventId:source.cue.eventId, cloneInstanceId:lineage.cloneIID,
      nativeFrameCount:lineage.frame, directorTime:lineage.time}};
}

module.exports = Object.freeze({bindEarlyCameraRoles});
