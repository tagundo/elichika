"use strict";
// Read a private host packet and independently rebind it. No upload or launch.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const fixture=require("../camera1-floor-onset.json");
const {bindFloor4774,requireKnownStrict}=require("./bind-floor-4774.cjs");
const {timeOf}=require("./capture-camera-witness.js");
const {sourceCase,windowsFor}=require("./role-schema.js");

function clockOnly(status, window) {
  const value=status?.nearbyClock;
  const {first,last}=window;
  const rows={};
  for (const side of ["before","after"]) {
    const row=value?.[side];
    if (row===undefined || row===null) { rows[side]=null; continue; }
    const {time,tick,nativeFrameCount,renderTag,directorTimeLE}=row;
    assert.ok(timeOf(directorTimeLE)===time && tick===Math.floor(time*60) && nativeFrameCount>=0 && nativeFrameCount<=0x7fffffff &&
      Number.isInteger(nativeFrameCount) && Number.isInteger(renderTag) && renderTag>=0 && renderTag<=0xffffffff &&
      (side==="before" ? time<first : time>=last),"nearby original prepared clock was outside its declared scope");
    rows[side]={time,tick,nativeFrameCount,renderTag,directorTimeLE};
  }
  return rows;
}

function verify(host,strict=false) {
  const {positive,ranges}=windowsFor(sourceCase(fixture,"floor4774"));
  const selected=[...positive,...ranges].find(row=>row.id===host?.window);
  assert.ok(host?.schema==="android-early-camera1-run/1" && host.case==="floor4774" && selected,"wrong host case or epoch window");
  const pending=host.pending, clocks=clockOnly(pending?.status ?? host.observer?.camera?.raw,selected);
  if (host.status==="unavailable") {
    assert.equal(host.receipt,null,"unavailable capture already carries a success receipt");
    assert.ok(!strict,"exact original Camera1 order is unavailable");
    return {schema:selected.mode ? "floor-camera1-range-unavailable/1" : "floor-camera1-4774-unavailable/1",
      status:clocks.after ? "passed-window-without-verified-job" : "window-not-confirmed",preparedClockBrackets:clocks,
      ...(selected.scope && {captureScope:selected.scope})};
  }
  assert.ok(host.status==="captured" && host.reason===null && pending?.roleFailure===null && pending.captures?.length===1 &&
    pending.captures[0]?.witness?.id===selected.id,
    "unverified host capture result");
  const {sessionId,loadEpoch,observationId}=pending.observation.source;
  assert.ok([sessionId,loadEpoch,observationId].every(value=>typeof value==="string" && /^[a-f0-9]{32}$/.test(value)), "invalid stock host episode identifiers");
  const rebound=bindFloor4774({fixture,caseKey:host.case,capture:pending.captures[0],observation:pending.observation,
    episode:{sessionId,loadEpoch,observationId},nearbyClock:clocks});
  // JSON transports collapse signed zero in decoded numbers. The original
  // little-endian bytes remain exact in the companion fields for every draw.
  const canonical=value=>JSON.parse(JSON.stringify(value));
  assert.deepEqual(canonical(rebound),canonical(host.receipt),"host receipt differs from verified same-submission data");
  if (strict) requireKnownStrict(rebound);
  return rebound;
}

function safePublication(result) {
  if (["floor-camera1-4774-unavailable/1","floor-camera1-range-unavailable/1"].includes(result.schema)) return result;
  const {schema,chartId,tick,fps,queue,witness,source,rawOutputCount,nativeFrameCount,renderTag,directorTimeLE,
    preparedClockBrackets,draws,cloneRoles,fifthPresence,comparisons,unresolvedEntryIds,undecidedPairs,orderStatus}=result;
  const {platform,unitySha256,timelineSHA256,stageModelSHA256,stageEffectSHA256,sessionId,loadEpoch,observationId,
    cameraOwnerPath,cameraInstanceId}=source;
  const roles=cloneRoles.map(({lineage,roles},index)=>({scope:index===0 ? "floor02" : "floor03Peer",
    cloneIID:lineage.cloneIID,clipOrdinal:lineage.clipOrdinal,eventId:lineage.eventId,managedFrame:lineage.frame,
    roles:roles.map(({key,authoredOwnerPath,rendererInstanceId,queue})=>({key,authoredOwnerPath,rendererInstanceId,queue}))}));
  const native={nativeFrameCount,renderTag,directorTimeLE,rawOutputCount,cameraOwnerPath,cameraInstanceId};
  const prepared={scope:"prepared-Camera1-clock-only",before:preparedClockBrackets.before,after:preparedClockBrackets.after};
  const ranged=schema==="floor-camera1-renderer-census-range/1";
  const provenClock={id:witness.id,first:witness.first,last:witness.last,...(ranged
    ? {mode:witness.mode,actualTick:witness.actualTick} : {nominalTick:witness.nominalTick}),
    actualDirectorTime:witness.actualDirectorTime,referenceTickRule:witness.referenceTickRule};
  return {schema,chartId,tick,fps,queue,source:{platform,unitySha256,timelineSHA256,stageModelSHA256,stageEffectSHA256,
    sessionId,loadEpoch,observationId},witness:provenClock,native,preparedClockBrackets:prepared,roles,draws,
    fifthPresence,comparisons,unresolvedEntryIds,undecidedPairs,orderStatus,productAdmission:false,
    ...(result.captureScope && {captureScope:result.captureScope}),
    ...(ranged && {sourceShot:result.sourceShot,floorTargetPresence:result.floorTargetPresence,nativeCamera:result.nativeCamera})};
}

if (require.main===module) {
  try { process.stdout.write(JSON.stringify(safePublication(verify(JSON.parse(fs.readFileSync(0,"utf8")))))+"\n"); }
  catch (_) { process.stderr.write("floor capture withheld: private host or native join differs\n"); process.exitCode=1; }
}
module.exports=Object.freeze({verify,safePublication});
