"use strict";
const witness = require("./capture-camera-witness.js");
const {SITE} = require("./same-camera-submission.js");
const {SORT, SORTED, UNITY_SHA} = require("./android-camera-order-frida.js");

const DATA_ADDRESS_MASK=(1n<<56n)-1n;
// Only the exact fields consumed by the pinned CameraData/Camera observers.
const CAMERA_DATA_FIELDS=new Map([[8n,8],[0x748n,64],[0x798n,12],[0x7a4n,12],[0x7b4n,4],[0x7bcn,4],
  [0x7c8n,8],[0x7d0n,8],[0x7d8n,8],[0x830n,8]]);
const CAMERA_FIELDS=new Map([[8n,4],[0x524n,1],[0x527n,1],[0x530n,8]]);

function cameraReadTransport(process, makePointer, owner) {
  const camera=BigInt(owner.camera);
  let failure="none", dataScope=null, cameraScope=null;
  function mappedRead(address,length,raw=address) {
    failure="none";
    const tag=raw>>56n ? ", high-byte-set" : "";
    const reject=reason=>{failure=reason+tag;return null;};
    const start=makePointer("0x"+address.toString(16));
    let range;
    try { range=process.findRangeByAddress(start); } catch(_) { return reject("range-lookup-failed"); }
    if (!range) return reject("no-range");
    if (range.protection[0]!=="r") return reject("not-readable");
    const base=BigInt(range.base.toString());
    if (address<base || address+BigInt(length)>base+BigInt(range.size)) return reject("range-end");
    let buffer;
    try { buffer=start.readVolatile(length); } catch(_) { return reject("read-failed"); }
    if (buffer===null || buffer.byteLength!==length) return reject("read-failed");
    return new Uint8Array(buffer);
  }
  function proveField(address,length,label) {
    let bytes=mappedRead(address,length);
    // A high byte by itself is insufficient. Only a no-range raw lookup at
    // this trusted identity field permits a canonical map/read trial.
    const canonical=bytes===null && failure==="no-range, high-byte-set";
    if (canonical) bytes=mappedRead(address&DATA_ADDRESS_MASK,length,address);
    if (!bytes) throw Error(`unreadable native clock span: ${label} (${failure})`);
    return {view:new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength),canonical};
  }
  function provePreparedCameraData(data) {
    dataScope=null;
    cameraScope=null;
    if (!(data>>56n || camera>>56n)) return;
    const ownerField=proveField(data+8n,8,"camera-data-owner");
    if (ownerField.view.getBigUint64(0,true)!==camera) throw Error("prepared Camera1 object differs");
    const iidField=proveField(camera+8n,4,"native-camera-identity");
    if (iidField.view.getInt32(0,true)!==owner.cameraInstanceId) throw Error("prepared Camera1 identity changed");
    if (ownerField.canonical) dataScope=data;
    if (iidField.canonical) cameraScope=camera;
  }
  function inScope(address,length,base,fields) {
    return base!==null && address>>56n===base>>56n && fields.get(address-base)===length;
  }
  return {readFailure:()=>failure,provePreparedCameraData,copy(address,length) {
    const canonical=inScope(address,length,dataScope,CAMERA_DATA_FIELDS) ||
      inScope(address,length,cameraScope,CAMERA_FIELDS);
    return mappedRead(canonical ? address&DATA_ADDRESS_MASK : address,length,address);
  }};
}

function install(owner,provenance,requests,onCaptured) {
  if (Process.platform!=="linux" || Process.arch!=="arm64" || Process.pointerSize!==8 || provenance.unitySha256!==UNITY_SHA)
    throw Error("the original Android GL engine build is required");
  const unityModules=()=>Process.enumerateModules().filter(row=>row.name==="libunity.so");
  const images=unityModules();
  if (images.length!==1) throw Error("exactly one loaded Unity engine is required");
  const {base,size,path}=images[0];
  const image={base:base.toString(),arch:Process.arch,pointerSize:Process.pointerSize,unitySha256:provenance.unitySha256};
  const io=cameraReadTransport(Process,ptr,owner);
  io.assertCurrentImage=()=>{
    const rows=unityModules();
    if (rows.length!==1 || rows[0].base.toString()!==image.base || rows[0].size!==size || rows[0].path!==path)
      throw Error("live Android Unity module identity changed");
  };
  const hooks=[];
  let installed=true, ready=false;
  if (onCaptured !== undefined && typeof onCaptured !== "function") throw Error("invalid camera completion notification");
  // The sort can complete on a worker. Deliver only the verified clock after
  // the native callback returns so a caller can request UnityMain separately.
  const notify = onCaptured && (sample => setImmediate(() => {
    if (installed) onCaptured(sample);
  }));
  const run=witness.capture(io,image,owner,provenance,requests,notify);
  function detach() {
    if (!installed) return;
    installed=false;
    while (hooks.length) hooks.pop().detach();
  }
  function attach(offset,handler,registers) {
    const address=base.add(Number(offset));
    hooks.push(Interceptor.attach(address,function () {
      if (!ready || !installed || this.threadId!==owner.mainThreadId) return;
      const values=Object.fromEntries(registers.map(name=>[name,this.context[name].toString()]));
      handler({...values,loadEpoch:owner.loadEpoch,threadId:this.threadId,pc:address.toString()});
    }));
  }
  try {
    hooks.push(Interceptor.attach(base.add(SORT),function () {
      if (ready && installed) run.beforeSort(this.context.x0.toString(),this.threadId);
    }));
    hooks.push(Interceptor.attach(base.add(SORTED),function () {
      if (ready && installed) run.afterSort(this.context.x19.toString(),this.threadId);
    }));
    attach(SITE.projection,run.projection,["sp","x0","x1","x19","x20","x21"]);
    attach(SITE.submit,run.submitted,["sp","x1","x2","x8","x20","x21","x22","x23","x25"]);
    attach(SITE.prepared,run.prepared,["sp","x20","x8"]);
    Interceptor.flush();
    run.sealHooks();
    ready=true;
  } catch(error) { detach(); run.finish(); throw error; }
  return {
    status:run.status,
    finish() { detach(); return run.finish(); },
    cancel() { detach(); run.finish(); },
  };
}

module.exports=Object.freeze({install,cameraReadTransport});
