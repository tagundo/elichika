"use strict";

const {sourceCase,windowsFor,observedFloorRoles}=require("./role-schema.js");
const {timeOf}=require("./capture-camera-witness.js");
const queue=3000;
const iid=value=>Number.isInteger(value) && value!==0 && (value|0)===value;
const uint=(value,max)=>Number.isInteger(value) && value>=0 && value<=max;
function need(ok,message) { if (!ok) throw Error(message); }
function decode(text,size) {
  need(typeof text==="string" && text.length===size*2 && /^[a-f0-9]+$/.test(text),"invalid sanitized native row");
  return Buffer.from(text,"hex");
}
function allowed(bytes,spans) {
  need(bytes.every((value,index)=>value===0 || spans.some(([start,length])=>index>=start && index<start+length)),
    "native row contains an unapproved byte lane");
}

function readVector(row,width) {
  const bytes=decode(row?.rawLE,width*4);
  const values=Array.from({length:width},(_,index)=>bytes.readFloatLE(index*4));
  need(Array.isArray(row?.values) && row.values.length===width && values.every((value,index)=>Number.isFinite(value) && value===row.values[index]),
    "Camera1 native Float32 values differ");
  return values;
}

function readNativeCamera(frame) {
  const sortView=frame.cameraSortView, projection=frame.transparentCpuProjection;
  need([1,2,3].includes(sortView?.sortMode),"unknown native Camera1 sort view");
  readVector(sortView.worldToCamera,16);
  readVector(sortView.eye,3);
  if (sortView.sortMode===3) readVector(sortView.sortAxis,3);
  else need(sortView.sortAxis===null,"unexpected native Camera1 sort axis");
  const {selector,storedNonJittered,variant}=projection || {};
  need(uint(selector,1) && uint(storedNonJittered,1) && variant===(selector ? "jittered-standard" : storedNonJittered
    ? "stored-non-jittered" : "standard-fallback"),"unknown native Camera1 CPU projection variant");
  for (const key of ["worldToCamera","projection"])
    need(readVector(projection[key],16).every((value,index)=>value===frame[key][index]),"submitted Camera1 matrices differ");
}

function readNearClock(value,frame,window) {
  need(value && Object.keys(value).sort().join(",")==="after,before" && value.after,"missing same-episode right-side clock");
  for (const side of ["before","after"]) {
    const row=value[side];
    if (side==="before" && row===null) continue;
    need(row && uint(row.nativeFrameCount,0x7fffffff) && uint(row.renderTag,0xffffffff) && row.renderTag!==frame.renderTag &&
      timeOf(row.directorTimeLE)===row.time && row.tick===Math.floor(row.time*60) && (side==="before"
        ? row.time<window.first && row.nativeFrameCount<frame.nativeFrameCount
        : row.time>=window.last && row.nativeFrameCount>frame.nativeFrameCount), "nearby prepared clock does not bracket the captured tick");
  }
  return {scope:"prepared-Camera1-clock-only",before:value.before,after:value.after};
}

