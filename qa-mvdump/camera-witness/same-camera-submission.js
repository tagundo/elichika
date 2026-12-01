/* Offline host adapter for held native observations and the existing replay format. */
"use strict";
const raw = require("./camera-order-raw.js");
const sortCollector = require("./android-camera-order-frida.js");
const activeClock = require("./read-active-camera-clock.js");
const pins = require("./matrix-window-pins.json");
const clockPins = require("./active-clock-pins.json");
const SITE=Object.freeze({prepared:activeClock.OFFSET.prepared,submit:0x24d178n,projection:0x25ea10n,projectionReturn:0x25f068n});

function need(ok, reason) { if (!ok) throw new Error(reason); }
function uint(io, address, size = 4, label) {
  const bytes=raw.boundedCopy(io,address,size,label);
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  if (size===8) return raw.address(view.getBigUint64(0,true));
  return size===4 ? view.getUint32(0,true) : bytes[0];
}
function sourceFloats(io, address, length, label) {
  const bytes=raw.boundedCopy(io,address,length*4,label);
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  const values=Array.from({length},(_,index)=>view.getFloat32(index*4,true));
  need(values.every(Number.isFinite),"non-finite native Camera1 field");
  return {values,rawLE:raw.hex(bytes)};
}
function captureSortView(io,data) {
  const sortMode=uint(io,data+0x7b4n,4,"camera-data-sort-mode");
  need([1,2,3].includes(sortMode),"unrecognized native sort mode");
  return {sortMode, worldToCamera:sourceFloats(io,data+0x748n,16,"camera-data-sort-view"),
    eye:sourceFloats(io,data+0x798n,3,"camera-data-sort-eye"),
    sortAxis:sortMode===3 ? sourceFloats(io,data+0x7a4n,3,"camera-data-sort-axis") : null};
}
function sameSortView(one,two) {
  return one.sortMode===two.sortMode && one.worldToCamera.rawLE===two.worldToCamera.rawLE &&
    one.eye.rawLE===two.eye.rawLE && one.sortAxis?.rawLE===two.sortAxis?.rawLE;
}

function prepareObserver(io,image,owner) {
  owner=Object.freeze({...owner});
  const base=raw.address(image.base), camera=raw.address(owner.camera), clockAtSubmit=activeClock.prepare(io,image,owner);
  need(image.unitySha256===pins.unitySha256,"collector and active Camera1 ownership disagree");
  const hookSites={prepared:SITE.prepared,projection:SITE.projection,submit:SITE.submit,
    sort:BigInt(sortCollector.SORT),sorted:BigInt(sortCollector.SORTED)};
  const hookWindows=Object.entries(hookSites).map(([name,offset])=>{
    const pin=pins.hookRedirectWindows[name];
    // Frida 16.6.6 ARM64 redirects occupy 4, 8 or at most 16 bytes.
    need(pin && BigInt(pin.offset)===offset && pin.bytes.length===32,"pinned Android redirect layout differs");
    return [offset,pin.bytes];
  });
  const matrixWindows=Object.values(pins.windows).map(row=>[BigInt(row.offset),row.bytes]);
  const read=([offset,expected])=>raw.hex(raw.boundedCopy(io,base+offset,expected.length/2));
  for (const row of matrixWindows)
    need(read(row)===row[1],"original Android matrix window changed");
  for (const row of hookWindows)
    need(read(row)===row[1],"original Android redirect window changed");
  sortCollector.authenticate(io,base,image.arch,image.pointerSize,image.unitySha256);
  const codeWindows=[
    ...hookWindows,
    ...Object.values(clockPins.windows).map(row=>[BigInt(row.offset),row.hex]),
    ...matrixWindows,
    ...sortCollector.WINDOWS.map(([offset,hex])=>[BigInt(offset),hex]),
  ];
  let sealed=null;
  function checkRelocations() {
    for (const [offset,target] of Object.entries(clockPins.relocations))
      need(uint(io,base+BigInt(offset),8,"pinned-clock-relocation")===base+BigInt(target),
        "native Android clock relocation changed");
  }
  function checkLive() {
    io.assertCurrentImage?.();
    const expected=sealed ?? codeWindows;
    for (const row of expected)
      need(read(row)===row[1],"live Android pinned code differs from the verified observer");
    checkRelocations();
  }
  function sealHooks() {
    need(!sealed,"Android hook windows were already sealed");
    io.assertCurrentImage?.();
    for (const row of hookWindows)
      need(read(row).slice(0,8)!==row[1].slice(0,8),"Android observer hook was not installed");
    const affected=(offset)=>hookWindows.some(([site])=>offset>=site&&offset<site+16n);
    const actual=codeWindows.map(row=>{
      const live=read(row);
      for (let byte=0;byte<row[1].length/2;byte++) {
        const index=byte*2;
        need(live.slice(index,index+2)===row[1].slice(index,index+2) || affected(row[0]+BigInt(byte)),
          "Android hook changed an unrelated pinned byte");
      }
      return [row[0],live];
    });
    checkRelocations();
    sealed=actual;
  }
  return Object.freeze({peek:clockAtSubmit.peek,sealHooks,prepare(options) {
    checkLive();
    return prepareCapture(io,owner,options,base,camera,clockAtSubmit,checkLive);
  }});
}

