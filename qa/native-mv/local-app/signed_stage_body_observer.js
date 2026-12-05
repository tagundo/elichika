  // Temporary signed Stage QA. The UI stays in control of playback.
  var stageBodyHook = null;
  var stageBodyRequest = null;
  var stageBodyPaths = __STAGE_BODY_PATHS__;

  function stageBodyFrame(request) {
    var ctx = new Ctx("frame", {budget:{soft:150,hard:300}});
    var clock = readClockEnd(ctx, request.directors);
    if (typeof clock.directorTime !== "number" || typeof clock.frameCount !== "number") return;
    request.latest = clock.directorTime;
    if (request.samples.length >= 45 || request.frames.has(clock.frameCount) || request.lastSample === clock.directorTime ||
        !request.points.some(function (point) { return Math.abs(point - clock.directorTime) <= .30; })) return;
    var joints = {}, transform = "UnityEngine.Transform";
    Object.keys(request.joints).forEach(function (key) {
      var tr = request.joints[key];
      joints[key] = {
        position: g(ctx, transform, "get_position", tr, rd(ctx, 3, 9)),
        localRotation: g(ctx, transform, "get_localRotation", tr, rd(ctx, 4, 9)),
        localPosition: g(ctx, transform, "get_localPosition", tr, rd(ctx, 3, 9))
      };
    });
    joints.hips.rotation = g(ctx, transform, "get_rotation", request.joints.hips, rd(ctx, 4, 9));
    var end = readClockEnd(ctx, request.directors);
    if (clock.frameCount !== end.frameCount || clock.directorTime !== end.directorTime) {
      request.discarded++;
      return;
    }
    request.frames.add(clock.frameCount);
    request.lastSample = clock.directorTime;
    request.samples.push({mainCameraPostRender:true, unityFrame:clock.frameCount, seconds:clock.directorTime, joints:joints});
  }

  rpc.exports.signedstagearmbody = function (points) {
    requireReady();
    if (!Array.isArray(points) || points.length < 1 || points.length > 4 ||
        !points.every(function (p) { return typeof p === "number" && p > 0 && p < 110.7; })) throw new Error("INVALID_BODY_POINTS");
    return H.onMain(function () {
      var ctx = new Ctx("frame", {budget:{soft:300,hard:650}});
      var directors = readDirectors(ctx);
      var candidates = liveDirectors(ctx);
      if (!directors.main || !directors.main.item.heldByLiveDirector) throw new Error("BODY_DIRECTOR_UNAVAILABLE");
      var live = candidates.filter(function (candidate) {
        var field = fieldAny(candidate, ["<TimelineDirector>k__BackingField", "timelineDirector", "playableDirector", "director"]);
        return field && alive(field.value) && iid(field.value) === iid(directors.main.object);
      });
      if (live.length !== 1) throw new Error("BODY_DIRECTOR_IDENTITY_MISMATCH");
      var member = memberList(ctx);
      if (member.length !== 1 || member[0].memberId !== 9) throw new Error("BODY_NICO_UNAVAILABLE");
      var body = H.call(member[0].object, "get_BodyParts");
      var animator = H.call(body, "get_Animator");
      var root = trOf(ctx, animator);
      if (!alive(root) || !activeGo(ctx, animator)) throw new Error("BODY_ANIMATOR_UNAVAILABLE");
      var joints = {};
      Object.keys(stageBodyPaths).forEach(function (key) {
        var bone = refValue(inv(ctx, "UnityEngine.Transform", "Find", root, [Il2Cpp.string(stageBodyPaths[key])]));
        if (alive(bone)) joints[key] = bone;
        else if (!key.endsWith("ToeEnd")) throw new Error("BODY_JOINT_UNAVAILABLE_" + key.toUpperCase());
      });
      var manager = H.call(live[0], "get_CameraManager");
      var camera = H.call(H.call(manager, "get_MainCamera"), "get_Camera");
      if (!alive(camera)) throw new Error("BODY_CAMERA_UNAVAILABLE");
      if (!stageBodyHook) {
        var callback = H.findClass("UnityEngine.Camera", true).method("FireOnPostRender", 1);
        if (!callback.isStatic || callback.parameters[0].type.name !== "UnityEngine.Camera" || callback.virtualAddress.isNull())
          throw new Error("BODY_RENDER_CALLBACK_UNAVAILABLE");
        stageBodyHook = Interceptor.attach(callback.virtualAddress, {
          onEnter: function (args) {
            var request = stageBodyRequest;
            this.capture = request && this.threadId === request.tid && args[0].equals(request.camera) ? request : null;
          },
          onLeave: function () {
            if (!this.capture || this.capture !== stageBodyRequest) return;
            try { stageBodyFrame(this.capture); } catch (_) { this.capture.discarded++; }
          }
        });
      }
      stageBodyRequest = {tid:Process.getCurrentThreadId(), camera:camera.handle, points:points, directors:directors,
        joints:joints, latest:null, lastSample:null, discarded:0, frames:new Set(), samples:[]};
      return {mainThread:true, memberId:member[0].memberId, jointCount:Object.keys(joints).length,
        animatorInstanceId:iid(animator), cameraInstanceId:iid(camera), directorTime:directors.main.item.time};
    });
  };

  rpc.exports.signedstagebodyprogress = function () {
    var request = stageBodyRequest;
    return request && {latestSeconds:request.latest, frames:request.samples.length};
  };

  rpc.exports.signedstagebodyfinish = function () {
    var request = stageBodyRequest;
    stageBodyRequest = null;
    if (stageBodyHook) {
      stageBodyHook.detach();
      stageBodyHook = null;
    }
    return request && {samples:request.samples, discarded:request.discarded};
  };
