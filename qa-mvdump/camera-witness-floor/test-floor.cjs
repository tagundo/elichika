"use strict";
const assert=require("node:assert/strict");
const path=require("node:path");
const qa=path.resolve(process.argv[2] || "toolkit/qa");
const early=path.join(qa,"camera-early-binding")+path.sep;
const fixture=require(path.join(qa,"camera1-floor-onset.json")), schema=require(early+"role-schema.js");
const {bindFloor4774,requireKnownStrict}=require(early+"bind-floor-4774.cjs");
const caseKey="floor4774", scopes=schema.sourceCase(fixture,caseKey), window=schema.windowsFor(scopes).positive[0];
const episode={sessionId:"a".repeat(32),loadEpoch:"b".repeat(32),observationId:"c".repeat(32)};
const source={...scopes.pins,...episode,origin:"external-original-observation",cameraInstanceId:16,
  cameraOwnerPath:"/EntryPoint/Live/Cameras/MainCamera/Offset/Camera"};
const time=4774.5/60, frameCount=555, tag=123001;
function clock(at,frame,renderTag) {
  const bytes=Buffer.alloc(8);
  bytes.writeDoubleLE(at);
  return {time:at,tick:Math.floor(at*60),directorTimeLE:bytes.toString("hex"),nativeFrameCount:frame,renderTag};
}
function blob(values) {
  const bytes=Buffer.alloc(values.length*4);
  values.forEach((value,index)=>bytes.writeFloatLE(value,index*4));
  return {values,rawLE:bytes.toString("hex")};
}
const matMap=new Map(), meshMap=new Map();
const resource=(id,map,start)=>{
  if (id===null) return null;
  if (!map.has(id)) map.set(id,start+map.size);
  return map.get(id);
};
const clones=[scopes,scopes.floorPeer].map(({chart,cue,roles},i)=>{
  const root=i*1000+80, clone=root+70;
  const lineage={directorPath:"/EntryPoint/Live",directorIID:55,heldDirectorIID:55,synchronizerDirectorIID:55,
    directorAssetName:chart.directorAssetName,trackClass:chart.trackClass,trackPath:chart.trackPath,trackClipCount:chart.trackClipCount,
    eventId:cue.eventId,anchorKey:cue.anchorKey,clipOrdinal:cue.ordinal,clipAssetClass:cue.clipAssetClass,clipDisplayName:cue.displayName,
    clipStart:cue.sourceStart,clipDuration:cue.sourceDuration,activeClipOrdinals:[cue.ordinal],prefabName:chart.prefabName,
    clipAssetIID:root-5,prefabIID:root-3,cloneIID:clone,clonePath:chart.activeClonePathHint,cloneEnumerationComplete:true,
    matchingCloneIIDs:[clone],cameraCorrectorIID:source.cameraInstanceId,cameraEnabled:true,cameraMask:1<<15,
    frame:frameCount+1,frameAfter:frameCount+1,time:time+1/60,timeAfter:time+1/60};
  return {lineage,roles:roles.map((role,j)=>{
    const base=root+200+j*5;
    const materialIIDs=role.materialSlots.map(id=>resource(id,matMap,80000));
    const meshIIDs=role.meshSlots.map(id=>resource(id,meshMap,90000));
    return {key:role.key,authoredOwnerPath:role.ownerPath,liveOwnerPath:lineage.clonePath+role.ownerPath.slice(chart.prefabName.length+1),
      siblingPath:role.siblingPath,cloneIID:clone,component:role.component,mode:role.mode,layer:role.layer,activeInHierarchy:true,rendererEnabled:true,
      prefabRendererIID:base,rendererInstanceId:base+1,particleSystemInstanceId:base+2,gameObjectInstanceId:base+3,
      queue:role.queue,materialName:role.materialName,shaderName:role.shader.name,shaderIID:707,prefabShaderIID:707,
      materialIIDs,prefabMaterialIIDs:materialIIDs,meshIIDs,prefabMeshIIDs:meshIIDs};
  })};
});
const target=clones[0].roles[2].rendererInstanceId, fifth=clones[1].roles[4].rendererInstanceId, unknown=-781;
function packet({rows=[[target,3000,-37.4],[fifth,3000,-68.8],[999,2900,-90]],reverse=false}={}) {
  const batch={beforeSortHex:[],afterSortHex:[],drawEntriesHex:{},renderNodesHex:{},shaderInstanceId:{"0x1":707},
    comparatorContextByte8:0,q3000WorldBoundsLE:{}};
  const sorted=[];
  for (const [i,[owner,q,key]] of rows.entries()) {
    const entry=Buffer.alloc(0x38), node=Buffer.alloc(0x1a0), item=Buffer.alloc(0x10);
    item.writeUInt32LE(i,8);
    entry.writeBigUInt64LE(1n,0);
    entry.writeUInt32LE(i,0x0c);
    entry.writeUInt16LE(q,0x10);
    entry.writeFloatLE(key,0x20);
    node.writeInt32LE(owner,0x190);
    const hex=item.toString("hex");
    batch.beforeSortHex.push(hex);
    batch.drawEntriesHex[i]=entry.toString("hex");
    batch.renderNodesHex[i]=node.toString("hex");
    if (q===3000) batch.q3000WorldBoundsLE[i]=blob([0,0,-i,1,2,3]).rawLE;
    sorted.push({q,key,hex});
  }
  sorted.sort((a,b)=>a.q-b.q || a.key-b.key);
  batch.afterSortHex=(reverse ? sorted.reverse() : sorted).map(row=>row.hex);
  const view=blob(Array.from({length:16},(_,i)=>i%5===0?1:0)), projection=blob(Array.from({length:16},(_,i)=>i%5===0?2:0));
  const frame={...clock(time,frameCount,tag),fps:60,directorInstanceId:55,worldToCamera:view.values,projection:projection.values,
    cameraSortView:{sortMode:1,eye:blob([0,0,-1]),worldToCamera:view,sortAxis:null},
    transparentCpuProjection:{variant:"standard-fallback",selector:0,storedNonJittered:0,worldToCamera:view,projection},
    unboundMainCameraBatch:batch};
  delete frame.time;
  const {platform,unitySha256,timelineSHA256,stageModelSHA256,stageEffectSHA256,cameraInstanceId,cameraOwnerPath}=source;
  const capture={schema:"unity-camera-order-pending-roles/1",unityBuildId:"e8c9d46cd7c5a461c723007e4714c3318ed9553c",
    platform,unitySha256,timelineSHA256,stageModelSHA256,stageEffectSHA256,cameraInstanceId,cameraOwnerPath,...episode,frames:[frame],
    witness:{id:window.id,first:window.first,last:window.last,nominalTick:4774,actualDirectorTime:time,
      referenceTickRule:"floor-actual-director-time-times-reference-fps"}};
  return {fixture,caseKey,capture,observation:{source,clones},episode,
    nearbyClock:{before:clock(4773.6/60,frameCount-1,tag-1),after:clock(4775.4/60,frameCount+1,tag+1)}};
}
const checked=bindFloor4774(packet());
assert.equal(checked.fifthPresence,"submitted");
assert.equal(checked.productAdmission,false);
assert.deepEqual(checked.draws.map(row=>row.role),["floor03Peer/flo_05","floor02/flo_03"]);
assert.equal(checked.comparisons[0].decides,"float32-distance");
requireKnownStrict(checked);
const someUnknown=bindFloor4774(packet({rows:[[target,3000,-37],[fifth,3000,-68],[unknown,3000,-10]]}));
assert.equal(someUnknown.orderStatus,"unresolved");
assert.equal(someUnknown.draws[2].rendererIID,unknown);
assert.throws(()=>requireKnownStrict(someUnknown),/unknown owner/);
const tied=bindFloor4774(packet({rows:[[target,3000,-37],[fifth,3000,-37]]}));
assert.equal(tied.undecidedPairs.length,1);
assert.throws(()=>requireKnownStrict(tied),/comparator tie/);
const absent=bindFloor4774(packet({rows:[[target,3000,-37],[999,2900,0]]}));
assert.equal(absent.fifthPresence,"verified-clone-absent-from-this-job");
assert.throws(()=>bindFloor4774(packet({rows:[[fifth,3000,-68],[999,2900,0]]})),/flo_03 did not submit/);
assert.throws(()=>bindFloor4774(packet({reverse:true})),/inverts an earlier comparator key/);
function reject(change,pattern,options) {
  const input=structuredClone(packet(options));
  change(input,input.capture.frames[0],input.capture.frames[0].unboundMainCameraBatch);
  assert.throws(()=>bindFloor4774(input),pattern);
}
reject(input=>{input.capture.loadEpoch="case-wrong";},/capture and episode/);
reject(input=>{input.observation.clones.pop();},/two original floor clones/);
reject(input=>{for (const field of ["frame","frameAfter"]) input.observation.clones[1].lineage[field]++;},/single frame/);
reject(input=>{input.observation.clones[1].lineage.clonePath="/other";},/clone path/);
reject(input=>{input.observation.clones[1].roles[4].prefabMaterialIIDs=[80099,null];},/slots differ/);
reject((input,frame,batch)=>{delete batch.q3000WorldBoundsLE[1];},/sanitized native row/);
reject((input,frame,batch)=>{batch.q3000WorldBoundsLE[2]=batch.q3000WorldBoundsLE[1];},/complete queue 3000 owners/);
reject((input,frame,batch)=>{batch.renderNodesHex[1]="01"+batch.renderNodesHex[1].slice(2);},/unapproved byte lane/);
reject((input,frame)=>{frame.projection=[666,...frame.projection.slice(1)];},/submitted Camera1 matrices differ/);
reject(input=>{input.nearbyClock.after=null;},/right-side clock/);
reject(input=>{input.nearbyClock.after.renderTag=tag;},/bracket/);
console.log("PASS strongest exact floor tick, complete q3000 draw census, paired clone/episode checks, AABB/native matrix integrity, fifth presence/absence, strict-known/unresolved/unknown/inverted controls");
const {verify}=require(early+"verify-floor-packet.cjs");
function hostPacket(input) {
  return {schema:"android-early-camera1-run/1",case:caseKey,window:window.id,status:"captured",reason:null,discovery:null,observer:null,
    pending:{status:{nearbyClock:input.nearbyClock},roleFailure:null,observation:input.observation,captures:[input.capture]},
    receipt:bindFloor4774(input)};
}
assert.deepEqual(verify(hostPacket(packet()),true),checked);
const tampered=hostPacket(packet());
tampered.receipt.tick=999;
assert.throws(()=>verify(tampered),/host receipt differs/);
assert.throws(()=>verify(hostPacket(packet({rows:[[target,3000,-37],[unknown,3000,-10]]})),true),/unknown owner/);
const missed=hostPacket(packet());
missed.status="unavailable"; missed.pending.captures=[]; missed.receipt=null;
assert.equal(verify(missed).status,"passed-window-without-verified-job");
assert.throws(()=>verify(missed,true),/exact original Camera1 order is unavailable/);
console.log("PASS independent local rebind, tamper rejection and missed-frame summary");

