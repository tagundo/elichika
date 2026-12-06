  var stageCaptureHook = null, stageCaptureSamples = [];

  rpc.exports.stagecapturearm = function (requestedSeconds, actorSuit, actorShader, readAnyPlayingFrame, skipSkirt) {
    requireReady();
    if (!Number.isFinite(requestedSeconds) || requestedSeconds <= 0 || requestedSeconds >= 110.7)
      throw new Error("STAGE_CAPTURE_INVALID_TIME");
    var stockSuit = [400092001, 400092002].includes(actorSuit) && actorShader === "AS/Member";
    var scopedSuit = actorSuit === 1000930001 && /^Elichika\/Member\/elichika_mv_suit_93000_1_[0-9a-f]{16}$/.test(actorShader);
    if (!stockSuit && !scopedSuit)
      throw new Error("STAGE_CAPTURE_INVALID_ACTOR_PROFILE");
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
      var members = memberList(ctx), actor = null, actorProbeError = false, skirt = null;
      var actorIdentity = {members:members.length, memberId:null, suitId:null};
      if (members.length === 1) {
        actorIdentity.memberId = members[0].memberId;
        actorIdentity.suitId = members[0].suitId;
      }
      if (actorIdentity.memberId === 9) {
        try {
          actor = locateActorLighting(ctx, members[0], [actorShader, "AS/Member", "Hidden/InternalErrorShader",
            "Elichika/Member/elichika_mv_suit_93000_1_0ee810d2111877bc"]);
        } catch (_) { actorProbeError = true; }
        if (requestedSeconds >= 80 && skipSkirt !== true && actorIdentity.suitId === actorSuit) {
          try { skirt = locateNativeSkirt(ctx, members[0], live[0]); } catch (_) {}
        }
      }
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
              var actorLighting = null, cameraData = null, skirtSample = null;
              var inShot = readAnyPlayingFrame === true || (requestedSeconds >= 80 ? Math.abs(clock.directorTime - requestedSeconds) <= .85 :
                clock.directorTime >= .75 && clock.directorTime <= 3.4);
              if (actor && inShot) {
                try {
                  actorLighting = readActorLighting(frameCtx, actor);
                  cameraData = readDirectionalCamera(frameCtx, camera);
                } catch (_) { actorProbeError = true; }
              }
              if (skirt && inShot) {
                try { skirtSample = readNativeSkirt(frameCtx, skirt, clock.directorTime); } catch (_) {}
              }
              stageCaptureSamples.push({seconds:clock.directorTime, frame:clock.frameCount, atMs:frameTime,
                stageObjectsActive:activeTargets, camera:cameraData,
                actorLighting:actorLighting, actorLightingProbeError:actorProbeError, nativeSkirt:skirtSample});
            }
          } catch (_) {}
        }
      });
      return {heldSeconds:directors.main.item.time, nativeCamera:true, actorLightingBound:actor !== null,
        actorIdentity:actorIdentity, skirtProbeBound:skirt !== null};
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
