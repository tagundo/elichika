/* Offline host adapter for held native observations and the existing replay format. */
"use strict";
const raw = require("./camera-order-raw.js");
const sortCollector = require("./android-camera-order-frida.js");
const activeClock = require("./read-active-camera-clock.js");
const pins = require("./matrix-window-pins.json");
const clockPins = require("./active-clock-pins.json");
const SITE=Object.freeze({prepared:activeClock.OFFSET.prepared,submit:0x24d178n,projection:0x25ea10n,projectionReturn:0x25f068n});
const JOB_HEADER_SIZE=0x28;
const DATA_ADDRESS_MASK=(1n<<56n)-1n;
const DRAW_ENTRY_FIELDS=new Map([[0x88n,"draw-entry-base"],[0x98n,"draw-entry-count"]]);
const NODE_HOLDER_FIELDS=new Map([[0n,[8,"render-node-holder"]],[0x10038n,[4,"render-node-count"]]]);
const NODE_STRIDE=0x1a0n, SORT_ITEM_STRIDE=0x10n, DRAW_ENTRY_STRIDE=0x38n;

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

function readWrittenJob(io,job,writer) {
  let bytes;
  try { bytes=raw.boundedCopy(io,job,JOB_HEADER_SIZE,"transparent-job-header"); }
  catch(error) {
    if (!(job>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
    const local=raw.address(job&DATA_ADDRESS_MASK);
    need(local+BigInt(JOB_HEADER_SIZE)<=DATA_ADDRESS_MASK+1n,"transparent job native span crosses its address tag");
    bytes=raw.boundedCopy(io,local,JOB_HEADER_SIZE,"transparent-job-header-canonical");
  }
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  need(writer.every((value,index)=>view.getBigUint64(index*8,true)===value),
    "transparent job header differs from the native writer");
  return bytes;
}

function readDrawArgsWord(io,args,offset,label) {
  try { return raw.boundedCopy(io,args+offset,8,label); }
  catch(error) {
    if (!(args>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
    const local=raw.address(args&DATA_ADDRESS_MASK);
    need(local+offset+8n<=DATA_ADDRESS_MASK+1n,"submitted DrawArgs field crosses its address tag");
    return raw.boundedCopy(io,local+offset,8,label+"-canonical");
  }
}

function readDrawArgsCamera(io,args,data) {
  const bytes=readDrawArgsWord(io,args,0x10n,"submitted-camera-data");
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength);
  need(view.getBigUint64(0,true)===data,"submitted DrawArgs CameraData differs from the prepared camera");
  return bytes;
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
  const slots=new Map(options.renderTags.map(tag=>[tag,{tag}]));
  const jobs=new Map();
  function verifyNodeHolder(entry) {
    const {data,handle,tag}=entry.slot;
    need(uint(io,data+8n,8,"node-holder-camera")===camera &&
      uint(io,data+0x7bcn,4,"node-holder-render-tag")===tag &&
      uint(io,data+0x830n,8,"node-holder-data-handle")===handle &&
      uint(io,camera+0x530n,8,"node-holder-camera-handle")===handle,
    "render-node holder Camera1 handle or epoch changed");
    // The pinned constructor retains this culling object and stores both
    // interior addresses alongside its raw owner in CameraData.
    const owner=raw.address(uint(io,data+0x7c8n,8,"node-holder-culling-owner"));
    const holder=uint(io,data+0x7d0n,8,"camera-data-node-holder");
    const tail=uint(io,data+0x7d8n,8,"node-holder-culling-tail");
    need(owner%8n===0n && owner>>56n===tail>>56n && holder===entry.holder &&
      holder===owner+8n && tail===owner+0x10068n,"render-node holder native owner tuple differs");
  }
  function copyNodeHolderField(entry,address,length,offset,label) {
    const ordinary=io.copy(address,length);
    if (ordinary!==null || !(entry.holder>>56n) || io.readFailure?.()!=="no-range, high-byte-set") return ordinary;
    if (!entry.holderPinsChecked) {
      checkLive();
      entry.holderPinsChecked=true;
    }
    verifyNodeHolder(entry);
    const local=raw.address(entry.holder&DATA_ADDRESS_MASK);
    need(local+offset+BigInt(length)<=DATA_ADDRESS_MASK+1n,"render-node holder field crosses its address tag");
    const bytes=raw.boundedCopy(io,local+offset,length,label+"-canonical");
    verifyNodeHolder(entry);
    entry.holderAuthenticated=true;
    return bytes;
  }
  function nodeVectorJob(header,storage) {
    const entry=jobs.get(header.job);
    need(entry?.readingStorage && entry.holder===storage.holder && entry.args===header.args &&
      entry.slot.data===header.data && entry.slot.tag===header.renderTag && header.camera===camera,
    "render-node vector does not belong to the active native sort job");
    return entry;
  }
  function nodeVectorHeader(entry,storage) {
    if (!entry.holderPinsChecked) {
      checkLive();
      entry.holderPinsChecked=true;
    }
    verifyNodeHolder(entry);
    const scoped={copy(address,width) {
      const offset=address-entry.holder;
      return copyNodeHolderField(entry,address,width,offset,"render-node-vector-header");
    },readFailure:io.readFailure};
    const nodes=uint(scoped,entry.holder,8,"render-node-vector-base");
    const count=uint(scoped,entry.holder+0x10038n,4,"render-node-vector-count");
    const length=uint(scoped,entry.holder+0x10n,8,"render-node-vector-length");
    const capacityBits=uint(scoped,entry.holder+0x18n,8,"render-node-vector-capacity");
    verifyNodeHolder(entry);
    const capacity=capacityBits>>1n, local=raw.address(nodes&DATA_ADDRESS_MASK);
    need(nodes===storage.nodes && count===storage.nodeCount,"render-node vector base or count changed");
    need((capacityBits&1n)===0n && count>0 && BigInt(count)<=length && length<=capacity,
      "render-node vector does not have valid owned capacity");
    need(local%8n===0n && local+capacity*NODE_STRIDE<=DATA_ADDRESS_MASK+1n,
      "render-node vector allocation crosses its address tag");
    return {length,capacity,local};
  }
  function verifyNodeVector(entry,storage) {
    const live=nodeVectorHeader(entry,storage), first=entry.nodeVector;
    need(live.length===first.length && live.capacity===first.capacity && live.local===first.local,
      "render-node vector changed across native sort");
  }
  function sortItemVector(entry,header,length) {
    need(entry?.readingStorage && entry.args===header.args && entry.slot.data===header.data &&
      entry.slot.tag===header.renderTag && header.camera===camera,
    "sort-item vector does not belong to the active native sort job");
    readDrawArgsCamera(io,header.args,entry.slot.data);
    const word=(offset,label)=>{
      const bytes=readDrawArgsWord(io,header.args,offset,label);
      return new DataView(bytes.buffer,bytes.byteOffset,8).getBigUint64(0,true);
    };
    const begin=word(0xe8n,"sort-item-vector-base"), count=word(0xf8n,"sort-item-vector-count");
    const capacityBits=word(0x100n,"sort-item-vector-capacity"), capacity=capacityBits>>1n;
    need(begin===header.begin && count===header.count && count*SORT_ITEM_STRIDE===BigInt(length) &&
      begin+count*SORT_ITEM_STRIDE===header.end && begin>>56n===header.end>>56n,
    "sort-item vector base or count differs from the native job");
    need((capacityBits&1n)===0n && count>0n && count<=capacity,
      "sort-item vector does not have valid owned capacity");
    const local=raw.address(begin&DATA_ADDRESS_MASK);
    need(local%8n===0n && local+capacity*SORT_ITEM_STRIDE<=DATA_ADDRESS_MASK+1n,
      "sort-item vector allocation crosses its address tag");
    readDrawArgsCamera(io,header.args,entry.slot.data);
    return {begin,count,capacityBits,local};
  }
  function readSortItems(header,length,phase) {
    const entry=jobs.get(header.job), label=phase+"-sort-items";
    const initial=entry?.sortItemVector;
    function verifyVector(previous) {
      readWrittenJob(io,header.job,entry.writer);
      const live=sortItemVector(entry,header,length);
      if (previous) need(live.begin===previous.begin && live.count===previous.count &&
        live.capacityBits===previous.capacityBits,"sort-item vector changed across native sort");
      return live;
    }
    if (initial) {
      checkLive();
      verifyVector(initial);
    }
    let bytes;
    try { bytes=raw.boundedCopy(io,header.begin,length,label); }
    catch(error) {
      if (!(header.begin>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
      need(entry?.readingStorage && (phase==="before" || initial),
        "missing authenticated sort-item vector at the native sort boundary");
      if (!initial) checkLive();
      const vector=verifyVector(initial);
      bytes=raw.boundedCopy(io,vector.local,length,label+"-canonical");
      verifyVector(vector);
      if (phase==="before") entry.sortItemVector=vector;
      return bytes;
    }
    if (initial) verifyVector(initial);
    return bytes;
  }
  function drawEntryJob(header) {
    const job=jobs.get(header.job);
    need(job?.readingStorage && job.args===header.args && job.slot.data===header.data &&
      job.slot.tag===header.renderTag && header.camera===camera,
    "draw-entry vector does not belong to the active native sort job");
    return job;
  }
  function drawEntryVector(job,header,storage) {
    readWrittenJob(io,header.job,job.writer);
    readDrawArgsCamera(io,header.args,job.slot.data);
    const word=(offset,label)=>{
      const bytes=readDrawArgsWord(io,header.args,offset,label);
      return new DataView(bytes.buffer,bytes.byteOffset,8).getBigUint64(0,true);
    };
    const base=word(0x88n,"draw-entry-vector-base"), count=word(0x98n,"draw-entry-vector-count");
    const capacityBits=word(0xa0n,"draw-entry-vector-capacity"), capacity=capacityBits>>1n;
    need(base===storage.entries && count===BigInt(storage.entryCount),"draw-entry vector base or count changed");
    need((capacityBits&1n)===0n && count>0n && count<=capacity,"draw-entry vector does not have valid owned capacity");
    const local=raw.address(base&DATA_ADDRESS_MASK);
    need(local%8n===0n && local+capacity*DRAW_ENTRY_STRIDE<=DATA_ADDRESS_MASK+1n,
      "draw-entry vector allocation crosses its address tag");
    readDrawArgsCamera(io,header.args,job.slot.data);
    return {local,count,capacityBits};
  }
  function verifyDrawEntryVector(job,header,storage) {
    const current=drawEntryVector(job,header,storage), initial=job.drawEntries;
    need(current.local===initial.local && current.count===initial.count && current.capacityBits===initial.capacityBits,
      "draw-entry vector changed across native sort");
  }
  const jobIO={...io,readSortItems,pinDrawEntryVector(header,storage) {
    const job=drawEntryJob(header);
    // Even an ordinary DrawEntry vector can own a tagged Shader pointer.
    // A failed snapshot leaves ordinary reads eligible, but forbids aliases.
    try {
      if (storage.entries>>56n) checkLive();
      job.drawEntries=drawEntryVector(job,header,storage);
    }
    catch(error) { job.drawEntriesFailure=error; }
  },readDrawEntry(header,storage,entryId) {
    need(Number.isInteger(entryId) && entryId>=0 && entryId<storage.entryCount,"native DrawEntry index out of range");
    const offset=BigInt(entryId)*DRAW_ENTRY_STRIDE;
    try { return raw.boundedCopy(io,storage.entries+offset,Number(DRAW_ENTRY_STRIDE),"draw-entry"); }
    catch(error) {
      if (!(storage.entries>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
      const job=drawEntryJob(header);
      if (!job.drawEntries) throw job.drawEntriesFailure ?? error;
      if (!job.readingCanonicalEntries) {
        checkLive();
        verifyDrawEntryVector(job,header,storage);
        job.readingCanonicalEntries=true;
      }
      return raw.boundedCopy(io,job.drawEntries.local+offset,Number(DRAW_ENTRY_STRIDE),"draw-entry-canonical");
    }
  },readShaderIdentity(header,storage,entryId,bytes) {
    // The original comparator loads the full pointer from DrawEntry+0, compares
    // it unchanged, then reads exactly four bytes at +8 in the distinct-pointer arm.
    const shader=raw.address(new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength).getBigUint64(0,true));
    const local=shader&DATA_ADDRESS_MASK;
    need(!(shader>>56n) || (local>0n && local%8n===0n && local+12n<=DATA_ADDRESS_MASK+1n),
      "draw-shader identity crosses its address tag or is not aligned");
    const job=drawEntryJob(header);
    job.shaderOwners??=new Map();
    const previous=job.shaderOwners.get(local);
    let signed, fallback=false;
    try { signed=uint(io,shader+8n,4,"draw-shader-identity")|0; }
    catch(error) {
      if (!(shader>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
      need(!previous || previous.shader===shader,"draw-shader identity has ambiguous raw owners");
      if (!job.drawEntries) throw job.drawEntriesFailure ?? error;
      if (!job.shaderAliases) {
        if (!job.readingCanonicalEntries) checkLive();
        verifyDrawEntryVector(job,header,storage);
        job.shaderAliases=[];
      }
      const owner=raw.hex(bytes);
      need(raw.hex(jobIO.readDrawEntry(header,storage,entryId))===owner,"draw-shader DrawEntry owner changed");
      signed=uint(io,local+8n,4,"draw-shader-identity-canonical")|0;
      need(signed!==0,"draw-shader identity is zero");
      job.shaderAliases.push({entryId,owner,local,signed});
      fallback=true;
    }
    if (previous && previous.shader!==shader) {
      need(!previous.fallback,"draw-shader identity has ambiguous raw owners");
      job.shaderOwners.set(local,{shader:null,fallback:false});
    } else job.shaderOwners.set(local,{shader,fallback});
    return signed;
  },closeShaderIdentities(header,storage) {
    const job=drawEntryJob(header);
    if (!job.shaderAliases) return;
    verifyDrawEntryVector(job,header,storage);
    for (const {entryId,owner,local,signed} of job.shaderAliases) {
      need(raw.hex(jobIO.readDrawEntry(header,storage,entryId))===owner,"draw-shader DrawEntry owner changed");
      const current=uint(io,local+8n,4,"draw-shader-identity-canonical")|0;
      need(current===signed,"draw-shader identity changed within the native sort batch");
    }
    verifyDrawEntryVector(job,header,storage);
  },closeDrawEntryVector(header,storage) {
    const job=drawEntryJob(header);
    if (job.readingCanonicalEntries) verifyDrawEntryVector(job,header,storage);
  },pinRenderNodeVector(header,storage) {
    if (!(storage.nodes>>56n)) return;
    const entry=nodeVectorJob(header,storage);
    // Require a positive vector snapshot for the fallback. An available raw
    // row still follows the same native read path as before.
    try { entry.nodeVector=nodeVectorHeader(entry,storage); }
    catch (error) { entry.nodeVectorFailure=error; }
  },readRenderNode(header,storage,nodeId) {
    need(Number.isInteger(nodeId) && nodeId>=0 && nodeId<storage.nodeCount,"native RenderNode index out of range");
    const offset=BigInt(nodeId)*NODE_STRIDE;
    try { return raw.boundedCopy(io,storage.nodes+offset,Number(NODE_STRIDE),"render-node"); }
    catch (error) {
      if (!(storage.nodes>>56n) || io.readFailure?.()!=="no-range, high-byte-set") throw error;
      const entry=nodeVectorJob(header,storage);
      if (!entry.nodeVector) throw entry.nodeVectorFailure ?? error;
      if (!entry.readingCanonicalNodes) {
        verifyNodeVector(entry,storage);
        entry.readingCanonicalNodes=true;
      }
      return raw.boundedCopy(io,entry.nodeVector.local+offset,Number(NODE_STRIDE),"render-node-canonical");
    }
  },closeRenderNodeVector(header,storage) {
    const entry=nodeVectorJob(header,storage);
    if (entry.readingCanonicalNodes) verifyNodeVector(entry,storage);
  },copy(address,length) {
    const header=jobs.get(address);
    if (length===JOB_HEADER_SIZE && header) return readWrittenJob(io,address,header.writer);
    if (length===8) {
      const job=address-0x18n, context=jobs.get(job);
      if (context) return readWrittenJob(io,job,context.writer).slice(0x18,0x20);
      for (const entry of jobs.values()) {
        const offset=address-entry.args;
        if (offset===0x10n) return readDrawArgsCamera(io,entry.args,entry.slot.data);
        const label=entry.readingStorage ? DRAW_ENTRY_FIELDS.get(offset) : null;
        if (label) {
          readDrawArgsCamera(io,entry.args,entry.slot.data);
          return readDrawArgsWord(io,entry.args,offset,label);
        }
      }
    }
    if (length===4 || length===8) for (const entry of jobs.values()) {
      if (!entry.readingStorage) continue;
      const offset=address-entry.holder, field=NODE_HOLDER_FIELDS.get(offset);
      if (field?.[0]===length) return copyNodeHolderField(entry,address,length,offset,field[1]);
    }
    return io.copy(address,length);
  }};
  const session=sortCollector.createSession(jobIO,{...options,moduleBase:base,cameraPointer:camera});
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
    checkLive();
    // The original ordinary allocator's result remains in raw x8 and x2.
    // x25 is the engine's own DrawArgs pointer stored at job +0x18.
    const job=raw.address(event.x2), args=raw.address(event.x25), stack=raw.address(event.sp);
    need(job===raw.address(event.x8) && job%8n===0n,"transparent job differs from the native allocation result");
    // DrawArgs construction saves the input CameraData at SP+0x60 and
    // DrawArgs+0x10. The allocation at SP+0x100 is reloaded into raw x25.
    const data=uint(io,stack+0x60n,8,"submitted-stack-camera-data");
    const slot=[...slots.values()].find(row=>row.data===data);
    if (!slot || slot.failure) return;
    try {
      need(!slot.clock && !jobs.has(job),"more than one Camera1 sort submission for the render tag");
      need(uint(io,stack+0x100n,8,"submitted-stack-draw-args")===args && args%8n===0n,
        "submitted DrawArgs differs from the raw native stack owner");
      need(slotFor(data)===slot && (uint(io,camera+8n)|0)===owner.cameraInstanceId,"submitted job Camera1 identity changed");
      checkView(slot,data);
      const {tag}=activeClock.readRenderingEpoch(io,base,data);
      const {frame,clockState}=activeClock.readLogicalFrame(io,base);
      need(clockState===slot.clockState,"submitted logical TimeManager identity differs from preparation");
      need(tag===slot.tag && frame===slot.frame,
        "submitted job frame or Camera1 epoch differs from preparation");
      readDrawArgsCamera(io,args,data);
      // Original STP words at 0x24d15c..0x24d164, before the job is queued.
      // Admit only this fixed header after the raw CameraData ownership join.
      const context=BigInt(event.x20);
      need(context===0n || context===1n,"unexpected transparent job context");
      const writer=[BigInt(event.x21),BigInt(event.x22),BigInt(event.x23),args,context];
      jobs.set(job,{slot,writer,args,readingStorage:false});
      const header=raw.readJob(jobIO,job,sortCollector.LAYOUT);
      need(header.args===args && header.data===data && header.camera===camera && header.renderTag===slot.tag,
        "transparent job draw arguments changed during verification");
      const clock=clockAtSubmit({...event,preparedCameraData:slot.data,preparedRenderTag:slot.tag,
        preparedClockState:slot.clockState},jobIO);
      need(clock.nativeFrameCount===slot.frame,"logical frame differs from CameraData preparation");
      slot.clock=clock;
      slot.job=job;
      session.submitted(event.x1,job);
    } catch (error) { jobs.delete(job); fail(slot,error); }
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
    const entry=jobs.get(job), slot=entry?.slot;
    if (closed || !slot?.clock || slot.failure) return;
    try {
      const header=raw.readJob(jobIO,job,sortCollector.LAYOUT);
      need(header.renderTag===slot.tag && header.camera===camera && (uint(io,camera+8n)|0)===owner.cameraInstanceId,
        "sort job frame or camera identity changed");
      checkView(slot,header.data);
      const holder=raw.address(uint(io,header.data+0x7d0n,8,"camera-data-node-holder"));
      if (phase==="before" && entry.holder===undefined) entry.holder=holder;
      if (entry.holder!==undefined) need(entry.holder===holder,"render-node holder changed across native sort");
      if (entry.holderAuthenticated) {
        checkLive();
        entry.holderPinsChecked=true;
        verifyNodeHolder(entry);
      }
      entry.readingStorage=entry.holder!==undefined;
      if (phase==="before") session.enter(job,thread);
      else {session.leave(job,thread); jobs.delete(job);}
    } catch (error) { jobs.delete(job); fail(slot,error); }
    finally { entry.readingStorage=false; entry.holderPinsChecked=false; }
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
