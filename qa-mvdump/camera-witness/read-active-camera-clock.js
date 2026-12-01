"use strict";
const pins = require("./active-clock-pins.json");
const matrixPins = require("./matrix-window-pins.json");
const OFFSET = Object.freeze({
  sort:0x2523b0n, submit:0x24d178n, prepared:0x25ebdcn, rendererSlot:0xe837a0n,
  timeSlot:0xebd280n, directorTable:0xe28c18n, directorGetTime:0x584078n,
  rootTable:0xe1dc58n, rootGetTime:0x385bf8n,
});
const limit=1n<<64n;
const DIRECTOR_FIELDS=Object.freeze({
  "native-director-identity":[0x8n,4],
  "native-director-vtable":[0n,8],
  "director-handles":[0x88n,0x1c],
  "graph-handle-generation":[0x20n,4],
  "root-handle-generation":[0x20n,4],
  "graph-object":[0x28n,8],
  "root-object":[0x28n,8],
  "root-vtable":[0n,8],
  "raw-director-time":[0x38n,8],
});
const digits = Array.from({length: 256}, (_, value) => value.toString(16).padStart(2,"0"));
function need(ok, reason) { if (!ok) throw new Error(reason); }
function address(value) {
  if (typeof value === "string" && /^0x[0-9a-f]{1,16}$/i.test(value)) value=BigInt(value);
  need(typeof value==="bigint" && value>0n && value<limit && value%4n===0n,"invalid native pointer");
  return value;
}
function bytes(io, ptr, n, label) {
  ptr=address(ptr);
  need(Number.isInteger(n) && n>0 && n<=0x100 && ptr+BigInt(n)<=limit,"invalid native copy span");
  const out=io.copy(ptr,n);
  if (!(out instanceof Uint8Array) || out.length!==n)
    throw Error(`unreadable native clock span: ${label ?? "original-code"} (${io.readFailure?.() ?? "no-detail"})`);
  return out.slice();
}
function view(source) { return new DataView(source.buffer,source.byteOffset,source.byteLength); }
function uint64(io, at, label) { return view(bytes(io,at,8,label)).getBigUint64(0,true); }
function ptr(io, at, label) { return address(uint64(io,at,label)); }
function uint(io, at, label) { return view(bytes(io,at,4,label)).getUint32(0,true); }
function iid(io, object, label) {return view(bytes(io,object+8n,4,label)).getInt32(0,true);}
function hex(source) { return Array.from(source,x=>digits[x]).join(""); }