if (process.argv[3]) require("node:fs").writeFileSync(process.argv[3],JSON.stringify(hostPacket(packet()))+"\n");

const {ranges:[range,sortRange]}=schema.windowsFor(scopes);
function rangePacket(when=4782.25/60, rows=[[clones[0].roles[0].rendererInstanceId,3000,-36.7],[fifth,3000,-72.2]], selected=range) {
  const input=structuredClone(packet({rows}));
  const frame=input.capture.frames[0], timing=clock(when,frameCount,tag);
  delete timing.time;
  Object.assign(frame,timing);
  const {id,first,last,mode,sourceShot}=selected;
  input.capture.witness={id,first,last,mode,actualDirectorTime:when,actualTick:frame.tick,
    referenceTickRule:"floor-actual-director-time-times-reference-fps"};
  input.observation.sourceShot=Object.fromEntries(["eventId","ordinal","displayName","start","duration","activeOffsetCount"]
    .map(key=>[key,sourceShot[key]]));
  for (const row of input.observation.clones) Object.assign(row.lineage,{time:when+1/60,timeAfter:when+1/60});
  input.nearbyClock={before:clock(4773.6/60,frameCount-1,tag-1),after:clock(last+.4/60,frameCount+4,tag+4)};
  return input;
}
const later=bindFloor4774(rangePacket());
assert.equal(later.schema,"floor-camera1-renderer-census-range/1");
assert.equal(later.tick,4782);
assert.equal(later.witness.actualTick,4782);
assert.equal(later.witness.actualDirectorTime,4782.25/60);
assert.equal(Object.hasOwn(later.witness,"nominalTick"),false);
assert.equal(later.sourceShot.ordinal,46);
assert.equal(later.draws.length,2);
assert.equal(later.floorTargetPresence.flo_01,"submitted");
assert.equal(later.floorTargetPresence.flo_03,"verified-clone-absent-from-this-job");
assert.equal(later.productAdmission,false);
requireKnownStrict(later);
assert.equal(bindFloor4774(rangePacket(4774/60)).tick,4774);
assert.equal(bindFloor4774(rangePacket(4795.99/60)).tick,4795);
assert.throws(()=>bindFloor4774(rangePacket(4796/60)),/same-submission Camera1 tick/);
assert.throws(()=>bindFloor4774(rangePacket(4773.99/60)),/same-submission Camera1 tick/);
const allAbsent=bindFloor4774(rangePacket(4782.25/60,[[fifth,3000,-62],[999,2900,-80]]));
assert.equal(allAbsent.orderStatus,"verified-floor-targets-absent");
assert.ok(Object.values(allAbsent.floorTargetPresence).every(value=>value==="verified-clone-absent-from-this-job"));
assert.throws(()=>requireKnownStrict(allAbsent), /unresolved original comparator tie/);
const emptyQueue=bindFloor4774(rangePacket(4782.25/60,[[999,2900,-60],[998,2900,-80]]));
assert.deepEqual(emptyQueue.draws,[]);
assert.equal(emptyQueue.orderStatus,"verified-floor-targets-absent");

