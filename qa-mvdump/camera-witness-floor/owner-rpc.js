  const stockCameraQA=globalThis.AndroidPendingCameraQA;
  const earlyCloneOwner=createEarlyClipOwnership(qaOwnerPins.clone);
  function verifyQaRendererABI(unitySha256) {
    const pins=qaOwnerPins.renderer;
    const loaded=Process.enumerateModules().filter(row=>row.name==="libunity.so");
    if(loaded.length!==1||pins.unitySha256!==unitySha256)throw Error("Renderer ABI image mismatch");
    for(const {offset,bytesLE} of pins.windows) {
      const payload=loaded[0].base.add(Number(offset)).readByteArray(bytesLE.length/2);
      const actual=Array.from(new Uint8Array(payload),byte=>byte.toString(16).padStart(2,"0")).join("");
      if(actual!==bytesLE)throw Error("Original renderer ABI byte window differs");
    }
  }
  const earlyCameraOwner=createManagedEarlyCameraProvider({fixture:qaOwnerPins.fixture,schema:stockCameraQA.schema,
    cloneOwnership:earlyCloneOwner,install:stockCameraQA.witness.install,verifyRendererABI:verifyQaRendererABI});
  rpc.exports.mvruntimeorderearlyepoch=function(options) {
    requireReady();
    const {pins,cue}=stockCameraQA.schema.sourceCase(qaOwnerPins.fixture,options?.caseKey);
    if(!Object.entries(pins).every(([key,value])=>options[key]===value)||options.eventId!==cue.eventId||
      options.anchorKey!==cue.anchorKey||![options.sessionId,options.loadEpoch].every(value=>typeof value==="string"&&/^[A-Za-z0-9_-]{1,128}$/.test(value)))
      throw Error("Exact stock early epoch is required");
    const epoch={sessionId:options.sessionId,loadEpoch:options.loadEpoch};
    return H.onMain(()=>{verifyQaRendererABI(pins.unitySha256);return earlyCloneOwner.attach(epoch);});
  };
  rpc.exports.mvruntimeorderearlyarm=earlyCameraOwner.arm;
  rpc.exports.mvruntimeorderearlystatus=function() {return {camera:earlyCameraOwner.status(),clone:earlyCloneOwner.status()};};
  rpc.exports.mvruntimeorderearlyfinish=earlyCameraOwner.finish;
  rpc.exports.mvruntimeorderearlycancel=function() {earlyCameraOwner.cancel();return earlyCloneOwner.close();};
