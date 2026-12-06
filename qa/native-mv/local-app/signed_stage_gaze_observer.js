  // Read the active native gaze clip and the two original iris transforms.
  function heldGazeCue(ctx, director, seconds) {
    var asset = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_playableAsset", director, []);
    if (!alive(asset) || H.fullType(asset) !== "UnityEngine.Timeline.TimelineAsset")
      throw new Error("HELD_GAZE_TIMELINE_MISSING");
    var lanes = timelineTracks(asset).filter(function (row) {
      return alive(row.track) && /(?:^|\.)MemberGazeTrack$/.test(H.fullType(row.track)) && fv(row.track, "m_Muted") === false;
    });
    if (lanes.length !== 1) throw new Error("HELD_GAZE_TRACK_AMBIGUOUS");
    var track = lanes[0].track, clips = listItems(fv(track, "m_Clips"), 1024), active = [];
    if (!clips.length || clips.total > 1024) throw new Error("HELD_GAZE_CLIPS_UNAVAILABLE");
    clips.forEach(function (clip) {
      var start = fv(clip, "m_Start"), duration = fv(clip, "m_Duration");
      if (!Number.isFinite(start) || !Number.isFinite(duration) || duration <= 0 || seconds < start || seconds >= start + duration) return;
      var playable = fv(clip, "m_Asset");
      if (!alive(playable) || !/(?:^|\.)MemberGazeClip$/.test(H.fullType(playable)))
        throw new Error("HELD_GAZE_PLAYABLE_MISMATCH");
      var target = numberField(playable, ["target"]), weight = numberField(playable, ["weightForDirection"]);
      if (!Number.isInteger(target) || !Number.isFinite(weight) || weight < 0 || weight > 1)
        throw new Error("HELD_GAZE_PLAYABLE_FIELDS_INVALID");
      if (weight > 0) active.push({start:start, duration:duration, target:target, weight:weight});
    });
    if (active.length > 1) throw new Error("HELD_GAZE_CUE_AMBIGUOUS");
    return {trackInstanceId:iid(track), timelineInstanceId:iid(asset), clipCount:clips.length,
      trackEnabled:true, active:active[0] || null};
  }

  function heldEyeBones(ctx, member, renderer) {
    var transform = H.findClass("UnityEngine.Transform", true), byName = {};
    function collect(components, names) {
      if (components.total > 512) return;
      components.filter(alive).forEach(function (node) {
        var name = stripName(nameOf(ctx, node));
        if (!names.includes(name)) return;
        var key = iid(node), previous = byName[name] || (byName[name] = {});
        previous[key] = node;
      });
    }
    try { collect(items(H.call(renderer, "get_bones"), 512), ["LeftEye1", "RightEye1", "Eye_Root"]); }
    catch (_) {}
    var root = resolvePath(ctx, member.root);
    var names = ["LeftEye1", "RightEye1", "Eye_Root"].filter(function (name) { return !byName[name]; });
    if (alive(root) && names.length)
      collect(componentsInChildren(ctx, root, transform, 512), names);
    function unique(name) {
      var matches = Object.values(byName[name] || {});
      return matches.length === 1 ? matches[0] : null;
    }
    return {leftEye:unique("LeftEye1"), rightEye:unique("RightEye1"), eyeRoot:unique("Eye_Root")};
  }

  function heldEyePose(ctx, bones) {
    var values = {};
    Object.keys(bones).forEach(function (key) {
      var node = bones[key];
      if (alive(node)) values[key] = transformOf(ctx, node, "heldGaze." + key, true);
    });
    return values;
  }
