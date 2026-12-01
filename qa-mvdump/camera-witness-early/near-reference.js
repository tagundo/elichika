"use strict";

const MODE = "near-reference";
const REFERENCE = "display02-5182";
const tick = 5182, fps = 60;
const SCHEMA = "unity-camera-order-near-reference/1";
const RULE = "floor-actual-director-time-times-reference-fps";

function requests(source, referenceId) {
  const exact = source.chart?.primaryWindows?.find(row => row.id === REFERENCE);
  if (referenceId !== REFERENCE || source.chart?.chartId !== 1001603 || exact?.nominalTick !== tick ||
      exact.fps !== fps || exact.targetDrawMode !== "allMatchingDraws" ||
      exact.targetKeys?.join(",") !== "carrier,receiver" ||
      !source.cue || source.cue.sourceStart > tick/fps || source.cue.sourceStart + source.cue.sourceDuration < 5200/fps)
    throw Error("unverified near-reference case");
  return [0,1].map(slot=>{
    const firstTick = tick + 9 * slot;
    return {id:REFERENCE+"-near-"+(slot+1), first:firstTick/fps, last:(firstTick+9)/fps,
      fps, nominalTick:firstTick, referenceTick:tick, sampling:MODE, targetKeys:[...exact.targetKeys]};
  });
}

function validWindow(row) {
  const index = (row.nominalTick - tick)/9;
  return [0,1].includes(index) && row.id === REFERENCE+"-near-"+(index+1) &&
    row.referenceTick === tick && row.fps === fps && row.first === row.nominalTick/fps &&
    row.last === (row.nominalTick+9)/fps && row.sampling === MODE;
}

function matches(row, time, observedTick) {
  return validWindow(row) && Number.isFinite(time) && time >= row.first && time < row.last &&
    observedTick === Math.floor(time * row.fps);
}

function marker(row, frame, actualDirectorTime) {
  if (!matches(row, actualDirectorTime, frame.tick))
    throw Error("actual clock is outside the authorized near-reference window");
  return {schema:SCHEMA, sampling:MODE, referenceAnchor:REFERENCE, referenceFPS:fps, referenceTick:tick,
    nativeFrameCount:frame.nativeFrameCount, directorTimeLE:frame.directorTimeLE, actualDirectorTime,
    sampledReferenceTick:frame.tick, deltaReferenceTicks:frame.tick-tick, deltaDirectorSeconds:actualDirectorTime-tick/fps,
    clockRule:RULE, exactReferenceTieClaim:false};
}

function state(raw, results, pending, last) {
  const complete = raw.windows.every(row=>row.captured || (!row.active && row.tries >= 3)) ||
    (Number.isFinite(raw.lastPreparedDirectorTime) && raw.lastPreparedDirectorTime >= last);
  if (pending.size || raw.windows.some(row=>row.captured && !results.has(row.id))) return "managed-pending";
  if (!complete) return "armed";
  return Array.from(results.values()).some(row=>row.observation) ? "ready" : "rejected";
}

module.exports = Object.freeze({MODE,REFERENCE,SCHEMA,requests,validWindow,matches,marker,state});
