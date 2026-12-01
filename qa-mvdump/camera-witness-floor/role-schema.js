"use strict";

const sha = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const iid = value => Number.isInteger(value) && value !== 0 && value >= -(2 ** 31) && value < 2 ** 31;
const token = value => typeof value === "string" && /^[a-zA-Z0-9_-]{1,128}$/.test(value);
const exactArray = (left, right) => Array.isArray(left) && Array.isArray(right) && left.length === right.length &&
  left.every((value, index) => value === right[index]);
const unique = values => new Set(values).size === values.length;
const packedPins = {"Timeline.unity": "timelineSHA256", "StageModel.unity": "stageModelSHA256",
  "StageEffect.unity": "stageEffectSHA256"};

function need(ok, reason) { if (!ok) throw Error(reason); }

function pathId(value) {
  if (typeof value !== "string" || !/^-?[1-9][0-9]{0,18}$/.test(value)) return false;
  return BigInt.asIntN(64, BigInt(value)) === BigInt(value);
}

function sourceCase(fixture, caseKey) {
  need(fixture?.schema === "android-camera1-x8-source-followup/1" && sha(fixture.engineSHA256) &&
    Object.hasOwn(fixture.passes || {}, caseKey), "unknown source fixture/case");
  const chart = fixture.passes[caseKey], isFloor = caseKey === "floor4774";
  const source = chartCase(fixture, chart);
  if (isFloor) {
    const peer = chartCase(fixture, chart.floorPeer, true);
    need(peer.chart.chartId === chart.chartId && Object.entries(source.pins).every(([key,value]) => peer.pins[key] === value) &&
      peer.chart.trackPath !== chart.trackPath && peer.cue.eventId !== source.cue.eventId && peer.chart.prefabPathId !== chart.prefabPathId &&
      peer.chart.directorAssetName === chart.directorAssetName &&
      peer.cue.sourceStart === source.cue.sourceStart && peer.cue.sourceDuration === source.cue.sourceDuration &&
      exactArray(peer.roles.map(role=>role.mode),[0,0,0,0,2]) && peer.roles[4].key === "flo_05", "invalid paired floor source");
    source.floorPeer = peer;
  }
  return source;
}

