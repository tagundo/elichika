  // Inserted only in the private standalone QA observer copy.
  var registeredMachine = null, registeredNonce = null, registeredGeneration = 0;
  ALLOW["UnityEngine.Shader"].push("GetGlobalTexture");
  SIG["UnityEngine.Shader::GetGlobalTexture"] = INT;
  ALLOW["UnityEngine.RenderTexture"].push("get_depth", "IsCreated");
  ALLOW["UnityEngine.Mesh"].push("get_vertexCount");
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

  function registeredStageRig(ctx, stage) {
    // Resolve the actual additive scene's root, which the Timeline binder addresses
    // below /EntryPoint/Live/Stages/MainStage rather than in the actor hierarchy.
    var roots = items(H.call(stage, "GetRootGameObjects"), 32).filter(function (root) {
      return alive(root) && nameOf(ctx, root) === "bg0006_01_mdl";
    });
    if (roots.length !== 1) return null;
    return refValue(inv(ctx, "UnityEngine.Transform", "Find", trOf(ctx, roots[0]), [Il2Cpp.string("ElichikaStageRig")]));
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
        encoded >= 0 && encoded < 8192 ? encoded - 1 : null,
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

  rpc.exports.registeredmv = function (withStageTransform, withDepthProbe, withStageShafts, withCracker) {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("frame", {}), result = {scene: H.metadata().scene};
      if (result.scene !== "LiveMv" && result.scene !== "LiveMvCore") return result;
      var directors = liveDirectors(ctx);
      if (directors.length !== 1) return result;
      var director = directors[0];
      var playable = H.call(director, "get_TimelineDirector");
      var machine = H.call(director, "get_MusicMachine");
      if (!alive(playable) || !isObj(machine) || !registeredClock(ctx, result, playable, machine)) return result;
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
      result.boundMembers = memberList(ctx).map(function (member) {
        return {memberId: member.memberId, suitId: member.suitId};
      });
      result.duration = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_duration", playable);
      if (result.stageLoaded && result.stage === "bg0006_01_s1" && result.musicPlaying) {
        var floorWindow = withStageTransform === true && (result.seconds <= 5 || result.seconds >= 45.7 && result.seconds <= 50.35);
        var shaftWindow = withStageShafts === true && !result.musicPaused &&
          (result.seconds >= 45.7 && result.seconds <= 47 || result.seconds >= 48.16 && result.seconds <= 50.35);
        var crackerWindow = withCracker === true && !result.musicPaused && [48, 79.2].some(function (cue) {
          var offset = Math.abs(result.seconds - cue);
          return offset >= .099999 && offset <= 2.000001;
        });
        if (floorWindow || shaftWindow || crackerWindow) {
          var rig = null;
          try { rig = registeredStageRig(ctx, stage); } catch (_) {}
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

  // ---------------------------------------------------------------- stored SIFAC stage takes (QA only, G6)
  // A per-frame ring for the stored take device check: Time.frameCount, PlayableDirector.time (double), the raw
  // float32 local TRS of chosen stored joints (one varying joint per stored group or chunk) and main-layer probes,
  // and the input weights of the stage output's AnimationLayerMixerPlayable; once per director, the child
  // override tracks' TimelineClips as read back at runtime and the graph's outputs. Everything is read-only:
  // Unity getters through inv() (ALLOW), Timeline fields through fv(), and the playable graph through the exact
  // read-only engine internal calls below (no Set*), each only after an IsValid check and inside its bounds,
  // so no engine call can raise. Playable handles are plain {pointer, version} structs that the engine
  // versions; they are the only state kept across frames and are re-checked with IsValid every frame.
  var TAKE_ICALLS = {
    "UnityEngine.Playables.PlayableDirector::GetGraphHandle_Injected": ["void", ["pointer", "pointer"]],
    "UnityEngine.Playables.PlayableGraph::IsValid_Injected": ["bool", ["pointer"]],
    "UnityEngine.Playables.PlayableGraph::GetOutputCount_Injected": ["int", ["pointer"]],
    "UnityEngine.Playables.PlayableGraph::GetOutputInternal_Injected": ["bool", ["pointer", "int", "pointer"]],
    "UnityEngine.Playables.PlayableOutputHandle::IsValid_Injected": ["bool", ["pointer"]],
    "UnityEngine.Playables.PlayableOutputHandle::GetPlayableOutputType_Injected": ["pointer", ["pointer"]],
    "UnityEngine.Playables.PlayableOutputHandle::GetSourcePlayable_Injected": ["void", ["pointer", "pointer"]],
    "UnityEngine.Playables.PlayableOutputHandle::GetSourceOutputPort_Injected": ["int", ["pointer"]],
    "UnityEngine.Playables.PlayableOutputHandle::GetWeight_Injected": ["float", ["pointer"]],
    "UnityEngine.Animations.AnimationPlayableOutput::InternalGetTarget": ["pointer", ["pointer"]],
    "UnityEngine.Playables.PlayableHandle::IsValid_Injected": ["bool", ["pointer"]],
    "UnityEngine.Playables.PlayableHandle::GetPlayableType_Injected": ["pointer", ["pointer"]],
    "UnityEngine.Playables.PlayableHandle::GetInputCount_Injected": ["int", ["pointer"]],
    "UnityEngine.Playables.PlayableHandle::GetInputHandle_Injected": ["void", ["pointer", "int", "pointer"]],
    "UnityEngine.Playables.PlayableHandle::GetInputWeightFromIndex_Injected": ["float", ["pointer", "int"]]
  };
  var TAKE_RING = 4096, TAKE_ERRORS = 16, TAKE_JOINTS = 16, TAKE_PROBES = 16, TAKE_LAYERS = 16;
  var TAKE_TRACKS = 512, TAKE_TRACK_DEPTH = 8, TAKE_READS = 64;
  var TAKE_FIELDS = ["frame", "directorTime", "unityTime", "deltaTime", "realtime", "joints", "probes", "weights"];
  var TAKE = { ring: [], dropped: 0, duplicates: 0, running: false, armed: false, stopped: false, leaseUntil: 0,
    leaseFrame: -1, ticks: 0, starts: 0, errors: 0, lastError: null, lastFrame: null, spec: null, director: null,
    loads: [], graph: null, searches: 0, readGraph: null, reads: 0 };
  var takeFunctions = {};

  function takeIcall(name) {
    var spec = TAKE_ICALLS[name];
    if (!spec || DENY.test(String(name).split("::")[1] || "")) throw new Error("MVDUMP_POLICY_NOT_ALLOWED:" + name);
    if (!takeFunctions.hasOwnProperty(name)) {
      var entry = null, api = typeof Il2Cpp !== "undefined" ? Il2Cpp.api : null;
      if (api && api.resolveInternalCall) {
        var handle = api.resolveInternalCall(Memory.allocUtf8String(name));
        if (handle && !handle.isNull()) entry = new NativeFunction(handle, spec[0], spec[1]);
      }
      takeFunctions[name] = entry;
    }
    if (!takeFunctions[name]) throw new Error("MVDUMP_ICALL_UNAVAILABLE:" + name);
    return takeFunctions[name];
  }
  function takeCall(ctx, name) {
    var fn = takeIcall(name), args = Array.prototype.slice.call(arguments, 2);
    if (ctx) ctx.calls++;
    return fn.apply(null, args);
  }
  // A 16-byte engine handle struct (IntPtr m_Handle, UInt32 m_Version) as plain JSON, and back.
  function handleOf(memory) { return { pointer: memory.readPointer().toString(), version: memory.add(8).readU32() }; }
  function handleMemory(handle) {
    var memory = Memory.alloc(16);
    memory.writePointer(ptr(handle.pointer));
    memory.add(8).writeU32(handle.version);
    return memory;
  }
  function validPlayable(ctx, handle) {
    return !!handle && !!takeCall(ctx, "UnityEngine.Playables.PlayableHandle::IsValid_Injected", handleMemory(handle));
  }
  function typeObject(name) {
    var klass = H.findClass(name, true);
    return klass ? klass.type.object.handle : null;
  }
  function f32s(value, count) {
    if (!value || !value.handle || (typeof value.isNull === "function" && value.isNull())) return null;
    var out = [];
    for (var i = 0; i < count; i++) {
      var n = value.handle.add(4 * i).readFloat();
      out.push(isFinite(n) ? n : null);
    }
    return out;
  }
  function takeDirector(ctx) {
    var klass = cls(ctx, "LiveMusicMachine"), machine = klass ? liveRef(staticValue(klass, "instance")) : null;
    var sync = machine ? synchronizerOf(machine) : null;
    return sync ? liveRef(fv(sync, "timelineDirector")) : null;
  }
  function takeRig(ctx, spec) {
    var go = refValue(inv(ctx, "UnityEngine.GameObject", "Find", null, [Il2Cpp.string(spec.rig)]));
    return alive(go) ? trOf(ctx, go) : null;
  }
  function takeChild(ctx, rig, path) {
    var child = path ? refValue(inv(ctx, "UnityEngine.Transform", "Find", rig, [Il2Cpp.string(path)])) : rig;
    return alive(child) ? child : null;
  }
  function takeJoint(ctx, rig, path) {
    var joint = takeChild(ctx, rig, path), T = "UnityEngine.Transform";
    if (!joint) return null;
    var position = f32s(inv(ctx, T, "get_localPosition", joint), 3), rotation = f32s(inv(ctx, T, "get_localRotation", joint), 4);
    var scale = f32s(inv(ctx, T, "get_localScale", joint), 3);
    return position && rotation && scale ? position.concat(rotation, scale) : null;
  }
  function takeProbe(ctx, rig, probe) {
    var node = takeChild(ctx, rig, probe.path), T = "UnityEngine.Transform";
    if (!node) return null;
    if (probe.kind === "localPosition" || probe.kind === "localScale") return f32s(inv(ctx, T, "get_" + probe.kind, node), 3);
    if (probe.kind === "localRotation") return f32s(inv(ctx, T, "get_localRotation", node), 4);
    var go = refValue(inv(ctx, "UnityEngine.Component", "get_gameObject", node));
    if (probe.kind === "activeSelf") return alive(go) ? !!inv(ctx, "UnityEngine.GameObject", "get_activeSelf", go) : null;
    if (probe.kind !== "materialFloat" && probe.kind !== "materialColor") return null;
    var draws = componentsOf(ctx, node, H.findClass("UnityEngine.Renderer", true), 1);
    var materials = draws.length === 1 ? items(inv(ctx, "UnityEngine.Renderer", "get_sharedMaterials", draws[0]), 4) : [];
    var material = materials.length ? materials[Math.min(materials.length - 1, probe.material || 0)] : null;
    var id = inv(ctx, "UnityEngine.Shader", "PropertyToID", null, [Il2Cpp.string(probe.property)]);
    if (!alive(material) || !inv(ctx, "UnityEngine.Material", "HasProperty", material, [id])) return null;
    return probe.kind === "materialFloat" ? inv(ctx, "UnityEngine.Material", "GetFloat", material, [id])
      : f32s(inv(ctx, "UnityEngine.Material", "GetColor", material, [id]), 4);
  }

  // Every track of the asset with its parent, through m_Tracks / m_Children. The dump's timelineTracks stops at depth
  // 3, and the stock stage track already sits at depth 3 (StageEffect/Expert/Control/fx_stg_..._root), so its child
  // override tracks are at depth 4: this walk goes to TAKE_TRACK_DEPTH, bounded by TAKE_TRACKS entries.
  function takeTrackList(asset) {
    var out = [];
    function visit(track, depth, parent) {
      if (!isObj(track) || out.length >= TAKE_TRACKS) return;
      out.push({ track: track, depth: depth, parent: parent });
      var own = out.length - 1;
      if (depth < TAKE_TRACK_DEPTH) listItems(fv(track, "m_Children"), 64).forEach(function (child) { visit(child, depth + 1, own); });
    }
    listItems(fv(asset, "m_Tracks"), 128).forEach(function (track) { visit(track, 0, null); });
    return out;
  }
  // The child override tracks under their parent AnimationTrack, read through fields after the graph was built.
  function takeTracks(ctx, director, prefix) {
    var asset = g(ctx, "UnityEngine.Playables.PlayableDirector", "get_playableAsset", director);
    if (!alive(asset)) return { missing: "playableAsset" };
    var tracks = takeTrackList(asset), out = { tracks: [], walked: tracks.length };
    function number(clip, name) { var v = fv(clip, name); return typeof v === "number" && isFinite(v) ? v : null; }
    tracks.forEach(function (entry) {
      var track = entry.track, name = alive(track) ? nameOf(ctx, track) : null;
      if (entry.parent === null || typeof name !== "string" || name.indexOf(prefix) !== 0) return;
      var parent = tracks[entry.parent].track;
      var row = { name: name, depth: entry.depth, parent: alive(parent) ? nameOf(ctx, parent) : null,
        parentChildren: listItems(fv(parent, "m_Children"), 64).total, class: H.fullType(track), clips: [] };
      var clips = listItems(fv(track, "m_Clips"), 4096);
      row.clipCount = clips.total !== undefined ? clips.total : clips.length;
      clips.forEach(function (clip) {
        if (!isObj(clip)) return;
        var playable = fv(clip, "m_Asset"), animation = alive(playable) ? fv(playable, "m_Clip") : null;
        row.clips.push({ start: number(clip, "m_Start"), duration: number(clip, "m_Duration"),
          clipIn: number(clip, "m_ClipIn"), timeScale: number(clip, "m_TimeScale"),
          preExtrapolationMode: enumInt(fv(clip, "m_PreExtrapolationMode")),
          postExtrapolationMode: enumInt(fv(clip, "m_PostExtrapolationMode")),
          preExtrapolationTime: number(clip, "m_PreExtrapolationTime"),
          postExtrapolationTime: number(clip, "m_PostExtrapolationTime"),
          easeIn: number(clip, "m_EaseInDuration"), easeOut: number(clip, "m_EaseOutDuration"),
          blendIn: number(clip, "m_BlendInDuration"), blendOut: number(clip, "m_BlendOutDuration"),
          name: str(fv(clip, "m_DisplayName")), animation: alive(animation) ? nameOf(ctx, animation) : null });
      });
      out.tracks.push(row);
    });
    return out;
  }

  // The graph's outputs, the AnimationPlayableOutput of the stage rig and the layer mixer below its track port.
  function takeGraph(ctx, director, spec) {
    var graph = Memory.alloc(16), D = "UnityEngine.Playables.PlayableDirector";
    if (!alive(director) || !isA(director, H.findClass(D, true))) return { missing: "director" };
    takeCall(ctx, D + "::GetGraphHandle_Injected", director.handle, graph);
    if (!takeCall(ctx, "UnityEngine.Playables.PlayableGraph::IsValid_Injected", graph)) return { missing: "graph" };
    var count = takeCall(ctx, "UnityEngine.Playables.PlayableGraph::GetOutputCount_Injected", graph);
    var animationOutput = typeObject("UnityEngine.Animations.AnimationPlayableOutput");
    var layerMixer = typeObject("UnityEngine.Animations.AnimationLayerMixerPlayable");
    var out = { handle: handleOf(graph), outputCount: count, outputs: [], stage: null,
      types: { animationOutput: !!animationOutput, layerMixer: !!layerMixer } };
    for (var i = 0; i < Math.min(count, 64); i++) {
      var output = Memory.alloc(16), row = { index: i };
      takeCall(ctx, "UnityEngine.Playables.PlayableGraph::GetOutputInternal_Injected", graph, i, output);
      out.outputs.push(row);
      if (!takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::IsValid_Injected", output)) continue;
      var type = takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::GetPlayableOutputType_Injected", output);
      row.animation = !!animationOutput && !type.isNull() && type.equals(animationOutput);
      row.weight = takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::GetWeight_Injected", output);
      if (!row.animation) continue;
      var target = takeCall(ctx, "UnityEngine.Animations.AnimationPlayableOutput::InternalGetTarget", output);
      var animator = target.isNull() ? null : new Il2Cpp.Object(target);
      row.target = alive(animator) ? nameOf(ctx, animator) : null;
      if (row.target !== spec.rig || out.stage) continue;
      var source = Memory.alloc(16);
      takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::GetSourcePlayable_Injected", output, source);
      var port = takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::GetSourceOutputPort_Injected", output);
      var stage = { output: handleOf(output), outputIndex: i, timeline: handleOf(source), port: port, chain: [], mixer: null };
      var node = stage.timeline, index = port;
      for (var depth = 0; depth < 6 && validPlayable(ctx, node); depth++) {
        var memory = handleMemory(node), inputs = takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputCount_Injected", memory);
        if (index >= inputs) break;
        var child = Memory.alloc(16);
        takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputHandle_Injected", memory, index, child);
        node = handleOf(child);
        if (!validPlayable(ctx, node)) break;
        var childMemory = handleMemory(node);
        var childType = takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetPlayableType_Injected", childMemory);
        var childInputs = takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputCount_Injected", childMemory);
        var isLayer = !!layerMixer && !childType.isNull() && childType.equals(layerMixer);
        stage.chain.push({ inputs: childInputs, layerMixer: isLayer });
        // Without the layer mixer type in the metadata, the first node that mixes several inputs stands in.
        if (isLayer || (!layerMixer && childInputs > 1)) { stage.mixer = node; stage.mixerBy = isLayer ? "type" : "inputs"; break; }
        if (childInputs !== 1) break;
        index = 0;
      }
      out.stage = stage;
    }
    return out;
  }
  function takeWeights(ctx, stage) {
    if (!stage || !stage.mixer || !validPlayable(ctx, stage.mixer) || !validPlayable(ctx, stage.timeline)) return null;
    var output = handleMemory(stage.output), mixer = handleMemory(stage.mixer), timeline = handleMemory(stage.timeline);
    if (!takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::IsValid_Injected", output)) return null;
    var inputs = takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputCount_Injected", mixer), layers = [];
    for (var i = 0; i < Math.min(inputs, TAKE_LAYERS); i++) {
      layers.push(takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputWeightFromIndex_Injected", mixer, i));
    }
    var trackInputs = takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputCount_Injected", timeline);
    return { output: takeCall(ctx, "UnityEngine.Playables.PlayableOutputHandle::GetWeight_Injected", output),
      track: stage.port < trackInputs ? takeCall(ctx, "UnityEngine.Playables.PlayableHandle::GetInputWeightFromIndex_Injected",
        timeline, stage.port) : null, layerCount: inputs, layers: layers };
  }

  function takeRow(ctx, spec) {
    var T = "UnityEngine.Time", director = takeDirector(ctx), row = [null, null, null, null, null, null, null, null];
    row[0] = inv(ctx, T, "get_frameCount", null, []);
    row[2] = inv(ctx, T, "get_time", null, []);
    row[3] = inv(ctx, T, "get_deltaTime", null, []);
    row[4] = inv(ctx, T, "get_realtimeSinceStartup", null, []);
    if (!director) return row;
    row[1] = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_time", director, []);
    var id = iid(director);
    if (TAKE.director !== id) { TAKE.director = id; TAKE.graph = null; TAKE.searches = 0; TAKE.readGraph = null; TAKE.reads = 0; }
    // Discover the stage output once its graph exists (and again if the engine rebuilds it).
    var load = { frame: row[0], directorTime: row[1], realtime: row[4], director: id }, logged = false;
    if ((!TAKE.graph || !TAKE.graph.stage || !TAKE.graph.stage.mixer || !validPlayable(ctx, TAKE.graph.stage.mixer)) &&
        TAKE.searches < 64) {
      TAKE.searches++;
      logged = true;
      try { TAKE.graph = load.graph = takeGraph(ctx, director, spec); } catch (error) { TAKE.graph = null; load.graphError = short(error); }
    }
    // Read the child tracks back once per built graph: the clip rows are read after the graph was built from them.
    // The readback reads Timeline fields only, so it does not wait for the layer mixer walk: a graph whose walk
    // finds no stage mixer (or throws once the director plays) is still read back.
    var graphKey = TAKE.graph && TAKE.graph.handle ? TAKE.graph.handle.pointer + ":" + TAKE.graph.handle.version
      : (load.graphError && typeof row[1] === "number" && row[1] > 0 ? "playing" : null);
    if (graphKey !== null && graphKey !== TAKE.readGraph && TAKE.reads < TAKE_READS) {
      TAKE.reads++;
      TAKE.readGraph = graphKey;
      logged = true;
      try { load.tracks = takeTracks(ctx, director, spec.trackPrefix); } catch (error) { load.tracksError = short(error); }
    }
    if (logged) TAKE.loads.push(load);
    var rig = takeRig(ctx, spec);
    if (rig) {
      row[5] = spec.joints.map(function (joint) { try { return takeJoint(ctx, rig, joint.path); } catch (_) { return null; } });
      row[6] = spec.probes.map(function (probe) { try { return takeProbe(ctx, rig, probe); } catch (_) { return null; } });
    }
    try { row[7] = takeWeights(ctx, TAKE.graph && TAKE.graph.stage); } catch (error) { ctx.err("weights", error); }
    return row;
  }
  function takeArm() {
    TAKE.armed = true; TAKE.running = true;
    H.onMain(takeTick).then(null, function (error) { TAKE.armed = false; TAKE.running = false; TAKE.lastError = short(error); });
  }
  function takeTick() {
    TAKE.armed = false;
    if (TAKE.stopped || !TAKE.spec) { TAKE.running = false; return true; }
    var ctx = new Ctx("frame", { budget: { soft: 10, hard: 20 } }), row = null;
    try { row = takeRow(ctx, TAKE.spec); } catch (error) { TAKE.errors++; TAKE.lastError = short(error); }
    if (ctx.errors.length) { TAKE.errors++; TAKE.lastError = ctx.errors[0].at + ": " + ctx.errors[0].error; }
    if (row && typeof row[0] === "number") {
      if (TAKE.lastFrame !== null && row[0] <= TAKE.lastFrame) TAKE.duplicates++;
      else {
        TAKE.lastFrame = row[0];
        TAKE.ring.push(row);
        if (TAKE.ring.length > TAKE_RING) { TAKE.ring.shift(); TAKE.dropped++; }
      }
    }
    TAKE.ticks++;
    var frame = row ? row[0] : null;
    if (TAKE.stopped || Date.now() > TAKE.leaseUntil || (typeof frame === "number" && frame > TAKE.leaseFrame) ||
        TAKE.errors > TAKE_ERRORS) {
      TAKE.running = false;
      return true;
    }
    takeArm();
    return true;
  }
  function takeSpec(options) {
    var spec = options && typeof options === "object" ? options : {};
    function path(value) { return typeof value === "string" && value.length <= 512 && !/\\/.test(value) ? value : null; }
    var joints = Array.isArray(spec.joints) ? spec.joints.slice(0, TAKE_JOINTS) : [];
    var probes = Array.isArray(spec.probes) ? spec.probes.slice(0, TAKE_PROBES) : [];
    var kinds = ["localPosition", "localRotation", "localScale", "activeSelf", "materialFloat", "materialColor"];
    return { rig: typeof spec.rig === "string" && /^[A-Za-z0-9_-]{1,64}$/.test(spec.rig) ? spec.rig : "ElichikaStageRig",
      trackPrefix: typeof spec.trackPrefix === "string" && spec.trackPrefix ? spec.trackPrefix.slice(0, 64) : "ElichikaTake/",
      joints: joints.filter(function (joint) { return joint && path(joint.path) !== null; })
        .map(function (joint) { return { name: String(joint.name || joint.path).slice(0, 120), path: joint.path }; }),
      probes: probes.filter(function (probe) { return probe && path(probe.path) !== null && kinds.indexOf(probe.kind) >= 0 &&
          (probe.kind.indexOf("material") !== 0 || /^_[A-Za-z0-9_]{1,63}$/.test(String(probe.property))); })
        .map(function (probe) { return { name: String(probe.name || probe.path).slice(0, 120), path: probe.path, kind: probe.kind,
          property: probe.property, material: clampInt(probe.material, 0, 3, 0) }; }),
      leaseMs: clampInt(spec.leaseMs, 500, 60000, 5000), leaseFrames: clampInt(spec.leaseFrames, 1, 7200, 600) };
  }
  function takeDrain() {
    var out = { fields: TAKE_FIELDS.slice(), running: TAKE.running, stopped: TAKE.stopped, ticks: TAKE.ticks, starts: TAKE.starts,
      errors: TAKE.errors, lastError: TAKE.lastError, dropped: TAKE.dropped, duplicates: TAKE.duplicates, ring: TAKE_RING,
      joints: TAKE.spec ? TAKE.spec.joints : [], probes: TAKE.spec ? TAKE.spec.probes : [], loads: TAKE.loads, rows: TAKE.ring };
    TAKE.ring = []; TAKE.loads = []; TAKE.dropped = 0; TAKE.duplicates = 0;
    return out;
  }
  // {lease: spec} starts or renews the per-frame ring ({rig, trackPrefix, joints: [{name, path}], probes: [{name, path,
  // kind, property, material}], leaseMs, leaseFrames}; paths relative to the rig); {stop: true} ends it. Both return
  // (and empty) the rows and load readbacks gathered since the last drain.
  rpc.exports.registeredstoredtakes = function (options) {
    requireReady();
    options = options || {};
    return H.onMain(function () {
      if (options.stop === true) { TAKE.stopped = true; TAKE.leaseUntil = 0; return takeDrain(); }
      if (options.lease && typeof options.lease === "object") {
        var ctx = new Ctx("frame", { budget: { soft: 10, hard: 20 } }), spec = takeSpec(options.lease);
        TAKE.spec = spec;
        TAKE.stopped = false;
        TAKE.leaseUntil = Date.now() + spec.leaseMs;
        TAKE.leaseFrame = Number(inv(ctx, "UnityEngine.Time", "get_frameCount", null, [])) + spec.leaseFrames;
        if (TAKE.errors > TAKE_ERRORS) TAKE.errors = 0;
        if (!TAKE.running && !TAKE.armed) { TAKE.starts++; takeArm(); }
      }
      return takeDrain();
    });
  };
