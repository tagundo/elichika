  rpc.exports.mvruntimeorderearlydeck=function() {
    requireReady();
    return H.onMain(()=>{
      requireReady();
      const need=(condition,message)=>{if(!condition)throw Error("MVDUMP_EARLY_DECK:"+message);};
      const main=H.dispatcherStatus()?.mainTid;
      need(Number.isInteger(main)&&main>0&&Process.getCurrentThreadId()===main,"unverified UnityMain");
      const clone=earlyCloneOwner.status();
      need(clone.armed===true&&clone.failure===null&&!earlyCameraOwner.occupied(),"early epoch unavailable");
      const ctx=new Ctx("full",{budget:{soft:50,hard:100}});
      const frame=inv(ctx,"UnityEngine.Time","get_frameCount",null);
      const rootType="LLAS.Scene.LiveMvDeckSelect.LiveMvDeckSelectRoot";
      const rows=instances(ctx,H.findClass(rootType,true),16);
      need(Number.isInteger(rows.total)&&rows.total<=16,"deck root enumeration incomplete");
      const active=rows.filter(row=>display01FullType(row,rootType)&&activeGo(ctx,row));
      need(active.length===1,"active stock deck root missing or ambiguous");
      const [root]=active,vo=refValue(fv(root,"liveMvDeckSelectVO")),stage=refValue(fv(root,"selectedStage"));
      const button=liveRef(fv(root,"playButton")),buttonType="LLAS.Components.UI.ProductButton";
      const nested=(value,name)=>isObj(value)&&value.class.name===name&&
        value.class.declaringClass?.name==="LiveMvDeckSelectDM"&&value.class.declaringClass?.namespace==="LLAS.DM";
      need(nested(vo,"LiveMvDeckSelectVO")&&nested(stage,"SelectableStageVO"),"missing typed selected stage");
      need(display01FullType(button,buttonType)&&activeGo(ctx,button),"missing active typed Play button");
      const liveId=fv(vo,"<LiveMasterId>k__BackingField"),stageId=fv(stage,"<StageId>k__BackingField");
      const isLocked=fv(stage,"<IsLocked>k__BackingField"),isMovieLive=fv(vo,"<IsMovieLive>k__BackingField"),
        is2dOnly=fv(vo,"<Is2dOnly>k__BackingField");
      const rootInstanceId=iid(root),playButtonInstanceId=iid(button);
      need([liveId,stageId].every(value=>Number.isInteger(value)&&value>0)&&
        [isLocked,isMovieLive,is2dOnly].every(value=>typeof value==="boolean")&&
        [rootInstanceId,playButtonInstanceId].every(display01IID),"deck fields unavailable");
      need(frame===inv(ctx,"UnityEngine.Time","get_frameCount",null)&&Number.isInteger(frame)&&frame>=0&&
        !ctx.pastHard()&&!ctx.truncated&&!ctx.errors.length,"deck snapshot exceeded one frame");
      return {liveId,stageId,isLocked,isMovieLive,is2dOnly,rootInstanceId,playButtonInstanceId,buttonType};
    });
  };