function chartCase(fixture, chart, duplicateFloorMaterials = false) {
  const cue = chart?.cue;
  need(Number.isSafeInteger(chart?.chartId) && typeof chart.directorAssetName === "string" &&
    typeof chart.prefabName === "string" && typeof chart.trackPath === "string" &&
    chart.trackClass === "LLAS.Components.Timeline.CustomControlTrack" &&
    cue?.clipAssetClass === "LLAS.Components.Timeline.CustomControlClip" &&
    typeof chart.cab === "string" && /^cab-[a-f0-9]{32}$/.test(chart.cab) &&
    [chart.trackPathId, chart.clipPathId, chart.prefabPathId].every(pathId) &&
    Number.isInteger(chart.trackClipCount) && chart.trackClipCount <= 64 &&
    Number.isInteger(chart.ordinal) && chart.ordinal >= 0 && chart.ordinal < chart.trackClipCount && cue.ordinal === chart.ordinal &&
    cue.eventId === `${chart.cab}:${chart.trackPathId}:${chart.ordinal}` && cue.anchorKey === `clip:${chart.cab}:${chart.clipPathId}` &&
    typeof cue.displayName === "string" && Number.isFinite(cue.sourceStart) && cue.sourceStart >= 0 &&
    Number.isFinite(cue.sourceDuration) && cue.sourceDuration > 0 && Number.isFinite(cue.sourceStart + cue.sourceDuration), "invalid typed cue");
  const pins = {platform: "android", chartId: chart.chartId, unitySha256: fixture.engineSHA256};
  for (const [filename, field] of Object.entries(packedPins)) {
    const asset = chart.sourcePins?.android?.[filename];
    need(sha(asset?.sha256) && Number.isSafeInteger(asset.bytes) && asset.bytes > 0, "invalid original asset pin");
    pins[field] = asset.sha256;
  }
  const roles = chart.roleRecords;
  need(Array.isArray(roles) && roles.length >= 2 && roles.length <= 32, "invalid source role count");
  const keys = new Set();
  for (const role of roles) {
    need(token(role?.key) && !keys.has(role.key) && role.component === "UnityEngine.ParticleSystemRenderer" &&
      role.rendererEnabled === true && Number.isInteger(role.layer) && role.layer >= 0 && role.layer <= 31 &&
      Number.isInteger(role.queue) && role.queue >= 2501 && role.queue <= 5000 &&
      typeof role.ownerPath === "string" && role.ownerPath.startsWith(`/${chart.prefabName}/`) &&
      Array.isArray(role.siblingPath) && role.siblingPath.length === role.ownerPath.split("/").length - 2 &&
      role.siblingPath.every(index => Number.isSafeInteger(index) && index >= 0) &&
      [role.gameObjectPathId, role.transformPathId, role.particleSystemPathId, role.rendererPathId, role.shader?.pathId].every(pathId) &&
      typeof role.shader.name === "string" && typeof role.materialName === "string", "invalid source role identity");
    const material = role.materialSlots?.[0], mesh = role.meshSlots?.[0];
    need(pathId(material) && (role.mode === 0 && role.mesh === null &&
      exactArray(role.meshSlots,[null,null,null,null]) && exactArray(role.materialSlots,[material,null]) ||
      role.mode === 4 && typeof role.mesh?.name === "string" && role.mesh.subMeshes === 1 && pathId(mesh) &&
      exactArray(role.meshSlots,[mesh,null,null,null]) && exactArray(role.materialSlots,[material,material]) ||
      duplicateFloorMaterials && [0,2].includes(role.mode) && role.mesh === null && role.queue === 3000 &&
      exactArray(role.meshSlots,[null,null,null,null]) && exactArray(role.materialSlots,[material,material])), "unproved mesh/material slot form");
    keys.add(role.key);
  }
  for (const field of ["gameObjectPathId", "transformPathId", "particleSystemPathId", "rendererPathId", "ownerPath"]) {
    need(unique(roles.map(role => role[field])), "aliased source role identity");
  }
  need(unique(roles.map(role => role.siblingPath.join("/"))), "aliased source sibling occurrence");
  return {chart, cue, pins, roles, keys};
}

function floorRangeEnd(id) {
  if (id === "floor-shot46-range") return 4796;
  if (id === "floor-shot46-sort-only") return 4979;
  return null;
}

function windowsFor(source) {
  const {chart, cue, keys} = source, positive = chart.primaryWindows, control = chart.activationControl;
  const validTick = (tick,fps) => Number.isSafeInteger(tick) && tick >= 0 && [30,60].includes(fps);
  need(Array.isArray(positive) && positive.length >= 1 && positive.length <= 3 && unique(positive.map(win => win.id)),
    "invalid positive window inventory");
  for (const [index, win] of positive.entries()) {
    const {id, first, last, fps, nominalTick, targetKeys} = win;
    need(token(id) && validTick(nominalTick,fps) && first === nominalTick/fps && last === (nominalTick+1)/fps &&
      first >= cue.sourceStart && last <= cue.sourceStart+cue.sourceDuration &&
      (index === 0 || positive[index-1].last <= first) && win.targetDrawMode === "allMatchingDraws" &&
      Array.isArray(targetKeys) && (source.floorPeer ? exactArray(targetKeys,["flo_03"]) && nominalTick === 4774 && fps === 60 : targetKeys.length >= 2) &&
      unique(targetKeys) && targetKeys.every(key => keys.has(key)),
      "invalid positive window");
  }
  if (control !== undefined) {
    const {ticks,fps} = control;
    need(Array.isArray(ticks) && ticks.length >= 1 && ticks.length <= 3 &&
      ticks.every((tick,i) => validTick(tick,fps) && (!i || ticks[i-1] < tick) &&
        !positive.some(win => tick/fps >= win.first && tick/fps < win.last)), "invalid activation control ticks");
  }
  const ranges=[];
  for (const [range,sortOnly] of [[chart.rangeWindow,false],[chart.sortWindow,true]]) {
    if (range===undefined) continue;
    const shot=range.sourceShot, id=sortOnly ? "floor-shot46-sort-only" : "floor-shot46-range";
    const targets=sortOnly ? ["flo_01","flo_02","flo_03","flo_04"] : ["flo_01","flo_03"];
    need(source.floorPeer && range.id === id && range.mode === "actual-submission-range" &&
      range.scope === (sortOnly ? "sort-only" : undefined) && range.fps === 60 && range.first === 4774/60 &&
      range.last === floorRangeEnd(id)/60 && range.nominalTick === undefined &&
      exactArray(range.targetKeys,targets) && range.targetKeys.every(key=>keys.has(key)) &&
      range.targetDrawMode === "allMatchingDraws" && shot?.eventId === chart.cab+":4375945075369499177:46" &&
      shot.trackPath === "CameraMotion/Camera1" && shot.trackClips === 63 && shot.ordinal === 46 &&
      shot.displayName === "4773_4979" && shot.start === 79.55 && shot.duration === 3.433333333333333 &&
      shot.animation === "so0006_4773f_4979f_camera" && shot.offsetTrackPath === "CameraOffset/Camera1" &&
      shot.offsetClips === 33 && shot.activeOffsetCount === 0, "invalid original floor shot range");
    ranges.push(range);
  }
  return {positive,ranges,activation:control?.ticks.map(tick => ({kind:"activation",tick,fps:control.fps,
    requiresSeparateObserver:true, acceptsMissingDraws:true})) || []};
}

