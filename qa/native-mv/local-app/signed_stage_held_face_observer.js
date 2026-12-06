  // Read the actual authored main camera while normal Stage playback is paused.
  var heldFaceHook = null, heldFaceFrames = [];
  var heldBeamCullHook = null, heldBeamRestore = null;
  var heldFurRenderer = null;

  function heldStageBeams(ctx) {
    var go = "UnityEngine.GameObject", tr = "UnityEngine.Transform", renderer = "UnityEngine.Renderer";
    var root = refValue(inv(ctx, go, "Find", null, [Il2Cpp.string("ElichikaStageRig")]));
    if (!alive(root)) throw new Error("FLARE_STAGE_RIG_MISSING");
    var beams = ["002", "004"].map(function (slot) {
      var path = "bml_axisNode/hokoten_root/stage_master/locate_ef_laserbeam_" + slot + "/BeamMesh";
      var node = refValue(inv(ctx, tr, "Find", trOf(ctx, root), [Il2Cpp.string(path)]));
      if (!alive(node)) throw new Error("FLARE_BEAM_NODE_MISSING");
      var draws = componentsOf(ctx, node, H.findClass(renderer, true), 2).filter(alive);
      if (draws.length !== 1) throw new Error("FLARE_BEAM_DRAW_AMBIGUOUS");
      return {slot:Number(slot), renderer:draws[0]};
    });
    function stockEffect(name) {
      var parent = resolvePath(ctx, "/EntryPoint/Live/Stages/MainStage/Effect"), node = null;
      if (alive(parent)) {
        var children = Math.min(inv(ctx, tr, "get_childCount", parent), 48);
        for (var index = 0; index < children; index++) {
          var candidate = refValue(inv(ctx, tr, "GetChild", parent, [index]));
          if (alive(candidate) && stripName(nameOf(ctx, candidate)) === name) { node = candidate; break; }
        }
      }
      var draws = alive(node) ? componentsInChildren(ctx, node, H.findClass(renderer, true), 24) : [];
      if (draws.total > 24) throw new Error("FLARE_STOCK_EFFECT_DRAW_LIMIT");
      return {present:alive(node), active:alive(node) && activeGo(ctx, node), draws:draws.filter(alive).map(function (draw) {
        return {renderer:draw, node:pathInfo(ctx, draw).path};
      })};
    }
    return {root:root, beams:beams, overlay:stockEffect("fx_ove_so2035_01"), stockStage:stockEffect("fx_stg_so2035_02")};
  }

  function heldFlareMaterial(ctx, slot) {
    var material = "UnityEngine.Material", summary = materialSummary(ctx, slot), props = {};
    ["_TintColor", "_Color", "_EmissiveColor", "_SrcBlend", "_DstBlend", "_BlendSrc", "_BlendDst"].forEach(function (name, index) {
      var prop = propertyId(ctx, name);
      if (!inv(ctx, material, "HasProperty", slot, [prop])) return;
      var v = inv(ctx, material, index < 3 ? "GetColor" : "GetFloat", slot, [prop]);
      props[name] = index < 3 ? raw(ctx, v, 4, "flare.color", 8) : num(ctx, v, "flare.blend", 8);
    });
    return {materialAsset:summary.name, shader:summary.shader, queue:summary.renderQueue, properties:props};
  }

  function heldFlareInventory(ctx, scope) {
    var renderer = "UnityEngine.Renderer", draws = [], seen = {}, scanned = 0, truncated = false;
    var stages = resolvePath(ctx, "/EntryPoint/Live/Stages");
    [scope.root, stages].filter(alive).forEach(function (root) {
      var itemsInRoot = componentsInChildren(ctx, root, H.findClass(renderer, true), 220);
      if (itemsInRoot.total > 220) truncated = true;
      itemsInRoot.filter(alive).forEach(function (draw) {
        var id = iid(draw);
        if (seen[id]) return;
        seen[id] = true;
        scanned++;
        if (!inv(ctx, renderer, "get_enabled", draw) || !inv(ctx, renderer, "get_isVisible", draw) || !activeGo(ctx, draw)) return;
        var slots = items(inv(ctx, renderer, "get_sharedMaterials", draw), 16).filter(alive);
        var effects = slots.filter(function (slot) {
          var mat = materialSummary(ctx, slot);
          return mat.renderQueue >= 2500 || /glow|flare|flash|beam|laser|shaft|additive/i.test(mat.name + "/" + mat.shader);
        });
        if (!effects.length) return;
        if (draws.length >= 64) { truncated = true; return; }
        draws.push({node:pathInfo(ctx, draw).path, id:id, materials:effects.map(function (slot) {
          return heldFlareMaterial(ctx, slot);
        })});
      });
    });
    return {scanned:scanned, truncated:truncated, visible:draws};
  }

  function heldBeamState(ctx, entry) {
    var renderer = "UnityEngine.Renderer";
    return {slot:entry.slot, node:entry.node, id:iid(entry.renderer), enabled:inv(ctx, renderer, "get_enabled", entry.renderer),
      visible:inv(ctx, renderer, "get_isVisible", entry.renderer), active:activeGo(ctx, entry.renderer),
      material:items(inv(ctx, renderer, "get_sharedMaterials", entry.renderer), 1).filter(alive).map(function (slot) {
        return heldFlareMaterial(ctx, slot);
      })};
  }

  function heldDonorEffects(ctx) {
    var transform = "UnityEngine.Transform", renderer = "UnityEngine.Renderer", particle = "UnityEngine.ParticleSystem";
    var stage = resolvePath(ctx, "/EntryPoint/Live/Stages/MainStage");
    var root = alive(stage) ? resolvePath(ctx, "/EntryPoint/Live/Stages/MainStage/Effect") : null;
    var rig = refValue(inv(ctx, "UnityEngine.GameObject", "Find", null, [Il2Cpp.string("ElichikaStageRig")]));
    function components(node, name, limit) {
      if (!alive(node)) return [];
      var klass = H.findClass(name, true);
      if (!klass) throw new Error("HELD_EFFECT_COMPONENT_UNAVAILABLE:" + name);
      var result = componentsInChildren(ctx, node, klass, limit);
      if (result.total > limit) throw new Error("HELD_EFFECT_COMPONENT_LIMIT:" + name);
      return result.filter(alive);
    }
    function state(object) {
      return {path:pathInfo(ctx, object).path, active:activeGo(ctx, object)};
    }
    var donors = [];
    var nodes = components(root, transform, 800);
    nodes.forEach(function (object) {
      var name = stripName(nameOf(ctx, object));
      if (/^(Cloud|soft_fog|fx_.+so2035.*|dis_01)$/i.test(name)) donors.push(state(object));
    });
    var draws = components(root, renderer, 320).map(function (draw) {
      var value = state(draw);
      value.enabled = inv(ctx, renderer, "get_enabled", draw) === true;
      value.visible = inv(ctx, renderer, "get_isVisible", draw) === true;
      value.materials = items(inv(ctx, renderer, "get_sharedMaterials", draw), 12).filter(alive).map(function (slot) {
        var mat = materialSummary(ctx, slot);
        return {name:mat.name, shader:mat.shader, queue:mat.renderQueue};
      });
      return value;
    });
    var particles = components(root, particle, 240).map(function (system) {
      var value = state(system);
      // The GL client may strip some individual ParticleSystem readbacks.
      ["isPlaying", "isEmitting", "isPaused", "particleCount"].forEach(function (property) {
        try { value[property] = H.call(system, "get_" + property); }
        catch (_) { value[property] = null; }
      });
      return value;
    });
    var markerParent = "bml_axisNode/hokoten_root/stage_master";
    var markers = [markerParent, markerParent + "/locate_ef_laserbeam_002/BeamMesh",
      markerParent + "/locate_ef_laserbeam_004/BeamMesh"].map(function (path) {
      if (!alive(rig)) return {path:path, present:false};
      var marker = refValue(inv(ctx, transform, "Find", trOf(ctx, rig), [Il2Cpp.string(path)]));
      return {path:path, present:alive(marker), active:alive(marker) && activeGo(ctx, marker)};
    });
    var nativeScripts = {effect:0, ambient:0, ambientLinked:false};
    if (alive(root)) {
      var namespace = "LLAS.Scene.Live.Components.";
      var effect = components(root, namespace + "LiveCoreStageEffect", 4);
      var ambient = components(root, namespace + "LiveCoreStageAmbient", 4);
      nativeScripts.effect = effect.length;
      nativeScripts.ambient = ambient.length;
      var link = effect.length === 1 ? fv(effect[0], "ambient") : null;
      nativeScripts.ambientLinked = alive(link) && ambient.length === 1 && iid(link) === iid(ambient[0]);
    }
    var sourceBeams = [];
    if (alive(rig)) {
      try {
        sourceBeams = heldStageBeams(ctx).beams.map(function (beam) { return heldBeamState(ctx, beam); });
      } catch (_) {}
    }
    return {stage:alive(stage) ? state(stage) : null, root:alive(root) ? state(root) : null,
      rig:alive(rig) ? state(rig) : null, markers:markers, transforms:nodes.length,
      namedDonorNodes:donors, draws:draws, particles:particles, nativeScripts:nativeScripts, sourceBeams:sourceBeams};
  }

  function heldLipCurve(clip, field) {
    var curve = fv(clip, field);
    if (!isObj(curve)) return null;
    var keys = items(H.call(curve, "get_keys"), 8);
    if (keys.total > 8) throw new Error("HELD_LIP_CURVE_LIMIT");
    return keys.map(function (key) {
      return ["m_Time", "m_Value", "m_InTangent", "m_OutTangent", "m_WeightedMode"].map(function (name) {
        var n = key.field(name).value;
        if (typeof n !== "number" || !isFinite(n)) throw new Error("HELD_LIP_KEY_INVALID");
        return n;
      });
    });
  }

  function heldLipEnvelope(clip, seconds) {
    var answer = {easeIn:fv(clip, "m_EaseInDuration"), easeOut:fv(clip, "m_EaseOutDuration"),
      blendIn:fv(clip, "m_BlendInDuration"), blendOut:fv(clip, "m_BlendOutDuration")};
    try {
      answer.curveIn = heldLipCurve(clip, "m_MixInCurve");
      answer.curveOut = heldLipCurve(clip, "m_MixOutCurve");
    } catch (_) { answer.curveReadFailed = true; }
    try {
      answer.mixInDuration = H.call(clip, "get_mixInDuration");
      answer.mixOutDuration = H.call(clip, "get_mixOutDuration");
      answer.mixIn = H.call(clip, "EvaluateMixIn", [seconds]);
      answer.mixOut = H.call(clip, "EvaluateMixOut", [seconds]);
    } catch (_) { answer.mixReadFailed = true; }
    return answer;
  }

  function heldLipCue(ctx, director, seconds) {
    var asset = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_playableAsset", director, []);
    if (!alive(asset) || H.fullType(asset) !== "UnityEngine.Timeline.TimelineAsset")
      throw new Error("HELD_LIP_TIMELINE_MISSING");
    var trackClass = "LLAS.Components.Timeline.MemberLipSyncTrack";
    var clipClass = "LLAS.Components.Timeline.MemberLipSyncClip";
    var lanes = timelineTracks(asset).filter(function (row) {
      return alive(row.track) && H.fullType(row.track) === trackClass
        && fv(row.track, "isRinaFacial") === false && fv(row.track, "m_Muted") === false;
    });
    if (lanes.length !== 1) throw new Error("HELD_LIP_TRACK_AMBIGUOUS");
    var track = lanes[0].track;
    var clips = listItems(fv(track, "m_Clips"), 1024);
    if (!clips.length || clips.total > 1024) throw new Error("HELD_LIP_CLIPS_UNAVAILABLE");
    var active = [];
    clips.forEach(function (clip) {
      var start = fv(clip, "m_Start"), duration = fv(clip, "m_Duration");
      // Authored touches can differ by an ULP in double-precision sums. Label the right-hand clip at the shared edge.
      var membershipTime = seconds + 0.0000001;
      if (typeof start !== "number" || typeof duration !== "number" || membershipTime < start || membershipTime >= start + duration) return;
      var playable = fv(clip, "m_Asset");
      if (!alive(playable) || H.fullType(playable) !== clipClass) throw new Error("HELD_LIP_PLAYABLE_MISMATCH");
      var index = numberField(playable, ["index"]), weight = numberField(playable, ["weight"]);
      if (!Number.isInteger(index) || typeof weight !== "number" || weight < 0 || weight > 1)
        throw new Error("HELD_LIP_PLAYABLE_FIELDS_INVALID");
      if (weight > 0) active.push({start:start, duration:duration, index:index, weight:weight,
        envelope:heldLipEnvelope(clip, seconds)});
    });
    if (active.length !== 1) throw new Error("HELD_LIP_CUE_AMBIGUOUS");
    return {trackInstanceId:iid(track), timelineInstanceId:iid(asset), clipCount:clips.length,
      trackEnabled:fv(track, "m_Muted") === false, active:active[0]};
  }

  function heldFaceClock(ctx, directors, music) {
    var clock = readClockEnd(ctx, directors);
    var state = g(ctx, "UnityEngine.Playables.PlayableDirector", "get_state", directors.main.object, en("PlayState"));
    return {seconds:clock.directorTime, frame:clock.frameCount, playState:state && state.v,
      audioMs:H.call(music, "get_MusicPlayingTime"), audioPaused:H.call(music, "get_IsPausedMusic") === true};
  }

  function heldPropLighting(ctx, member, camera) {
    var root = resolvePath(ctx, member.root);
    if (!alive(root)) return [];
    var renderer = "UnityEngine.Renderer", material = "UnityEngine.Material";
    var draws = componentsInChildren(ctx, root, H.findClass(renderer, true), 48);
    if (draws.total > 48) return [];
    var mask = g(ctx, "UnityEngine.Camera", "get_cullingMask", camera, enumInt);
    function textureOf(slot, name) {
      var property = propertyId(ctx, name);
      if (!inv(ctx, material, "HasProperty", slot, [property])) return null;
      var texture = refValue(inv(ctx, material, "GetTexture", slot, [property]));
      return alive(texture) ? {textureAsset:nameOf(ctx, texture),
        width:inv(ctx, "UnityEngine.Texture", "get_width", texture),
        height:inv(ctx, "UnityEngine.Texture", "get_height", texture)} : null;
    }
    var found = [];
    draws.filter(alive).forEach(function (draw) {
      items(inv(ctx, renderer, "get_sharedMaterials", draw), 16).filter(alive).forEach(function (slot) {
        var label = stripName(nameOf(ctx, slot));
        if (!['nicomic_mt', 'nicomic_fur_mt'].includes(label)) return;
        var shader = refValue(inv(ctx, material, "get_shader", slot));
        var colors = {};
        ["_TintColor", "_AmbientColor", "_RimlightColor"].forEach(function (name) {
          var prop = propertyId(ctx, name);
          if (inv(ctx, material, "HasProperty", slot, [prop]))
            colors[name] = raw(ctx, inv(ctx, material, "GetColor", slot, [prop]), 4, "heldProp." + name, 8);
        });
        var rim = propertyId(ctx, "_RimglightIntensity"), cull = propertyId(ctx, "_CullMode");
        var mesh = null, skin = "UnityEngine.SkinnedMeshRenderer", filter = "UnityEngine.MeshFilter";
        if (isA(draw, H.findClass(skin, true))) mesh = refValue(inv(ctx, skin, "get_sharedMesh", draw));
        else {
          var component = refValue(g(ctx, "UnityEngine.Component", "GetComponent", draw, null,
            [H.findClass(filter, true).type.object]));
          if (alive(component)) mesh = refValue(inv(ctx, filter, "get_sharedMesh", component));
        }
        var node = refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", draw));
        var layer = g(ctx, "UnityEngine.GameObject", "get_layer", node, enumInt);
        var bone = null;
        function matrix(source, method) {
          try { return raw(ctx, H.call(source, method), 16, "heldProp." + method, 9); } catch (_) { return null; }
        }
        try { bone = refValue(H.call(draw, "get_rootBone")); } catch (_) {}
        found.push({materialAsset:label, materialId:iid(slot), rendererId:iid(draw),
          rendererAsset:stripName(nameOf(ctx, draw)), underHandProp:pathInfo(ctx, draw).segments.includes("ElichikaHandProp"),
          active:activeGo(ctx, draw), enabled:inv(ctx, renderer, "get_enabled", draw) === true,
          visible:inv(ctx, renderer, "get_isVisible", draw) === true,
          layer:layer, includedInMainCamera:Number.isInteger(layer) && Number.isInteger(mask) && (mask & (1 << layer)) !== 0,
          shader:alive(shader) ? nameOf(ctx, shader) : null,
          shaderSupported:alive(shader) && H.call(shader, "get_isSupported") === true,
          queue:inv(ctx, material, "get_renderQueue", slot), tint:colors._TintColor || null,
          ambient:colors._AmbientColor || null, rimColor:colors._RimlightColor || null,
          rimIntensity:inv(ctx, material, "HasProperty", slot, [rim]) ?
            num(ctx, inv(ctx, material, "GetFloat", slot, [rim]), "heldProp.rim", 8) : null,
          cullMode:inv(ctx, material, "HasProperty", slot, [cull]) ?
            num(ctx, inv(ctx, material, "GetFloat", slot, [cull]), "heldProp.cull", 8) : null,
          bounds:g(ctx, renderer, "get_bounds", draw, function (v) { return raw(ctx, v, 6, "heldProp.bounds", 9); }),
          localToWorld:matrix(draw, "get_localToWorldMatrix"), worldToLocal:matrix(draw, "get_worldToLocalMatrix"),
          rootBoneToWorld:alive(bone) ? matrix(bone, "get_localToWorldMatrix") : null,
          vertexCount:alive(mesh) ? num(ctx, H.call(mesh, "get_vertexCount"), "heldProp.vertices") : null,
          texture:textureOf(slot, "_MainTex"), furNoise:textureOf(slot, "_RimlightTex")});
      });
    });
    return found;
  }

  function heldFurDraw(ctx, member) {
    var root = resolvePath(ctx, member.root);
    var kind = "UnityEngine.SkinnedMeshRenderer";
    var renderers = componentsInChildren(ctx, root, H.findClass(kind, true), 48);
    var matches = renderers.filter(function (draw) {
      return alive(draw) && activeGo(ctx, draw)
        && stripName(nameOf(ctx, draw)) === "nicomic_fur_mt_Bone1"
        && pathInfo(ctx, draw).segments.includes("ElichikaHandProp");
    });
    if (renderers.total > 48 || matches.length !== 1 || H.call(matches[0], "get_enabled") !== true)
      throw new Error("HELD_FUR_RENDERER_UNAVAILABLE");
    return matches[0];
  }

  function heldFurChannels(ctx, renderer) {
    var mesh = refValue(g(ctx, "UnityEngine.SkinnedMeshRenderer", "get_sharedMesh", renderer));
    if (!alive(mesh)) return null;
    var size = num(ctx, H.call(mesh, "get_vertexCount"), "heldFur.vertices");
    if (size !== 9471) return null;
    var readable = null;
    try { readable = H.call(mesh, "get_isReadable") === true; } catch (_) {}
    var source = {meshReadable:readable, count:size, verticesPerShell:231};
    if (readable === false) return source;
    function sample(getter, decode) {
      try {
        var data = H.call(mesh, getter);
        var length = Number(data.length);
        if (length !== size) return {length:length};
        var shells = [];
        for (var shell = 0; shell < 41; shell++) {
          var first = shell * 231;
          shells.push([decode(data.get(first)), decode(data.get(first + 115))]);
        }
        return {length:length, samples:shells};
      } catch (_) { return null; }
    }
    source.colorAlpha8 = sample("get_colors32", function (value) { return value.handle.add(3).readU8(); });
    var uv = function (value) { return raw(ctx, value, 2, "heldFur.uv", 9); };
    source.uv0 = sample("get_uv", uv);
    source.uv2 = sample("get_uv2", uv);
    source.baseVertexIndices = [0, 16, 40, 80, 110, 140, 180, 220];
    function geometry(getter) {
      try {
        var data = H.call(mesh, getter);
        if (Number(data.length) !== size) return null;
        return source.baseVertexIndices.map(function (index) {
          return raw(ctx, data.get(index), 3, "heldFur.geometry", 9);
        });
      } catch (_) { return null; }
    }
    source.basePositions = geometry("get_vertices");
    source.baseNormals = geometry("get_normals");
    return source;
  }

  function heldMemberSpots(ctx) {
    var result = [];
    ["MemberSpotLightShaft", "LiveCoreMemberSpotlightArea"].forEach(function (name, kind) {
      instances(ctx, cls(ctx, name), 16).forEach(function (spot) {
        if (!activeGo(ctx, spot)) return;
        var cached = fieldAny(spot, ["cachedColor", "<CachedColor>k__BackingField"]);
        result.push({shaft:kind === 0, enabled:g(ctx, "UnityEngine.Behaviour", "get_enabled", spot, bool),
          drawIndex:numberField(spot, ["currentDrawIndex", "<CurrentDrawIndex>k__BackingField"]),
          color:cached ? raw(ctx, cached.value, 4, "heldFace.spotColor", 7) : null});
      });
    });
    return result;
  }

  rpc.exports.stageheldarm = function (targetSeconds, wantSuit, wantShader, flareMode, probeFur, probeGaze) {
    requireReady();
    if (!Number.isFinite(targetSeconds) || targetSeconds < 0 || targetSeconds > 110.7)
      throw new Error("HELD_FACE_INVALID_TIME");
    return H.onMain(function () {
      if (heldFaceHook) throw new Error("HELD_FACE_ALREADY_ARMED");
      var ctx = new Ctx("frame", {budget:{soft:450,hard:1000}});
      var directors = readDirectors(ctx);
      var live = liveDirectors(ctx).filter(function (candidate) {
        var field = fieldAny(candidate, ["<TimelineDirector>k__BackingField", "timelineDirector", "playableDirector", "director"]);
        return directors.main && field && alive(field.value) && iid(field.value) === iid(directors.main.object);
      });
      if (live.length !== 1) throw new Error("HELD_FACE_DIRECTOR_MISSING");
      var music = musicMachine(ctx), manager = H.call(live[0], "get_CameraManager");
      var camera = H.call(H.call(manager, "get_MainCamera"), "get_Camera");
      if (!alive(camera) || !music) throw new Error("HELD_FACE_CAMERA_OR_AUDIO_MISSING");
      var before = heldFaceClock(ctx, directors, music);
      if (before.playState !== 0 || !before.audioPaused || Math.abs(before.seconds - targetSeconds) > .006
          || Math.abs(before.audioMs - 1000 * targetSeconds) > 36)
        throw new Error("HELD_FACE_TRANSPORT_NOT_PAUSED");
      var members = memberList(ctx);
      if (members.length !== 1 || members[0].memberId !== 9 || members[0].suitId !== wantSuit)
        throw new Error("HELD_FACE_COSTUME_MISMATCH");
      var actor = locateActorLighting(ctx, members[0], [wantShader]);
      if (!actor) throw new Error("HELD_FACE_MATERIAL_MISSING");
      var head = actor.draws.find(function (draw) {
        return draw.part === "Head" && /^(?:Face|CombineFace)$/i.test(stripName(nameOf(ctx, draw.renderer)));
      });
      if (!head) throw new Error("HELD_FACE_RENDERER_MISSING");
      var eyeBones = null;
      if (probeGaze) {
        try { eyeBones = heldEyeBones(ctx, members[0], head.renderer); } catch (_) {}
      }

      // Like .5's stock-camera refresh, wake only camera drawing. Do not
      // resume the PlayableDirector, music, or write any camera pose.
      var woke = H.call(manager, "get_IsPause") === true;
      if (woke) H.call(manager, "Resume");
      var after = heldFaceClock(ctx, directors, music);
      if (H.call(manager, "get_IsPause") || after.playState !== 0 || !after.audioPaused
          || after.seconds !== before.seconds || after.audioMs !== before.audioMs)
        throw new Error("HELD_FACE_CAMERA_WAKE_MOVED_CLOCK");

      var tid = Process.getCurrentThreadId(), previousFrame = before.frame, fixed = null;
      var callback = H.findClass("UnityEngine.Camera", true).method("FireOnPostRender", 1);
      if (!callback.isStatic || callback.parameters[0].type.name !== "UnityEngine.Camera" || callback.virtualAddress.isNull())
        throw new Error("HELD_FACE_RENDER_CALLBACK_MISSING");
      var fur = probeFur ? heldFurDraw(ctx, members[0]) : null, furChannels = null;
      if (fur) {
        heldFurRenderer = fur;
        try { furChannels = heldFurChannels(ctx, fur); } catch (_) {}
      }
      var inspectDonorEffects = flareMode === "donor-effects";
      var flare = flareMode && !inspectDonorEffects ? heldStageBeams(ctx) : null, hidden = [];
      if (flareMode === "hidden" || flareMode === "overlay-hidden") {
        var hideDraws = flareMode === "hidden" ? flare.beams : flare.overlay.draws;
        var precull = H.findClass("UnityEngine.Camera", true).method("FireOnPreCull", 1);
        if (!precull.isStatic || precull.parameters[0].type.name !== "UnityEngine.Camera" || precull.virtualAddress.isNull())
          throw new Error("FLARE_MAIN_CAMERA_PRE_CULL_MISSING");
        heldBeamRestore = function () {
          hidden.splice(0).forEach(function (beam) {
            if (alive(beam.renderer)) H.call(beam.renderer, "set_enabled", [true]);
          });
        };
        heldBeamCullHook = Interceptor.attach(precull.virtualAddress, {onEnter:function (args) {
          if (this.threadId !== tid || !args[0].equals(camera.handle)) return;
          heldBeamRestore();
          hideDraws.forEach(function (beam) {
            if (alive(beam.renderer) && H.call(beam.renderer, "get_enabled") === true) {
              hidden.push(beam);
              H.call(beam.renderer, "set_enabled", [false]);
            }
          });
        }});
      }
      heldFaceFrames = [];
      heldFaceHook = Interceptor.attach(callback.virtualAddress, {
        onEnter: function (args) {
          this.matches = this.threadId === tid && args[0].equals(camera.handle);
        },
        onLeave: function () {
          if (!this.matches) return;
          try {
            var read = new Ctx("frame", {budget:{soft:450,hard:1000}});
            var clock = heldFaceClock(read, directors, music);
            if (clock.frame <= previousFrame) return;
            previousFrame = clock.frame;
            var cameraState = readDirectionalCamera(read, camera);
            if (!fixed) {
              var renderer = head.renderer;
              var mesh = refValue(g(read, "UnityEngine.SkinnedMeshRenderer", "get_sharedMesh", renderer));
              var all = alive(mesh) ? shapeNames(read, mesh) : {names:[],count:0};
              var shape = all.names.map(function (name, index) {
                return g(read,"UnityEngine.SkinnedMeshRenderer","GetBlendShapeWeight",renderer,
                  function (v) { return num(read, v, "heldFace.weight", 7); }, [index]);
              });
              var spots = null;
              try { spots = heldMemberSpots(read); } catch (_) {}
              var props = [], propReadIssue = null;
              try { props = heldPropLighting(read, members[0], camera); }
              catch (error) { propReadIssue = String(error).slice(0, 160); }
              fixed = {actorLighting:readActorLighting(read, actor), memberSpots:spots, props:props, propReadIssue:propReadIssue,
                face:{bounds:g(read,"UnityEngine.Renderer","get_bounds",renderer,function (v) {
                    return raw(read, v, 6, "heldFace.bounds", 9);
                  }), weights:shape, weightCount:all.count}};
              if (flareMode === "lip-calibrated") {
                try { fixed.face.cue = heldLipCue(read, directors.main.object, clock.seconds); }
                catch (error) { fixed.face.witnessFailed = true; }
              }
              if (probeGaze) {
                try { fixed.gaze = heldGazeCue(read, directors.main.object, clock.seconds); }
                catch (_) { fixed.gaze = {witnessFailed:true}; }
              }
              if (inspectDonorEffects) {
                var effects = new Ctx("full", {budget:{soft:3000,hard:6000}});
                try { fixed.donorEffects = heldDonorEffects(effects); }
                catch (error) { fixed.donorEffects = {error:String(error).slice(0,160)}; }
              }
              if (flare && (flareMode === "baseline" || flareMode === "lip-calibrated")) {
                var scan = new Ctx("full", {budget:{soft:2000,hard:4000}});
                try { fixed.flareInventory = heldFlareInventory(scan, flare); }
                catch (error) { fixed.flareInventory = {error:String(error).slice(0,160)}; }
                try {
                  var core = liveCoreCameras(scan)[0];
                  fixed.flarePost = core ? postProcessValues(scan, core.object) : null;
                } catch (error) { fixed.flarePost = {error:String(error).slice(0,160)}; }
              }
            }
            var row = {clock:clock, camera:cameraState, actorLighting:fixed.actorLighting,
              face:fixed.face, memberSpots:fixed.memberSpots, props:fixed.props, propReadIssue:fixed.propReadIssue,
              cameraPaused:H.call(manager,"get_IsPause") === true};
            if (probeGaze) {
              row.gaze = fixed.gaze;
              try { row.eyePose = eyeBones ? heldEyePose(read, eyeBones) : {}; } catch (_) { row.eyePose = {}; }
            }
            if (inspectDonorEffects) row.donorEffects = fixed.donorEffects;
            if (alive(fur)) row.heldFur = {rendererId:iid(fur),
              enabled:H.call(fur, "get_enabled") === true, visible:H.call(fur, "get_isVisible") === true};
            if (flare) {
              function effectRows(effect) {
                return {present:effect.present, active:effect.active, draws:effect.draws.map(function (draw) {
                  return heldBeamState(read, draw);
                })};
              }
              row.flare = {beams:flare.beams.map(function (beam) { return heldBeamState(read, beam); }),
                overlay:effectRows(flare.overlay), stockStage:effectRows(flare.stockStage),
                hiddenForDraw:hidden.map(function (beam) { return beam.slot; }),
                hiddenRenderers:hidden.map(function (draw) { return iid(draw.renderer); }),
                inventory:fixed.flareInventory, post:fixed.flarePost};
            }
            heldFaceFrames.push(row);
            if (heldFaceFrames.length > 6) heldFaceFrames.shift();
          } catch (error) {
            heldFaceFrames.push({errorCode:1});
            if (heldFaceFrames.length > 6) heldFaceFrames.shift();
          } finally {
            if (heldBeamRestore) heldBeamRestore();
          }
        }
      });
      return {before:before, after:after, wokeCamera:woke, furChannels:furChannels,
        actorIdentity:{memberId:members[0].memberId,suitId:members[0].suitId}};
    });
  };

  rpc.exports.stageheldread = function () { return heldFaceFrames.slice(); };
  rpc.exports.stageheldfurvisibility = function (enabled) {
    return H.onMain(function () {
      var draw = heldFurRenderer;
      if (!heldFaceHook || !alive(draw) || typeof enabled !== "boolean")
        throw new Error("HELD_FUR_VISIBILITY_UNAVAILABLE");
      H.call(draw, "set_enabled", [enabled]);
      if (H.call(draw, "get_enabled") !== enabled)
        throw new Error("HELD_FUR_VISIBILITY_WRITE_UNCONFIRMED");
      return {rendererId:iid(draw), enabled:enabled};
    });
  };

  rpc.exports.stageheldfinish = function () {
    if (heldBeamCullHook) {
      heldBeamCullHook.detach();
      heldBeamCullHook = null;
    }
    var restore = heldBeamRestore;
    heldBeamRestore = null;
    var fur = heldFurRenderer;
    heldFurRenderer = null;
    if (heldFaceHook) {
      heldFaceHook.detach();
      heldFaceHook = null;
    }
    heldFaceFrames = [];
    return restore || fur ? H.onMain(function () {
      if (restore) restore();
      if (alive(fur) && H.call(fur, "get_enabled") !== true) H.call(fur, "set_enabled", [true]);
    }) : null;
  };