function readDraws(batch,roles) {
  const before=batch?.beforeSortHex, after=batch?.afterSortHex, input=new Set(before), output=new Set(after);
  need(Array.isArray(before) && Array.isArray(after) && before.length>=2 && before.length<=2048 && after.length===before.length &&
    input.size===before.length && output.size===before.length && after.every(item=>input.has(item)) &&
    uint(batch?.comparatorContextByte8,255), "invalid native camera permutation or context");
  const centers=batch.q3000WorldBoundsLE;
  need(centers && typeof centers==="object" && !Array.isArray(centers),"missing published native queue-3000 bounds");
  const beforePosition=new Map(before.map((item,index)=>[item,index]));
  const queuePeers=[], queueNodes=new Set(), drawnEntries=new Set(), seenNodes=new Map();
  for (const [ordinal,text] of after.entries()) {
    const item=decode(text,0x10), entryId=item.readInt32LE(8);
    need(item.readBigUInt64LE(0)<=2048n,"unredacted native pass alias");
    need(uint(entryId,32767),"invalid DrawEntry index");
    const entry=decode(batch.drawEntriesHex?.[entryId],0x38), nodeId=entry.readUInt32LE(0x0c), actualQueue=entry.readUInt16LE(0x10);
    need(uint(nodeId,32767),"invalid RenderNode index");
    allowed(entry,[[0,16],[0x10,2],[0x1c,2],[0x20,4],[0x2c,8]]);
    let rendererIID=seenNodes.get(nodeId);
    if (rendererIID===undefined) {
      const node=decode(batch.renderNodesHex?.[nodeId],0x1a0);
      allowed(node,[[0xb8,4],[0xe4,4],[0x100,4],[0x122,2],[0x190,4]]);
      rendererIID=node.readInt32LE(0x190);
      seenNodes.set(nodeId,rendererIID);
    }
    if (actualQueue!==queue) continue;
    need(iid(rendererIID),"queue 3000 draw had no live Renderer IID");
    const shaderAlias=entry.readBigUInt64LE(0), shaderIID=batch.shaderInstanceId?.["0x"+shaderAlias.toString(16)];
    need(shaderAlias>0n && shaderAlias<=32768n && iid(shaderIID),"queue 3000 shader identity is missing");
    const distance=entry.readFloatLE(0x20), order=entry.readUInt32LE(0x2c);
    need(Number.isFinite(distance),"native queue 3000 distance is invalid");
    const owner=roles.get(rendererIID);
    need(!owner || shaderIID===owner.shaderIID,"observed clone renderer and native draw shader differ");
    const worldBoundsLE=centers[nodeId];
    const nativeBox=decode(worldBoundsLE,0x18), worldBounds=Array.from({length:6},(_,i)=>nativeBox.readFloatLE(i*4));
    need(worldBounds.every((value,index)=>Number.isFinite(value) && (index<3 || value>=0)),"invalid published World AABB");
    queueNodes.add(nodeId);
    if (owner) {
      need(!drawnEntries.has(entryId),"known clone submitted one DrawEntry more than once");
      drawnEntries.add(entryId);
    }
    queuePeers.push({ordinal,beforeOrdinal:beforePosition.get(text),entryId,nodeId,rendererIID,shaderIID,queue,order,
      distance,distanceLE:entry.subarray(0x20,0x24).toString("hex"),passFlags:item.readUInt32LE(12),
      worldBoundsLE,worldBounds,role:owner ? owner.role : null});
  }
  need(Object.keys(centers).length===queueNodes.size && Object.keys(centers).every(key=>
    /^(0|[1-9][0-9]{0,4})$/.test(key) && queueNodes.has(Number(key))),"bounds sidecar differs from complete queue 3000 owners");
  return queuePeers;
}

function comparePrimary(first,second) {
  if (first.order!==second.order) return ["draw-order-word",first.order,second.order];
  if (first.distance!==second.distance) return ["float32-distance",first.distance,second.distance];
  return [null,null,null];
}