function observedRoles(source, observation, expectedEpisode) {
  const {chart,cue,pins,roles} = source, value = observation?.source, line = observation?.lineage;
  need(value?.origin === "external-original-observation" && Object.entries(pins).every(([key,pin]) => value[key] === pin) &&
    ["sessionId","loadEpoch","observationId"].every(key => token(expectedEpisode?.[key]) && value[key] === expectedEpisode[key]),
    "original source or episode mismatch");
  need(line?.directorPath === "/EntryPoint/Live" && iid(line.directorIID) && line.heldDirectorIID === line.directorIID &&
    line.synchronizerDirectorIID === line.directorIID && line.directorAssetName === chart.directorAssetName &&
    line.trackClass === chart.trackClass && line.trackPath === chart.trackPath && line.trackClipCount === chart.trackClipCount &&
    line.eventId === cue.eventId && line.anchorKey === cue.anchorKey && line.clipOrdinal === cue.ordinal &&
    line.clipAssetClass === cue.clipAssetClass && line.clipDisplayName === cue.displayName &&
    line.clipStart === cue.sourceStart && line.clipDuration === cue.sourceDuration &&
    exactArray(line.activeClipOrdinals,[cue.ordinal]) && line.prefabName === chart.prefabName &&
    iid(line.clipAssetIID) && iid(line.prefabIID) && iid(line.cloneIID) && line.prefabIID !== line.cloneIID &&
    line.cloneEnumerationComplete === true && exactArray(line.matchingCloneIIDs,[line.cloneIID]) &&
    typeof line.clonePath === "string" && line.clonePath.startsWith("/") && !line.clonePath.endsWith("/"), "unverified active typed clip/clone lineage");
  need(iid(value.cameraInstanceId) && value.cameraOwnerPath === "/EntryPoint/Live/Cameras/MainCamera/Offset/Camera" &&
    line.cameraCorrectorIID === value.cameraInstanceId && line.cameraEnabled === true && Number.isInteger(line.cameraMask) &&
    roles.every(role => (line.cameraMask & (1 << role.layer)) !== 0), "unverified Camera1 owner/layer");
  need(Number.isSafeInteger(line.frame) && line.frame >= 0 && line.frame === line.frameAfter &&
    Number.isFinite(line.time) && line.time === line.timeAfter && line.time >= cue.sourceStart &&
    line.time < cue.sourceStart + cue.sourceDuration, "discovery crossed a frame or active interval");
  const rows = observation.roles;
  need(Array.isArray(rows) && rows.length === roles.length && unique(rows.map(row => row?.key)), "incomplete live role inventory");
  const resolved = new Map(), sourceToLive = new Map(), liveToSource = new Map();
  function bind(kind, path, id) {
    const sourceKey = `${kind}:${path}`, liveKey = `${kind}:${id}`;
    need(iid(id) && (!sourceToLive.has(sourceKey) || sourceToLive.get(sourceKey) === id) &&
      (!liveToSource.has(liveKey) || liveToSource.get(liveKey) === path), "inconsistent authored-to-live resource identities");
    sourceToLive.set(sourceKey,id);
    liveToSource.set(liveKey,path);
  }
  for (const role of roles) {
    const row = rows.find(value => value?.key === role.key);
    need(row?.authoredOwnerPath === role.ownerPath && row.liveOwnerPath === line.clonePath + role.ownerPath.slice(chart.prefabName.length+1) &&
      exactArray(row.siblingPath,role.siblingPath) && row.cloneIID === line.cloneIID && row.component === role.component &&
      row.mode === role.mode && row.layer === role.layer && row.rendererEnabled === true && row.activeInHierarchy === true &&
      [row.prefabRendererIID,row.rendererInstanceId,row.particleSystemInstanceId,row.gameObjectInstanceId].every(iid) &&
      row.prefabRendererIID !== row.rendererInstanceId, "live role failed exact renderer/source join");
    const joinSlots = (kind,sourceSlots,authoredSlots,liveSlots) => {
      need(exactArray(liveSlots,authoredSlots) && liveSlots.length === sourceSlots.length, "live slots differ from authored prefab");
      sourceSlots.forEach((path,index) => {
        if (path === null) need(liveSlots[index] === null, "non-null empty source slot");
        else bind(kind,path,liveSlots[index]);
      });
    };
    need(row.queue === role.queue && row.materialName === role.materialName && row.shaderName === role.shader.name &&
      row.shaderIID === row.prefabShaderIID, "live Material or Shader identity differs");
    bind("shader",`${role.shader.cab}:${role.shader.pathId}`,row.shaderIID);
    joinSlots("material",role.materialSlots,row.prefabMaterialIIDs,row.materialIIDs);
    joinSlots("mesh",role.meshSlots,row.prefabMeshIIDs,row.meshIIDs);
    resolved.set(role.key,row);
  }
  for (const field of ["prefabRendererIID","rendererInstanceId","particleSystemInstanceId","gameObjectInstanceId"]) {
    need(unique(rows.map(row => row[field])), "duplicate live role owner or renderer");
  }
  need(unique(rows.flatMap(row => [row.prefabRendererIID,row.rendererInstanceId])), "source and clone renderer sets alias");
  return resolved;
}

