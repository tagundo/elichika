  // Read-only tracing of the real original camera, with no compositor copies during play.
  var skirtTrace = null;

  rpc.exports.skirttracearm = function (phase, anchor) {
    requireReady();
    if (!Number.isFinite(anchor) || (phase === "continuous" ? anchor < 0 || anchor > .25 :
        phase !== "seek" || anchor < 77.5 || anchor > 79.5)) throw new Error("SKIRT_TRACE_BAD_REQUEST");
    return H.onMain(function () {
      if (skirtTrace) throw new Error("SKIRT_TRACE_ALREADY_RUNNING");
      var ctx = new Ctx("frame", {budget:{soft:250,hard:600}});
      var directors = readDirectors(ctx), main = directors.main;
      if (!main || !main.item.heldByLiveDirector || Math.abs(main.item.duration - 110.7) > .1 ||
          !main.item.state || main.item.state.n !== "Paused" || Math.abs(main.item.time-anchor) > .07)
        throw new Error("SKIRT_TRACE_UNSETTLED_ORIGINAL_TRANSPORT");
      var live = liveDirectors(ctx).filter(function (candidate) {
        var field = fieldAny(candidate, ["<TimelineDirector>k__BackingField", "timelineDirector", "playableDirector", "director"]);
        return field && alive(field.value) && iid(field.value) === iid(main.object);
      });
      var members = memberList(ctx);
      if (live.length !== 1 || members.length !== 1 || members[0].memberId !== 9 || members[0].suitId !== 1000930001)
        throw new Error("SKIRT_TRACE_WRONG_ACTOR_OR_SUIT");
      var source = locateNativeSkirt(ctx, members[0], live[0]);
      if (!source) throw new Error("SKIRT_TRACE_STOCK_RIG_MISSING");
      var firstMode = H.call(source.group, "GetSkirtSafeMode");
      var costumeDisable = H.call(source.manager, "get_SkirtsafeDisable");
      if (firstMode !== false || costumeDisable !== false) throw new Error("SKIRT_TRACE_UNEXPECTED_STOCK_MODE");
      var manager = H.call(live[0], "get_CameraManager");
      var camera = H.call(H.call(manager, "get_MainCamera"), "get_Camera");
      var callback = H.findClass("UnityEngine.Camera", true).method("FireOnPostRender", 1);
      if (!alive(camera) || !callback.isStatic || callback.parameters[0].type.name !== "UnityEngine.Camera" || callback.virtualAddress.isNull())
        throw new Error("SKIRT_TRACE_NATIVE_CAMERA_MISSING");
      var tips = [source.skirt.SkirtA1_Dyna.tip, source.skirt.LeftSkirtB1_Dyna.tip, source.skirt.RightSkirtB1_Dyna.tip];
      var thread = Process.getCurrentThreadId();
      var run = {phase:phase, anchor:anchor, source:source, latest:main.item.time, firstPlaying:null,
        latestSample:-100, inflight:0, dropped:0, rows:[], hook:null};
      var transform = "UnityEngine.Transform", time = "UnityEngine.Time";
      run.hook = Interceptor.attach(callback.virtualAddress, {
        onEnter: function (args) { this.match = this.threadId === thread && args[0].equals(camera.handle); },
        onLeave: function () {
          if (!this.match) return;
          try {
            var frame = new Ctx("frame", {}), clock = readClockEnd(frame, directors), t = clock.directorTime;
            if (!Number.isFinite(t) || t <= run.latest) return;
            run.latest = t;
            run.inflight++;
            if (run.firstPlaying === null) run.firstPlaying = t;
            var inWindow = (phase === "continuous" && (t <= 3.3 || (t >= 44.2 && t <= 45.1) || (t >= 77.4 && t <= 78.1))) ||
              (t >= 78.4 && t <= 82.7);
            if (!inWindow || t - run.latestSample < .04 || run.rows.length >= 400) return;
            run.latestSample = t;
            var pos = function (object) { return g(frame, transform, "get_position", object, rd(frame, 3, 8)); };
            var rot = function (object) { return g(frame, transform, "get_rotation", object, rd(frame, 4, 8)); };
            run.rows.push({seconds:t, frame:clock.frameCount, wallSeconds:clock.realtimeSinceStartup,
              deltaTime:g(frame, time, "get_deltaTime", null, function (value) { return num(frame, value, "skirt.deltaTime", 8); }),
              hips:pos(source.hips), hipsRotation:rot(source.hips), thighRotations:source.knees.map(rot),
              skirtTips:tips.map(pos), safeSwingBone:H.call(source.group, "GetSkirtSafeMode"),
              costumeSkirtSafeDisabled:H.call(source.manager, "get_SkirtsafeDisable")});
          } catch (_) { run.dropped++; }
        }
      });
      skirtTrace = run;
      return {phase:phase, heldSeconds:main.item.time, memberId:source.memberId, suitId:source.suitId,
        nativeCamera:true, safeSwingBone:firstMode, costumeSkirtSafeDisabled:costumeDisable};
    });
  };

  rpc.exports.skirttraceprogress = function () {
    return skirtTrace && {latest:skirtTrace.latest, nativePlayingFrames:skirtTrace.inflight, observedRows:skirtTrace.rows.length};
  };

  rpc.exports.skirttracefinish = function () {
    if (!skirtTrace) return null;
    var run = skirtTrace;
    skirtTrace = null;
    run.hook.detach();
    return {phase:run.phase, anchor:run.anchor, firstPlaying:run.firstPlaying, lastPlaying:run.latest,
      nativePlayingFrames:run.inflight, dropped:run.dropped, rows:run.rows};
  };
