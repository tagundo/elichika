"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const {schedules}=require("./display01-role-presence-plan.json");
const code=fs.readFileSync(require.resolve("./capture-camera-witness.js"),"utf8");
const fake={
  peek:event=>event.clock,
  prepare({renderTags}) {
    let sample,done=false;
    return {
      prepared:event=>{sample=event.clock;},
      submitted:event=>{done=event.complete;},
      status:()=>({sort:{matched:done?renderTags:[],rejected:{}},phases:[{
        projected:done,directorTimeLE:sample?.directorTimeLE,nativeFrameCount:sample?.nativeFrameCount,
      }]}),
      finish:frames=>({frames}),
    };
  },
};
const mod={exports:{}};
vm.runInNewContext(code,{module:mod,require:name=>{
  assert.equal(name,"./same-camera-submission.js");
  return {prepareObserver:()=>fake};
}});
const owner={mainThreadId:1,loadEpoch:"synthetic"};

for (const {windows} of schedules) {
  const [left,exact,right]=windows;
  const targets=[{rendererInstanceId:1,queue:2900},{rendererInstanceId:2,queue:2900}];
  function replay(requested, eligible, optional) {
    const run=mod.exports.capture({}, {}, owner, optional?{supplementalWindowIds:[left.id,right.id]}:{},
      requested.map(window=>({...window,targets})));
    for (const [index,row] of windows.entries()) {
      const time=(row.first+row.last)/2, bytes=Buffer.alloc(8);
      bytes.writeDoubleLE(time);
      run.prepared({threadId:1,loadEpoch:owner.loadEpoch,clock:{renderTag:index+100,nativeFrameCount:index+100,
        directorTimeLE:bytes.toString("hex"),time}});
      run.submitted({complete:eligible.has(row.id)});
    }
    return JSON.parse(JSON.stringify(run.finish()));
  }
  let received=replay(windows,new Set(windows.map(row=>row.id)),true);
  assert.deepEqual(received.captures.map(row=>row.witness.id),[left.id,exact.id]);
  assert.deepEqual(received.status.windows.map(row=>row.tries),[1,1,0]);
  const [leftStatus,strictStatus,rightStatus]=received.status.windows;
  const leftClock=Buffer.alloc(8);
  leftClock.writeDoubleLE((left.first+left.last)/2);
  assert.deepEqual(leftStatus.attemptClocks,[{directorTimeLE:leftClock.toString("hex"),nativeFrameCount:100}]);
  assert.equal(Object.hasOwn(strictStatus,"attemptClocks"),false);
  assert.deepEqual(rightStatus.attemptClocks,[]);
  received=replay(windows,new Set([right.id,exact.id]),true);
  assert.deepEqual(received.captures.map(row=>row.witness.id),[exact.id,right.id]);
  received=replay(windows,new Set([left.id,right.id]),true);
  assert.deepEqual(received.captures.map(row=>row.witness.id),[left.id]);
  received=replay([exact],new Set([left.id,exact.id,right.id]),false);
  assert.deepEqual(received.captures.map(row=>row.witness.id),[exact.id]);
  assert.deepEqual(received.status.windows.map(row=>row.id),[exact.id]);
  assert.equal(Object.hasOwn(received.status.windows[0],"attemptClocks"),false);
}
assert.throws(()=>mod.exports.capture({}, {}, owner, {supplementalWindowIds:["invented"]},
  [{...schedules[0].windows[1],targets:[{},{}]}]),/invalid optional Camera1 windows/);
console.log("Optional Camera1 mux: three schedules, one supplemental receipt, strict and ordinary paths, malformed request");
