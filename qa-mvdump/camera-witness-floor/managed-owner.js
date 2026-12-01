  // Insert in the read-only mvdump closure after the retained Display01 helpers.
  function createManagedEarlyCameraProvider(deps) {
    const {fixture, schema, cloneOwnership, install, verifyRendererABI} = deps;
    const Type = Object.freeze({camera:"UnityEngine.Camera", director:"UnityEngine.Playables.PlayableDirector",
      renderer:"UnityEngine.Renderer", particle:"UnityEngine.ParticleSystem", particleRenderer:"UnityEngine.ParticleSystemRenderer",
      gameObject:"UnityEngine.GameObject", transform:"UnityEngine.Transform", behaviour:"UnityEngine.Behaviour"});
    const cameraPath="/EntryPoint/Live/Cameras/MainCamera/Offset/Camera", directorPath="/EntryPoint/Live";
    const episodeFields=["sessionId","loadEpoch","observationId"];
    let task=null;
    function need(ok,message) { if(!ok) throw Error("MVDUMP_EARLY_CAMERA:"+message); }
    function whole(rows,limit,description) {
      need(Number.isInteger(rows.total)&&rows.total<=limit,description+" enumeration incomplete");
      return rows;
    }
    function liveId(object) {
      need(alive(object)&&display01IID(iid(object)),"non-live Unity identity");
      return iid(object);
    }
    function sameObject(left,right) { return isObj(left)&&isObj(right)&&left.handle.equals(right.handle); }
    function currentMain() {
      requireReady();
      const tid=H.dispatcherStatus()?.mainTid;
      need(Number.isInteger(tid)&&tid>0&&Process.getCurrentThreadId()===tid,"unverified UnityMain");
      return tid;
    }
    function freshPath(ctx, object) {
      const names=[];
      for(let tr=trOf(ctx,object);tr;tr=refValue(inv(ctx,Type.transform,"get_parent",tr))) {
        need(alive(tr)&&names.length<24&&!ctx.pastHard(),"hierarchy walk incomplete");
        const name=nameOf(ctx,tr);
        need(typeof name==="string"&&name.length&& !name.includes("/"),"invalid hierarchy segment");
        names.unshift(name);
      }
      need(names.length>0,"missing hierarchy");
      return "/"+names.join("/");
    }
    function directorAndCamera(source) {
      const tid=currentMain(),ctx=new Ctx("full",{budget:{soft:100,hard:180}});
      const frame=inv(ctx,"UnityEngine.Time","get_frameCount",null);
      const held=whole(instances(ctx,cls(ctx,"LiveDirector"),32),32,"LiveDirector").filter(row=>activeGo(ctx,row))
        .map(row=>fieldAny(row,["<TimelineDirector>k__BackingField","timelineDirector","playableDirector","director"]))
        .map(row=>row&&liveRef(row.value)).filter(row=>alive(row)&&display01FullType(row,Type.director));
      need(held.length===1&&freshPath(ctx,held[0])===directorPath,"ambiguous stock held Director");
      const machineClass=cls(ctx,"LiveMusicMachine");
      const machine=machineClass&&liveRef(staticValue(machineClass,"instance"));
      const callback=machine&&refValue(fv(machine,"<OnSyncMusicTime>k__BackingField"));
      const delegates=callback&&fv(callback,"delegates");
      const subscribers=delegates instanceof Il2Cpp.Array&&!delegates.isNull() ?
        whole(items(delegates,16),16,"music subscriber") : callback ? [callback] : [];
      const syncs=subscribers.map(row=>isObj(row)?refValue(fv(row,"m_target")):null)
        .filter(row=>display01FullType(row,SYNCHRONIZER));
      need(syncs.length===1,"ambiguous stock music synchronizer");
      const sync=syncs[0],director=liveRef(fv(sync,"timelineDirector"));
      need(sameObject(director,held[0]),"synchronizer Director differs from held Director");
      const asset=inv(ctx,Type.director,"get_playableAsset",director);
      const time=inv(ctx,Type.director,"get_time",director);
      need(alive(asset)&&nameOf(ctx,asset)===source.chart.directorAssetName&&Number.isFinite(time)&&time>=0,
        "wrong active Timeline asset or clock");
      const cameraClass=H.findClass(Type.camera,true);
      const correctors=whole(instances(ctx,cls(ctx,"CameraAspectCorrector"),64),64,"CameraAspectCorrector")
        .filter(row=>activeGo(ctx,row)&&inv(ctx,Type.behaviour,"get_isActiveAndEnabled",row)===true)
        .map(row=>liveRef(fv(row,"target"))).filter(row=>display01FullType(row,Type.camera));
      // First select by the observed corrector and then close same-path live duplication.
      const candidates=whole(instances(ctx,cameraClass,128),128,"Camera")
        .filter(row=>activeGo(ctx,row)&&nameOf(ctx,row)==="Camera"&&freshPath(ctx,row)===cameraPath);
      need(candidates.length===1,"Camera1 hierarchy missing or ambiguous");
      const camera=candidates[0],camid=liveId(camera),directorId=liveId(director);
      need(correctors.filter(row=>sameObject(row,camera)).length===1&&
        inv(ctx,Type.behaviour,"get_isActiveAndEnabled",camera)===true,"Camera1 corrector or activation mismatch");
      const cameraMask=inv(ctx,Type.camera,"get_cullingMask",camera);
      need(Number.isInteger(cameraMask)&&source.roles.every(role=>(cameraMask&(1<<role.layer))!==0),
        "Camera1 does not admit source role layers");
      need(Number.isInteger(frame)&&frame>=0,"invalid Unity frame");
      const owner=Object.freeze({role:"Camera1",loadEpoch:source.episode.loadEpoch,mainThreadId:tid,camera:display01Native(camera),
        cameraInstanceId:camid,managedSynchronizer:sync.handle.toString(),managedDirector:director.handle.toString(),
        nativeDirector:display01Native(director),directorInstanceId:directorId});
      return {ctx,owner,cameraMask,asset,director,frame,time};
    }
    function closeSnapshot(state) {
      const {ctx,director,time,frame}=state;
      const frameAfter=inv(ctx,"UnityEngine.Time","get_frameCount",null);
      const timeAfter=inv(ctx,Type.director,"get_time",director);
      need(!ctx.truncated&&!ctx.pastHard()&&!ctx.errors.length&&time===timeAfter&&frame===frameAfter,
        "managed snapshot exceeded its bounded frame");
      return {frameAfter,timeAfter};
    }
    function authoredTrack(state,path) {
      const {ctx,asset}=state;
      // Walk only the exact path, closing each sibling list rather than accepting a truncated global scan.
      const names=path.split("/");
      let list=fv(asset,"m_Tracks"),track;
      for(const name of names) {
        const matches=whole(listItems(list,128),128,"Timeline siblings")
          .filter(row=>alive(row)&&nameOf(ctx,row)===name);
        need(matches.length===1&&fv(matches[0],"m_Muted")===false,"ambiguous or muted typed Timeline path");
        track=matches[0];
        list=fv(track,"m_Children");
      }
      return track;
    }
    function authoredClip(source, state) {
      const {chart,cue}=source,{ctx,time}=state;
      const track=authoredTrack(state,chart.trackPath);
      need(display01FullType(track,chart.trackClass),"wrong live Timeline track type");
      const clips=whole(listItems(fv(track,"m_Clips"),64),64,"Timeline clip");
      need(clips.total===chart.trackClipCount&&clips.length===clips.total,"authored clip count differs");
      const active=clips.map((clip,i)=>({clip,i,start:fv(clip,"m_Start"),duration:fv(clip,"m_Duration")}))
        .filter(row=>Number.isFinite(row.start)&&Number.isFinite(row.duration)&&row.start<=time&&time<row.start+row.duration);
      need(active.length===1&&active[0].i===cue.ordinal,"typed clip is not uniquely active");
      const {clip,start,duration}=active[0],clipAsset=liveRef(fv(clip,"m_Asset")),prefab=clipAsset&&liveRef(fv(clipAsset,"prefabGameObject"));
      need(start===cue.sourceStart&&duration===cue.sourceDuration&&str(fv(clip,"m_DisplayName"))===cue.displayName&&
        fv(clip,"m_ClipIn")===cue.clipIn&&fv(clip,"m_TimeScale")===cue.timeScale&&
        display01FullType(clipAsset,cue.clipAssetClass)&&display01FullType(prefab,Type.gameObject)&&
        nameOf(ctx,prefab)===chart.prefabName,"runtime clip differs from authored occurrence");
      return {clipAsset,prefab,start,duration};
    }
    function sourceShot(state, shot, sample) {
      const motion=authoredTrack(state,shot.trackPath), offsets=authoredTrack(state,shot.offsetTrackPath);
      need(display01FullType(motion,"UnityEngine.Timeline.AnimationTrack"),"wrong native CameraMotion track type");
      const close=(track, expected, label)=>{
        const clips=whole(listItems(fv(track,"m_Clips"),128),128,label);
        need(clips.total===expected&&clips.length===expected,"original Camera1 clip inventory changed");
        const rows=clips.map((clip,index)=>({clip,index,start:fv(clip,"m_Start"),duration:fv(clip,"m_Duration")}));
        need(rows.every(row=>Number.isFinite(row.start)&&Number.isFinite(row.duration)&&row.duration>=0),"unreadable Camera1 clip interval");
        return rows.filter(row=>row.start<=sample.directorTime&&sample.directorTime<row.start+row.duration);
      };
      const active=close(motion,shot.trackClips,"CameraMotion clips"), activeOffsets=close(offsets,shot.offsetClips,"CameraOffset clips");
      need(active.length===1&&activeOffsets.length===0,"original Camera1 shot has an unexpected overlap");
      const {clip,index,start,duration}=active[0], playable=liveRef(fv(clip,"m_Asset"));
      const animation=playable&&liveRef(fv(playable,"m_Clip"));
      need(index===shot.ordinal&&start===shot.start&&duration===shot.duration&&str(fv(clip,"m_DisplayName"))===shot.displayName&&
        display01FullType(playable,"UnityEngine.Timeline.AnimationPlayableAsset")&&alive(animation)&&
        nameOf(state.ctx,animation)===shot.animation,"original Camera1 shot identity changed");
      return {eventId:shot.eventId,ordinal:index,displayName:shot.displayName,start,duration,activeOffsetCount:0};
    }
    function rendererState(state, tr, role, klass) {
      const {ctx}=state,renderer=display01Single(ctx,tr,klass,Type.particleRenderer);
      const materialList=whole(items(inv(ctx,Type.renderer,"get_sharedMaterials",renderer),3),3,"shared Material");
      need(materialList.total===role.materialSlots.length,"source shared Material slot count differs");
      const materialIIDs=materialList.map((material,index)=>{
        if(role.materialSlots[index]===null) {
          need(!isObj(material),"authored empty Material slot changed");
          return null;
        }
        need(nameOf(ctx,material)===role.materialName,"authored Material name differs");
        return liveId(material);
      });
      const shader=inv(ctx,"UnityEngine.Material","get_shader",materialList[0]);
      const queue=inv(ctx,"UnityEngine.Material","get_renderQueue",materialList[0]);
      need(nameOf(ctx,shader)===role.shader.name&&queue===role.queue,"runtime shader or native queue differs");
      const raw=ptr(display01Native(renderer));
      const mode=raw.add(0x1c0).readU16();
      const meshIIDs=role.meshSlots.map((_,index)=>raw.add(0x390+index*4).readS32()||null);
      need(mode===role.mode&&meshIIDs.every((value,i)=>(value===null)===(role.meshSlots[i]===null)),
        "runtime particle mode or Mesh slot occupancy differs");
      return {renderer,mode,queue,materialIIDs,meshIIDs,shaderIID:liveId(shader)};
    }
    function snapshotClip(source,state) {
      const {ctx,owner,frame,time,cameraMask}=state,{chart,cue}=source;
      const active=authoredClip(source,state);
      const matches=cloneOwnership.match(source.episode,active.clipAsset,active.prefab);
      need(Array.isArray(matches)&&matches.length===1&&display01FullType(matches[0],Type.gameObject)&&activeGo(ctx,matches[0]),
        "no unique source-proven clip clone");
      const clone=matches[0],cloneIID=liveId(clone),clonePath=freshPath(ctx,clone);
      need(cloneIID!==liveId(active.prefab)&&clonePath===chart.activeClonePathHint,"live prefab clone path or identity changed");
      const cloneRoot=trOf(ctx,clone),prefabRoot=trOf(ctx,active.prefab);
      const ps=H.findClass(Type.particle,true),rend=H.findClass(Type.particleRenderer,true);
      need(ps&&rend,"particle renderer class unavailable");
      const roles=source.roles.map(role=>{
        const sourceTr=display01Child(ctx,prefabRoot,role.siblingPath),targetTr=display01Child(ctx,cloneRoot,role.siblingPath);
        const liveOwnerPath=clonePath+role.ownerPath.slice(chart.prefabName.length+1);
        need(freshPath(ctx,sourceTr)===role.ownerPath&&freshPath(ctx,targetTr)===liveOwnerPath,"pinned source sibling differs");
        const before=rendererState(state,sourceTr,role,rend),after=rendererState(state,targetTr,role,rend);
        const go=inv(ctx,"UnityEngine.Component","get_gameObject",targetTr);
        const particle=display01Single(ctx,targetTr,ps,Type.particle);
        const layer=inv(ctx,Type.gameObject,"get_layer",go), activeInHierarchy=activeGo(ctx,go);
        const rendererEnabled=inv(ctx,Type.renderer,"get_enabled",after.renderer);
        return {key:role.key,authoredOwnerPath:role.ownerPath,liveOwnerPath,siblingPath:[...role.siblingPath],
          cloneIID,component:Type.particleRenderer,mode:after.mode,layer,activeInHierarchy,rendererEnabled,
          prefabRendererIID:liveId(before.renderer),rendererInstanceId:liveId(after.renderer),particleSystemInstanceId:liveId(particle),
          gameObjectInstanceId:liveId(go),queue:after.queue,materialName:role.materialName,shaderName:role.shader.name,
          shaderIID:after.shaderIID,prefabShaderIID:before.shaderIID,materialIIDs:after.materialIIDs,prefabMaterialIIDs:before.materialIIDs,
          meshIIDs:after.meshIIDs,prefabMeshIIDs:before.meshIIDs};
      });
      return {lineage:{directorPath,directorIID:owner.directorInstanceId,
        heldDirectorIID:owner.directorInstanceId,synchronizerDirectorIID:owner.directorInstanceId,directorAssetName:chart.directorAssetName,
        trackClass:chart.trackClass,trackPath:chart.trackPath,trackClipCount:chart.trackClipCount,eventId:cue.eventId,
        anchorKey:cue.anchorKey,clipOrdinal:cue.ordinal,clipAssetClass:cue.clipAssetClass,clipDisplayName:cue.displayName,
        clipStart:active.start,clipDuration:active.duration,activeClipOrdinals:[cue.ordinal],prefabName:chart.prefabName,
        clipAssetIID:liveId(active.clipAsset),prefabIID:liveId(active.prefab),cloneIID,clonePath,cloneEnumerationComplete:true,
        matchingCloneIIDs:[cloneIID],cameraCorrectorIID:owner.cameraInstanceId,cameraEnabled:true,cameraMask,frame,time},roles};
    }
    function postSort(source, expected, sample, shot) {
      const state=directorAndCamera(source),{owner,frame,time}=state;
      need(Object.keys(expected).every(key=>expected[key]===owner[key]),"Camera1 or Director replaced after pre-arm");
      need(frame>=sample.nativeFrameCount&&frame-sample.nativeFrameCount<=16&&
        time>=sample.directorTime&&time-sample.directorTime<=0.25,"managed role capture missed raw frame");
      const primary=snapshotClip(source,state);
      if (source.floorPeer) {
        const secondary=snapshotClip({...source.floorPeer,episode:source.episode},state);
        const proof=shot ? sourceShot(state,shot,sample) : null;
        const end=closeSnapshot(state);
        const clones=[primary,secondary].map(item=>({...item,lineage:{...item.lineage,...end}}));
        const observation={source:publicSource(source,owner),clones,...(proof && {sourceShot:proof})};
        schema.observedFloorRoles(source,observation,source.episode);
        return observation;
      }
      const result={source:publicSource(source,owner),lineage:{...primary.lineage,...closeSnapshot(state)},roles:primary.roles};
      schema.planRequests(fixture,source.caseKey,result,source.episode);
      return result;
    }
    function publicSource(source,owner) {
      return {...source.pins,...source.episode,origin:"external-original-observation",cameraOwnerPath:cameraPath,
        cameraInstanceId:owner.cameraInstanceId};
    }
    async function arm(options) {
      requireReady();
      need(task===null&&!deps.occupied?.(),"camera owner already armed");
      const source={...schema.sourceCase(fixture,options.caseKey),caseKey:options.caseKey};
      const {cue,pins}=source;
      need(Object.entries(pins).every(([key,value])=>options[key]===value)&&options.eventId===cue.eventId&&options.anchorKey===cue.anchorKey&&
        episodeFields.every(key=>typeof options[key]==="string"&&/^[A-Za-z0-9_-]{1,128}$/.test(options[key])),"source or episode pins differ");
      source.episode=Object.freeze(Object.fromEntries(episodeFields.map(key=>[key,options[key]])));
      const {positive,range}=schema.windowsFor(source);
      const selected=range?.id===options.windowId ? range : positive.find(row=>row.id===options.windowId);
      need(selected,"missing exact selected positive capture window");
      const {id,first,last,fps,nominalTick,mode,sourceShot:shot}=selected;
      const ticket={run:null,state:"arming",observation:null,failure:null};
      task=ticket;
      try {
        return await H.onMain(()=>{
          need(task===ticket&&!deps.occupied?.(),"camera ownership expired before arming");
          need(cloneOwnership.accepts(source.episode),"pre-graph clone observer epoch unavailable");
          verifyRendererABI(pins.unitySha256);
          const state=directorAndCamera(source);
          const {owner,time,frame}=state;
          need(time<first,"already passed exact capture window start");
          closeSnapshot(state);
          const provenance=publicSource(source,owner);
          const onCaptured=sample=>{
            if(task!==ticket||ticket.state!=="armed"||sample.id!==id||sample.fps!==fps||
              (mode ? !(sample.directorTime>=first&&sample.directorTime<last&&Math.floor(sample.directorTime*fps)===sample.tick) : sample.tick!==nominalTick))return;
            ticket.state="managed-pending";
            // The native transport calls us only after its deferred notification.
            // Even then, enqueue the single read through the validated UnityMain dispatcher.
            H.onMain(()=>{
              need(task===ticket,"camera ownership expired before role read");
              return postSort(source,owner,sample,shot);
            }).then(result=>{
              if(task!==ticket)return;
              ticket.observation=result;
              ticket.state="ready";
            },error=>{
              if(task!==ticket)return;
              ticket.failure=String(error?.message||error).slice(0,180);
              ticket.state="rejected";
            });
          };
          ticket.run=install(owner,{...provenance,verifiedOwnerPath:provenance.cameraOwnerPath,pendingRoles:true,
            ...(source.floorPeer && {floor4774:true})},
            [{id,first,last,fps,...(mode ? {mode} : {nominalTick})}],onCaptured);
          ticket.state="armed";
          return {source:provenance,windowId:id,discoveryClock:{frame,time,sameSubmission:false}};
        });
      } catch(error) {
        if(task===ticket)task=null;
        ticket.run?.cancel();
        throw error;
      }
    }
    function status() {
      if (!task) return null;
      const raw=task.run?.status()??null;
      let {state,failure}=task;
      if (raw?.nearbyClock) {
        // Let the same playback pass the right boundary even if the role
        // snapshot succeeds immediately, so a missed tick is explainable.
        if (!raw.nearbyClock.after && (state==="ready" || state==="rejected")) state="armed";
        if (raw.nearbyClock.after && state==="armed" && !raw.windows[0].active && !raw.windows[0].captured) {
          state="rejected";
          failure="exact Camera1 tick not captured; see nearby prepared clock";
        }
      }
      return {state,failure,raw};
    }
    function finish() {
      if(!task)return null;
      need(task.state!=="arming"&&task.state!=="managed-pending","role observation is still pending");
      const old=task;
      task=null;
      return {...old.run.finish(),observation:old.observation,roleFailure:old.failure};
    }
    function cancel() {
      const old=task;
      task=null;
      old?.run?.cancel();
      return true;
    }
    return Object.freeze({arm,status,finish,cancel,occupied:()=>task!==null});
  }
