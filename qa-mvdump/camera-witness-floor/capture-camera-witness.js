"use strict";
const adapter = require("./same-camera-submission.js");
const {floorRangeEnd} = require("./role-schema.js");

function need(ok, message) { if (!ok) throw Error(message); }
function timeOf(hex) {
  need(typeof hex === "string" && /^[a-f0-9]{16}$/.test(hex), "invalid raw director clock");
  const bytes=Uint8Array.from(hex.match(/../g), byte=>parseInt(byte,16));
  const time=new DataView(bytes.buffer).getFloat64(0,true);
  need(Number.isFinite(time), "non-finite raw director clock");
  return time;
}

function capture(io,image,owner,provenance,requests,onCaptured) {
  need(Array.isArray(requests) && requests.length > 0 && requests.length <= 3,"capture one to three witness windows");
  const ids=new Set();
  const pendingRoles=provenance.pendingRoles === true, floor4774=provenance.floor4774 === true;
  const floorRange=floor4774 && requests.length===1 && requests[0].mode==="actual-submission-range";
  const candidate=requests[0], lastTick=floorRange ? floorRangeEnd(candidate.id) : null;
  need(!floor4774 || pendingRoles && requests.length===1 && candidate.fps===60 && (floorRange
    ? lastTick!==null && candidate.first===4774/60 && candidate.last===lastTick/60 && candidate.nominalTick===undefined
    : candidate.nominalTick===4774), "floor bounds witness requires the exact pending 4774 interval or the pinned shot range");
  const nearbyClock=floor4774 ? {before:null,after:null} : null;
  need(onCaptured === undefined || pendingRoles && typeof onCaptured === "function",
    "completion notification requires an early camera capture");
  const wanted=requests.map(({id,first,last,fps,nominalTick,targets,mode})=>{
    need(typeof id==="string" && /^[a-zA-Z0-9_-]{1,64}$/.test(id) && !ids.has(id),"invalid witness ID");
    ids.add(id);
    need(Number.isFinite(first) && first>=0 && Number.isFinite(last) && last>first && (floorRange || last-first<=0.3) &&
      (fps===30 || fps===60) && (floorRange || mode===undefined && Number.isInteger(nominalTick) && nominalTick/fps>=first && nominalTick/fps<last),
      "invalid original witness window");
    if (pendingRoles) {
      need(targets===undefined && (floorRange || first===nominalTick/fps && last===(nominalTick+1)/fps),
        "early camera capture requires one exact tick without prebound roles");
    } else {
      need(Array.isArray(targets) && targets.length >= 2 && targets.length <= 32,"witness needs all contested roles");
    }
    return {id,first,last,fps,nominalTick,targets:targets?.map(row=>({...row})),tries:0,failures:[]};
  }).sort((a,b)=>a.first-b.first);
  need(wanted.every((entry,i)=>i===0 || wanted[i-1].last<=entry.first),"witness windows overlap");
  const observer=adapter.prepareObserver(io,image,owner);
  const active=new Map();
  const preparationFailures=new Map();
  let closed=false,lastFailure=null,emptyFrames=0;

  function retain(row,error) {
    const message=String(error?.message??error).slice(0,190);
    if (row && row.failures.length<4) row.failures.push(message);
    else if (!row) {
      lastFailure=message;
      if (preparationFailures.has(message) || preparationFailures.size < 8)
        preparationFailures.set(message,(preparationFailures.get(message)??0)+1);
    }
  }
  function closeSlot(state) { active.delete(state.sample.renderTag); state.row.active=null; }
  function consider(state) {
    const report=state.session.status();
    const [phase]=report.phases;
    const rejected=report.sort.rejected[state.sample.renderTag] || phase.failure;
    if (rejected) { retain(state.row,rejected); closeSlot(state); return; }
    if (!phase.projected || !report.sort.matched.includes(state.sample.renderTag)) return;
    try {
      const {row,sample}=state;
      // This raw stamp came from the native sort submission, independently
      // of the choice to sample a render tag during CameraData preparation.
      const actualTime=timeOf(phase.directorTimeLE);
      need(actualTime>=row.first && actualTime<row.last,"submitted raw clock was outside the witness window");
      need(phase.nativeFrameCount===sample.nativeFrameCount && phase.directorTimeLE===sample.directorTimeLE,
        "prepared and submitted stamps differed");
      const tick=Math.floor(actualTime*row.fps);
      need(!pendingRoles || (floorRange ? tick>=4774 && tick<lastTick : tick===row.nominalTick),"raw submission did not match the selected early interval");
      const result=state.session.finish([{renderTag:sample.renderTag,nativeFrameCount:phase.nativeFrameCount,
        directorTimeLE:phase.directorTimeLE,tick,fps:row.fps}]);
      row.receipt={...result,witness:{id:row.id,first:row.first,last:row.last,
        ...(floorRange ? {mode:"actual-submission-range",actualTick:tick} : {nominalTick:row.nominalTick}),
        actualDirectorTime:actualTime,referenceTickRule:"floor-actual-director-time-times-reference-fps"}};
      onCaptured?.({id:row.id,tick,fps:row.fps,nativeFrameCount:phase.nativeFrameCount,directorTime:actualTime});
    } catch(error) { retain(state.row,error); }
    finally { closeSlot(state); }
  }
  function prepared(event) {
    if (closed || event.threadId!==owner.mainThreadId || event.loadEpoch!==owner.loadEpoch ||
        (!nearbyClock || nearbyClock.after) && wanted.every(row=>row.receipt || row.tries>=3)) return;
    let sample;
    try { sample=observer.peek(event); }
    catch(error) { retain(null,error); return; }
    if (!sample) return;
    if (nearbyClock) {
      const [{first,last}]=wanted;
      const before=sample.time<first && (!nearbyClock.before || sample.time>nearbyClock.before.time);
      const after=sample.time>=last && (!nearbyClock.after || sample.time<nearbyClock.after.time);
      if (before || after) {
        const {time,directorTimeLE,nativeFrameCount,renderTag}=sample;
        nearbyClock[before ? "before" : "after"]={time,tick:Math.floor(time*60),directorTimeLE,nativeFrameCount,renderTag};
      }
    }
    for (const state of active.values()) {
      if (state.sample.nativeFrameCount < sample.nativeFrameCount) {
        consider(state);
        if (active.has(state.sample.renderTag)) {
          retain(state.row,"the next Camera1 preparation arrived before a complete observed draw");
          closeSlot(state);
        }
      }
    }
    const row=wanted.find(x=>!x.active && !x.receipt && x.tries<3 && sample.time>=x.first && sample.time<x.last);
    if (!row) { emptyFrames++; return; }
    row.tries++;
    try {
      const session=observer.prepare({...provenance,renderTags:[sample.renderTag],targets:row.targets});
      const state={row,sample,session};
      session.prepared(event);
      active.set(sample.renderTag,state);
      row.active=state;
      consider(state);
    } catch(error) { retain(row,error); }
  }
  function observe(stage,...args) {
    if (closed) return;
    for (const state of active.values()) {
      try { state.session[stage](...args); consider(state); }
      catch(error) { retain(state.row,error); closeSlot(state); }
    }
  }
  function status() {
    return {closed,emptyFrames,lastFailure,preparationFailures:Object.fromEntries(preparationFailures),
      ...(nearbyClock && {nearbyClock:{...nearbyClock}}), windows:wanted.map(row=>({id:row.id,tries:row.tries,
      captured:!!row.receipt,active:!!row.active,failures:[...row.failures]}))};
  }
  function finish() {
    closed=true;
    active.clear();
    for (const row of wanted) row.active=null;
    return {status:status(),captures:wanted.flatMap(row=>row.receipt?[row.receipt]:[])};
  }
  return {prepared,sealHooks:observer.sealHooks,submitted:(event)=>observe("submitted",event),
    projection:(event)=>observe("transparentProjection",event),
    beforeSort:(job,thread)=>observe("beforeSort",job,thread),afterSort:(job,thread)=>observe("afterSort",job,thread),status,finish};
}

module.exports=Object.freeze({capture,timeOf});
