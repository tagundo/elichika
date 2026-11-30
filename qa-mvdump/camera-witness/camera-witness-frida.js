"use strict";
const witness = require("./capture-camera-witness.js");
const {SITE} = require("./same-camera-submission.js");
const {SORT, SORTED, UNITY_SHA} = require("./android-camera-order-frida.js");

function install(owner,provenance,requests) {
  if (Process.platform!=="linux" || Process.arch!=="arm64" || Process.pointerSize!==8 || provenance.unitySha256!==UNITY_SHA)
    throw Error("the original Android GL engine build is required");
  const images=Process.enumerateModules().filter(row=>row.name==="libunity.so");
  if (images.length!==1) throw Error("exactly one loaded Unity engine is required");
  const {base}=images[0];
  const image={base:base.toString(),arch:Process.arch,pointerSize:Process.pointerSize,unitySha256:provenance.unitySha256};
  let failure = "none";
  const io={readFailure:()=>failure,copy(address,length) {
    failure="none";
    const start=ptr("0x"+address.toString(16));
    const tag=address >> 56n ? ", high-byte-set" : "";
    const reject=reason=>{failure=reason+tag;return null;};
    let range;
    try { range=Process.findRangeByAddress(start); } catch(_) { return reject("range-lookup-failed"); }
    if (!range) return reject("no-range");
    if (range.protection[0]!=="r") return reject("not-readable");
    const baseAddress=BigInt(range.base.toString());
    if (address<baseAddress || address+BigInt(length)>baseAddress+BigInt(range.size)) return reject("range-end");
    let buffer;
    try { buffer=start.readVolatile(length); } catch(_) { return reject("read-failed"); }
    return buffer===null ? reject("read-failed") : new Uint8Array(buffer);
  }};
  const run=witness.capture(io,image,owner,provenance,requests);
  const hooks=[];
  let installed=true;
  function detach() {
    if (!installed) return;
    installed=false;
    while (hooks.length) hooks.pop().detach();
  }
  function attach(offset,handler,registers) {
    const address=base.add(Number(offset));
    hooks.push(Interceptor.attach(address,function () {
      if (!installed || this.threadId!==owner.mainThreadId) return;
      const values=Object.fromEntries(registers.map(name=>[name,this.context[name].toString()]));
      handler({...values,loadEpoch:owner.loadEpoch,threadId:this.threadId,pc:address.toString()});
    }));
  }
  try {
    hooks.push(Interceptor.attach(base.add(SORT),function () {
      if (installed) run.beforeSort(this.context.x0.toString(),this.threadId);
    }));
    hooks.push(Interceptor.attach(base.add(SORTED),function () {
      if (installed) run.afterSort(this.context.x19.toString(),this.threadId);
    }));
    attach(SITE.projection,run.projection,["sp","x0","x1","x21"]);
    attach(SITE.submit,run.submitted,["x1","x2"]);
    attach(SITE.prepared,run.prepared,["sp","x20","x8"]);
  } catch(error) { detach(); run.finish(); throw error; }
  return {
    status:run.status,
    finish() { detach(); return run.finish(); },
    cancel() { detach(); run.finish(); },
  };
}

module.exports=Object.freeze({install});
