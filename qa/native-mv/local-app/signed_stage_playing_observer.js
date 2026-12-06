  var stageCaptureHook = null, stageCaptureSamples = [];

  rpc.exports.stagecapturearm = function () {
    requireReady();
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
              stageCaptureSamples.push({seconds:clock.directorTime, frame:clock.frameCount, atMs:frameTime,
                stageObjectsActive:activeTargets});
            }
          } catch (_) {}
        }
      });
      return {heldSeconds:directors.main.item.time, nativeCamera:true};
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