function bindFloor4774({fixture,caseKey,capture,observation,episode,nearbyClock}) {
  need(caseKey==="floor4774","wrong floor witness case");
  const source=sourceCase(fixture,caseKey), [{id,first,last,nominalTick,fps}]=windowsFor(source).positive;
  const [primary,peer]=observedFloorRoles(source,observation,episode);
  const {chartId,...pins}=source.pins;
  need(capture?.schema==="unity-camera-order-pending-roles/1" && capture.unityBuildId==="e8c9d46cd7c5a461c723007e4714c3318ed9553c" &&
    ["sessionId","loadEpoch","observationId"].every(key=>Object.hasOwn(episode || {},key)) && Object.entries({...pins,...episode}).every(([k,v])=>capture[k]===v) &&
    capture.cameraInstanceId===observation.source.cameraInstanceId && capture.cameraOwnerPath===observation.source.cameraOwnerPath &&
    Array.isArray(capture.frames) && capture.frames.length===1,"unmatched stock floor capture and episode");
  const {witness,frames:[frame]}=capture, time=timeOf(frame.directorTimeLE), {lineage}=primary;
  need(witness?.id===id && witness.first===first && witness.last===last && witness.nominalTick===nominalTick &&
    witness.actualDirectorTime===time && witness.referenceTickRule==="floor-actual-director-time-times-reference-fps" && frame.fps===fps && frame.tick===nominalTick && time>=first && time<last && Math.floor(time*fps)===nominalTick &&
    uint(frame.renderTag,0xffffffff) && uint(frame.nativeFrameCount,0x7fffffff) && frame.directorInstanceId===lineage.directorIID &&
    lineage.frame>=frame.nativeFrameCount && lineage.frame-frame.nativeFrameCount<=16 && lineage.time>=time && lineage.time-time<=0.25 &&
    [frame.worldToCamera,frame.projection].every(matrix=>Array.isArray(matrix) && matrix.length===16 && matrix.every(Number.isFinite)),
    "floor witness was not the exact same-submission Camera1 tick");
  readNativeCamera(frame);
  const clock=readNearClock(nearbyClock,frame,{first,last});
  const roles=new Map([primary,peer].flatMap((scope,index)=>scope.roles.map(value=>[value.rendererInstanceId,
    {role:`${index===0 ? "floor02" : "floor03Peer"}/${value.key}`,shaderIID:value.shaderIID}])));
  const draws=readDraws(frame.unboundMainCameraBatch,roles);
  const target=draws.filter(row=>row.role==="floor02/flo_03");
  need(target.length>=1,"source-proven target flo_03 did not submit to exact Camera1");
  const fifth=draws.filter(row=>row.role==="floor03Peer/flo_05");
  for (let index=1;index<draws.length;index++) {
    const [key,a,b]=comparePrimary(draws[index-1],draws[index]);
    need(key===null || a<b,"native post-sort queue 3000 inverts an earlier comparator key");
  }
  const comparisons=[];
  for (const wanted of target) {
    for (const other of draws) {
      if (other.rendererIID===wanted.rendererIID) continue;
      const [key,a,b]=comparePrimary(wanted,other);
      comparisons.push({targetEntry:wanted.entryId,peerEntry:other.entryId,peerRole:other.role,decides:key,values:key && [a,b],
        nativeRelation:wanted.ordinal<other.ordinal ? "before" : "after"});
    }
  }
  const unresolved=draws.filter(row=>!row.role).map(row=>row.entryId);
  const tied=comparisons.filter(row=>row.decides===null).map(row=>[row.targetEntry,row.peerEntry]);
  return {schema:"floor-camera1-renderer-census/1",chartId,source:observation.source,tick:nominalTick,fps,witness,
    nativeFrameCount:frame.nativeFrameCount,renderTag:frame.renderTag,directorTimeLE:frame.directorTimeLE,
    preparedClockBrackets:clock,queue,rawOutputCount:frame.unboundMainCameraBatch.afterSortHex.length,
    cloneRoles:[primary,peer],draws,fifthPresence:fifth.length ? "submitted" : "verified-clone-absent-from-this-job",
    comparisons,unresolvedEntryIds:unresolved,undecidedPairs:tied,
    orderStatus:unresolved.length || tied.length ? "unresolved" : "strict-known-queue-relations",
    productAdmission:false};
}

function requireKnownStrict(receipt) {
  need(receipt.schema==="floor-camera1-renderer-census/1" && receipt.orderStatus==="strict-known-queue-relations" &&
    Array.isArray(receipt.unresolvedEntryIds) && receipt.unresolvedEntryIds.length===0 &&
    Array.isArray(receipt.undecidedPairs) && receipt.undecidedPairs.length===0,"unknown owner or unresolved original comparator tie");
}

module.exports=Object.freeze({bindFloor4774,requireKnownStrict});
