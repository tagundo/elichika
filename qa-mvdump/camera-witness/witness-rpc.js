  // This is the isolated QA bundle. Runtime material registration IDs are
  // scoped to the observation and never exported as authored sort rules.
  var cameraWitness = null;
  rpc.exports.mvruntimeorderarmwindow = async function (options) {
    if (cameraWitness) throw Error("camera witness already armed");
    const cue = DISPLAY01.cues.find(item=>item.eventId===options?.eventId);
    display01Need(cue && cue.anchorKey===options.anchorKey, "unknown authored witness cue");
    const sampling=DISPLAY01.rolePresence?.find(row=>row.eventId===cue.eventId);
    display01Need(!!sampling===(options.rolePresence===true),"optional Camera1 host and bundle disagree");
    const witness = cue.primaryCapture;
    const branch = witness.actorBranch;
    const member = branch.slice("idol_".length);
    // The remaining authored roles, including the spark, are still present
    // in the live discovery and full batch when they actually submit.
    const selected = new Set([branch,`${branch}/circle_${member}`]);
    return globalThis.QA_MVDUMP_DISPLAY01_DISCOVERY.withOwner(options,(owner,snapshot)=>{
      display01Need(!cameraWitness,"camera witness already armed");
      const rows = [...selected].map(key=>snapshot.observedRoles.filter(row=>row.key===key));
      display01Need(rows.every(matches=>matches.length===1),"missing contested renderer roles in the live clone");
      // Diagnostic count order is always carrier, then its direct circle.
      const targets = rows.map(([row])=>({rendererInstanceId:row.rendererInstanceId,queue:2900,allMatchingDraws:true}));
      const first = Math.max(cue.startSeconds,witness.timeSeconds-0.095);
      const last = Math.min(cue.startSeconds+cue.durationSeconds,witness.timeSeconds+0.095);
      const provenance = {...snapshot.source,verifiedOwnerPath:snapshot.source.cameraOwnerPath,diagnoseMissingRoles:true};
      const primary={
        id:`display01-${cue.clipOrdinal}`,first,last,fps:witness.fps,nominalTick:witness.tick,targets,
      };
      let requests=[primary];
      if (sampling) {
        const [before,middle,after]=sampling.windows;
        display01Need(middle.id===primary.id && middle.first===first && middle.last===last &&
          middle.fps===primary.fps && middle.nominalTick===primary.nominalTick,"optional schedule changed the original window");
        requests=[{...before,targets},primary,{...after,targets}];
        provenance.supplementalWindowIds=[before.id,after.id];
      }
      const run = globalThis.AndroidCameraWitness.install(owner,provenance,requests);
      cameraWitness = {run,snapshot};
    });
  };
  rpc.exports.mvruntimeorderwindowstatus = function () { return cameraWitness?.run.status() ?? null; };
  rpc.exports.mvruntimeorderwindowfinish = function () {
    if (!cameraWitness) return null;
    const {run,snapshot} = cameraWitness;
    cameraWitness = null;
    return {...run.finish(),discovery:snapshot};
  };
  rpc.exports.mvruntimeorderwindowcancel = function () {
    cameraWitness?.run.cancel();
    cameraWitness = null;
    return true;
  };