for (const [mutate,pattern] of [
  [input=>{input.capture.witness.nominalTick=4774;},/same-submission Camera1 tick/],
  [input=>{input.capture.witness.actualTick=4774;},/same-submission Camera1 tick/],
  [input=>{input.capture.witness.actualDirectorTime=4774/60;},/same-submission Camera1 tick/],
  [input=>{input.observation.sourceShot.ordinal=45;},/original Camera1 shot proof/],
  [input=>{input.observation.sourceShot.activeOffsetCount=1;},/original Camera1 shot proof/],
  [input=>{input.observation.clones.pop();},/two original floor clones/],
  [input=>{input.capture.frames[0].unboundMainCameraBatch.q3000WorldBoundsLE[0]=null;},/invalid sanitized native row/],
  [input=>{input.capture.frames[0].directorInstanceId=555;},/same-submission Camera1 tick/],
  [input=>{input.capture.frames[0].unboundMainCameraBatch.afterSortHex.reverse();},/inverts an earlier comparator key/],
]) {const input=rangePacket(); mutate(input); assert.throws(()=>bindFloor4774(input),pattern);}
const actualInput=rangePacket(), actualHost=hostPacket(actualInput);
actualHost.window=range.id;
assert.deepEqual(verify(actualHost,true),later);
const {safePublication}=require(early+"verify-floor-packet.cjs");
const published=safePublication(verify(actualHost));
assert.equal(published.witness.actualTick,4782);
assert.equal(Object.hasOwn(published.witness,"nominalTick"),false);
assert.equal(published.sourceShot.ordinal,46);
assert.equal(published.nativeCamera.cpuProjectionLE,actualInput.capture.frames[0].transparentCpuProjection.projection.rawLE);
actualHost.window=window.id;
assert.throws(()=>verify(actualHost),/clock was outside|unverified host capture result/);
console.log("PASS actual in-shot range times, native bits and two-role presence/absence, shot/offset/clock/bounds wrong controls, exclusive right boundary");
if (process.argv[4]) {
  actualHost.window=range.id;
  require("node:fs").writeFileSync(process.argv[4],JSON.stringify(actualHost)+"\n");
}

