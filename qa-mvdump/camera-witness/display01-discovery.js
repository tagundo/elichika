  // Insert inside the existing read-only mvdump extension, before its RPC exports.
  var DISPLAY01 = __DISPLAY01_PLAN__;
  var DISPLAY01_ROOT = "/fx_dis_par_so2022_03 [Timeline]";
  var DISPLAY01_CAMERA = "/EntryPoint/Live/Cameras/MainCamera/Offset/Camera";
  var DISPLAY01_DIRECTOR = "/EntryPoint/Live";
  var DISPLAY01_PS = "UnityEngine.ParticleSystem";
  var DISPLAY01_PSR = "UnityEngine.ParticleSystemRenderer";
  var DISPLAY01_PD = "UnityEngine.Playables.PlayableDirector";
  var DISPLAY01_TS = "UnityEngine.Transform";
  var DISPLAY01_GO = "UnityEngine.GameObject";
  var DISPLAY01_RENDERER = "UnityEngine.Renderer";
  var DISPLAY01_SHADER = "AS/General/Transparent";

  function display01Need(ok, message) {
    if (!ok) throw new Error("MVDUMP_DISPLAY01:" + message);
  }
  function display01String(value) {
    return typeof value === "string" && /^[a-zA-Z0-9_.:-]{1,128}$/.test(value);
  }
  function display01IID(value) {
    return Number.isInteger(value) && value !== 0 && value >= -0x80000000 && value <= 0x7fffffff;
  }
  function display01Options(options) {
    display01Need(options && options.platform === "android" && options.chartId === DISPLAY01.chartId &&
      options.unitySha256 === DISPLAY01.unitySha256 && options.timelineSHA256 === DISPLAY01.timelineSHA256 &&
      options.stageModelSHA256 === DISPLAY01.stageModelSHA256 && options.stageEffectSHA256 === DISPLAY01.stageEffectSHA256 &&
      [options.sessionId, options.loadEpoch, options.observationId].every(display01String),
      "source or episode pins do not match");
    var cue = DISPLAY01.cues.filter(function (row) { return row.eventId === options.eventId; });
    display01Need(cue.length === 1 && cue[0].anchorKey === options.anchorKey, "unrecognized clip occurrence");
    return cue[0];
  }
  function display01Native(object) {
    var id = iid(object);
    display01Need(alive(object) && display01IID(id), "Unity Object is not live");
    var native = object.handle.add(initOffsets().cachedPtr).readPointer();
    display01Need(native.add(8).readS32() === id, "managed and native Object IIDs disagree");
    return native.toString();
  }
  function display01FullType(object, type) {
    return isObj(object) && H.fullType(object) === type;
  }
  function display01TrackPath(ctx, tracks, index) {
    var names = [];
    while (Number.isInteger(index) && index >= 0 && index < tracks.length && names.length < 5) {
      var row = tracks[index];
      names.unshift(nameOf(ctx, row.track));
      if (fv(row.track, "m_Muted") !== false) return null;
      index = row.parent;
    }
    return index === null ? names.join("/") : null;
  }
  function display01Clip(ctx, asset, cue, time) {
    var tracks = timelineTracks(asset);
    display01Need(tracks.length < CAPS.timelineTracks, "Timeline enumeration cap");
    var matched = tracks.filter(function (row, index) {
      return display01FullType(row.track, "LLAS.Components.Timeline.CustomControlTrack") &&
        nameOf(ctx, row.track) === "display_01" && display01TrackPath(ctx, tracks, index) === DISPLAY01.trackPath;
    });
    display01Need(matched.length === 1, "active unmuted source Display track is missing or ambiguous");
    var clips = listItems(fv(matched[0].track, "m_Clips"), 64);
    display01Need(clips.length === clips.total && clips.length === 5, "original Display track clip count differs");
    var active = clips.map(function (clip, i) { return {clip:clip, ordinal:i}; }).filter(function (entry) {
      var start = fv(entry.clip, "m_Start"), duration = fv(entry.clip, "m_Duration");
      return Number.isFinite(start) && Number.isFinite(duration) && start <= time && time < start + duration;
    });
    display01Need(active.length === 1 && active[0].ordinal === cue.clipOrdinal, "requested Display clip is not uniquely active");
    var clip = active[0].clip, start = fv(clip, "m_Start"), duration = fv(clip, "m_Duration"),
      clipAsset = fv(clip, "m_Asset"), prefab = fv(clipAsset, "prefabGameObject");
    display01Need(start === cue.startSeconds && Math.abs(duration - cue.durationSeconds) <= 1e-10 &&
      str(fv(clip, "m_DisplayName")) === "fx_par_so2022_07" &&
      alive(clipAsset) && display01FullType(clipAsset, "LLAS.Components.Timeline.CustomControlClip") &&
      alive(prefab) && display01FullType(prefab, DISPLAY01_GO) &&
      nameOf(ctx, prefab) === "fx_dis_par_so2022_03", "managed clip differs from pinned typed source");
    return { asset: clipAsset, prefab: prefab };
  }
  function display01UniqueRoot(ctx, psClass) {
    // A root-name lookup alone can silently choose another same-name clone. All valid
    // clones carry the source marker at root/idol_1, so consider every live occurrence.
    var particles = instances(ctx, psClass, CAPS.enumerate), candidates = new Map();
    display01Need(Number.isInteger(particles.total) && particles.total <= CAPS.enumerate,
      "ParticleSystem enumeration did not close");
    particles.forEach(function (ps) {
      display01Need(!ctx.pastHard(), "bounded source root discovery expired");
      if (nameOf(ctx, ps) !== "idol_1" || !activeGo(ctx, ps)) return;
      var tr = trOf(ctx, ps);
      var parent = tr && refValue(inv(ctx, DISPLAY01_TS, "get_parent", tr));
      var root = parent && refValue(inv(ctx, DISPLAY01_TS, "get_parent", parent));
      if (!root || pathInfo(ctx, ps).path !== DISPLAY01_ROOT + "/root/idol_1" ||
          !activeGo(ctx, root) || !display01IID(iid(root))) return;
      candidates.set(iid(root), root);
    });
    display01Need(candidates.size === 1, "live Display clone root is missing or ambiguous");
    return candidates.values().next().value;
  }
  function display01Child(ctx, tr, siblingPath) {
    siblingPath.forEach(function (index) {
      display01Need(alive(tr) && index < inv(ctx, DISPLAY01_TS, "get_childCount", tr),
        "pinned sibling is missing");
      tr = refValue(inv(ctx, DISPLAY01_TS, "GetChild", tr, [index]));
      display01Need(alive(tr) && inv(ctx, DISPLAY01_TS, "GetSiblingIndex", tr) === index,
        "pinned sibling is ambiguous");
    });
    return tr;
  }
  function display01Single(ctx, tr, klass, type) {
    var rows = componentsOf(ctx, tr, klass, 2);
    display01Need(rows.length === 1 && rows.total === 1 && alive(rows[0]) && display01FullType(rows[0], type),
      "expected one " + type + " on pinned sibling");
    return rows[0];
  }
  function display01Materials(ctx, renderer, role) {
    var slots = items(inv(ctx, DISPLAY01_RENDERER, "get_sharedMaterials", renderer), 3);
    display01Need(slots.total === 2 && slots.length === 2, "bound material slot count differs");
    return slots.map(function (material, slot) {
      display01Need(alive(material) && display01IID(iid(material)) &&
        nameOf(ctx, material) === role.materialName, "bound material differs from typed source");
      var shader = inv(ctx, "UnityEngine.Material", "get_shader", material);
      var queue = inv(ctx, "UnityEngine.Material", "get_renderQueue", material);
      display01Need(alive(shader) && display01IID(iid(shader)) && nameOf(ctx, shader) === DISPLAY01_SHADER &&
        queue === role.queue, "bound shader or queue differs from typed source");
      return { slot:slot, instanceId:iid(material), name:role.materialName, shaderInstanceId:iid(shader),
        shaderName:DISPLAY01_SHADER, renderQueue:queue };
    });
  }
  function display01Observe(options, cue, onOwner) {
    requireReady();
    var ctx = new Ctx("full", {budget:{soft:100, hard:180}});
    // Read only the active holder. The full diagnostic reader also probes
    // timeUpdateMode, an unavailable optional getter in this Android build.
    var playableDirectorClass = H.findClass(DISPLAY01_PD, true), holders = liveDirectors(ctx);
    display01Need(playableDirectorClass && holders.length < 4, "active LiveDirector enumeration did not close");
    var held = holders.map(function (holder) {
      var field = fieldAny(holder, ["<TimelineDirector>k__BackingField", "timelineDirector", "playableDirector", "director"]);
      return field && liveRef(field.value);
    }).filter(function (value) { return alive(value) && isA(value, playableDirectorClass); });
    display01Need(held.length === 1 && pathInfo(ctx, held[0]).path === DISPLAY01_DIRECTOR,
      "active held LiveDirector identity is missing or ambiguous");
    var musicClass = cls(ctx, "LiveMusicMachine");
    var machine = musicClass && liveRef(staticValue(musicClass, "instance"));
    var sync = machine && synchronizerOf(machine);
    var director = sync && liveRef(fv(sync, "timelineDirector"));
    display01Need(display01FullType(sync, SYNCHRONIZER) && alive(director) && iid(director) === iid(held[0]),
      "music synchronizer and LiveDirector disagree");
    var tid = H.dispatcherStatus().mainTid, frame = inv(ctx, "UnityEngine.Time", "get_frameCount", null);
    display01Need(Number.isInteger(tid) && tid > 0 && typeof Process !== "undefined" &&
      Process.getCurrentThreadId() === tid && Number.isInteger(frame) && frame >= 0, "unverified UnityMain callback");
    var asset = inv(ctx, DISPLAY01_PD, "get_playableAsset", director);
    var time = inv(ctx, DISPLAY01_PD, "get_time", director);
    display01Need(alive(asset) && Number.isFinite(time) && nameOf(ctx, asset) === "so2022_expert",
      "authored stock director does not identify so2022_expert");
    var clip = display01Clip(ctx, asset, cue, time);
    correctorObjects(ctx);
    var cameras = cameraCensus(ctx);
    var matched = cameras.filter(function (camera) { return camera.info.path === DISPLAY01_CAMERA; });
    display01Need(cameras.length < CAPS.cameras && matched.length === 1 &&
      matched[0].role === "main" && matched[0].roleSource === "MainCamera rig + corrector target" &&
      inv(ctx, "UnityEngine.Behaviour", "get_isActiveAndEnabled", matched[0].object) === true &&
      (inv(ctx, "UnityEngine.Camera", "get_cullingMask", matched[0].object) & (1 << 26)) !== 0,
      "active Camera1 and corrector target are missing or ambiguous");
    var camera = matched[0], psClass = H.findClass(DISPLAY01_PS, true), rendererClass = H.findClass(DISPLAY01_PSR, true);
    display01Need(psClass && rendererClass, "required particle component type unavailable");
    var liveRoot = display01UniqueRoot(ctx, psClass), sourceRoot = trOf(ctx, clip.prefab);
    var liveRootID = goIid(ctx, liveRoot);
    display01Need(alive(sourceRoot) && display01IID(liveRootID) && liveRootID !== iid(clip.prefab),
      "authored prefab and active clone are indistinguishable");
    var sourceOwnerIds = new Set(), renderIds = new Set(), shaderIds = new Set(), materialIds = new Map();
    var cloneGeneration = cue.clipOrdinal + ":" + liveRootID;
    var roles = DISPLAY01.roles.map(function (role) {
      display01Need(!ctx.pastHard(), "bounded role discovery expired");
      var tr = display01Child(ctx, liveRoot, role.siblingPath);
      var sourceTr = display01Child(ctx, sourceRoot, role.siblingPath);
      var livePath = DISPLAY01_ROOT + role.ownerPath.slice("/fx_dis_par_so2022_03".length);
      display01Need(pathInfo(ctx,tr).path === livePath && pathInfo(ctx,sourceTr).path === role.ownerPath &&
        activeGo(ctx,tr), "pinned role or authored prefab sibling path differs");
      var ps = display01Single(ctx, tr, psClass, DISPLAY01_PS);
      var renderer = display01Single(ctx, tr, rendererClass, DISPLAY01_PSR);
      var sourceRenderer = display01Single(ctx, sourceTr, rendererClass, DISPLAY01_PSR);
      var go = inv(ctx, "UnityEngine.Component", "get_gameObject", tr);
      display01Need(alive(go) && inv(ctx, DISPLAY01_GO, "get_layer", go) === role.layer &&
        inv(ctx, DISPLAY01_RENDERER, "get_enabled", renderer) === true,
        "particle renderer layer or activation differs");
      display01Native(renderer);
      var sourceOwnerId = goIid(ctx, sourceTr), rendererId = iid(renderer);
      display01Need(display01IID(sourceOwnerId) && display01IID(iid(ps)) &&
        !sourceOwnerIds.has(sourceOwnerId) && !renderIds.has(rendererId) &&
        iid(sourceRenderer) !== rendererId, "duplicate or aliased particle owner");
      sourceOwnerIds.add(sourceOwnerId);
      renderIds.add(rendererId);
      var sourceSlots = display01Materials(ctx, sourceRenderer, role), slots = display01Materials(ctx, renderer, role);
      display01Need(slots[0].instanceId === slots[1].instanceId && slots.every(function (slot, index) {
        return sourceSlots[index].instanceId === slot.instanceId && sourceSlots[index].shaderInstanceId === slot.shaderInstanceId;
      }), "runtime shared Material does not match both original prefab slot referents");
      shaderIds.add(slots[0].shaderInstanceId);
      var previousMaterial = materialIds.get(role.materialPathId);
      display01Need(previousMaterial === undefined || previousMaterial === slots[0].instanceId,
        "source Material identity is inconsistent across siblings");
      materialIds.set(role.materialPathId, slots[0].instanceId);
      return Object.assign({}, role, {anchorKey:cue.anchorKey, origin:"external-original-observation",
        loadEpoch:options.loadEpoch, sessionId:options.sessionId, observationId:options.observationId, cloneGeneration:cloneGeneration,
        liveOwnerPath:livePath, gameObjectInstanceId:iid(go), particleSystemInstanceId:iid(ps), rendererInstanceId:rendererId,
        authoredPrefabRendererInstanceId:iid(sourceRenderer), materials:slots,
        liveSharedMaterialMatchesAuthoredPrefab:true,
        rendererVisible:inv(ctx, DISPLAY01_RENDERER, "get_isVisible", renderer) === true,
        sortingOrder:inv(ctx, DISPLAY01_RENDERER, "get_sortingOrder", renderer)});
    });
    display01Need(shaderIds.size === 1,"the original rendering roles do not share one native Shader identity");
    display01Need(materialIds.size === 3 && new Set(materialIds.values()).size === 3,
      "the original three source Materials do not resolve to distinct live objects");
    display01Need(ctx.errors.length === 0,"managed lookup failed at " + ctx.errors.slice(0,3).map(function (row) {
      return String(row.at).replace(/[^a-z0-9_.:]/gi, "").slice(0,55);
    }).join(", "));
    display01Need(!ctx.pastHard(),"role discovery exceeded its bounded UnityMain time");
    display01Need(frame === inv(ctx, "UnityEngine.Time", "get_frameCount", null),"source snapshot crossed a managed frame");
    display01Need(time === inv(ctx, DISPLAY01_PD, "get_time", director),"Director clock changed within the source snapshot");
    var owner = {role:"Camera1", loadEpoch:options.loadEpoch, mainThreadId:tid,
      camera:display01Native(camera.object), cameraInstanceId:camera.iid,
      managedSynchronizer:sync.handle.toString(), managedDirector:director.handle.toString(),
      nativeDirector:display01Native(director), directorInstanceId:iid(director)};
    var source = {origin:"external-original-observation", platform:"android",
      chartId:DISPLAY01.chartId, unitySha256:options.unitySha256, timelineSHA256:options.timelineSHA256,
      stageModelSHA256:options.stageModelSHA256, stageEffectSHA256:options.stageEffectSHA256,
      loadEpoch:options.loadEpoch, sessionId:options.sessionId, cameraOwnerPath:DISPLAY01_CAMERA, cameraInstanceId:camera.iid};
    var publicSnapshot = {schema:"unity-camera-order-display01-discovery/1", source:source, eventId:cue.eventId,
      anchorKey:cue.anchorKey, clipOrdinal:cue.clipOrdinal, clipAssetInstanceId:iid(clip.asset),
      authoredPrefabInstanceId:iid(clip.prefab), liveCloneGameObjectInstanceId:liveRootID, cloneGeneration:cloneGeneration,
      director:{asset:"so2022_expert", path:DISPLAY01_DIRECTOR, instanceId:iid(director)}, cameraRoleSource:camera.roleSource,
      discoveryClock:{frameCount:frame, directorTime:time, sameSubmission:false}, observedRoles:roles,
      proof:{callerSourcePinsChecked:true, nativeSerializedPathIdsAvailable:false, sharedMaterialsMatchedLivePrefabSlots:true}};
    if (onOwner) onOwner(Object.freeze(owner), publicSnapshot);
    return publicSnapshot;
  }
  function display01Discover(options, onOwner) {
    requireReady();
    var accepted = Object.freeze(Object.assign({}, options));
    var cue = display01Options(accepted);
    return H.onMain(function () { return display01Observe(accepted, cue, onOwner); });
  }
  globalThis.QA_MVDUMP_DISPLAY01_DISCOVERY = Object.freeze({withOwner:display01Discover});
  rpc.exports.mvruntimeorderdiscover = function (options) { return display01Discover(options); };
