"use strict";
const adapter = require("./same-camera-submission.js");

function need(ok, message) { if (!ok) throw Error(message); }
function timeOf(hex) {
  need(typeof hex === "string" && /^[a-f0-9]{16}$/.test(hex), "invalid raw director clock");
  const bytes=Uint8Array.from(hex.match(/../g), byte=>parseInt(byte,16));
  const time=new DataView(bytes.buffer).getFloat64(0,true);
  need(Number.isFinite(time), "non-finite raw director clock");
  return time;
}

function capture(io,image,owner,provenance,requests) {
  need(Array.isArray(requests) && requests.length > 0 && requests.length <= 3,"capture one to three witness windows");
  const ids=new Set();
  const wanted=requests.map(({id,first,last,fps,nominalTick,targets})=>{
    need(typeof id==="string" && /^[a-zA-Z0-9_-]{1,64}$/.test(id) && !ids.has(id),"invalid witness ID");
    ids.add(id);
    need(Number.isFinite(first) && first>=0 && Number.isFinite(last) && last>first && last-first<=0.3 &&
      (fps===30 || fps===60) && Number.isInteger(nominalTick) && nominalTick/fps>=first && nominalTick/fps<last,
      "invalid original witness window");
    need(Array.isArray(targets) && targets.length >= 2 && targets.length <= 32,"witness needs all contested roles");
    return {id,first,last,fps,nominalTick,targets:targets.map(row=>({...row})),tries:0,failures:[],
      beforeClock:null,afterClock:null,roleAbsence:[]};
  }).sort((a,b)=>a.first-b.first);
  need(wanted.every((entry,i)=>i===0 || wanted[i-1].last<=entry.first),"witness windows overlap");
  const supplemental=new Set(provenance.supplementalWindowIds ?? []);
  need(supplemental.size===0 || wanted.length===3 && supplemental.size===2 &&
    supplemental.has(wanted[0].id) && supplemental.has(wanted[2].id),"invalid optional Camera1 windows");
  const observer=adapter.prepareObserver(io,image,owner);
  const active=new Map();
  const preparationFailures=new Map();
  let closed=false,lastFailure=null,emptyFrames=0;
  let supplementalCaptured=false;

  function complete(row) {
    return row.receipt || row.tries>=3 || supplementalCaptured&&supplemental.has(row.id);
  }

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
  function consider(state, closing = false) {
    const report=state.session.status();
    const [phase]=report.phases;
    const sortRejection=report.sort.rejected[state.sample.renderTag];
    const rejected=sortRejection || phase.failure;
    if (rejected) {
      const counted=typeof sortRejection==="string" && /^missing-target\.roles-(?:0-(?:[0-9]|[12][0-9]|3[0-2])|(?:[1-9]|[12][0-9]|3[0-2])-0)$/.test(sortRejection);
      const sameFrame=counted && provenance.diagnoseMissingRoles===true && !phase.failure && phase.prepared &&
        phase.submitted && phase.nativeFrameCount===state.sample.nativeFrameCount &&
        phase.directorTimeLE===state.sample.directorTimeLE;
      if (sameFrame && !phase.projected && !closing) {
        state.waitingRoleProjection=true;
        return;
      }
      const joined=sameFrame && phase.projected;
      if (joined) state.row.roleAbsence.push({code:sortRejection,directorTimeLE:phase.directorTimeLE,
        nativeFrameCount:phase.nativeFrameCount});
      retain(state.row,counted && !joined ? "target pass count differs or a required renderer did not submit" : rejected);
      closeSlot(state);
      return;
    }
    if (!phase.projected || !report.sort.matched.includes(state.sample.renderTag)) return;
    try {
      const {row,sample}=state;
      if (supplementalCaptured && supplemental.has(row.id)) return;
      // This raw stamp came from the native sort submission, independently
      // of the choice to sample a render tag during CameraData preparation.
      const actualTime=timeOf(phase.directorTimeLE);
      need(actualTime>=row.first && actualTime<row.last,"submitted raw clock was outside the witness window");
      need(phase.nativeFrameCount===sample.nativeFrameCount && phase.directorTimeLE===sample.directorTimeLE,
        "prepared and submitted stamps differed");
      const tick=Math.floor(actualTime*row.fps);
      const result=state.session.finish([{renderTag:sample.renderTag,nativeFrameCount:phase.nativeFrameCount,
        directorTimeLE:phase.directorTimeLE,tick,fps:row.fps}]);
      row.receipt={...result,witness:{id:row.id,first:row.first,last:row.last,
        nominalTick:row.nominalTick,actualDirectorTime:actualTime,referenceTickRule:"floor-actual-director-time-times-reference-fps"}};
      if (supplemental.has(row.id)) supplementalCaptured=true;
    } catch(error) { retain(state.row,error); }
    finally { closeSlot(state); }
  }
  function prepared(event) {
    if (closed || event.threadId!==owner.mainThreadId || event.loadEpoch!==owner.loadEpoch ||
        wanted.every(complete)) return;
    let sample;
    try { sample=observer.peek(event); }
    catch(error) { retain(null,error); return; }
    if (!sample) return;
    for (const row of wanted) {
      if (sample.time<row.first && (!row.beforeClock || sample.time>row.beforeClock.time)) row.beforeClock=sample;
      if (sample.time>=row.last && (!row.afterClock || sample.time<row.afterClock.time)) row.afterClock=sample;
    }
    for (const state of active.values()) {
      if (state.sample.nativeFrameCount < sample.nativeFrameCount) {
        consider(state,true);
        if (active.has(state.sample.renderTag)) {
          retain(state.row,"the next Camera1 preparation arrived before a complete observed draw");
          closeSlot(state);
        }
      }
    }
    const row=wanted.find(x=>!x.active && !complete(x) && sample.time>=x.first && sample.time<x.last);
    if (!row) { emptyFrames++; return; }
    row.tries++;
    if (supplemental.has(row.id)) (row.attemptClocks ??= []).push(sample);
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
    const clockFields=sample=>sample ? {directorTimeLE:sample.directorTimeLE,nativeFrameCount:sample.nativeFrameCount} : null;
    return {closed,emptyFrames,lastFailure,preparationFailures:Object.fromEntries(preparationFailures),windows:wanted.map(row=>({id:row.id,tries:row.tries,
      captured:!!row.receipt,active:!!row.active,failures:[...row.failures],
      ...(supplemental.has(row.id) && {attemptClocks:(row.attemptClocks??[]).map(clockFields)}),
      ...(row.roleAbsence.length && {roleAbsence:row.roleAbsence.map(observation=>({...observation}))}),
      nearestPreparation:{before:clockFields(row.beforeClock),after:clockFields(row.afterClock)}}))};
  }
  function finish() {
    closed=true;
    for (const state of active.values()) if (state.waitingRoleProjection) consider(state,true);
    active.clear();
    for (const row of wanted) row.active=null;
    return {status:status(),captures:wanted.flatMap(row=>row.receipt?[row.receipt]:[])};
  }
  return {prepared,sealHooks:observer.sealHooks,submitted:(event)=>observe("submitted",event),
    projection:(event)=>observe("transparentProjection",event),
    beforeSort:(job,thread)=>observe("beforeSort",job,thread),afterSort:(job,thread)=>observe("afterSort",job,thread),status,finish};
}

module.exports=Object.freeze({capture,timeOf});