function readPinnedCounter(io, at, label) {
  const field=address(at);
  try { return uint(io,field,label); }
  catch(error) {
    if (!(field>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
    return uint(io,field&((1n<<56n)-1n),label+"-canonical");
  }
}

function directorField(io, object, label) {
  const [offset,length]=DIRECTOR_FIELDS[label];
  const at=address(object+offset);
  try { return bytes(io,at,length,label); }
  catch(error) {
    if (!(at>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
    return bytes(io,at&((1n<<56n)-1n),length,label+"-canonical");
  }
}

function readLogicalFrame(io, base) {
  // This is Unity Time.get_frameCount, the pinned World singleton slot 7.
  // The logical counter is separate from the CameraData rendering epoch.
  const slot=base+OFFSET.timeSlot, clockState=ptr(io,slot,"time-manager-singleton");
  const frame=readPinnedCounter(io,clockState+0xc8n,"logical-frame-count");
  need(frame<=0x7fffffff,"logical frame outside replay range");
  need(ptr(io,slot,"time-manager-singleton")===clockState,"logical TimeManager identity changed during frame observation");
  return {clockState,frame};
}

function readRenderingEpoch(io, base, data) {
  const tag=uint(io,data+0x7bcn,"camera-data-render-tag"), slot=base+OFFSET.rendererSlot;
  const renderState=ptr(io,slot,"render-state-singleton");
  // The pinned camera path copies this exact singleton field into CameraData.
  need(readPinnedCounter(io,renderState+0x388n,"render-state-tag")===tag,"prepared rendering epoch differs");
  need(ptr(io,slot,"render-state-singleton")===renderState,"render-state singleton changed during tag observation");
  return {tag,renderState};
}

function authenticate(io, image) {
  need(image?.arch==="arm64" && image.pointerSize===8 && image.unitySha256===pins.unitySha256,
    "unsupported verified Android image");
  const base=address(image.base);
  for (const pin of Object.values(pins.windows)) {
    need(hex(bytes(io,base+BigInt(pin.offset),pin.hex.length/2))===pin.hex,"original Android clock window changed");
  }
  const continuation=matrixPins.windows.sortPrepContinuation;
  need(matrixPins.unitySha256===image.unitySha256 &&
    hex(bytes(io,base+BigInt(continuation.offset),continuation.bytes.length/2,"prepare-continuation"))===continuation.bytes,
    "original Camera1 prepare continuation changed");
  for (const [slot,expected] of Object.entries(pins.relocations)) {
    need(ptr(io,base+BigInt(slot))===base+BigInt(expected),"native Android clock relocation changed");
  }
  return base;
}

function preparedCameraRegisters(io,event,camera) {
  const stack=address(event.sp);
  // Unity saved the full Camera pointer at SP+8 and x20 at SP+0x18.
  // At this instruction x8 already holds Unity's own load from [x20].
  if (uint64(io,stack+8n,"prepared-stack-camera")!==camera) return null;
  const handle=address(event.x20);
  need(uint64(io,stack+0x18n,"prepared-stack-handle")===handle,"prepared CameraData handle and saved register differ");
  return { stack,handle,data:address(event.x8) };
}

function prepare(io, image, owner) {
  const base=authenticate(io,image);
  need(owner?.role==="Camera1" && typeof owner.loadEpoch==="string" && owner.loadEpoch.length>0 &&
    owner.loadEpoch.length<=128 && Number.isInteger(owner.mainThreadId) && owner.mainThreadId>0 &&
    Number.isInteger(owner.cameraInstanceId) && owner.cameraInstanceId!==0 &&
    Number.isInteger(owner.directorInstanceId) && owner.directorInstanceId!==0,
    "missing authenticated Camera1/director ownership");
  const camera=address(owner.camera), managedSync=address(owner.managedSynchronizer),
    managedDirector=address(owner.managedDirector), director=address(owner.nativeDirector);
  const thread=owner.mainThreadId, epoch=owner.loadEpoch, cameraIID=owner.cameraInstanceId, directorIID=owner.directorInstanceId;
  const stableKeys=["data","tag","renderState","clockState","frame","graph","graphGeneration","graphObject",
    "rootHandle","rootGeneration","root"];
  function managedDirectorIsCurrent() {
    return ptr(io,managedSync+0x10n,"synchronizer-director")===managedDirector &&
      ptr(io,managedDirector+0x10n,"managed-cached-director")===director;
  }
  function requireLiveHandles(graph,graphGeneration,rootHandle,rootGeneration) {
    need(view(directorField(io,graph,"graph-handle-generation")).getUint32(0,true)===graphGeneration,
      "expired native Director graph handle");
    need(view(directorField(io,rootHandle,"root-handle-generation")).getUint32(0,true)===rootGeneration,
      "expired native Director root handle");
  }
  function activeDirector() {
    // The held managed Director and its cached raw pointer must both match
    // the original Camera1 owner before any tagged native Director field.
    need(managedDirectorIsCurrent() &&
      view(directorField(io,director,"native-director-identity")).getInt32(0,true)===directorIID,
      "active stock director identity changed");
    const directorVtable=view(directorField(io,director,"native-director-vtable")).getBigUint64(0,true);
    need(directorVtable===base+OFFSET.directorTable && ptr(io,directorVtable+0x110n,"director-virtual-getter")===base+OFFSET.directorGetTime,
      "native Director getter does not match the proved method");
    const handles=view(directorField(io,director,"director-handles"));
    const graph=address(handles.getBigUint64(0,true)), rootHandle=address(handles.getBigUint64(0x10,true));
    const graphGeneration=(handles.getUint32(8,true)&0xfffffffe)>>>0;
    const rootGeneration=(handles.getUint32(0x18,true)&0xfffffffe)>>>0;
    requireLiveHandles(graph,graphGeneration,rootHandle,rootGeneration);
    // Graph CreatePlayableHandle and the Director getter prove these two
    // payload fields after their respective native generation checks.
    const graphObject=address(view(directorField(io,graph,"graph-object")).getBigUint64(0,true));
    const root=address(view(directorField(io,rootHandle,"root-object")).getBigUint64(0,true));
    const rootVtable=view(directorField(io,root,"root-vtable")).getBigUint64(0,true);
    need(rootVtable===base+OFFSET.rootTable && ptr(io,rootVtable+0x60n,"root-virtual-getter")===base+OFFSET.rootGetTime,
      "active root getter is outside the proved generic Playable profile");
    requireLiveHandles(graph,graphGeneration,rootHandle,rootGeneration);
    need(managedDirectorIsCurrent(),"active stock director identity changed");
    return {graph,graphGeneration,graphObject,rootHandle,rootGeneration,root};
  }
  function stableClock(read) {
    const first=read();
    const clock=directorField(io,first.root,"raw-director-time");
    const second=read();
    need(stableKeys.every(key=>first[key]===second[key]) &&
      hex(clock)===hex(directorField(io,second.root,"raw-director-time")),"submission clock or native identity changed during copy");
    const time=view(clock).getFloat64(0,true);
    need(Number.isFinite(time),"non-finite source Playable clock");
    return {first,time,directorTimeLE:hex(clock)};
  }
  function currentCamera(data) {
    need(ptr(io,data+8n,"camera-data-owner")===camera && iid(io,camera,"native-camera-identity")===cameraIID,"prepared Camera1 object differs");
    const {tag,renderState}=readRenderingEpoch(io,base,data);
    const {clockState,frame}=readLogicalFrame(io,base);
    return {data,tag,renderState,clockState,frame,...activeDirector()};
  }
  // A cheap selection sample. The final clock is always copied again when
  // the actual matching sort job is submitted by the original engine.
  function atPrepare(event) {
    need(event?.loadEpoch===epoch && event.threadId===thread && address(event.pc)===base+OFFSET.prepared,
      "not the verified main-thread Camera1 prepared callback");
    const prepared=preparedCameraRegisters(io,event,camera);
    if (!prepared) return null;
    io.provePreparedCameraData?.(prepared.data);
    const value=stableClock(()=>{
      const current=preparedCameraRegisters(io,event,camera);
      need(current && current.stack===prepared.stack && current.handle===prepared.handle &&
        current.data===prepared.data,"Camera1 source registers changed during prepare");
      return currentCamera(current.data);
    });
    return {renderTag:value.first.tag,time:value.time,nativeFrameCount:value.first.frame,
      directorTimeLE:value.directorTimeLE};
  }
  function atSubmit(event, jobIO=io) {
    need(event?.loadEpoch===epoch && event.threadId===thread && address(event.pc)===base+OFFSET.submit &&
      address(event.x1)===base+OFFSET.sort,"not the approved main-thread Camera1 ordinary submit");
    const job=address(event.x2);
    const preparedData=address(event.preparedCameraData);
    function current() {
      const drawArgs=ptr(jobIO,job+0x18n,"submitted-draw-args"), data=ptr(jobIO,drawArgs+0x10n,"submitted-camera-data");
      need(data===preparedData,"prepared CameraData object differs");
      const current=currentCamera(data);
      if (event.preparedClockState!==undefined)
        need(current.clockState===event.preparedClockState,"submitted logical TimeManager identity differs from preparation");
      need(current.tag===event.preparedRenderTag,"prepared rendering epoch differs");
      return current;
    }
    const {first,directorTimeLE}=stableClock(current);
    return {clockJoin:"observed-same-camera-submission",loadEpoch:epoch,cameraInstanceId:cameraIID,
      directorInstanceId:directorIID,renderTag:first.tag,nativeFrameCount:first.frame,directorTimeLE};
  }
  atSubmit.peek=atPrepare;
  return atSubmit;
}

module.exports = Object.freeze({OFFSET, authenticate, prepare, preparedCameraRegisters, readLogicalFrame, readRenderingEpoch});
