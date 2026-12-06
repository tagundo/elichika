  // Inserted only in the private standalone QA observer copy.
  var registeredMachine = null, registeredNonce = null, registeredGeneration = 0;
  var registeredRibbonWeighted = false, registeredRibbonWeightReads = 0;
  var registeredStageProbe = null, registeredStageReads = 0, registeredAssetIdentity = null;
  var registeredStageClipPath = null, registeredGraphSearches = 0;
  var registeredRenderListener = null, registeredPendingRender = null, registeredLastRender = null;
  var registeredOpticalTracks = null;
  var registeredLegs = null, registeredLegSearches = 0;
  var registeredMicRoot = null, registeredMicSearches = 0;
  var registeredDisplayRoot = null, registeredDisplaySearches = 0;
  var registeredMallDraws = null;
  var registeredActorLighting = null;
  ALLOW["UnityEngine.Shader"].push("GetGlobalTexture");
  SIG["UnityEngine.Shader::GetGlobalTexture"] = INT;
  ALLOW["UnityEngine.RenderTexture"].push("get_depth", "IsCreated");
  ALLOW["UnityEngine.Mesh"].push("get_vertexCount");
  ALLOW["UnityEngine.Mesh"].push("get_subMeshCount", "GetIndexCount", "get_boneWeights");
  ALLOW["UnityEngine.SkinnedMeshRenderer"].push("get_bones");
  SIG["UnityEngine.Mesh::GetIndexCount"] = INT;
  ALLOW["UnityEngine.Transform"].push("InverseTransformPoint");
  SIG["UnityEngine.Transform::InverseTransformPoint"] = ["UnityEngine.Vector3"];
  ALLOW["UnityEngine.Playables.PlayableDirector"].push("GetGenericBinding");
  SIG["UnityEngine.Playables.PlayableDirector::GetGenericBinding"] = ["UnityEngine.Object"];
  ALLOW["UnityEngine.Shader"].forEach(function (name) { STATIC_METHODS["UnityEngine.Shader::" + name] = 1; });
  delete STATIC_CLASSES["UnityEngine.Shader"];
  ALLOW["UnityEngine.Shader"].push("get_isSupported");

  function registeredClock(ctx, result, playable, machine) {
    var state = H.call(H.findClass("DotUnder.State"), "get_Inst");
    var selected = H.call(state, "get_LiveMv");
    if (!isObj(selected)) return false;
    var nonce = String(H.call(selected, "get_UniqId"));
    if (!/^-?[1-9][0-9]*$/.test(nonce)) return false;
    if (registeredNonce !== nonce || !registeredMachine || !registeredMachine.equals(machine.handle)) {
      registeredNonce = nonce;
      registeredMachine = machine.handle;
      registeredGeneration += 1;
      registeredRibbonWeighted = false;
      registeredRibbonWeightReads = 0;
      registeredStageProbe = null;
      registeredStageReads = 0;
      registeredAssetIdentity = null;
      registeredStageClipPath = null;
      registeredGraphSearches = 0;
      registeredLastRender = null;
      registeredOpticalTracks = null;
      registeredLegs = null;
      registeredLegSearches = 0;
      registeredMicRoot = null;
      registeredMicSearches = 0;
      registeredDisplayRoot = null;
      registeredDisplaySearches = 0;
      registeredMallDraws = null;
      registeredActorLighting = null;
    }
    result.live = H.call(selected, "get_LiveMasterId");
    result.musicGeneration = registeredGeneration;
    result.director = iid(playable);
    result.musicFinished = H.call(machine, "get_IsFinishedMusic") === true;
    result.musicLengthMs = H.call(machine, "get_MusicLength");
    result.musicMs = H.call(machine, "get_MusicPlayingTime");
    result.musicPlaying = H.call(machine, "get_IsPlayingMusic") === true;
    result.musicPaused = H.call(machine, "get_IsPausedMusic") === true;
    result.seconds = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_time", playable);
    result.frame = inv(ctx, "UnityEngine.Time", "get_frameCount", null);
    return true;
  }

  function registeredGraphClocks(ctx, director) {
    var graph = H.call(director, "get_playableGraph");
    var count = H.call(graph, "GetRootPlayableCount");
    if (!Number.isInteger(count) || count < 1 || count > 8) return null;
    var playback = H.call(H.call(graph, "GetRootPlayable", [0]), "GetHandle");
    var proof = {rootCount: count, rootSeconds: H.call(playback, "GetTime"),
      rootPreviousSeconds: H.call(playback, "GetPreviousTime")};

    function handleAt(path) {
      var handle = H.call(H.call(graph, "GetRootPlayable", [path[0]]), "GetHandle");
      for (var index = 1; index < path.length; index++) {
        handle = H.call(H.call(handle, "GetInput", [path[index]]), "GetHandle");
      }
      return handle;
    }

    if (!registeredStageClipPath && registeredGraphSearches < 3) {
      registeredGraphSearches++;
      var started = Date.now(), visited = 0;
      try {
        var clipType = H.findClass("UnityEngine.Animations.AnimationClipPlayable");
        var queue = Array.from({length: count}, function (_, index) { return [index]; });
        while (queue.length && visited++ < 640 && Date.now() - started < 650) {
          var path = queue.pop(), handle = handleAt(path);
          if (!handle || H.call(handle, "IsValid") !== true) continue;
          var type = H.call(handle, "GetPlayableType"), full = H.call(type, "get_FullName");
          if (full && full.content === "UnityEngine.Animations.AnimationClipPlayable" &&
              clipType.valueTypeSize === handle.type.class.valueTypeSize) {
            var clip = H.call(new Il2Cpp.ValueType(handle.handle, clipType.type), "GetAnimationClip");
            if (alive(clip) && nameOf(ctx, clip) === "ElichikaStageTransforms") {
              registeredStageClipPath = path;
              break;
            }
          }
          if (path.length >= 16) continue;
          var children = H.call(handle, "GetInputCount");
          if (Number.isInteger(children) && 0 < children && children <= 256) {
            for (var child = children - 1; child >= 0; child--) queue.push(path.concat(child));
          }
        }
      } catch (_) {}
      proof.searchVisited = visited;
    }
    if (registeredStageClipPath) {
      var stageClip = handleAt(registeredStageClipPath);
      if (stageClip && H.call(stageClip, "IsValid") === true) {
        proof.stageClipSeconds = H.call(stageClip, "GetTime");
        proof.stageClipPreviousSeconds = H.call(stageClip, "GetPreviousTime");
      }
    }
    return proof;
  }

  function registeredCameraOptics(ctx, main, playableAsset) {
    var result = {};
    if (!registeredOpticalTracks) {
      var outputs = H.call(playableAsset, "get_outputTrackCount");
      if (Number.isInteger(outputs) && outputs > 0 && outputs <= 512) {
        var trackClass = H.findClass("UnityEngine.Timeline.TrackAsset", true);
        var census = {outputTracks: outputs, donorPostOutputs: 0, donorParticleOutputs: 0,
          donorDisplayPatternOutputs: 0, donorFlashOutputs: 0};
        for (var index = 0; index < outputs; index++) {
          var track = H.call(playableAsset, "GetOutputTrack", [index]);
          var names = [];
          for (var depth = 0; depth < 9 && alive(track) && isA(track, trackClass); depth++) {
            names.unshift(nameOf(ctx, track));
            track = H.call(track, "get_parent");
          }
          var stageIndex = names.indexOf("StageEffect");
          if (stageIndex < 0 || names[stageIndex + 1] !== "Expert") continue;
          var section = names[stageIndex + 2], child = names[stageIndex + 3];
          if (section === "Post") census.donorPostOutputs++;
          if (section === "Control" && child === "Particle") census.donorParticleOutputs++;
          if (section === "Display" && child === "dis_pattern_01") census.donorDisplayPatternOutputs++;
          if (section === "Flash Light") census.donorFlashOutputs++;
        }
        registeredOpticalTracks = census;
      }
    }
    if (registeredOpticalTracks) Object.assign(result, registeredOpticalTracks);
    try {
      var cameraPost = H.call(main, "get_PostProcess"), profile = fv(cameraPost, "profile");
      var dof = fv(profile, "depthOfField"), bloom = fv(profile, "bloom");
      if (alive(cameraPost) && isObj(profile)) {
        result.postComponentEnabled = fv(cameraPost, "enablePostEffect") === true;
        result.depthOfFieldEnabled = H.call(dof, "get_enabled") === true;
        result.bloomEnabled = H.call(bloom, "get_enabled") === true;
      }
      try {
        var lens = H.call(dof, "get_settings");
        result.focusDistance = lens.field("focusDistance").value;
        result.aperture = lens.field("aperture").value;
        result.focalLength = lens.field("focalLength").value;
        result.useCameraFov = lens.field("useCameraFov").value;
      } catch (_) {}
      try {
        var highlight = H.call(bloom, "get_settings").field("bloom").value;
        result.bloomIntensity = highlight.field("intensity").value;
        result.bloomThreshold = highlight.field("threshold").value;
      } catch (_) {}
    } catch (_) {}
    return result;
  }

  function registeredKnees(ctx, member) {
    var transform = "UnityEngine.Transform";
    if (!registeredLegs) {
      if (registeredLegSearches++ >= 3) return null;
      var body = H.call(member.object, "get_BodyParts");
      var hips = trOf(ctx, H.call(body, "get_LeftHand"));
      for (var depth = 0; depth < 18 && alive(hips) && nameOf(ctx, hips) !== "Hips"; depth++) {
        hips = refValue(inv(ctx, transform, "get_parent", hips));
      }
      if (!alive(hips) || nameOf(ctx, hips) !== "Hips") return null;
      var legs = ["Left", "Right"].map(function (side) {
        var thigh = side + "UpLeg", calf = thigh + "/" + side + "Leg";
        return [thigh, calf, calf + "/" + side + "Foot"].map(function (path) {
          return refValue(inv(ctx, transform, "Find", hips, [Il2Cpp.string(path)]));
        });
      });
      if (!legs.every(function (leg) { return leg.every(alive); })) return null;
      registeredLegs = legs;
    }
    var angles = registeredLegs.map(function (leg) {
      var points = leg.map(function (joint) {
        return raw(ctx, inv(ctx, transform, "get_position", joint), 3, "kneeProbe", 9);
      });
      if (!points.every(function (point) { return point && point.every(Number.isFinite); })) return null;
      var thigh = points[1].map(function (value, axis) { return value - points[0][axis]; });
      var calf = points[2].map(function (value, axis) { return value - points[1][axis]; });
      var length = Math.hypot.apply(null, thigh) * Math.hypot.apply(null, calf);
      if (!(length > .01)) return null;
      var cosine = thigh.reduce(function (sum, value, axis) { return sum + value * calf[axis]; }, 0) / length;
      return Math.acos(Math.max(-1, Math.min(1, cosine))) * 180 / Math.PI;
    });
    return angles.every(Number.isFinite) ? {leftDegrees: angles[0], rightDegrees: angles[1]} : null;
  }

  function registeredStandingMic(ctx) {
    var gameObject = "UnityEngine.GameObject", transform = "UnityEngine.Transform";
    if (!alive(registeredMicRoot)) {
      if (registeredMicSearches++ >= 8) return null;
      var effect = inv(ctx, gameObject, "Find", null, [Il2Cpp.string("fx_stg_so2035_01")]);
      registeredMicRoot = effect && refValue(inv(ctx, transform, "Find", trOf(ctx, effect), [Il2Cpp.string("root")]));
    }
    if (!alive(registeredMicRoot)) return null;
    var node = refValue(inv(ctx, transform, "Find", registeredMicRoot, [Il2Cpp.string("microphone")]));
    if (!alive(node)) return {present: false, active: false, rendererEnabled: false, meshPresent: false};
    var renderers = componentsOf(ctx, node, H.findClass("UnityEngine.MeshRenderer", true), 2);
    var filters = componentsOf(ctx, node, H.findClass("UnityEngine.MeshFilter", true), 2);
    if (renderers.total > 1 || filters.total > 1) return null;
    return {present: true, active: activeGo(ctx, node),
      rendererEnabled: alive(renderers[0]) && inv(ctx, "UnityEngine.Renderer", "get_enabled", renderers[0]) === true,
      meshPresent: alive(filters[0]) && alive(inv(ctx, "UnityEngine.MeshFilter", "get_sharedMesh", filters[0]))};
  }

  function registeredDonorBoardsInactive(ctx) {
    var transform = "UnityEngine.Transform";
    if (!alive(registeredDisplayRoot) && registeredDisplaySearches++ < 8) {
      registeredDisplayRoot = resolvePath(ctx, "/EntryPoint/Live/Stages/MainStage/Effect/dis_01");
    }
    if (!alive(registeredDisplayRoot)) return null;
    var donorBoards = ["main_01", "sub_01"].map(function (name) {
      return refValue(inv(ctx, transform, "Find", registeredDisplayRoot, [Il2Cpp.string(name)]));
    });
    if (!donorBoards.every(alive)) return null;
    return !donorBoards.some(function (board) { return activeGo(ctx, board); });
  }

  function registeredBackdrop(ctx, rig) {
    var transform = "UnityEngine.Transform", renderer = "UnityEngine.Renderer";
    var donorBoardsInactive = registeredDonorBoardsInactive(ctx);
    if (donorBoardsInactive === null) return null;
    var monitor = refValue(inv(ctx, transform, "Find", rig, [Il2Cpp.string("bml_axisNode/LiveStage_root/monitor")]));
    if (!alive(monitor)) return null;
    var meshRenderer = H.findClass("UnityEngine.MeshRenderer", true);
    var draw = refValue(inv(ctx, transform, "Find", monitor, [Il2Cpp.string("monitor_001_mesh")]));
    var mask = refValue(inv(ctx, transform, "Find", monitor, [Il2Cpp.string("mon_dotmask")]));
    if (!alive(draw) || !alive(mask)) return null;
    var drawRenderers = componentsOf(ctx, draw, meshRenderer, 2);
    var maskRenderers = componentsOf(ctx, mask, meshRenderer, 2);
    if (drawRenderers.total !== 1 || maskRenderers.total !== 1) return null;
    var display = drawRenderers[0];
    var materials = items(inv(ctx, renderer, "get_sharedMaterials", display), 2);
    var material = materials.total === 1 ? materials[0] : null;
    if (!alive(material)) return null;
    var property = inv(ctx, "UnityEngine.Shader", "PropertyToID", null, [Il2Cpp.string("_MainTex")]);
    var texture = refValue(inv(ctx, "UnityEngine.Material", "GetTexture", material, [property]));
    if (!alive(texture)) return null;
    return {active: activeGo(ctx, draw), rendererEnabled: inv(ctx, renderer, "get_enabled", display) === true,
      visible: inv(ctx, renderer, "get_isVisible", display) === true,
      maskEnabled: inv(ctx, renderer, "get_enabled", maskRenderers[0]) === true,
      donorBoardsInactive: donorBoardsInactive,
      materialIdentity: stripName(nameOf(ctx, material)) === "monitor_001",
      textureIdentity: nameOf(ctx, texture) === "StageTexture11",
      width: inv(ctx, "UnityEngine.Texture", "get_width", texture),
      height: inv(ctx, "UnityEngine.Texture", "get_height", texture)};
  }

  function registeredPedestrianMall(ctx, rig) {
    var renderer = "UnityEngine.Renderer";
    if (!registeredMallDraws) {
      var meshRenderer = H.findClass("UnityEngine.MeshRenderer", true);
      var meshFilter = H.findClass("UnityEngine.MeshFilter", true);
      var sourcePaths = {
        floor: "bml_axisNode/hokoten_root/stage_master/Stage_floor",
        road: "bml_axisNode/hokoten_root/road",
        buildings: "bml_axisNode/hokoten_root/Hokoten_Building_mesh",
        sky: "bml_axisNode/hokoten_root/skydome",
      };
      var located = {};
      for (var role in sourcePaths) {
        var node = refValue(inv(ctx, "UnityEngine.Transform", "Find", rig, [Il2Cpp.string(sourcePaths[role])]));
        if (!alive(node)) return null;
        var draws = componentsOf(ctx, node, meshRenderer, 2), filters = componentsOf(ctx, node, meshFilter, 2);
        if (draws.total !== 1 || filters.total !== 1) return null;
        var mesh = refValue(inv(ctx, "UnityEngine.MeshFilter", "get_sharedMesh", filters[0]));
        var materials = items(inv(ctx, renderer, "get_sharedMaterials", draws[0]), 16);
        if (!alive(mesh) || materials.total > 16 || !materials.every(alive)) return null;
        located[role] = {draw: draws[0], mesh: mesh, description: {
          vertices: inv(ctx, "UnityEngine.Mesh", "get_vertexCount", mesh),
          submeshes: inv(ctx, "UnityEngine.Mesh", "get_subMeshCount", mesh),
          materials: materials.map(function (material) { return stripName(nameOf(ctx, material)); }),
        }};
      }
      registeredMallDraws = located;
    }
    var proof = {donorBoardsInactive: registeredDonorBoardsInactive(ctx), objects: {}};
    for (var role in registeredMallDraws) {
      var source = registeredMallDraws[role];
      if (!alive(source.draw) || !alive(source.mesh)) return null;
      proof.objects[role] = Object.assign({}, source.description, {active: activeGo(ctx, source.draw),
        enabled: inv(ctx, renderer, "get_enabled", source.draw) === true,
        visible: inv(ctx, renderer, "get_isVisible", source.draw) === true});
    }
    return proof;
  }

  function locateActorLighting(ctx, member, exactShaders) {
    var root = member && resolvePath(ctx, member.root);
    if (!alive(root)) return null;
    var mesh = H.findClass("UnityEngine.SkinnedMeshRenderer", true);
    var renderers = componentsInChildren(ctx, root, mesh, 48);
    if (renderers.total > 48) return null;
    var source = {memberId: member.memberId, suitId: member.suitId, draws: []};
    var expected = exactShaders || ["AS/Member"];
    var materialClass = "UnityEngine.Material", rendererClass = "UnityEngine.Renderer";
    for (var index = 0; index < renderers.length; index++) {
      var renderer = renderers[index];
      if (!alive(renderer)) continue;
      var slots = items(inv(ctx, rendererClass, "get_sharedMaterials", renderer), 16);
      if (slots.total > 16) continue;
      for (var slot = 0; slot < slots.length; slot++) {
        var material = slots[slot];
        if (!alive(material)) continue;
        var shader = refValue(inv(ctx, materialClass, "get_shader", material));
        var shaderName = alive(shader) ? nameOf(ctx, shader) : null;
        if (expected.includes(shaderName)) {
          var rendererName = stripName(nameOf(ctx, renderer)), materialName = stripName(nameOf(ctx, material));
          var isBody = rendererName === "Body" || /_body$/.test(materialName);
          var isFace = rendererName === "Face" || rendererName === "CombineFace";
          var isHead = isFace || rendererName === "Hair" || /_head$/.test(materialName);
          source.draws.push({renderer: renderer, material: material, slot: slot, isBody: isBody, isFace: isFace,
            isHead: isHead, shader: shader});
        }
      }
    }
    if (!source.draws.length) return null;
    source.draws.sort(function (a, b) {
      return Number(b.isBody) - Number(a.isBody) || Number(b.isFace) - Number(a.isFace);
    });
    var controllers = [["ambient", "LiveCoreMemberAmbient"], ["rim", "LiveCoreMemberRimlight"]];
    source.references = {};
    controllers.forEach(function (pair) {
      var klass = cls(ctx, pair[1]);
      if (!klass) return;
      var components = componentsInChildren(ctx, root, klass, 16);
      if (components.total > 16) return;
      source.references[pair[0]] = components.filter(alive).reduce(function (ids, component) {
        return ids.concat(materialIdsOf(fv(component, "materials")));
      }, []);
    });
    return source;
  }

  function readActorLighting(ctx, source) {
    var materialClass = "UnityEngine.Material", rendererClass = "UnityEngine.Renderer";
    var properties = {
      _AmbientColor: "GetColor", _TintColor: "GetColor", _RimlightColor: "GetColor",
      _RimlightDirection: "GetVector", _RimglightIntensity: "GetFloat", _RimglightPower: "GetFloat",
      _CHEEK: "GetFloat", _CheekIntensity: "GetFloat", _CheekTexArrayIndex: "GetFloat",
    };
    var out = {memberId: source.memberId, suitId: source.suitId, visibleMaterials: []}, seen = {};
    for (var index = 0; index < source.draws.length && out.visibleMaterials.length < 6; index++) {
      var draw = source.draws[index];
      if (!alive(draw.renderer) || !activeGo(ctx, draw.renderer) ||
          inv(ctx, rendererClass, "get_enabled", draw.renderer) !== true ||
          inv(ctx, rendererClass, "get_isVisible", draw.renderer) !== true) continue;
      var shared = items(inv(ctx, rendererClass, "get_sharedMaterials", draw.renderer), 16);
      var material = shared[draw.slot];
      if (!alive(material) || !alive(draw.material) || iid(material) !== iid(draw.material) || seen[iid(material)]) continue;
      var shader = refValue(inv(ctx, materialClass, "get_shader", material));
      if (!alive(shader) || !alive(draw.shader) || iid(shader) !== iid(draw.shader)) continue;
      var id = iid(material), controllerMatches = {};
      seen[id] = true;
      Object.keys(source.references).forEach(function (role) {
        controllerMatches[role] = source.references[role].includes(id);
      });
      var keywords = items(inv(ctx, materialClass, "get_shaderKeywords", material), 32).map(str);
      var row = {materialId: id, rendererId: iid(draw.renderer), materialSlot: draw.slot,
        shader: nameOf(ctx, shader), shaderSupported: H.call(shader, "get_isSupported") === true,
        body: draw.isBody, head: draw.isHead, face: draw.isFace,
        controllerMatches: controllerMatches, properties: {}, textures: {},
        usesCheek: keywords.includes("_CHEEK") || keywords.includes("_CHEEK_ON")};
      Object.keys(properties).forEach(function (name) {
        var property = propertyId(ctx, name), method = properties[name];
        if (!inv(ctx, materialClass, "HasProperty", material, [property])) return;
        var value = inv(ctx, materialClass, method, material, [property]);
        row.properties[name] = method === "GetFloat" ? num(ctx, value, "actorLighting." + name, 7) :
          raw(ctx, value, 4, "actorLighting." + name, 7);
      });
      ["_MainTex", "_CheekTex"].forEach(function (name) {
        var property = propertyId(ctx, name);
        if (!inv(ctx, materialClass, "HasProperty", material, [property])) return;
        var texture = refValue(inv(ctx, materialClass, "GetTexture", material, [property]));
        if (alive(texture)) row.textures[name] = {name: nameOf(ctx, texture),
          width: inv(ctx, "UnityEngine.Texture", "get_width", texture), height: inv(ctx, "UnityEngine.Texture", "get_height", texture)};
      });
      out.visibleMaterials.push(row);
    }
    return out.visibleMaterials.length ? out : null;
  }

  function readDirectionalCamera(ctx, camera) {
    var cameraClass = "UnityEngine.Camera";
    return {projection: g(ctx, cameraClass, "get_projectionMatrix", camera, function (value) {
      return raw(ctx, value, 16, "directional.projection", 9);
    }), worldToCamera: g(ctx, cameraClass, "get_worldToCameraMatrix", camera, function (value) {
      return raw(ctx, value, 16, "directional.worldToCamera", 9);
    })};
  }

  function registeredPostRender(director, playable, playableAsset, machine, rig, verifyOptics, member, verifyStandingMic,
                                verifyBackdrop, verifyMall, lightingSource) {
    var manager = H.call(director, "get_CameraManager");
    var main = H.call(manager, "get_MainCamera"), camera = H.call(main, "get_Camera");
    if (!alive(camera) || !alive(rig)) return false;
    if (!registeredRenderListener) {
      var callback = H.findClass("UnityEngine.Camera", true).method("FireOnPostRender", 1);
      if (!callback.isStatic || callback.parameters[0].type.name !== "UnityEngine.Camera" || callback.virtualAddress.isNull()) return false;
      registeredRenderListener = Interceptor.attach(callback.virtualAddress, {
        onEnter: function (args) {
          var pending = registeredPendingRender;
          this.capture = pending && this.threadId === pending.tid && args[0].equals(pending.camera) ? pending : null;
        },
        onLeave: function () {
          var request = this.capture;
          if (!request || request !== registeredPendingRender || request.generation !== registeredGeneration) return;
          registeredPendingRender = null;
          try {
            var render = {phase: "main-camera-post-render"};
            if (!registeredClock(request.ctx, render, request.playable, request.machine)) return;
            if (render.musicPlaying !== true || render.musicPaused || render.musicFinished) return;
            if (request.verifyMall) {
              try { render.pedestrianMall = registeredPedestrianMall(request.ctx, request.rig); } catch (_) {}
            } else {
              try { render.graph = registeredGraphClocks(request.ctx, request.playable); } catch (_) {}
              try { render.stageFloor = registeredStageFloor(request.ctx, request.rig); } catch (_) {}
              if (45 <= render.seconds && render.seconds <= 52)
                try { render.stageShafts = registeredStageShafts(request.ctx, request.rig); } catch (_) {}
              if ([48, 79.2].some(function (cue) { return Math.abs(render.seconds - cue) <= 3; }))
                try { render.stageCracker = registeredCracker(request.ctx, request.rig); } catch (_) {}
            }
            if (request.verifyOptics && (render.seconds <= 4 || render.seconds >= 55 && render.seconds <= 59 ||
                render.seconds >= 80 && render.seconds <= 85)) {
              try { render.optics = registeredCameraOptics(request.ctx, request.main, request.playableAsset); } catch (_) {}
            }
            if (request.member) {
              try { render.knees = registeredKnees(request.ctx, request.member); } catch (_) {}
            }
            if (request.verifyStandingMic) {
              try { render.standingMic = registeredStandingMic(request.ctx); } catch (_) {}
            }
            if (request.verifyBackdrop) {
              try { render.backdrop = registeredBackdrop(request.ctx, request.rig); } catch (_) {}
            }
            if (request.lightingSource) {
              try {
                render.memberLighting = readActorLighting(request.ctx, request.lightingSource);
                if (render.memberLighting) render.memberLighting.camera = readDirectionalCamera(request.ctx, request.mainCamera);
              } catch (_) {}
            }
            registeredLastRender = render;
          } catch (_) {}
        }
      });
    }
    registeredPendingRender = {ctx: new Ctx("frame", {}), tid: Process.getCurrentThreadId(), camera: camera.handle,
      generation: registeredGeneration, playable: playable, playableAsset: playableAsset, machine: machine, rig: rig, mainCamera: camera,
      main: main, verifyOptics: verifyOptics, member: member, verifyStandingMic: verifyStandingMic,
      verifyBackdrop: verifyBackdrop, verifyMall: verifyMall, lightingSource: lightingSource};
    return true;
  }

  function registeredStageRig(ctx, stage, director, playable, playableAsset, verifyMall) {
    if (registeredStageProbe && alive(registeredStageProbe.rig) || registeredStageReads >= 6) return registeredStageProbe;
    registeredStageReads++;
    var gameObject = "UnityEngine.GameObject", transform = "UnityEngine.Transform";
    var animator = H.findClass("UnityEngine.Animator", true);
    var rigName = "ElichikaStageRig", rootName = "bg0006_01_mdl", expectedScene = "bg0006_01_s1";
    var candidates = new Map(), proof = {rootEnumeration: false, directFind: false, matches: 0};

    function hasScene(go) {
      var scene = H.call(go, "get_scene");
      var name = H.call(scene, "get_name");
      return name && name.content === expectedScene && H.call(scene, "get_isLoaded") === true;
    }

    function add(go, fromModel) {
      if (!alive(go) || nameOf(ctx, go) !== rigName || !activeGo(ctx, go) || !fromModel && !hasScene(go)) return false;
      candidates.set(iid(go), go);
      return true;
    }

    try {
      var loader = H.call(fv(director, "assetLoader"), "get_Stage");
      var model = H.call(loader, "get_ModelInstance");
      proof.modelInstancePresent = alive(model);
      if (proof.modelInstancePresent) {
        var modelName = stripName(nameOf(ctx, model));
        if (modelName === rootName || modelName === "Model") proof.modelInstanceName = modelName;
        proof.modelInstanceInStageScene = hasScene(model);
        var authored = refValue(inv(ctx, transform, "Find", trOf(ctx, model), [Il2Cpp.string(rigName)]));
        proof.modelInstanceRig = alive(authored) && add(refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", authored)), true);
      }
    } catch (_) {}

    var scenes = [];
    try {
      var sceneManager = H.findClass("UnityEngine.SceneManagement.SceneManager", true);
      var total = H.call(sceneManager, "get_sceneCount");
      proof.sceneInventoryBounded = Number.isInteger(total) && total > 0 && total <= 32;
      if (proof.sceneInventoryBounded) for (var i = 0; i < total; i++) {
        var candidate = H.call(sceneManager, "GetSceneAt", [i]);
        var sceneName = H.call(candidate, "get_name");
        if (sceneName && sceneName.content === expectedScene && H.call(candidate, "get_isLoaded") === true) scenes.push(candidate);
      }
    } catch (_) {}
    proof.sameNameScenes = scenes.length;
    proof.rootSignatures = [];
    (scenes.length ? scenes : [stage]).forEach(function (candidate) {
      try {
        var roots = items(H.call(candidate, "GetRootGameObjects"), 32);
        var signature = {rootCount: roots.total, authoredRoots: 0, postSpawnModelRoots: 0, directRigs: 0};
        proof.rootSignatures.push(signature);
        proof.rootEnumeration = proof.rootEnumeration || roots.total > 0 && roots.total <= 32;
        roots.forEach(function (go) {
          if (!alive(go)) return;
          var name = stripName(nameOf(ctx, go));
          if (name === rootName || name === "Model") {
            if (name === rootName) signature.authoredRoots++;
            else signature.postSpawnModelRoots++;
            var rig = refValue(inv(ctx, transform, "Find", trOf(ctx, go), [Il2Cpp.string(rigName)]));
            if (alive(rig) && add(refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", rig)))) signature.directRigs++;
          }
          if (nameOf(ctx, go) === rigName && add(go)) signature.directRigs++;
        });
      } catch (_) {}
    });
    try { proof.directFind = add(inv(ctx, gameObject, "Find", null, [Il2Cpp.string(rigName)])); } catch (_) {}
    if (!verifyMall) {
      try {
        var objects = instances(ctx, animator, 64);
        proof.animatorInventoryBounded = objects.total <= 64;
        if (proof.animatorInventoryBounded) objects.forEach(function (component) {
          var go = refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", component));
          if (alive(go) && nameOf(ctx, go) === rigName) add(go);
        });
      } catch (_) {}
    }

    proof.matches = candidates.size;
    var rig = null;
    if (candidates.size === 1) {
      var root = candidates.values().next().value;
      rig = trOf(ctx, root);
      var path = pathInfo(ctx, root).segments;
      if (path.every(function (part) { return [rootName, rigName, "EntryPoint", "Live", "Stages", "MainStage", "Model"].includes(part); })) {
        proof.relativePath = path.join("/");
      }
      try {
        var attached = componentsOf(ctx, root, animator, 2);
        proof.serializedAnimator = attached.total === 1 && alive(attached[0]);
        if (proof.serializedAnimator && !verifyMall) {
          var tracks = instances(ctx, H.findClass("UnityEngine.Timeline.AnimationTrack", true), 2048);
          proof.timelineTrackInventoryBounded = tracks.total <= 2048;
          if (proof.timelineTrackInventoryBounded) {
            var currentTrack = tracks.filter(function (track) {
              return nameOf(ctx, track) === "fx_stg_so2035_02_root" && iid(H.call(track, "get_timelineAsset")) === iid(playableAsset);
            });
            proof.timelineTrackMatches = currentTrack.length;
            if (currentTrack.length === 1) {
              var bound = inv(ctx, "UnityEngine.Playables.PlayableDirector", "GetGenericBinding", playable, [currentTrack[0]]);
              proof.timelineAnimatorBound = alive(bound) && iid(bound) === iid(attached[0]);
            }
          }
        }
      } catch (_) {}
      if (!verifyMall) {
        try { proof.floorPresent = alive(inv(ctx, transform, "Find", rig, [Il2Cpp.string("bml_axisNode/LiveStage_root/Glow_Floor_A")])); } catch (_) {}
        try { proof.crackerPresent = alive(inv(ctx, transform, "Find", rig, [Il2Cpp.string("ElichikaCrackerClock")])); } catch (_) {}
      }
    }
    registeredStageProbe = {rig: rig, proof: proof};
    return registeredStageProbe;
  }

  function registeredNativeIdentity(expectedPicker) {
    if (registeredAssetIdentity) return registeredAssetIdentity;
    var state = H.call(H.findClass("DotUnder.State"), "get_Inst");
    var selection = H.call(state, "get_LiveMv");
    if (H.call(selection, "get_LiveMasterId") !== 93000) return null;
    var picker = H.call(selection, "get_LiveStageMasterId");
    var vo = H.call(H.findClass("LLAS.DM.LiveMvDM"), "GetLiveMvVO");
    var asset = H.call(vo, "get_AssetMasterId");
    var stage = H.call(H.call(H.findClass("LLAS.DM.Dbapi.Live3dAssetMaster"), "Get", [asset]), "get_LiveStageMasterId");
    var identity = {picker: picker, asset: asset, stage: stage};
    if (picker === expectedPicker && asset === 9300001 && stage === 1900000001) registeredAssetIdentity = identity;
    return identity;
  }

  function registeredStageFloor(ctx, rig) {
    var floor = refValue(inv(ctx, "UnityEngine.Transform", "Find", rig,
      [Il2Cpp.string("bml_axisNode/LiveStage_root/Glow_Floor_A")]));
    if (!floor || !activeGo(ctx, floor)) return null;
    var position = raw(ctx, inv(ctx, "UnityEngine.Transform", "get_localPosition", floor), 3, "stageFloor", 9);
    return position ? {instanceId: iid(floor), z: position[2]} : null;
  }

  function registeredStageShafts(ctx, rig) {
    if (!alive(rig)) return null;
    var renderer = "UnityEngine.Renderer", gameObject = "UnityEngine.GameObject";
    var candidates = componentsInChildren(ctx, rig, H.findClass("UnityEngine.MeshRenderer", true), 256);
    if (candidates.total > 256) return null;
    var result = {rigId: iid(rig), wrongShader: 0, draws: []};
    candidates.forEach(function (draw) {
      if (!alive(draw)) return;
      var go = refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", draw));
      if (!alive(go) || nameOf(ctx, go) !== "ShaftMesh") return;
      var materials = items(inv(ctx, renderer, "get_sharedMaterials", draw), 1);
      var shader = materials.total === 1 && alive(materials[0]) && inv(ctx, "UnityEngine.Material", "get_shader", materials[0]);
      if (!alive(shader) || nameOf(ctx, shader) !== "Elichika/StageShaft") {
        result.wrongShader++;
        return;
      }
      result.draws.push({id: iid(draw), selfActive: g(ctx, gameObject, "get_activeSelf", go, bool),
        active: g(ctx, gameObject, "get_activeInHierarchy", go, bool),
        enabled: g(ctx, renderer, "get_enabled", draw, bool), visible: g(ctx, renderer, "get_isVisible", draw, bool)});
    });
    return result;
  }

  function registeredCracker(ctx, rig) {
    var transform = "UnityEngine.Transform", renderer = "UnityEngine.Renderer", materialType = "UnityEngine.Material";
    var clock = refValue(inv(ctx, transform, "Find", rig, [Il2Cpp.string("ElichikaCrackerClock")]));
    if (!alive(clock)) return null;
    var scale = raw(ctx, inv(ctx, transform, "get_localScale", clock), 3, "crackerClock", 17);
    var draw = componentsOf(ctx, clock, H.findClass("UnityEngine.MeshRenderer", true), 1);
    var filters = componentsOf(ctx, clock, H.findClass("UnityEngine.MeshFilter", true), 1);
    if (!scale || draw.total !== 1 || filters.total !== 1 || !alive(draw[0]) || !alive(filters[0])) return null;
    var mesh = g(ctx, "UnityEngine.MeshFilter", "get_sharedMesh", filters[0]);
    var materials = items(inv(ctx, renderer, "get_sharedMaterials", draw[0]), 1);
    var material = materials.total === 1 ? materials[0] : null;
    var shader = g(ctx, materialType, "get_shader", material);
    if (!alive(mesh) || !alive(shader)) return null;

    function texture(property) {
      var id = inv(ctx, "UnityEngine.Shader", "PropertyToID", null, [Il2Cpp.string(property)]);
      var value = inv(ctx, materialType, "GetTexture", material, [id]);
      if (!alive(value) || !isA(value, H.findClass("UnityEngine.Texture2D", true))) return null;
      return { id: iid(value), width: g(ctx, "UnityEngine.Texture", "get_width", value),
        height: g(ctx, "UnityEngine.Texture", "get_height", value) };
    }

    var encoded = (scale[0] - 1) * 8192;
    return { clockId: iid(clock), rendererId: iid(draw[0]), shaderId: iid(shader),
      row: scale[0] !== null && scale[1] === 1 && scale[2] === 1 && Number.isInteger(encoded) &&
        encoded >= 0 && encoded < 8192 ? encoded - 1 : null, clockScaleX: scale[0],
      carrierVertices: g(ctx, "UnityEngine.Mesh", "get_vertexCount", mesh),
      sourceShader: nameOf(ctx, shader) === "Elichika/StageCracker",
      shaderSupported: g(ctx, "UnityEngine.Shader", "get_isSupported", shader, bool),
      rendererEnabled: activeGo(ctx, draw[0]) && g(ctx, renderer, "get_enabled", draw[0], bool),
      rendererVisible: g(ctx, renderer, "get_isVisible", draw[0], bool),
      atlas: texture("_MainTex"), trajectory: texture("_CrackerTrajectory") };
  }

  function registeredDepthTexture(ctx, texture) {
    if (!alive(texture)) return null;
    var render = isA(texture, H.findClass("UnityEngine.RenderTexture", true));
    return { id: iid(texture), width: g(ctx, "UnityEngine.Texture", "get_width", texture),
      height: g(ctx, "UnityEngine.Texture", "get_height", texture), renderTexture: render,
      format: render ? g(ctx, "UnityEngine.RenderTexture", "get_format", texture, enumInt) : null,
      depthBits: render ? g(ctx, "UnityEngine.RenderTexture", "get_depth", texture) : null,
      created: render ? g(ctx, "UnityEngine.RenderTexture", "IsCreated", texture, bool) : null };
  }

  function registeredCameraDepth(ctx, director) {
    var manager = H.call(director, "get_CameraManager");
    var main = alive(manager) ? H.call(manager, "get_MainCamera") : null;
    var camera = alive(main) ? H.call(main, "get_Camera") : null;
    if (!alive(camera)) return null;
    var unityCamera = "UnityEngine.Camera", shader = "UnityEngine.Shader";
    var mode = g(ctx, unityCamera, "get_depthTextureMode", camera, enumInt);
    var quality = fv(manager, "liveQualitySetting");
    var result = { cameraId: iid(camera), active: g(ctx, "UnityEngine.Behaviour", "get_isActiveAndEnabled", camera, bool),
      width: g(ctx, unityCamera, "get_pixelWidth", camera), height: g(ctx, unityCamera, "get_pixelHeight", camera),
      mode: mode, depthFlag: mode === null ? null : (mode & 1) !== 0,
      quality: { mode: numberField(quality, ["<Quality>k__BackingField"]),
        renderingResolution: numberField(quality, ["<RenderingResolution>k__BackingField"]),
        postEffect: numberField(quality, ["<PostEffect>k__BackingField"]),
        memberSpotLightShaft: numberField(quality, ["<MemberSpotLightShaft>k__BackingField"]),
        unityMsaa: g(ctx, "UnityEngine.QualitySettings", "get_antiAliasing", null) },
      managerDepth: registeredDepthTexture(ctx, fv(manager, "depthBuffer")),
      globalQuerySucceeded: false, globalDepth: null, globalMatchesManager: null };
    try {
      var depthProperty = inv(ctx, shader, "PropertyToID", null, [Il2Cpp.string("_CameraDepthTexture")]);
      var globalDepth = inv(ctx, shader, "GetGlobalTexture", null, [depthProperty]);
      result.globalDepth = registeredDepthTexture(ctx, globalDepth);
      result.globalQuerySucceeded = true;
      if (result.globalDepth && result.managerDepth) result.globalMatchesManager = result.globalDepth.id === result.managerDepth.id;
    } catch (_) {}
    return result;
  }

  function registeredHandProp(ctx, member) {
    var transform = "UnityEngine.Transform";
    var body = H.call(member.object, "get_BodyParts");
    var hand = trOf(ctx, H.call(body, "get_LeftHand"));
    if (!hand) return null;
    var prop = refValue(inv(ctx, transform, "Find", hand, [Il2Cpp.string("ElichikaHandProp")]));
    if (!alive(prop) || iid(inv(ctx, transform, "get_parent", prop)) !== iid(hand) || !activeGo(ctx, prop)) return null;
    return {hand: hand, prop: prop, actor: H.call(body, "get_Animator")};
  }

  function registeredWeightedRibbon(ctx, mesh, index) {
    var count = g(ctx, "UnityEngine.Mesh", "get_vertexCount", mesh);
    if (!Number.isInteger(count) || count < 1 || count > 20000) return false;
    var weights = inv(ctx, "UnityEngine.Mesh", "get_boneWeights", mesh);
    if (!weights || Number(weights.length) !== count || weights.elementType.name !== "UnityEngine.BoneWeight") return false;
    for (var vertex = 0; vertex < count; vertex++) {
      var record = weights.get(vertex);
      for (var lane = 0; lane < 4; lane++) {
        if (record.field("m_BoneIndex" + lane).value !== index) continue;
        var weight = record.field("m_Weight" + lane).value;
        if (Number.isFinite(weight) && weight > .000001 && weight <= 1.00001) return true;
      }
    }
    return false;
  }

  function registeredMemberProp(ctx, director, socket, ribbonJoint) {
    var transform = "UnityEngine.Transform", skinned = "UnityEngine.SkinnedMeshRenderer";
    var renderer = "UnityEngine.Renderer", meshType = "UnityEngine.Mesh";
    var propId = iid(socket.prop);
    var candidates = componentsInChildren(ctx, socket.actor, H.findClass(skinned, true), 128);
    if (candidates.total > 128) return null;
    var camera = H.call(H.call(H.call(director, "get_CameraManager"), "get_MainCamera"), "get_Camera");
    var mask = g(ctx, "UnityEngine.Camera", "get_cullingMask", camera);
    var result = {handBound: true, furParts: 0, micParts: 0, micIndices: 0, visibleParts: 0};
    function propBone(bone) {
      for (var depth = 0; alive(bone) && depth < 18; depth++) {
        if (iid(bone) === propId) return true;
        bone = refValue(inv(ctx, transform, "get_parent", bone));
      }
      return false;
    }
    candidates.forEach(function (draw) {
      if (!alive(draw) || !activeGo(ctx, draw) || g(ctx, renderer, "get_enabled", draw, bool) !== true) return;
      var materials = items(inv(ctx, renderer, "get_sharedMaterials", draw), 32);
      var mesh = g(ctx, skinned, "get_sharedMesh", draw);
      var submeshes = g(ctx, meshType, "get_subMeshCount", mesh);
      if (materials.total > 32 || submeshes !== materials.total) return;
      var matching = materials.map(function (material, slot) {
        var name = alive(material) ? String(nameOf(ctx, material) || "").replace(/ \(Instance\)$/, "") : "";
        return {slot: slot, name: name};
      }).filter(function (entry) { return entry.name === "nicomic_fur_mt" || entry.name === "nicomic_mt"; });
      if (!matching.length) return;
      var skin = items(inv(ctx, skinned, "get_bones", draw), 512);
      if (skin.total > 512 || !skin.some(propBone)) return;
      var owner = refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", draw));
      var layer = g(ctx, "UnityEngine.GameObject", "get_layer", owner), visible = g(ctx, renderer, "get_isVisible", draw, bool);
      var inCamera = Number.isInteger(mask) && Number.isInteger(layer) && (mask & (1 << layer)) !== 0;
      if (ribbonJoint && visible === true && inCamera && !registeredRibbonWeighted && registeredRibbonWeightReads < 6) {
        var boneIndex = skin.findIndex(function (bone) { return alive(bone) && iid(bone) === ribbonJoint; });
        if (boneIndex >= 0) {
          registeredRibbonWeightReads++;
          try { registeredRibbonWeighted = registeredWeightedRibbon(ctx, mesh, boneIndex); } catch (_) {}
        }
      }
      matching.forEach(function (entry) {
        var indices = g(ctx, meshType, "GetIndexCount", mesh, null, [entry.slot]);
        if (!Number.isInteger(indices) || indices < 3) return;
        if (entry.name === "nicomic_fur_mt") result.furParts++;
        else { result.micParts++; result.micIndices += indices; }
        if (visible === true && inCamera) result.visibleParts++;
      });
    });
    return result;
  }

  function registeredRibbonPose(ctx, socket) {
    var transform = "UnityEngine.Transform";
    var path = "kakuseiki_ctrl/kakuseiki_move/kaku_bon/kaku_bon_DM_00_00_start/" +
      "kaku_bon_DM_03_00_start/kaku_bon_DM_03_01/kaku_bon_DM_03_02";
    var knot = refValue(inv(ctx, transform, "Find", socket.prop, [Il2Cpp.string(path)]));
    if (!alive(knot) || !activeGo(ctx, knot)) return null;
    var point = inv(ctx, transform, "get_position", knot);
    return {instanceId: iid(knot),
      rotation: raw(ctx, inv(ctx, transform, "get_localRotation", knot), 4, "ribbonRotation", 9),
      handRelative: raw(ctx, inv(ctx, transform, "InverseTransformPoint", socket.hand, [point]), 3, "ribbonInHand", 9)};
  }

  function registeredEntry(ctx, expectedPicker) {
    var proof = {};
    try {
      var state = H.call(H.findClass("DotUnder.State"), "get_Inst");
      var mv = H.call(state, "get_LiveMv");
      var stage = isObj(mv) ? H.call(mv, "get_LiveStageMasterId") : null;
      proof.stateSongMatches = isObj(mv) && H.call(mv, "get_LiveMasterId") === 93000;
      proof.stateHasPlayNonce = isObj(mv) && /^-?[1-9][0-9]*$/.test(String(H.call(mv, "get_UniqId")));
      proof.stateStageMatchesPicker = Number.isInteger(expectedPicker) && stage === expectedPicker;
      proof.stateStageMatchesAsset = stage === 1900000001;
      proof.assetStatePresent = isObj(H.call(state, "get_LiveAssetState"));
    } catch (_) {}
    try {
      var loading = instances(ctx, H.findClass("LLAS.LoadingManager", true), 4).filter(function (item) {
        return activeGo(ctx, item);
      });
      if (loading.length === 1) {
        var manager = loading[0], scene = fv(manager, "loadingScene");
        proof.loadingBusy = fv(manager, "<IsBusy>k__BackingField") === true;
        proof.loadingShown = H.call(manager, "get_IsShowing") === true;
        if (alive(scene)) {
          proof.loadingGuardActive = activeGo(ctx, fv(scene, "guardButton"));
          proof.loadingPanelActive = activeGo(ctx, fv(scene, "loadingFullScreen"));
        }
      }
    } catch (_) {}
    var scenes = {liveMvSceneLoaded: "LiveMv", liveMvCoreSceneLoaded: "LiveMvCore", importedStageLoaded: "bg0006_01_s1"};
    if (expectedPicker === 1000801) scenes.pickerStageLoaded = "bg0008_01_s1";
    if (expectedPicker === 1000702) scenes.pickerStageLoaded = "bg0007_02_s1";
    if (expectedPicker === 1000601) scenes.pickerStageLoaded = "bg0006_01_s1";
    Object.keys(scenes).forEach(function (key) {
      try {
        var scene = H.call(H.findClass("UnityEngine.SceneManagement.SceneManager", true),
                           "GetSceneByName", [Il2Cpp.string(scenes[key])]);
        proof[key] = H.call(scene, "get_isLoaded") === true;
      } catch (_) {}
    });
    return proof;
  }

  // The runnable original GL client is pinned by SHA before this probe is used.
  // The range labels below are the known managed methods in that exact binary.
  var exceptionRanges = [
    [0x2146a9c,0x2147108,"<StartLiveLoadScenePreprocess>d__16.MoveNext"],
    [0x2147184,0x21478b4,"<StartLoadScenePreprocess>d__15.MoveNext"],
    [0x2146220,0x2146294,"<>c__DisplayClass15_0.<StartLoadScenePreprocess>b__2"],
    [0x2146294,0x2146310,"<>c__DisplayClass15_0.<StartLoadScenePreprocess>b__3"],
    [0x223f2dc,0x223fc1c,"<OnEnter>d__16.MoveNext"],
    [0x25d2998,0x25d2b64,"<StartLiveMv>d__25.MoveNext"],
    [0x25f4c8c,0x25f4ff8,"<>c__DisplayClass22_0.<Play>b__0"],
    [0x27050c8,0x2705448,"<TransitionSceneCoroutine>d__27.MoveNext"],
    [0x2920d10,0x2920d84,"LLAS.Scene.Live.LiveAssetLoader.LoadAsync"],
    [0x2b90f88,0x2b90ff4,"LLAS.AssetLoader.PackageManager.GetMusicPackageDownloader"],
    [0x2b91378,0x2b9156c,"LLAS.AssetLoader.PackageManager.GetLiveMemberModelPackageDownloader"],
    [0x2e83074,0x2e83180,"DotUnder.AssetMasterData.GetPackUrl"]
  ];
  var entryExceptionWatch = null, exceptionListeners = [];

  rpc.exports.registeredassetcatalog = function (expected) {
    requireReady();
    return H.onMain(function () {
      var result = {}, asset = H.findClass("DotUnder.AssetMasterData", true);
      if (!asset || !expected || !expected.rows || !expected.versions) return result;
      var tables = {timeline:"live_timeline",stage:"stage",prop:"live_prop_skeleton"};
      var packages = {live:"live:9300001",stage:"live:1900000001",music:"music:93000"};
      Object.keys(tables).forEach(function (role) {
        var row = expected.rows[role];
        if (!row || typeof row.key !== "string" || typeof row.pack !== "string") return;
        try {
          var data = H.call(asset,"Get",[Il2Cpp.string(tables[role]), Il2Cpp.string(row.key)]);
          result[role+"RowPresent"] = isObj(data);
          result[role+"PackMatches"] = isObj(data) && str(fv(data,"<PackName>k__BackingField")) === row.pack;
        } catch (_) {}
      });
      Object.keys(packages).forEach(function (role) {
        if (typeof expected.versions[role] !== "string") return;
        try {
          var version = str(H.call(asset,"GetPackageVersion",[Il2Cpp.string(packages[role])]));
          result[role+"PackagePresent"] = typeof version === "string" && version.length > 0;
          result[role+"PackageVersionMatches"] = version === expected.versions[role];
        } catch (_) {}
      });
      return result;
    });
  };

  function registeredExceptionSymbols(stack) {
    var result = [], pattern = /^\s*(?:at\s+)?((?:LLAS|DotUnder|Jigbox|UnityEngine|System)\.[A-Za-z_0-9.<>+`/:]+)\s*\(/;
    stack.split("\n").slice(0,40).forEach(function (line) {
      var match = pattern.exec(line);
      if (match && match[1].length <= 140 && result.length < 12 && result.indexOf(match[1]) < 0) result.push(match[1]);
    });
    return result;
  }

  rpc.exports.registeredarmexception = function () {
    requireReady();
    if (entryExceptionWatch) return {armed:exceptionListeners.length > 0};
    entryExceptionWatch = {constructorHooks:0, formatterHook:false, constructorSeen:false, formatterSeen:false,
                           nativeFrames:[], formattedFrames:[]};
    var binary = Process.findModuleByName("libil2cpp.so");
    var klass = H.findClass("System.Collections.Generic.KeyNotFoundException", true);
    if (!binary || !klass) return {armed:false};
    function captureNative(context) {
      if (entryExceptionWatch.constructorSeen) return;
      entryExceptionWatch.constructorSeen = true;
      Thread.backtrace(context, Backtracer.ACCURATE).forEach(function (pc) {
        if (pc.compare(binary.base) < 0 || pc.compare(binary.base.add(binary.size)) >= 0) return;
        var offset = pc.sub(binary.base).toUInt32();
        var symbol = exceptionRanges.find(function (row) { return offset >= row[0] && offset < row[1]; });
        if (symbol && entryExceptionWatch.nativeFrames.indexOf(symbol[2]) < 0) entryExceptionWatch.nativeFrames.push(symbol[2]);
      });
    }
    klass.methods.filter(function (method) { return method.name === ".ctor" && !method.virtualAddress.isNull(); })
      .slice(0,4).forEach(function (method) {
        try {
          exceptionListeners.push(Interceptor.attach(method.virtualAddress, {onEnter:function () {
            try { captureNative(this.context); } catch (_) {}
          }}));
          entryExceptionWatch.constructorHooks++;
        } catch (_) {}
      });
    var formatter = Module.findExportByName("libil2cpp.so", "il2cpp_format_stack_trace");
    if (formatter) try {
      exceptionListeners.push(Interceptor.attach(formatter, {
        onEnter:function (args) {
          if (args[0].isNull() || entryExceptionWatch.formatterSeen) return;
          try {
            if (new Il2Cpp.Object(args[0]).class.handle.equals(klass.handle)) {
              this.stackBuffer=args[1]; this.stackLimit=Math.min(args[2].toInt32(),4096);
            }
          } catch (_) {}
        },
        onLeave:function () {
          if (!this.stackBuffer || this.stackBuffer.isNull() || this.stackLimit<=0) return;
          try {
            entryExceptionWatch.formatterSeen = true;
            var rendered = this.stackBuffer.readUtf8String(this.stackLimit) || "";
            entryExceptionWatch.formattedFrames = registeredExceptionSymbols(rendered.split("\0",1)[0]);
          } catch (_) {}
        }
      }));
      entryExceptionWatch.formatterHook = true;
    } catch (_) {}
    return {armed:exceptionListeners.length > 0};
  };

  rpc.exports.registeredexceptiontrace = function () {
    exceptionListeners.forEach(function (listener) { try { listener.detach(); } catch (_) {} });
    exceptionListeners = [];
    return entryExceptionWatch;
  };

  rpc.exports.registeredmv = function (withStageTransform, withDepthProbe, withStageShafts, withCracker, withProp, withEntry, expectedPicker, withRibbon, withStageIdentity, verifyOptics, verifyStandingMic, verifyBackdrop, verifyMall, verifyActorLighting, expectedSuit, expectedDirectionalShader) {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("frame", {}), result = {scene: H.metadata().scene};
      if (withEntry === true) result.entry = registeredEntry(ctx, expectedPicker);
      if (result.scene !== "LiveMv" && result.scene !== "LiveMvCore") return result;
      var directors = liveDirectors(ctx);
      if (directors.length !== 1) return result;
      var director = directors[0];
      var playable = H.call(director, "get_TimelineDirector");
      var machine = H.call(director, "get_MusicMachine");
      if (!alive(playable) || !isObj(machine) || !registeredClock(ctx, result, playable, machine)) return result;
      if (registeredLastRender) {
        result.stagePostRender = registeredLastRender;
        registeredLastRender = null;
      }
      // Native FinishMusic pins the clock to MusicLength and sets this flag.
      // Read the terminal sample before the scene has to retain its performers.
      if (result.musicFinished) return result;
      var sceneObjects = instances(ctx, H.findClass("LLAS.Scene.Live.Live3DScene", true), 8)
        .filter(function (item) { return activeGo(ctx, item); });
      if (sceneObjects.length !== 1) return result;
      var selection = fv(director, "asset");
      if (!isObj(selection)) return result;
      var playableAsset = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_playableAsset", playable);
      if (!alive(playableAsset)) return result;
      var timeline = H.call(selection, "get_Timeline");
      var timelinePath = H.call(timeline, "get_Asset");
      var model = H.call(H.call(selection, "get_MainStage"), "get_ModelAsset");
      var stageName = fv(sceneObjects[0], "stageSceneName");
      if (!stageName || typeof stageName.content !== "string") return result;
      var stage = H.call(H.findClass("UnityEngine.SceneManagement.SceneManager", true),
                         "GetSceneByName", [stageName]);
      var timelineKey = H.call(timelinePath, "get_Pavement");
      var stageModel = H.call(model, "get_Pavement");
      result.timeline = timelineKey && timelineKey.content;
      result.stage = stageName.content;
      result.stageModel = stageModel && stageModel.content;
      result.stageLoaded = H.call(stage, "get_isLoaded") === true;
      result.members = directorAssetMembers(ctx);
      var members = memberList(ctx);
      result.boundMembers = members.map(function (member) {
        return {memberId: member.memberId, suitId: member.suitId};
      });
      result.duration = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_duration", playable);
      if (withStageIdentity === true) {
        try { result.nativeIdentity = registeredNativeIdentity(expectedPicker); } catch (_) {}
      }
      var openingWindow = result.seconds >= .5 && result.seconds <= 9;
      var propWindow = withProp === true && openingWindow;
      var ribbonWindow = withRibbon === true && (openingWindow || result.seconds >= 53 && result.seconds <= 57 ||
        result.seconds >= 77 && result.seconds <= 82 || result.seconds >= 99 && result.seconds <= 109);
      if ((propWindow || ribbonWindow) && members.length === 1 && members[0].memberId === 9 &&
          result.musicPlaying && !result.musicPaused) {
        try {
          var socket = registeredHandProp(ctx, members[0]);
          if (socket) {
            var ribbon = null;
            if (ribbonWindow) {
              try { ribbon = registeredRibbonPose(ctx, socket); } catch (_) {}
            }
            if (propWindow || ribbon && !registeredRibbonWeighted && registeredRibbonWeightReads < 6) {
              try {
                var prop = registeredMemberProp(ctx, director, socket, ribbon && ribbon.instanceId);
                if (propWindow) result.memberProp = prop;
              } catch (_) {}
            }
            if (ribbon) {
              ribbon.weightedVisible = registeredRibbonWeighted;
              result.memberRibbon = ribbon;
            }
          }
        } catch (_) {}
      }
      if (result.stageLoaded && result.stage === "bg0006_01_s1" && result.musicPlaying) {
        var floorWindow = withStageTransform === true && (result.seconds <= 5 || result.seconds >= 45.7 && result.seconds <= 50.35);
        var shaftWindow = withStageShafts === true && !result.musicPaused &&
          (result.seconds >= 45.7 && result.seconds <= 47 || result.seconds >= 48.16 && result.seconds <= 50.35);
        var crackerWindow = withCracker === true && !result.musicPaused && [48, 79.2].some(function (cue) {
          var offset = Math.abs(result.seconds - cue);
          return offset >= .099999 && offset <= 2.000001;
        });
        var stageReadbackWindow = result.seconds <= 5 || result.seconds >= 45 && result.seconds <= 52 ||
          result.seconds >= 76 && result.seconds <= 83;
        var opticsReadbackWindow = verifyOptics === true && (result.seconds >= 55 && result.seconds <= 59 ||
          result.seconds >= 83 && result.seconds <= 85);
        var actorReferenceWindow = !!expectedDirectionalShader && result.seconds >= 41 && result.seconds <= 44.7;
        var renderWindow = stageReadbackWindow || opticsReadbackWindow || actorReferenceWindow;
        if (floorWindow || shaftWindow || crackerWindow || withStageIdentity === true && renderWindow) {
          var rig = null;
          try {
            var observation = registeredStageRig(ctx, stage, director, playable, playableAsset, verifyMall === true);
            if (observation) {
              rig = observation.rig;
              result.stageRig = observation.proof;
            }
          } catch (_) {}
          if (withStageIdentity === true && renderWindow && alive(rig)) {
            if (stageReadbackWindow && verifyMall !== true) try { result.stagePreGraph = registeredGraphClocks(ctx, playable); } catch (_) {}
            var kneeWindow = verifyOptics === true && (result.seconds >= 55 && result.seconds <= 57 ||
              result.seconds >= 78.6 && result.seconds <= 81);
            var nico = members.length === 1 && members[0].memberId === 9 && members[0].suitId === expectedSuit ? members[0] : null;
            var lightWindow = verifyActorLighting === true && (result.seconds >= .6 && result.seconds <= 3.4 ||
              result.seconds >= 78 && result.seconds <= 83 || actorReferenceWindow);
            if (lightWindow && nico && !registeredActorLighting) {
              var shaders = expectedDirectionalShader ? [expectedDirectionalShader, "AS/Member"] : null;
              try { registeredActorLighting = locateActorLighting(ctx, nico, shaders); } catch (_) {}
            }
            try { result.stagePostRenderArmed = registeredPostRender(director, playable, playableAsset, machine, rig,
              verifyOptics === true, kneeWindow ? nico : null, verifyStandingMic === true, verifyBackdrop === true,
              verifyMall === true, lightWindow ? registeredActorLighting : null); } catch (_) {}
          }
          if (floorWindow) {
            try { result.stageFloor = registeredStageFloor(ctx, rig); } catch (_) { result.stageFloor = null; }
          }
          if (shaftWindow) {
            try { result.stageShafts = registeredStageShafts(ctx, rig); } catch (_) { result.stageShafts = null; }
          }
          if (crackerWindow) {
            try { result.stageCracker = registeredCracker(ctx, rig); } catch (_) { result.stageCracker = null; }
          }
        }
      }
      if (withDepthProbe === true && result.stageLoaded && result.musicPlaying && !result.musicPaused &&
          (result.seconds <= 5 || result.seconds >= 45.7 && result.seconds <= 47 ||
            result.seconds >= 48 && result.seconds <= 50.35)) {
        try { result.cameraDepth = registeredCameraDepth(ctx, director); }
        catch (_) { result.cameraDepth = null; }
      }
      return result;
    });
  };
  rpc.exports.registeredstoprender = function () {
    registeredPendingRender = null;
    registeredLastRender = null;
    if (registeredRenderListener) registeredRenderListener.detach();
    registeredRenderListener = null;
  };