const fromPreparedClock=Buffer.from("92ed7c3f355e5440","hex").readDoubleLE();
const sortInput=rangePacket(fromPreparedClock,undefined,sortRange), sortHost=hostPacket(sortInput);
sortHost.window=sortRange.id;
const sortReceipt=verify(sortHost);
assert.equal(sortReceipt.tick,4888);
assert.equal(sortReceipt.witness.actualDirectorTime,fromPreparedClock);
assert.equal(sortReceipt.captureScope,"sort-only");
assert.equal(sortReceipt.productAdmission,false);
assert.deepEqual(Object.keys(sortReceipt.floorTargetPresence),["flo_01","flo_02","flo_03","flo_04"]);
assert.equal(safePublication(sortReceipt).captureScope,"sort-only");
assert.equal(bindFloor4774(rangePacket(4978.99/60,undefined,sortRange)).tick,4978);
assert.throws(()=>bindFloor4774(rangePacket(4979/60,undefined,sortRange)),/same-submission Camera1 tick/);
assert.throws(()=>bindFloor4774(rangePacket(4773.99/60,undefined,sortRange)),/same-submission Camera1 tick/);
assert.throws(()=>bindFloor4774(rangePacket(fromPreparedClock)),/same-submission Camera1 tick/);
const spoof=structuredClone(sortInput);
spoof.capture.witness.id=range.id;
assert.throws(()=>bindFloor4774(spoof),/same-submission Camera1 tick/);
const unavailable={...sortHost,status:"unavailable",receipt:null};
const preparedOnly=safePublication(verify(unavailable));
assert.equal(preparedOnly.status,"passed-window-without-verified-job");
assert.equal(preparedOnly.captureScope,"sort-only");
assert.ok(!Object.hasOwn(preparedOnly,"draws"));
console.log("PASS sort-only actual 4888 submission model with preserved raw clock, both boundaries, scope spoof, and prepared-only refusal");
if (process.argv[5]) require("node:fs").writeFileSync(process.argv[5],JSON.stringify(sortHost)+"\n");
