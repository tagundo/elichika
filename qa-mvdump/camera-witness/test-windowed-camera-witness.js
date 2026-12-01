"use strict";
module.exports=function verify({adapter,sort,clockPins,matrixPins}) {
  const assert=(okay,why)=>{if(!okay)throw new Error(why);};
  const equal=(a,b,why)=>assert(JSON.stringify(a)===JSON.stringify(b),why);
  const base=0x70000000n;
  const [handleAddress,data,camera,args,job,holder,entries,nodes,items,pass,otherPass,shader,sync,managed,director,graphHandle,
    rootHandle,root,graph,renderState,timeState,graphics,stack] = Array.from({length:23},(_,i)=>0x7218000000n+BigInt(i)*0x20000n);
  const handle=handleAddress|0xb400000000000000n, prepStack=stack+0xc0n, submitStack=stack+0x20000n;
  const cameraId=-236, directorId=918, frame=5839, tag=6174, ownerThread=89, sorterThread=771;
  const drawView=[1,0,0,0,0,1,0,0,0,0,1,0,.25,0,-2,1];
  const sortView=[1,0,0,0,0,1,0,0,0,0,1,0,.125,0,-2,1];
  const projection=[2,0,0,0,0,3,0,0,0,0,-1.125,-1,0,0,-.4,0].map(Math.fround);
  const expectedTime="7777777777975540", sortEye=[-.125,0,2];
  const {prepared:prepareSite,submit:submitSite,projection:projectionSite,projectionReturn}=adapter.SITE;
  function fixture() {
    const regions=[];
    function allocate(address,count) {
      const bytes=new Uint8Array(count);
      regions.push({address,bytes});
      return new DataView(bytes.buffer);
    }
    function pin(offset,hex) {
      const data=allocate(base+BigInt(offset),hex.length/2);
      new Uint8Array(data.buffer).set(hex.match(/../g).map(value=>parseInt(value,16)));
    }
    for(const row of Object.values(clockPins.windows)) pin(row.offset,row.hex);
    for(const row of Object.values(matrixPins.windows)) pin(row.offset,row.bytes);
    for(const row of Object.values(matrixPins.hookRedirectWindows)) pin(row.offset,row.bytes);
    for(const [offset,hex] of sort.WINDOWS) pin(offset,hex);
    for(const [address,target] of Object.entries(clockPins.relocations))
      allocate(base+BigInt(address),8).setBigUint64(0,base+BigInt(target),true);
    const store=(address,value)=>allocate(address,8).setBigUint64(0,value,true);
    const time=allocate(timeState,0xcc), render=allocate(renderState,0x38c);
    store(base+0xebd280n,timeState);time.setUint32(0xc8,frame,true);
    store(base+0xe837a0n,renderState);render.setUint32(0x388,tag,true);
    // No mapped range exists for the raw x20 handle in this witness.
    const D=allocate(data,0x838), Cam=allocate(camera,0x538), P=allocate(stack,0x110);
    function matrix(view,offset,values){values.forEach((value,i)=>view.setFloat32(offset+i*4,value,true));}
    D.setBigUint64(8,camera,true);D.setUint32(0x7bc,tag,true);D.setUint32(0x7b4,1,true);
    D.setBigUint64(0x7c8,holder-8n,true);D.setBigUint64(0x7d0,holder,true);
    D.setBigUint64(0x7d8,holder+0x10060n,true);D.setBigUint64(0x830,handle,true);
    matrix(D,0x748,sortView);matrix(D,0x798,sortEye);
    Cam.setInt32(8,cameraId,true);Cam.setUint8(0x527,0);Cam.setUint8(0x524,1);Cam.setBigUint64(0x530,handle,true);
    matrix(P,0,drawView);matrix(P,0x40,projection);
    P.setBigUint64(0xb8,base+projectionReturn,true);P.setBigUint64(0xb0,handle,true);P.setBigUint64(0x90,camera,true);
    P.setBigUint64(0xc8,camera,true);P.setBigUint64(0xd8,handle,true);P.setBigUint64(0x100,data,true);
    const DrawStack=allocate(submitStack,0x108);
    DrawStack.setBigUint64(0x60,data,true);DrawStack.setBigUint64(0x100,args,true);
    const Sync=allocate(sync,0x18), Wrapped=allocate(managed,0x18), Director=allocate(director,0xa8);
    Sync.setBigUint64(0x10,managed,true);Wrapped.setBigUint64(0x10,director,true);
    Director.setBigUint64(0,base+0xe28c18n,true);Director.setInt32(8,directorId,true);
    Director.setBigUint64(0x88,graphHandle,true);Director.setUint32(0x90,38,true);
    Director.setBigUint64(0x98,rootHandle,true);Director.setUint32(0xa0,43,true);
    Director.setFloat64(0x78,0.25,true);
    for(const [handle,gen,object] of [[graphHandle,38,graph],[rootHandle,42,root]]){
      const view=allocate(handle,0x30);view.setUint32(0x20,gen,true);view.setBigUint64(0x28,object,true);
    }
    const R=allocate(root,0x40);R.setBigUint64(0,base+0xe1dc58n,true);R.setFloat64(0x38,5182/60,true);
    const J=allocate(job,0x30), A=allocate(args,0x108), H=allocate(holder,0x10040), I=allocate(items,0x40);
    J.setBigUint64(0,items,true);J.setBigUint64(8,items+48n,true);J.setBigUint64(0x10,3n,true);
    J.setBigUint64(0x18,args,true);J.setBigUint64(0x20,1n,true);
    A.setBigUint64(0x10,data,true);A.setBigUint64(0x88,entries,true);A.setBigUint64(0x98,3n,true);
    A.setBigUint64(0xe8,items,true);A.setBigUint64(0xf8,3n,true);A.setBigUint64(0x100,6n,true);
    H.setBigUint64(0,nodes,true);H.setBigUint64(0x10,3n,true);
    H.setBigUint64(0x18,6n,true);H.setUint32(0x10038,3,true);
    const E=allocate(entries,3*0x38), N=allocate(nodes,3*0x1a0);
    const S=allocate(shader,16);S.setInt32(8,812,true);
    for(let i=0;i<3;i++) {
      const e=i*0x38, n=i*0x1a0;
      E.setBigUint64(e,shader,true);E.setUint32(e+8,i===0?0xfff00000:0,true);E.setUint32(e+0xc,i,true);
      E.setUint16(e+0x10,i===2?3000:2900,true);E.setFloat32(e+0x20,-73.5,true);
      E.setUint32(e+0x2c,0x80008000,true);E.setUint32(e+0x30,0xfffff000,true);
      N.setUint32(n+0xe4,0xffffffff,true);N.setUint16(n+0x122,65535,true);N.setInt32(n+0x190,i+391,true);
    }
    function order(sequence) {
      sequence.forEach((entry,index)=>{
        const offset=index*0x10;
        I.setBigUint64(offset,entry===2?otherPass:pass,true);
        I.setUint32(offset+8,entry,true);I.setUint32(offset+12,0x1000100,true);
      });
    }
    order([0,2,1]);
    const owner={role:"Camera1",loadEpoch:"synthetic-submission-epoch",mainThreadId:ownerThread,camera,cameraInstanceId:cameraId,
      managedSynchronizer:sync,managedDirector:managed,nativeDirector:director,directorInstanceId:directorId};
    const image={base,arch:"arm64",pointerSize:8,unitySha256:clockPins.unitySha256};
    const path="/EntryPoint/Live/MainCamera/Camera1";
    const options={loadEpoch:owner.loadEpoch,cameraInstanceId:cameraId,cameraOwnerPath:path,verifiedOwnerPath:path,
      timelineSHA256:"a".repeat(64),stageModelSHA256:"b".repeat(64),stageEffectSHA256:"c".repeat(64),
      renderTags:[tag],targets:[{rendererInstanceId:391,queue:2900,expectedCount:1},{rendererInstanceId:392,queue:2900,expectedCount:1}]};
    const reads=[], readAddresses=[];
    let failure="none", taggedFault="no-range, high-byte-set", faultAddress=null;
    return {owner,image,options,order,D,A,J,H,E,I,S,Cam,P,DrawStack,time,render,regions,reads,readAddresses,rootClock:R,
      setTaggedFault(value, address=null){taggedFault=value;faultAddress=address;},
      io:{readFailure:()=>failure,copy(ptr,length){
        reads.push(length);readAddresses.push(ptr);
        failure="no-range";
        if (ptr>>56n) failure=faultAddress===null || ptr===faultAddress ? taggedFault : "no-range, high-byte-set";
        const region=regions.find(row=>ptr>=row.address&&ptr+BigInt(length)<=row.address+BigInt(row.bytes.length));
        const start=region?Number(ptr-region.address):0;
        return region?.bytes.slice(start,start+length)??null;
      }}};
  }
  const main={loadEpoch:"synthetic-submission-epoch",threadId:ownerThread};
  const prepared={...main,pc:base+prepareSite,sp:prepStack,x20:handle,x8:data};
  const submit={...main,pc:base+submitSite,sp:submitStack,x1:base+BigInt(sort.SORT),x2:job,x8:job,
    x20:1n,x21:items,x22:items+48n,x23:3n,x25:args};
  const taggedJob=job|0xb400000000000000n;
  const taggedSubmit={...submit,x2:taggedJob,x8:taggedJob};
  const taggedArgs=args|0xb400000000000000n;
  function tagDrawArgs(f) {
    f.DrawStack.setBigUint64(0x100,taggedArgs,true);
    f.J.setBigUint64(0x18,taggedArgs,true);
    return {...taggedSubmit,x25:taggedArgs};
  }
  const taggedItems=items|0xb400000000000000n;
  function tagSortItems(f,{pointer=taggedItems,count=3n}={}) {
    const submission=tagDrawArgs(f), end=pointer+count*16n;
    f.A.setBigUint64(0xe8,pointer,true);f.A.setBigUint64(0xf8,count,true);
    f.J.setBigUint64(0,pointer,true);f.J.setBigUint64(8,end,true);f.J.setBigUint64(0x10,count,true);
    return {...submission,x21:pointer,x22:end,x23:count};
  }
  const taggedEntries=entries|0xb400000000000000n;
  function tagDrawEntries(f) {
    f.A.setBigUint64(0x88,taggedEntries,true);
    f.A.setBigUint64(0xa0,6n,true);
    return tagSortItems(f);
  }
  const taggedHolder=holder|0xb400000000000000n;
  const taggedNodes=nodes|0xb400000000000000n;
  function tagNodeHolder(f) {
    f.D.setBigUint64(0x7c8,taggedHolder-8n,true);
    f.D.setBigUint64(0x7d0,taggedHolder,true);
    f.D.setBigUint64(0x7d8,taggedHolder+0x10060n,true);
  }
  function tagNodeVector(f) {
    tagNodeHolder(f);
    f.H.setBigUint64(0,taggedNodes,true);
  }
  const taggedGraphics=graphics|0xb400000000000000n;
  const optical={...main,pc:base+projectionSite,sp:stack,x0:graphics,x1:stack+0x40n,x19:graphics,x20:stack+0x40n,x21:0n};
  const labels=[{tick:5182,fps:60,nativeFrameCount:frame,renderTag:tag,directorTimeLE:expectedTime}];
  function run(f,session,projectionFirst=false,projectionEvent=optical,submission=submit) {
    session.prepared(prepared);
    if(projectionFirst) session.transparentProjection(projectionEvent);
    session.submitted(submission);
    session.beforeSort(submission.x2,sorterThread);
    f.order([1,0,2]);
    session.afterSort(submission.x2,sorterThread);
    if(!projectionFirst) session.transparentProjection(projectionEvent);
  }
  const f=fixture(), session=adapter.prepare(f.io,f.image,f.owner,f.options);
  run(f,session);
  const [observed]=session.status().phases;
  assert(observed.nativeFrameCount===frame&&observed.directorTimeLE===expectedTime,
    "host label can join the observed logical frame and raw clock without seeing pointers");
  const complete=session.finish(labels), sample=complete.frames[0];
  assert(!f.readAddresses.includes(handle),"full witness never dereferences raw x20");
  equal(sample.transparentMainCameraBatch.targetDrawEntryIndices,[0,1],"source target entries");
  equal(sample.transparentMainCameraBatch.afterSortHex.map(v=>parseInt(v.slice(16,18),16)),[1,0,2],"same-job raw result order");
  equal(sample.worldToCamera,drawView,"CPU draw view preserved");
  equal(sample.cameraSortView.worldToCamera.values,sortView,"native sort view preserved separately");
  equal(sample.cameraSortView.eye.values,sortEye,"native sort eye");
  equal(sample.projection,projection,"exact CPU projection selected");
  assert(sample.transparentCpuProjection.variant==="stored-non-jittered","nonjittered provenance");
  assert(sample.directorTimeLE===expectedTime&&sample.nativeFrameCount===frame&&sample.renderTag===tag,"separate exact clocks");
  const reverse=fixture(), queued=adapter.prepare(reverse.io,reverse.image,reverse.owner,reverse.options);
  run(reverse,queued,true);
  equal(queued.finish(labels),complete,"projection and sort hooks can complete either order");
  const tagged=fixture(), rawDevice=adapter.prepare(tagged.io,tagged.image,tagged.owner,tagged.options);
  run(tagged,rawDevice,false,{...optical,x0:taggedGraphics,x19:taggedGraphics});
  equal(rawDevice.finish(labels),complete,"the native mono branch yields identical evidence with an unmapped tagged graphics owner");
  assert(![...f.readAddresses,...tagged.readAddresses].some(address=>address===graphics+0x21b0n || address===taggedGraphics+0x21b0n),
    "the branch proof never reads the graphics mode via either device address");
  const taggedSort=fixture(), rawJobSession=adapter.prepare(taggedSort.io,taggedSort.image,taggedSort.owner,taggedSort.options);
  run(taggedSort,rawJobSession,false,optical,taggedSubmit);
  equal(rawJobSession.finish(labels),complete,"raw tagged job preserves the complete original worker packet");
  assert(taggedSort.readAddresses.includes(taggedJob) && taggedSort.readAddresses.includes(job),
    "the typed writer proof reads the small canonical header only after the raw map failed");
  const taggedDraw=fixture(), rawDrawSession=adapter.prepare(taggedDraw.io,taggedDraw.image,taggedDraw.owner,taggedDraw.options);
  run(taggedDraw,rawDrawSession,false,optical,tagDrawArgs(taggedDraw));
  equal(rawDrawSession.finish(labels),complete,"a typed tagged DrawArgs field keeps both raw owner identities and the batch");
  for (const offset of [0x10n,0x88n,0x98n]) {
    for (const address of [args+offset,taggedArgs+offset]) {
      assert(taggedDraw.readAddresses.includes(address),"split original DrawArgs field was read");
      assert(taggedDraw.readAddresses.every((read,i)=>read!==address || taggedDraw.reads[i]===8),
        "only this exact DrawArgs word was observed");
    }
  }
  assert(!taggedDraw.readAddresses.includes(args+0x90n) && !taggedDraw.readAddresses.includes(taggedArgs+0x90n),
    "unused DrawArgs vector metadata was not read");
  const nodeHolder=fixture(), nodeSession=adapter.prepare(nodeHolder.io,nodeHolder.image,nodeHolder.owner,nodeHolder.options);
  tagNodeHolder(nodeHolder);
  run(nodeHolder,nodeSession,false,optical,tagDrawArgs(nodeHolder));
  equal(nodeSession.finish(labels),complete,"tagged holder preserves the exact frame and sort rows");
  const holderWidths=new Map([[0n,8],[0x10038n,4]]);
  for (const [offset,width] of holderWidths) {
    for (const address of [holder+offset,taggedHolder+offset]) {
      assert(nodeHolder.readAddresses.includes(address),"both raw and canonical holder fields were observed");
      assert(nodeHolder.readAddresses.every((read,index)=>read!==address||nodeHolder.reads[index]===width),
        "only the native holder field width was read");
    }
  }
  assert(nodeHolder.readAddresses.every(address=>address<holder||address>=holder+0x10040n||holderWidths.has(address-holder)),
    "no other canonical holder fields are accessed");
  const vector=fixture(), vectorSession=adapter.prepare(vector.io,vector.image,vector.owner,vector.options);
  tagNodeVector(vector);
  run(vector,vectorSession,false,optical,tagDrawArgs(vector));
  equal(vectorSession.finish(labels),complete,"typed tagged node vector preserves all original projected evidence");
  for (const pointer of [nodes,taggedNodes]) {
    const reads=vector.readAddresses.flatMap((address,index)=>address>=pointer&&address<pointer+BigInt(3*0x1a0)
      ? [[address-pointer,vector.reads[index]]] : []);
    equal(reads.map(([offset,width])=>[Number(offset),width]),[[0,0x1a0],[0x340,0x1a0],[0x1a0,0x1a0]],
      "read only fixed-size DrawEntry-derived rows");
  }
  for (const pointer of [holder,taggedHolder]) for (const offset of [0x10n,0x18n]) {
    const indexes=vector.readAddresses.flatMap((address,index)=>address===pointer+offset ? [index] : []);
    assert(indexes.length===3&&indexes.every(index=>vector.reads[index]===8),
      "record owned vector length and capacity before, after and at closure");
  }
  const mappedVector=fixture(), mappedSession=adapter.prepare(mappedVector.io,mappedVector.image,mappedVector.owner,mappedVector.options);
  tagNodeVector(mappedVector);
  mappedVector.H.setBigUint64(0x18,7n,true);
  mappedVector.regions.push({address:taggedNodes,bytes:mappedVector.regions.find(row=>row.address===nodes).bytes});
  run(mappedVector,mappedSession);
  equal(mappedSession.finish(labels),complete,"an already readable raw row retains the original path");
  assert(!mappedVector.readAddresses.includes(nodes),"do not switch away from an actual readable raw range");
  const tagItems=fixture(), tagItemsSession=adapter.prepare(tagItems.io,tagItems.image,tagItems.owner,tagItems.options);
  const taggedVectorSubmit=tagSortItems(tagItems);
  tagNodeVector(tagItems);
  run(tagItems,tagItemsSession,false,optical,taggedVectorSubmit);
  equal(tagItemsSession.finish(labels),complete,"tagged sort items preserve exact original before and after packets");
  for (const pointer of [items,taggedItems]) {
    const widths=tagItems.readAddresses.flatMap((address,index)=>address===pointer ? [tagItems.reads[index]] : []);
    equal(widths,[0x30,0x30],"read exactly the native input and output vector payload, including every item");
  }
  for (const offset of [0xe8n,0xf8n,0x100n]) for (const pointer of [args,taggedArgs]) {
    const widths=tagItems.readAddresses.flatMap((address,index)=>address===pointer+offset ? [tagItems.reads[index]] : []);
    equal(widths,[8,8,8,8,8],"verify only the three exact owner words across both copies");
  }
  assert(!tagItems.readAddresses.includes(args+0xf0n)&&!tagItems.readAddresses.includes(taggedArgs+0xf0n),
    "sort-item allocator identifier is not read");
  const mappedItems=fixture(), mappedItemsSession=adapter.prepare(mappedItems.io,mappedItems.image,mappedItems.owner,mappedItems.options);
  const mappedSubmit=tagSortItems(mappedItems);
  mappedItems.A.setBigUint64(0x100,7n,true);
  mappedItems.regions.push({address:taggedItems,bytes:mappedItems.regions.find(row=>row.address===items).bytes});
  run(mappedItems,mappedItemsSession,false,optical,mappedSubmit);
  equal(mappedItemsSession.finish(labels),complete,"already-readable raw sort vector follows the original path");
  assert(!mappedItems.readAddresses.includes(items) && !mappedItems.readAddresses.includes(args+0x100n),
    "raw read does not need alias transport authorization");
  const tagEntries=fixture(), entrySession=adapter.prepare(tagEntries.io,tagEntries.image,tagEntries.owner,tagEntries.options);
  const entrySubmit=tagDrawEntries(tagEntries);
  tagNodeVector(tagEntries);
  run(tagEntries,entrySession,false,optical,entrySubmit);
  equal(entrySession.finish(labels),complete,"tagged DrawEntries preserve the existing exact packet");
  for (const base of [entries,taggedEntries]) {
    const reads=tagEntries.readAddresses.flatMap((address,i)=>address>=base&&address<base+168n
      ? [[String(address-base),tagEntries.reads[i]]] : []);
    equal(reads,[["0",56],["112",56],["56",56]],"read one exact slot per distinct DrawEntry ID");
  }
  assert(!tagEntries.readAddresses.includes(args+0x90n)&&!tagEntries.readAddresses.includes(taggedArgs+0x90n),
    "never read the DrawEntry allocator identifier");
  const mappedEntries=fixture(), mappedEntrySession=adapter.prepare(mappedEntries.io,mappedEntries.image,mappedEntries.owner,mappedEntries.options);
  const mappedEntrySubmit=tagDrawEntries(mappedEntries);
  mappedEntries.A.setBigUint64(0xa0,7n,true);
  mappedEntries.regions.push({address:taggedEntries,bytes:mappedEntries.regions.find(row=>row.address===entries).bytes});
  run(mappedEntries,mappedEntrySession,false,optical,mappedEntrySubmit);
  equal(mappedEntrySession.finish(labels),complete,"already-readable tagged DrawEntries use the unmodified raw payload");
  assert(!mappedEntries.readAddresses.includes(entries),"never bypass a readable raw mapping");
  const repeated=fixture(), repeatedSession=adapter.prepare(repeated.io,repeated.image,repeated.owner,repeated.options);
  tagDrawEntries(repeated);
  const repeatedSubmit=tagSortItems(repeated,{count:4n});
  repeated.A.setBigUint64(0x100,8n,true);
  repeated.order([0,2,1,2]); repeated.I.setUint32(3*0x10+12,0x1000101,true);
  repeatedSession.prepared(prepared); repeatedSession.submitted(repeatedSubmit); repeatedSession.beforeSort(taggedJob,sorterThread);
  repeated.order([1,0,2,2]); repeated.I.setUint32(3*0x10+12,0x1000101,true);
  repeatedSession.afterSort(taggedJob,sorterThread); repeatedSession.transparentProjection(optical);
  const repeatedBatch=repeatedSession.finish(labels).frames[0].transparentMainCameraBatch;
  equal(repeatedBatch.afterSortHex.length,4,"duplicate non-target entry is preserved with distinct pass flags");
  equal(repeated.readAddresses.filter(address=>address===entries+112n).length,1,"repeated entry uses one canonical payload read");
  const taggedShader=shader|0xb400000000000000n;
  function tagShader(f, pointer=taggedShader) {
    f.A.setBigUint64(0xa0,6n,true);
    for(let i=0;i<3;i++) f.E.setBigUint64(i*0x38,pointer,true);
  }
  const shaderWidths=f=>f.readAddresses.flatMap((address,i)=>address===shader+8n || address===taggedShader+8n ?
    [[address===taggedShader+8n ? "raw" : "alias", f.reads[i]]] : []);
  for (const entryTagged of [false,true]) {
    const f=fixture(), session=adapter.prepare(f.io,f.image,f.owner,f.options);
    tagShader(f);
    run(f,session,false,optical,entryTagged ? tagDrawEntries(f) : submit);
    equal(session.finish(labels),complete,"one independently tagged Shader preserves exact source evidence");
    equal(shaderWidths(f),[["raw",4],["alias",4],["alias",4]],"observe only the signed IID from each coherent Shader");
  }
  const mappedShader=fixture(), mappedShaderSession=adapter.prepare(mappedShader.io,mappedShader.image,mappedShader.owner,mappedShader.options);
  tagShader(mappedShader);
  mappedShader.regions.push({address:taggedShader,bytes:new Uint8Array(mappedShader.S.buffer.slice(0))});
  run(mappedShader,mappedShaderSession);
  equal(mappedShaderSession.finish(labels),complete,"a readable raw Shader pointer keeps the old ordinary path");
  equal(shaderWidths(mappedShader),[["raw",4]],"raw mapping bypasses the alias path entirely");
  const negativeShaderIid=fixture(), negativeShaderSession=adapter.prepare(negativeShaderIid.io,negativeShaderIid.image,
    negativeShaderIid.owner,negativeShaderIid.options);
  tagShader(negativeShaderIid);negativeShaderIid.S.setInt32(8,-812,true);
  run(negativeShaderIid,negativeShaderSession);
  equal(negativeShaderSession.finish(labels).frames[0].transparentMainCameraBatch.shaderInstanceId,{"0x1":-812},
    "the distinct-pointer comparator's native signed Shader InstanceID is preserved");
  let refused=0;
  function expectFailure(callback,re){
    try { callback(); } catch (error) {assert(re.test(error.message),String(error));refused++;return;}
    throw new Error("invalid observation accepted: "+re);
  }
  const cases=[
    ...[
      ["not-readable, high-byte-set",f=>f.setTaggedFault("not-readable, high-byte-set",taggedShader+8n),[]],
      ["read-failed, high-byte-set",f=>f.setTaggedFault("read-failed, high-byte-set",taggedShader+8n),[]],
      ["range-end, high-byte-set",f=>f.setTaggedFault("range-end, high-byte-set",taggedShader+8n),[]],
      ["draw-entry vector does not have valid owned capacity",f=>f.A.setBigUint64(0xa0,7n,true),[]],
      ["draw-shader identity crosses its address tag",f=>tagShader(f,0xb4fffffffffffff8n),[]],
      ["draw-shader identity is zero",f=>f.S.setInt32(8,0,true),["alias"]],
      ["draw-shader identity has ambiguous raw owners",f=>f.E.setBigUint64(0x38,shader|0xb500000000000000n,true),["alias"]],
    ].map(([detail,tweak,aliases])=>[/missing exact successful native Camera1 tag/,(f,s)=>{
      tagShader(f);tweak(f);run(f,s);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
      equal(shaderWidths(f).filter(([route])=>route==="alias").map(([route])=>route),aliases,"read no alternative of denied Shader");
    }]),
    [/missing exact successful native Camera1 tag/,(f,s)=>{
      tagShader(f);s.prepared(prepared);s.submitted(submit);s.beforeSort(job,sorterThread);
      f.A.setBigUint64(0xa0,8n,true);s.afterSort(job,sorterThread);s.transparentProjection(optical);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("draw-entry vector changed across native sort")),
        "a Shader does not inherit a stale DrawEntry vector");
      equal(shaderWidths(f),[["raw",4]],"stale vector never authorizes an alias read");
    }],
    ...[[taggedShader+8n,"draw-shader DrawEntry owner changed",true],
        [shader+8n,"draw-shader DrawEntry owner changed",true],
        [shader+8n,"draw-shader identity changed within the native sort batch",false]].map(([at,detail,changeOwner])=>
      [/missing exact successful native Camera1 tag/,(f,s)=>{
        tagShader(f);const copy=f.io.copy;let touched=false;
        f.io.copy=(address,width)=>{
          const bytes=copy(address,width);
          if (!touched && address===at && width===4) {
            if (changeOwner) f.E.setUint32(8,731,true);
            else f.S.setInt32(8,-913,true);
            touched=true;
          }
          return bytes;
        };
        run(f,s);
        assert(touched && Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
      }]),
    ...[
      ["draw-entry vector does not have valid owned capacity", f=>f.A.setBigUint64(0xa0,7n,true)],
      ["draw-entry vector does not have valid owned capacity", f=>f.A.setBigUint64(0xa0,4n,true)],
      ["draw-entry vector allocation crosses its address tag", f=>f.A.setBigUint64(0x88,0xb4ffffffffffffb0n,true)],
      ["draw-entry vector allocation crosses its address tag", f=>f.A.setBigUint64(0x88,taggedEntries+1n,true)],
      ["not-readable, high-byte-set", f=>f.setTaggedFault("not-readable, high-byte-set",taggedEntries)],
      ["read-failed, high-byte-set", f=>f.setTaggedFault("read-failed, high-byte-set",taggedEntries)],
      ["range-end, high-byte-set", f=>f.setTaggedFault("range-end, high-byte-set",taggedEntries)],
      ["native DrawEntry index out of range", f=>f.I.setInt32(8,-1,true)],
      ["native DrawEntry index out of range", f=>f.I.setInt32(8,3,true)],
    ].map(([detail,tweak])=>[/missing exact successful native Camera1 tag/,(f,s)=>{
      const submitted=tagDrawEntries(f);tweak(f);run(f,s,false,optical,submitted);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
      assert(!f.readAddresses.includes(entries),"refuse malformed entries before canonical payload access");
    }]),
    ...[[0x88,taggedEntries+8n,"sort storage changed"],[0x98,2n,"sort storage changed"],
        [0xa0,8n,"draw-entry vector changed across native sort"]].map(([offset,value,detail])=>
      [/missing exact successful native Camera1 tag/,(f,s)=>{
        const submitted=tagDrawEntries(f);s.prepared(prepared);s.submitted(submitted);s.beforeSort(taggedJob,sorterThread);
        f.A.setBigUint64(offset,value,true);s.afterSort(taggedJob,sorterThread);s.transparentProjection(optical);
        assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
        assert(!f.readAddresses.includes(entries),"mutated vector never reads the alias");
      }]),
    [/missing exact successful native Camera1 tag/,(f,s)=>{
      const submitted=tagDrawEntries(f), copy=f.io.copy;
      f.io.copy=(address,width)=>{
        const bytes=copy(address,width);
        if (address===entries && width===0x38) f.A.setBigUint64(0xa0,8n,true);
        return bytes;
      };
      run(f,s,false,optical,submitted);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("draw-entry vector changed across native sort")),
        "reject an owned DrawEntry vector changed during the batch read");
    }],
    ...[
      ["sort-item vector base or count differs", f=>f.A.setBigUint64(0xe8,items,true)],
      ["sort-item vector base or count differs", f=>f.A.setBigUint64(0xf8,2n,true)],
      ["sort-item vector does not have valid owned capacity", f=>f.A.setBigUint64(0x100,7n,true)],
      ["sort-item vector does not have valid owned capacity", f=>f.A.setBigUint64(0x100,4n,true)],
      ["not-readable, high-byte-set", f=>f.setTaggedFault("not-readable, high-byte-set",taggedItems)],
      ["read-failed, high-byte-set", f=>f.setTaggedFault("read-failed, high-byte-set",taggedItems)],
      ["range-end, high-byte-set", f=>f.setTaggedFault("range-end, high-byte-set",taggedItems)],
    ].map(([detail,tweak])=>[/missing exact successful native Camera1 tag/, (f,s)=>{
      const candidate=tagSortItems(f);
      tweak(f);
      run(f,s,false,optical,candidate);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
      assert(!f.readAddresses.includes(items),"refuse wrong native sort storage before alias access");
    }]),
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      const badOrigin=0xb4ffffffffffffb0n, candidate=tagSortItems(f,{pointer:badOrigin});
      f.A.setBigUint64(0x100,12n,true);
      run(f,s,false,optical,candidate);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("sort-item vector allocation crosses its address tag")),
        "a raw interval inside its tag is insufficient when the owned extent wraps");
      assert(!f.readAddresses.includes(0xffffffffffffb0n),"overflow refuses before canonical read");
    }],
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      run(f,s,false,optical,tagSortItems(f,{count:2049n}));
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("invalid native sort bounds/count")),
        "the immutable capture limit applies before considering tagged vector recovery");
      assert(!f.readAddresses.includes(items),"over-limit input does not read mapped vector");
    }],
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      const candidate=tagSortItems(f);
      s.prepared(prepared); s.submitted(candidate); s.beforeSort(candidate.x2,sorterThread);
      f.A.setBigUint64(0x100,8n,true); f.order([1,0,2]); s.afterSort(candidate.x2,sorterThread);
      s.transparentProjection(optical);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("sort-item vector changed across native sort")),
        "capacity cannot change between before and after snapshots");
      equal(f.readAddresses.filter(address=>address===items).length,1,"reject stale vector before reading after bytes");
    }],
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      const candidate=tagSortItems(f);
      const copy=f.io.copy;
      f.io.copy=(address,width)=>{
        const output=copy(address,width);
        if(address===items) f.A.setBigUint64(0xe8,items,true);
        return output;
      };
      run(f,s,false,optical,candidate);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("sort-item vector base or count differs")),
        "owner is rechecked after alias copy");
    }],
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      const candidate=tagSortItems(f);
      s.prepared(prepared); s.submitted(candidate); s.beforeSort(candidate.x2,sorterThread);
      f.order([1,0,2]); s.afterSort(candidate.x2,sorterThread+1); s.transparentProjection(optical);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("changed sort worker")),
        "the after capture stays on the worker that held before");
      equal(f.readAddresses.filter(address=>address===items).length,1,"other workers do not read the alias");
    }],
    [/sort view, eye/, (f,s)=>{s.prepared(prepared);f.D.setFloat32(0x748,2,true);s.submitted(submit);}],
    [/sort view, eye/, (f,s)=>{s.prepared(prepared);s.submitted(submit);s.beforeSort(job,sorterThread);
      f.D.setFloat32(0x798,7,true);s.afterSort(job,sorterThread);}],
    [/different logical Unity frame/, (f,s)=>{s.prepared(prepared);s.submitted(submit);f.time.setUint32(0xc8,frame+1,true);
      s.transparentProjection(optical);}],
    [/no exact Camera1/, (f,s)=>{s.prepared(prepared);s.submitted(submit);s.transparentProjection({...optical,threadId:ownerThread+1});}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{s.prepared(prepared);s.transparentProjection(optical);s.submitted(submit);
      s.beforeSort(job+0x10n,sorterThread);s.afterSort(job,sorterThread);}],
    [/unexpected native projection argument/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      s.transparentProjection({...optical,x1:stack+0x50n});}],
    [/unexpected native projection argument/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      s.transparentProjection({...optical,x20:stack+0x50n});}],
    [/projection graphics owner differs/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      s.transparentProjection({...optical,x0:graphics+0x1000n});}],
    [/projection graphics owner differs/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      s.transparentProjection({...optical,x0:taggedGraphics});}],
    [/no exact Camera1/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      s.transparentProjection({...optical,pc:base+0x25e9e8n});}],
    [/live Android pinned code differs/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      const stereo=f.regions.find(row=>row.address===base+BigInt(matrixPins.windows.projectionStereoExit.offset)).bytes;
      stereo[stereo.length-4]^=1;
      s.transparentProjection(optical);}],
    [/projection selector changed/, (f,s)=>{s.prepared(prepared);s.submitted(submit);f.Cam.setUint8(0x527,1);
      s.transparentProjection(optical);}],
    [/no exact Camera1/, (f,s)=>{s.prepared(prepared);s.submitted(submit);f.P.setBigUint64(0xb8,base+projectionReturn+0x58n,true);
      s.transparentProjection(optical);}],
    [/clock/, (f,s)=>run(f,s),[{...labels[0],directorTimeLE:"7777777777975541"}]],
    [/more than one Camera1 sort submission/, (f,s)=>{s.prepared(prepared);s.submitted(submit);s.submitted(submit);}],
    [/projection CameraData handle differs/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      f.P.setBigUint64(0xb0,handleAddress,true);s.transparentProjection(optical);}],
    [/projection CameraData handle differs/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      f.P.setBigUint64(0xd8,handleAddress,true);s.transparentProjection(optical);}],
    [/projection caller stack or Camera1 owner/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      f.P.setBigUint64(0xc8,camera+4n,true);s.transparentProjection(optical);}],
    [/sort view, eye, mode or data changed/, (f,s)=>{s.prepared(prepared);s.submitted(submit);
      const alias=data+0x10000n;f.regions.push({address:alias,bytes:new Uint8Array(f.D.buffer)});
      f.P.setBigUint64(0x100,alias,true);s.transparentProjection(optical);}],
    [/submitted DrawArgs CameraData differs/, (f,s)=>{s.prepared(prepared);
      const alias=data+0x10000n;f.regions.push({address:alias,bytes:new Uint8Array(f.D.buffer)});
      f.A.setBigUint64(0x10,alias,true);s.submitted(submit);}],
    [/submitted DrawArgs differs from the raw native stack owner/, (f,s)=>{s.prepared(prepared);
      const submission=tagDrawArgs(f);f.DrawStack.setBigUint64(0x100,args,true);s.submitted(submission);
      assert(!f.readAddresses.includes(args+0x10n),"raw stack owner mismatch refuses before the alias lookup");}],
    [/no exact Camera1/, (f,s)=>{s.prepared(prepared);
      const submission=tagDrawArgs(f);f.DrawStack.setBigUint64(0x60,data+0x10000n,true);s.submitted(submission);
      assert(!f.readAddresses.includes(args+0x10n),"unrelated stack CameraData refuses before the alias lookup");}],
    [/submitted DrawArgs CameraData differs/, (f,s)=>{s.prepared(prepared);const submission=tagDrawArgs(f);
      f.A.setBigUint64(0x10,data|0xb400000000000000n,true);s.submitted(submission);}],
    [/submitted DrawArgs CameraData differs/, (f,s)=>{s.prepared(prepared);s.submitted(tagDrawArgs(f));
      f.A.setBigUint64(0x10,data+0x10000n,true);s.beforeSort(taggedJob,sorterThread);}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      f.setTaggedFault("not-readable, high-byte-set",taggedArgs+0x88n);
      run(f,s,false,optical,tagDrawArgs(f));
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("draw-entry-base")),
        "a real raw mapping denied to the observer cannot be bypassed");
      assert(!f.readAddresses.includes(args+0x88n),"inaccessible raw draw state refuses canonical transport");}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{s.prepared(prepared);s.submitted(tagDrawArgs(f));
      assert(!f.readAddresses.includes(args+0x88n) && !f.readAddresses.includes(args+0x98n),
        "DrawEntry storage is not sampled at main-thread submit");
      s.transparentProjection(optical);s.beforeSort(taggedJob,sorterThread);
      f.A.setBigUint64(0x98,4n,true);f.order([1,0,2]);s.afterSort(taggedJob,sorterThread);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("sort storage changed")),
        "the worker does not admit changed DrawEntry storage");}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{f.A.setBigUint64(0x98,0n,true);
      run(f,s,false,optical,tagDrawArgs(f));
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("entry or node count exceeds bounds")),
        "invalid native DrawEntry count is refused");}],
    [/job header differs from the native writer/, (f,s)=>{s.prepared(prepared);const submission=tagDrawArgs(f);
      f.J.setBigUint64(0x18,args,true);s.submitted(submission);}],
    [/job header differs from the native writer/, (f,s)=>{s.prepared(prepared);f.J.setBigUint64(0x18,args+8n,true);
      s.submitted(taggedSubmit);}],
    [/job header differs from the native writer/, (f,s)=>{s.prepared(prepared);s.submitted(taggedSubmit);
      f.J.setBigUint64(0x10,4n,true);s.beforeSort(taggedJob,sorterThread);}],
    [/job header differs from the native writer/, (f,s)=>{s.prepared(prepared);s.submitted(taggedSubmit);
      s.beforeSort(taggedJob,sorterThread);f.J.setBigUint64(0,items+16n,true);s.afterSort(taggedJob,sorterThread);}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{s.prepared(prepared);s.submitted(taggedSubmit);
      s.transparentProjection(optical);s.beforeSort(job,sorterThread);s.afterSort(job,sorterThread);}],
    [/prepared rendering epoch differs/, (f,s)=>{s.prepared(prepared);f.render.setUint32(0x388,tag+1,true);
      s.submitted(taggedSubmit);assert(!f.readAddresses.includes(job),"epoch mismatch refuses before alias access");}],
    [/frame or Camera1 epoch differs/, (f,s)=>{s.prepared(prepared);f.time.setUint32(0xc8,frame+1,true);
      s.submitted(taggedSubmit);assert(!f.readAddresses.includes(job),"logical frame mismatch refuses before alias access");}],
    [/submitted job Camera1 identity changed/, (f,s)=>{s.prepared(prepared);f.D.setBigUint64(8,camera+4n,true);
      s.submitted(taggedSubmit);assert(!f.readAddresses.includes(job),"owner mismatch refuses before alias access");}],
    ...[[0x7c8,holder-8n],[0x7d8,taggedHolder+0x10068n]].map(([offset,value])=>
      [/missing exact successful native Camera1 tag/, (f,s)=>{
        tagNodeHolder(f);f.D.setBigUint64(offset,value,true);run(f,s);
        assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("render-node holder native owner tuple differs")),
          "a wrong raw culling owner or tail is rejected");
        assert(!f.readAddresses.includes(holder),"owner mismatch refuses before canonical read");
      }]),
    ...[["D",0x830],["Cam",0x530]].map(([view,offset])=>
      [/missing exact successful native Camera1 tag/, (f,s)=>{
        tagNodeHolder(f);f[view].setBigUint64(offset,handleAddress,true);run(f,s);
        assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("render-node holder Camera1 handle or epoch changed")),
          "both native owners must contain the known raw prepared handle");
        assert(!f.readAddresses.includes(holder),"handle alias refuses before canonical read");
      }]),
    [/render-node holder changed across native sort/, (f,s)=>{tagNodeHolder(f);s.prepared(prepared);
      s.submitted(submit);s.beforeSort(job,sorterThread);f.D.setBigUint64(0x7d0,holder,true);s.afterSort(job,sorterThread);}],
    [/render-node holder native owner tuple differs/, (f,s)=>{tagNodeHolder(f);s.prepared(prepared);s.submitted(submit);
      s.beforeSort(job,sorterThread);f.D.setBigUint64(0x7d8,holder+0x10060n,true);s.afterSort(job,sorterThread);}],
    [/missing exact successful native Camera1 tag/, (f,s)=>{tagNodeHolder(f);f.setTaggedFault("not-readable, high-byte-set",taggedHolder);
      run(f,s);assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("render-node-holder")),
        "the original holder range denial is retained");assert(!f.readAddresses.includes(holder),"denied map is never bypassed");}],
    ...[
      ["native RenderNode index out of range", f=>f.E.setUint32(0xc,3,true)],
      ["render-node vector does not have valid owned capacity", f=>f.H.setBigUint64(0x18,7n,true)],
      ["render-node vector does not have valid owned capacity", f=>f.H.setBigUint64(0x10,2n,true)],
      ["render-node vector does not have valid owned capacity", f=>f.H.setBigUint64(0x18,4n,true)],
      ["render-node vector allocation crosses its address tag", f=>f.H.setBigUint64(0,0xb4ffffffffffff00n,true)],
      ["not-readable, high-byte-set", f=>f.setTaggedFault("not-readable, high-byte-set",taggedNodes)],
      ["draw-entry", f=>f.A.setBigUint64(0x88,entries|0xa500000000000000n,true)],
    ].map(([detail,tweak])=>[/missing exact successful native Camera1 tag/, (f,s)=>{
      tagNodeVector(f);tweak(f);run(f,s);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(detail)),detail);
      assert(!f.readAddresses.includes(nodes),"invalid vector scope never reaches a canonical node read");
    }]),
    ...[[0,nodes],[0x18,8n]].map(([offset,value])=>[/missing exact successful native Camera1 tag/, (f,s)=>{
      tagNodeVector(f);s.prepared(prepared);s.submitted(submit);s.beforeSort(job,sorterThread);
      f.H.setBigUint64(offset,value,true);s.afterSort(job,sorterThread);s.transparentProjection(optical);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes(offset===0?"sort storage changed":
        "render-node vector changed across native sort")),"raw vector base or capacity moved during sort");
      assert(!f.readAddresses.includes(nodes),"stale native vector never reaches a canonical node read");
    }]),
    [/missing exact successful native Camera1 tag/, (f,s)=>{
      tagNodeVector(f);
      const copy=f.io.copy;
      f.io.copy=(address,width)=>{
        const bytes=copy(address,width);
        if (address===nodes && width===0x1a0) f.H.setBigUint64(0x18,8n,true);
        return bytes;
      };
      run(f,s);
      assert(Object.values(s.status().sort.rejected).some(reason=>reason.includes("render-node vector changed across native sort")),
        "reject a vector changed while the worker's rows were copied");
    }],
  ];
  for (const [reason,tweak,uses=labels] of cases) {
    const f=fixture(), session=adapter.prepare(f.io,f.image,f.owner,f.options);
    tweak(f,session);
    expectFailure(()=>session.finish(uses),reason);
  }
  const wrongJob=fixture(), wrongJobSession=adapter.prepare(wrongJob.io,wrongJob.image,wrongJob.owner,wrongJob.options);
  wrongJobSession.prepared(prepared);
  expectFailure(()=>wrongJobSession.submitted({...taggedSubmit,x8:job}),/job differs from the native allocation result/);
  assert(!wrongJob.readAddresses.includes(job),"raw job mismatch refuses before alias access");
  for (const fault of ["not-readable, high-byte-set","read-failed, high-byte-set","range-end, high-byte-set"]) {
    const bad=fixture(), badSession=adapter.prepare(bad.io,bad.image,bad.owner,bad.options);
    bad.setTaggedFault(fault);
    badSession.prepared(prepared);
    badSession.submitted(taggedSubmit);
    expectFailure(()=>badSession.finish(labels),/transparent-job-header/);
    assert(!bad.readAddresses.includes(job),"the observer honors inaccessible raw mappings");
    const draw=fixture(), drawSession=adapter.prepare(draw.io,draw.image,draw.owner,draw.options);
    draw.setTaggedFault(fault);
    drawSession.prepared(prepared);
    drawSession.submitted(tagDrawArgs(draw));
    expectFailure(()=>drawSession.finish(labels),/submitted-camera-data/);
    assert(!draw.readAddresses.includes(args+0x10n),"the observer honors inaccessible raw DrawArgs mappings");
  }
  const wrong=fixture();
  wrong.regions.find(row=>row.address===base+BigInt(matrixPins.windows.sortModeDispatch.offset)).bytes[0]^=1;
  expectFailure(()=>adapter.prepare(wrong.io,wrong.image,wrong.owner,wrong.options),/matrix window changed/);
  const badRestore=fixture();
  badRestore.regions.find(row=>row.address===base+BigInt(matrixPins.windows.projectionCallerOwnerReload.offset)).bytes[0]^=1;
  expectFailure(()=>adapter.prepare(badRestore.io,badRestore.image,badRestore.owner,badRestore.options),/matrix window changed/);
  const badPrepare=fixture(), badPrepared=adapter.prepare(badPrepare.io,badPrepare.image,badPrepare.owner,badPrepare.options);
  badPrepare.P.setBigUint64(0xd8,handleAddress,true);
  expectFailure(()=>badPrepared.prepared(prepared),/prepared CameraData handle and saved register differ/);
  const windowed=require("./capture-camera-witness.js");
  const window=(f, shift=0)=>({id:"synthetic-tie",first:5180/60+shift,last:5184/60+shift,fps:60,
    nominalTick:5182+60*shift,targets:f.options.targets});
  const observe=(f,request=window(f))=>windowed.capture(f.io,f.image,f.owner,f.options,[request]);
  for(const projectionFirst of [true,false]) {
    const trial=fixture(), live=observe(trial);
    run(trial,{...live,transparentProjection:live.projection},projectionFirst);
    const observed=live.finish();
    assert(observed.status.windows[0].captured&&observed.status.windows[0].tries===1,"dynamic acquisition without predicted tag");
    equal(observed.captures[0].frames,[sample],"windowed mux keeps exact arrays and clock/matrices");
    assert(observed.captures[0].witness.actualDirectorTime===5182/60,"actual floating director seconds preserved");
  }
  function missingRoles(f, diagnose=true) {
    f.options.diagnoseMissingRoles=diagnose;
    f.options.targets=f.options.targets.map(({rendererInstanceId,queue})=>({rendererInstanceId,queue,allMatchingDraws:true}));
    return observe(f);
  }
  for (const projectionFirst of [true,false]) {
    for (const [queues,code] of [[[3000,2900],"missing-target.roles-0-1"],
        [[2900,3000],"missing-target.roles-1-0"],[[3000,3000],"missing-target.roles-0-0"]]) {
      const trial=fixture(), live=missingRoles(trial);
      queues.forEach((queue,index)=>trial.E.setUint16(index*0x38+0x10,queue,true));
      run(trial,{...live,transparentProjection:live.projection},projectionFirst);
      const result=live.finish(), [row]=result.status.windows;
      assert(result.captures.length===0 && row.tries===1,"bounded absence never admits a witness");
      equal(row.roleAbsence,[{code,directorTimeLE:expectedTime,nativeFrameCount:frame}],"zero roles retain exact stamped counts");
      equal(row.failures,[code],"fixed public missing-role diagnostic");
    }
  }
  for (const [diagnose,project,typed] of [[false,true,false],[true,false,false],[true,true,true]]) {
    const trial=fixture(), live=missingRoles(trial,diagnose);
    trial.E.setUint16(0x10,3000,true);
    run(trial,{...live,transparentProjection:project?live.projection:()=>{}},true);
    const result=live.finish(), [row]=result.status.windows;
    assert(result.captures.length===0 && !!row.roleAbsence===typed,"diagnostic requires Display01 opt-in and joined projection");
    if (!typed) equal(row.failures,["target pass count differs or a required renderer did not submit"],"prior generic refusal survives");
  }
  const available=fixture(), availableLive=missingRoles(available);
  run(available,{...availableLive,transparentProjection:availableLive.projection},true);
  const retained=availableLive.finish();
  assert(retained.captures.length===1 && !retained.status.windows[0].roleAbsence,"both-role capture stays unchanged");
  equal(retained.captures[0].frames[0].transparentMainCameraBatch.targetOccurrences,
    [{rendererInstanceId:391,queue:2900,count:1},{rendererInstanceId:392,queue:2900,count:1}],"equal positive counts");
  const mutated=fixture(), mutatedLive=missingRoles(mutated);
  mutated.E.setUint16(0x10,3000,true);
  tagShader(mutated);
  const savedCopy=mutated.io.copy;
  let changedShader=false;
  mutated.io.copy=(address,width)=>{
    const bytes=savedCopy(address,width);
    if (!changedShader && address===shader+8n && width===4) {
      changedShader=true;
      mutated.S.setInt32(8,913,true);
    }
    return bytes;
  };
  run(mutated,{...mutatedLive,transparentProjection:mutatedLive.projection},true);
  const failed=mutatedLive.finish();
  assert(changedShader && failed.captures.length===0 && !failed.status.windows[0].roleAbsence,
    "failed native closing check cannot publish an absence");
  equal(failed.status.windows[0].failures,["draw-shader identity changed within the native sort batch"],"closing failure remains exact");
  const outside=fixture(), outsideLive=observe(outside,window(outside,1));
  run(outside,{...outsideLive,transparentProjection:outsideLive.projection});
  assert(!outsideLive.finish().captures.length&&outsideLive.status().windows[0].tries===0,"outside samples must not arm");
  const near=fixture(), request=window(near), nearest=observe(near,request);
  const timings=[request.first-0.24,request.first-0.01,request.first-0.03,request.last+0.12,request.last,request.last+0.06];
  for (const [i,seconds] of timings.entries()) {
    near.rootClock.setFloat64(0x38,seconds,true);
    near.time.setUint32(0xc8,frame+i,true);
    nearest.prepared(prepared);
  }
  const nearestOutput=nearest.finish(), [nearestStatus]=nearestOutput.status.windows;
  assert(!nearestOutput.captures.length && nearestStatus.tries===0,
    "recording neighboring prepared samples must not broaden the nominal half-open window");
  function nearestClock(i) {
    const bytes=new Uint8Array(8);
    new DataView(bytes.buffer).setFloat64(0,timings[i],true);
    return {directorTimeLE:Buffer.from(bytes).toString("hex"),nativeFrameCount:frame+i};
  }
  equal(nearestStatus.nearestPreparation,{before:nearestClock(1),after:nearestClock(4)},
    "nearest metadata stores only the closest actual raw clock/frame on each strict side");
  const changed=fixture(), changedLive=observe(changed);
  changedLive.prepared(prepared);
  changed.rootClock.setFloat64(0x38,5182/60+0.0005,true);
  changedLive.submitted(submit);changedLive.projection(optical);changedLive.beforeSort(job,sorterThread);
  changed.order([1,0,2]);changedLive.afterSort(job,sorterThread);
  assert(!changedLive.finish().captures.length&&/stamps differed/.test(changedLive.status().windows[0].failures[0]),
    "a changed clock between held preparation and submission must fail");
  const wrongThread=fixture(), wrongLive=observe(wrongThread);
  wrongLive.prepared({...prepared,threadId:ownerThread+1});wrongLive.submitted(submit);
  assert(!wrongLive.finish().captures.length&&wrongLive.status().windows[0].tries===0,"ignore non-main camera worker preparation");
  let overlap=false;
  try { windowed.capture(f.io,f.image,f.owner,f.options,[window(f),{...window(f),id:"overlap"}]); }
  catch(error) { overlap=/overlap/.test(error.message); }
  assert(overlap,"reject ambiguous overlapping witness schedule");
  return {summary:{passed:true,synthetic:true,refused,windowedWitnessChecks:18,maxRead:Math.max(...f.reads),beforeAndAfterProjection:true,
    directDirectorTimeLE:sample.directorTimeLE,logicalFrame:frame,renderEpoch:tag},capture:complete};
};

if (require.main === module) {
  const fs=require("node:fs");
  const result=module.exports({
    adapter:require("./same-camera-submission.js"),
    sort:require("./android-camera-order-frida.js"),
    clockPins:require("./active-clock-pins.json"),matrixPins:require("./matrix-window-pins.json"),
  });
  if (process.argv[2]) fs.writeFileSync(process.argv[2],JSON.stringify(result.capture,null,2)+"\n",{flag:"wx",mode:0o600});
  console.log(JSON.stringify(result.summary));
}
