"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const rootType = "LLAS.Scene.LiveMvDeckSelect.LiveMvDeckSelectRoot";
const buttonType = "LLAS.Components.UI.ProductButton";
const declaringClass = {name:"LiveMvDeckSelectDM",namespace:"LLAS.DM"};
const code = fs.readFileSync(__dirname+"/early-deck.js","utf8");

function sample({liveId=10016,stageId=1000501,duplicate=false,full=true,declaring=declaringClass,
  lock=false,frameChange=false,tid=44}={}) {
  const stage={class:{name:"SelectableStageVO",declaringClass:declaring},
    fields:{"<StageId>k__BackingField":stageId,"<IsLocked>k__BackingField":lock}};
  const button={type:buttonType,iid:-61,active:true};
  const vo={class:{name:"LiveMvDeckSelectVO",declaringClass},
    fields:{"<LiveMasterId>k__BackingField":liveId,"<IsMovieLive>k__BackingField":false,"<Is2dOnly>k__BackingField":false}};
  const row={type:rootType,iid:150,active:true,fields:{liveMvDeckSelectVO:vo,selectedStage:stage,playButton:button}};
  const rows=Object.assign(duplicate ? [row,{...row,iid:80}] : [row],{total:full ? (duplicate ? 2 : 1) : 17});
  let frames=0,calls=0;
  const ctx={rpc:{exports:{}},requireReady(){},H:{
    onMain(fn){calls++;return Promise.resolve().then(fn);},
    dispatcherStatus:()=>({mainTid:44}),findClass:type=>type,
  },Process:{getCurrentThreadId:()=>tid},earlyCloneOwner:{status:()=>({armed:true,failure:null})},
  earlyCameraOwner:{occupied:()=>false},Ctx:function() { this.pastHard=()=>false;this.errors=[]; },
  inv:()=>frameChange ? 100 + frames++ : 100,instances:()=>rows,
  refValue:x=>x,liveRef:x=>x,fv:(o,key)=>o?.fields?.[key],isObj:value=>typeof value==="object"&&value!==null,
  iid:value=>value.iid,display01FullType:(value,type)=>value?.type===type,
  activeGo:(_,value)=>value.active===true,display01IID:Number.isInteger};
  vm.runInNewContext(code,ctx);
  return {report:ctx.rpc.exports.mvruntimeorderearlydeck(),calls};
}

(async()=>{
  for(const [liveId,stageId] of [[10016,1000501],[10006,1000401]]) {
    const {report,calls}=sample({liveId,stageId});
    assert.equal(calls,1);
    assert.deepEqual(JSON.parse(JSON.stringify(await report)), {
      liveId,stageId,isLocked:false,isMovieLive:false,is2dOnly:false,rootInstanceId:150,playButtonInstanceId:-61,buttonType
    });
  }
  await assert.rejects(sample({stageId:null}).report,/deck fields unavailable/);
  await assert.rejects(sample({duplicate:true}).report,/missing or ambiguous/);
  await assert.rejects(sample({full:false}).report,/enumeration incomplete/);
  await assert.rejects(sample({declaring:{...declaringClass,namespace:"Other"}}).report,/missing typed selected stage/);
  await assert.rejects(sample({frameChange:true}).report,/exceeded one frame/);
  await assert.rejects(sample({tid:45}).report,/unverified UnityMain/);
  console.log("Typed native deck read: paired positive controls + six negative controls");
})().catch(error=>{console.error(error);process.exitCode=1;});
