  // Inserted only in the private standalone QA observer copy.
  function registeredStageFloor(ctx, stage) {
    // Resolve the actual additive scene's root, which the Timeline binder addresses
    // below /EntryPoint/Live/Stages/MainStage rather than in the actor hierarchy.
    var roots = items(H.call(stage, "GetRootGameObjects"), 32).filter(function (root) {
      return alive(root) && nameOf(ctx, root) === "bg0006_01_mdl";
    });
    if (roots.length !== 1) return null;
    var floor = refValue(inv(ctx, "UnityEngine.Transform", "Find", trOf(ctx, roots[0]),
      [Il2Cpp.string("ElichikaStageRig/bml_axisNode/LiveStage_root/Glow_Floor_A")]));
    if (!floor || !activeGo(ctx, floor)) return null;
    var position = raw(ctx, inv(ctx, "UnityEngine.Transform", "get_localPosition", floor), 3, "stageFloor", 9);
    return position ? {instanceId: iid(floor), z: position[2]} : null;
  }

  rpc.exports.registeredmv = function (withStageTransform) {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("frame", {}), result = {scene: H.metadata().scene};
      if (result.scene !== "LiveMv" && result.scene !== "LiveMvCore") return result;
      var directors = liveDirectors(ctx);
      var sceneObjects = instances(ctx, H.findClass("LLAS.Scene.Live.Live3DScene", true), 8)
        .filter(function (item) { return activeGo(ctx, item); });
      if (directors.length !== 1 || sceneObjects.length !== 1) return result;
      var director = directors[0], selection = fv(director, "asset");
      var playable = H.call(director, "get_TimelineDirector");
      var machine = H.call(director, "get_MusicMachine");
      if (!isObj(selection) || !alive(playable) || !isObj(machine)) return result;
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
      result.seconds = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_time", playable);
      result.duration = inv(ctx, "UnityEngine.Playables.PlayableDirector", "get_duration", playable);
      result.director = iid(playable);
      result.musicMs = H.call(machine, "get_MusicPlayingTime");
      result.musicPlaying = H.call(machine, "get_IsPlayingMusic") === true;
      result.frame = inv(ctx, "UnityEngine.Time", "get_frameCount", null);
      if (withStageTransform === true && result.stageLoaded && result.stage === "bg0006_01_s1" && result.musicPlaying &&
          (result.seconds <= 5 || result.seconds >= 45.7 && result.seconds <= 50.35)) {
        try { result.stageFloor = registeredStageFloor(ctx, stage); }
        catch (_) { result.stageFloor = null; }
      }
      return result;
    });
  };
