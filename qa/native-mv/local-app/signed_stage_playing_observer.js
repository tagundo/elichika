  var stageCaptureHook = null, stageCaptureSamples = [];

  rpc.exports.stagecapturearm = function (requestedSeconds) {
    requireReady();
    if (!Number.isFinite(requestedSeconds) || requestedSeconds <= 0 || requestedSeconds >= 110.7)
      throw new Error("STAGE_CAPTURE_INVALID_TIME");
    return H.onMain(function () {
      if (stageCaptureHook) throw new Error("STAGE_CAPTURE_ALREADY_ARMED");
      var ctx = new Ctx("frame", {budget:{soft:250,hard:600}});
      var directors = readDirectors(ctx);
      var live = liveDirectors(ctx).filter(function (candidate) {
        var field = fieldAny(candidate, ["<TimelineDirector>k__BackingField", "timelineDirector", "playableDirector", "director"]);
        return directors.main && field && alive(field.value) && iid(field.value) === iid(directors.main.object);
      });
      if (live.length !== 1) throw new Error("STAGE_CAPTURE_NATIVE_DIRECTOR_MISSING");
      var manager = H.call(live[0], "get_CameraManager");
      var camera = H.call(H.call(manager, "get_MainCamera"), "get_Camera");
      if (!alive(camera)) throw new Error("STAGE_CAPTURE_NATIVE_CAMERA_MISSING");
      var tid = Process.getCurrentThreadId(), previous = directors.main.item.time;
      var callback = H.findClass("UnityEngine.Camera", true).method("FireOnPostRender", 1);
      if (!callback.isStatic || callback.parameters[0].type.name !== "UnityEngine.Camera" || callback.virtualAddress.isNull())
        throw new Error("STAGE_CAPTURE_NATIVE_RENDER_CALLBACK_MISSING");
      var effectPath = "/EntryPoint/Live/Stages/MainStage/Effect/";
      var paths = {standingMicrophone:effectPath + "fx_stg_so2035_01/root/microphone",
        donorDisplayMain:effectPath + "dis_01/main_01", donorDisplaySub:effectPath + "dis_01/sub_01"};
      var targets = {};
      Object.keys(paths).forEach(function (name) {
        try { targets[name] = resolvePath(ctx, paths[name]); } catch (_) { targets[name] = null; }
      });
      var members = memberList(ctx), actor = null, actorProbeError = false;
      if (members.length === 1 && members[0].memberId === 9 && members[0].suitId === 400092002) {
        try { actor = locateActorLighting(ctx, members[0]); } catch (_) { actorProbeError = true; }
      }
      var actorWindow = requestedSeconds >= 80 ? .90 : requestedSeconds === 2 ? .55 : .33;
      stageCaptureSamples = [];
      stageCaptureHook = Interceptor.attach(callback.virtualAddress, {
        onEnter: function (args) {
          this.matches = this.threadId === tid && args[0].equals(camera.handle);
        },
        onLeave: function () {
          if (!this.matches || stageCaptureSamples.length >= 180) return;
          try {
            var frameCtx = new Ctx("frame", {});
            var clock = readClockEnd(frameCtx, directors);
            if (clock.directorTime > previous) {
              previous = clock.directorTime;
              var frameTime = Date.now(), activeTargets = {};
              Object.keys(targets).forEach(function (name) {
                var target = targets[name];
                activeTargets[name] = alive(target) ? activeGo(frameCtx, target) : null;
              });
              var actorLighting = null;
              if (actor && Math.abs(clock.directorTime - requestedSeconds) <= actorWindow) {
                try { actorLighting = readActorLighting(frameCtx, actor); } catch (_) { actorProbeError = true; }
              }
              stageCaptureSamples.push({seconds:clock.directorTime, frame:clock.frameCount, atMs:frameTime,
                stageObjectsActive:activeTargets, actorLighting:actorLighting, actorLightingProbeError:actorProbeError});
            }
          } catch (_) {}
        }
      });
      return {heldSeconds:directors.main.item.time, nativeCamera:true, actorLightingBound:actor !== null};
    });
  };

  rpc.exports.stagecapturefinish = function () {
    if (stageCaptureHook) {
      stageCaptureHook.detach();
      stageCaptureHook = null;
    }
    var result = stageCaptureSamples;
    stageCaptureSamples = [];
    return result;
  };
