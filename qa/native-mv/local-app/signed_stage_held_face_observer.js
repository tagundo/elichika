  // Read the actual authored main camera while normal Stage playback is paused.
  var heldFaceHook = null, heldFaceFrames = [];

  function heldFaceClock(ctx, directors, music) {
    var clock = readClockEnd(ctx, directors);
    var state = g(ctx, "UnityEngine.Playables.PlayableDirector", "get_state", directors.main.object, en("PlayState"));
    return {seconds:clock.directorTime, frame:clock.frameCount, playState:state && state.v,
      audioMs:H.call(music, "get_MusicPlayingTime"), audioPaused:H.call(music, "get_IsPausedMusic") === true};
  }

  function heldPropLighting(ctx, member) {
    var root = resolvePath(ctx, member.root);
    if (!alive(root)) return [];
    var renderer = "UnityEngine.Renderer", material = "UnityEngine.Material";
    var draws = componentsInChildren(ctx, root, H.findClass(renderer, true), 48);
    if (draws.total > 48) return [];
    var found = {};
    draws.filter(alive).forEach(function (draw) {
      if (!activeGo(ctx, draw) || inv(ctx, renderer, "get_enabled", draw) !== true ||
          inv(ctx, renderer, "get_isVisible", draw) !== true) return;
      items(inv(ctx, renderer, "get_sharedMaterials", draw), 16).filter(alive).forEach(function (slot) {
        var label = stripName(nameOf(ctx, slot));
        if (!['nicomic_mt', 'nicomic_fur_mt'].includes(label)) return;
        var shader = refValue(inv(ctx, material, "get_shader", slot));
        if (!alive(shader) || nameOf(ctx, shader) !== "AS/MemberProp") return;
        var tint = inv(ctx, material, "GetColor", slot, [propertyId(ctx, "_TintColor")]);
        var rim = inv(ctx, material, "GetFloat", slot, [propertyId(ctx, "_RimglightIntensity")]);
        found[label] = {materialAsset:label, shader:"AS/MemberProp",
          tint:raw(ctx, tint, 4, "heldProp.tint", 8), rimIntensity:num(ctx, rim, "heldProp.rim", 8)};
      });
    });
    return Object.values(found);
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

  rpc.exports.stageheldarm = function (targetSeconds, wantSuit, wantShader) {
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
              var props = [];
              try { props = heldPropLighting(read, members[0]); } catch (_) {}
              fixed = {actorLighting:readActorLighting(read, actor), memberSpots:spots, props:props,
                face:{bounds:g(read,"UnityEngine.Renderer","get_bounds",renderer,function (v) {
                    return raw(read, v, 6, "heldFace.bounds", 9);
                  }), weights:shape, weightCount:all.count}};
            }
            var row = {clock:clock, camera:cameraState, actorLighting:fixed.actorLighting,
              face:fixed.face, memberSpots:fixed.memberSpots, props:fixed.props,
              cameraPaused:H.call(manager,"get_IsPause") === true};
            heldFaceFrames.push(row);
            if (heldFaceFrames.length > 6) heldFaceFrames.shift();
          } catch (error) {
            heldFaceFrames.push({errorCode:1});
            if (heldFaceFrames.length > 6) heldFaceFrames.shift();
          }
        }
      });
      return {before:before, after:after, wokeCamera:woke,
        actorIdentity:{memberId:members[0].memberId,suitId:members[0].suitId}};
    });
  };

  rpc.exports.stageheldread = function () { return heldFaceFrames.slice(); };
  rpc.exports.stageheldfinish = function () {
    if (heldFaceHook) {
      heldFaceHook.detach();
      heldFaceHook = null;
    }
    heldFaceFrames = [];
  };