function prepare(io,image,owner,options) {
  return prepareObserver(io,image,owner).prepare(options);
}

function prepareCapture(io,owner,options,base,camera,clockAtSubmit,checkLive) {
  need(options.loadEpoch===owner.loadEpoch && options.cameraInstanceId===owner.cameraInstanceId,
    "collector and active Camera1 ownership disagree");
  const session=sortCollector.createSession(io,{...options,moduleBase:base,cameraPointer:camera});
  const slots=new Map(options.renderTags.map(tag=>[tag,{tag}]));
  const jobs=new Map();
  let closed=false;
  function fail(slot,error) { slot.failure=String(error?.message ?? error).slice(0,160); }
  function rightSite(event,site) {
    return !closed && event?.loadEpoch===owner.loadEpoch && event.threadId===owner.mainThreadId &&
      raw.address(event.pc)===base+site;
  }
  function slotFor(data) {
    if (uint(io,data+8n,8,"camera-data-owner")!==camera) return null;
    return slots.get(uint(io,data+0x7bcn,4,"camera-data-render-tag"));
  }
  function checkView(slot,data) {
    need(slot.data===data && slot.prepared && sameSortView(slot.prepared,captureSortView(io,data)),
      "prepared sort view, eye, mode or data changed");
  }
  function prepared(event) {
    if (!rightSite(event,SITE.prepared)) return;
    const prepared=activeClock.preparedCameraRegisters(io,event,camera);
    if (!prepared) return;
    const {stack,handle,data}=prepared, slot=slotFor(data);
    if (!slot || slot.failure) return;
    try {
      need(!slot.prepared,"more than one Camera1 preparation for the render tag");
      need((uint(io,camera+8n)|0)===owner.cameraInstanceId,"prepared Camera1 identity changed");
      slot.prepared=captureSortView(io,data);
      slot.stack=stack;
      slot.handle=handle;
      slot.data=data;
      const {frame,clockState}=activeClock.readLogicalFrame(io,base);
      slot.frame=frame;
      slot.clockState=clockState;
    } catch (error) { fail(slot,error); }
  }
  function submitted(event) {
    if (!rightSite(event,SITE.submit) || raw.address(event.x1)!==base+BigInt(sortCollector.SORT)) return;
    const job=raw.address(event.x2), header=raw.readJob(io,job,sortCollector.LAYOUT);
    if (header.camera!==camera) return;
    const slot=slots.get(header.renderTag);
    if (!slot || slot.failure) return;
    try {
      need(!slot.clock && !jobs.has(job),"more than one Camera1 sort submission for the render tag");
      checkLive();
      checkView(slot,header.data);
      const clock=clockAtSubmit({...event,preparedCameraData:slot.data,preparedRenderTag:slot.tag,
        preparedClockState:slot.clockState});
      need(clock.nativeFrameCount===slot.frame,"logical frame differs from CameraData preparation");
      slot.clock=clock;
      slot.job=job;
      jobs.set(job,slot);
      session.submitted(event.x1,job);
    } catch (error) { fail(slot,error); }
  }
  function transparentProjection(event) {
    if (!rightSite(event,SITE.projection)) return;
    const sp=raw.address(event.sp);
    // Filter subsequent standard resets and other legitimate projection callers.
    if (uint(io,sp+0xb8n,8)!==base+SITE.projectionReturn) return;
    if (uint(io,sp+0x90n,8)!==camera) return;
    // The child reserves 0xc0 bytes and saves its caller's x19 at SP+0xb0.
    // The parent reloads x19 from its saved x20; its SP+0x40 holds raw x8.
    const parentStack=sp+0xc0n;
    const data=uint(io,parentStack+0x40n,8), slot=slotFor(data);
    if (!slot || slot.failure) return;
    try {
      need(!slot.projection,"more than one transparent CPU projection for the render tag");
      need(slot.stack===parentStack && uint(io,parentStack+8n,8)===camera,
        "projection caller stack or Camera1 owner differs from preparation");
      need(uint(io,sp+0xb0n,8)===slot.handle && uint(io,parentStack+0x18n,8)===slot.handle,
        "projection CameraData handle differs from the raw prepared handle");
      need((uint(io,camera+8n)|0)===owner.cameraInstanceId,"projection Camera1 identity changed");
      checkView(slot,data);
      const {frame,clockState}=activeClock.readLogicalFrame(io,base);
      need(slot.frame===frame,"projection belongs to a different logical Unity frame");
      need(slot.clockState===clockState,"projection logical TimeManager identity differs from preparation");
      checkLive();
      // The pinned setup compares the graphics mode at 0x25e900. The nonzero
      // branch tail-calls at 0x25e9e8, so only the mono arm reaches this handoff.
      need(raw.address(event.x0)===raw.address(event.x19),"projection graphics owner differs from the native handoff");
      need(raw.address(event.x1)===sp+0x40n && raw.address(event.x20)===sp+0x40n,
        "unexpected native projection argument");
      const selector=uint(io,camera+0x527n,1,"camera-projection-selector");
      const storedNonJittered=uint(io,camera+0x524n,1,"camera-stored-nonjittered");
      need((selector===0 || selector===1) && (storedNonJittered===0 || storedNonJittered===1) &&
        Number(BigInt.asUintN(32,BigInt(event.x21)))===selector,"transparent projection selector changed");
      const variant=selector ? "jittered-standard" : storedNonJittered ? "stored-non-jittered" : "standard-fallback";
      slot.projection={variant,selector,storedNonJittered,
        worldToCamera:sourceFloats(io,sp,16),projection:sourceFloats(io,sp+0x40n,16)};
    } catch (error) { fail(slot,error); }
  }
  function sortBoundary(job,thread,phase) {
    job=raw.address(job);
    const slot=jobs.get(job);
    if (closed || !slot || slot.failure) return;
    try {
      const header=raw.readJob(io,job,sortCollector.LAYOUT);
      need(header.renderTag===slot.tag && header.camera===camera && (uint(io,camera+8n)|0)===owner.cameraInstanceId,
        "sort job frame or camera identity changed");
      checkView(slot,header.data);
      if (phase==="before") session.enter(job,thread);
      else {session.leave(job,thread); jobs.delete(job);}
    } catch (error) { fail(slot,error); }
  }
  function finish(labels) {
    need(!closed,"capture session already closed");
    closed=true;
    const seen=new Set();
    try {
      need(Array.isArray(labels) && labels.length===slots.size,"require one exact authored witness label per requested tag");
      const envelopes=labels.map(label=>{
        const slot=slots.get(label?.renderTag);
        need(slot && !seen.has(slot.tag),"authored witness label has duplicate or unmatched epoch");
        seen.add(slot.tag);
        need(!slot.failure,slot.failure || "native submission failed");
        need(slot.clock && slot.projection,"no exact Camera1 sort submission and CPU projection pair");
        need(label.nativeFrameCount===slot.clock.nativeFrameCount && label.directorTimeLE===slot.clock.directorTimeLE,
          "authored witness label does not match the raw submission clock");
        return {...slot.clock,tick:label.tick,fps:label.fps,
          worldToCamera:slot.projection.worldToCamera.values,projection:slot.projection.projection.values};
      });
      const result=session.finish(envelopes);
      for (const frame of result.frames) {
        const slot=slots.get(frame.renderTag);
        frame.directorInstanceId=slot.clock.directorInstanceId;
        frame.cameraSortView=slot.prepared;
        frame.transparentCpuProjection=slot.projection;
      }
      return result;
    } finally { session.cancel(); jobs.clear(); slots.clear(); }
  }
  return {prepared,submitted,transparentProjection,
    beforeSort:(job,thread)=>sortBoundary(job,thread,"before"),afterSort:(job,thread)=>sortBoundary(job,thread,"after"),
    finish,status:()=>({sort:session.status(),phases:[...slots.values()].map(({tag,prepared,clock,projection,failure})=>
      ({tag,prepared:!!prepared,submitted:!!clock,projected:!!projection,nativeFrameCount:clock?.nativeFrameCount??null,
        directorTimeLE:clock?.directorTimeLE??null,failure:failure??null}))})};
}
module.exports=Object.freeze({prepare,prepareObserver,SITE});