function planRequests(fixture, caseKey, observation, episode) {
  const source = sourceCase(fixture,caseKey), {positive,activation} = windowsFor(source);
  const rows = observedRoles(source,observation,episode);
  const requests = positive.map(({id,first,last,fps,nominalTick,targetKeys}) => ({id,first,last,fps,nominalTick,
    targets:targetKeys.map(key => ({rendererInstanceId:rows.get(key).rendererInstanceId,
      queue:rows.get(key).queue,allMatchingDraws:true}))}));
  return {requests,activation};
}

function observedFloorRoles(source, observation, episode) {
  need(source.floorPeer && Array.isArray(observation?.clones) && observation.clones.length === 2, "two original floor clones required");
  const scopes = [source,source.floorPeer].map((which,index)=>{
    const clone = observation.clones[index];
    need(clone?.lineage?.clonePath === which.chart.activeClonePathHint,"unexpected floor clone path");
    const roles = observedRoles(which,{source:observation.source,...clone},episode);
    return {lineage:clone.lineage,roles:[...roles.values()]};
  });
  const [first,second] = scopes.map(scope=>scope.lineage);
  need(["directorIID","cameraCorrectorIID","cameraMask","frame","frameAfter","time","timeAfter"].every(key=>first[key]===second[key]),
    "floor snapshots did not share a single frame/camera/director");
  const uniqueIDs = [...scopes.flatMap(({lineage})=>[lineage.cloneIID,lineage.prefabIID,lineage.clipAssetIID]),
    ...scopes.flatMap(({roles})=>roles.flatMap(role=>[role.prefabRendererIID,role.rendererInstanceId,role.particleSystemInstanceId,role.gameObjectInstanceId]))];
  need(unique(uniqueIDs),"floor source or clone identities alias across scopes");
  return scopes;
}

module.exports = Object.freeze({sourceCase,windowsFor,floorRangeEnd,planRequests,observedFloorRoles});
