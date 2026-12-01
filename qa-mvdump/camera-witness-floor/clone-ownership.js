  // Before the new Live graph is constructed, observe only stock calls from
  // CustomControlClip.CreatePlayable into the standard prefab controller.
  function createEarlyClipOwnership(pins) {
    const SITE = {create:0x35c0260,createReturn:0x26e7db0,
      initialize:0x35c6788,initializeReturn:0x35c0384};
    const fields=["sessionId","loadEpoch"];
    let episode=null, hooks=[], records=[], stack=[], failure=null;
    function need(ok,message) { if(!ok)throw Error("MVDUMP_EARLY_CLONE:"+message); }
    function accepts(value) { return episode!==null&&!failure&&fields.every(key=>value?.[key]===episode[key]); }
    function pointerStamp(managed,layout) {
      need(!managed.isNull(),"missing managed stock reference");
      const native=managed.add(layout.cachedPtr).readPointer();
      need(!native.isNull(),"missing cached original native object");
      const instance=native.add(8).readS32();
      need(display01IID(instance),"invalid original native InstanceID");
      return {managed:managed.toString(),native:native.toString(),instance};
    }
    function equal(left,right) {
      return left.managed===right.managed&&left.native===right.native&&left.instance===right.instance;
    }
    function currentMain() {
      requireReady();
      const main=H.dispatcherStatus()?.mainTid;
      need(Number.isInteger(main)&&main>0&&Process.getCurrentThreadId()===main,"wrong UnityMain thread");
      return main;
    }
    function detach() {
      while(hooks.length)hooks.pop().detach();
      stack=[];
    }
    function failed(error) { failure=String(error?.message||error).slice(0,160); }
    function attach(value) {
      const main=currentMain(),images=Process.enumerateModules().filter(image=>image.name==="libil2cpp.so");
      need(episode===null&&images.length===1&&Process.platform==="linux"&&Process.arch==="arm64"&&
        Process.pointerSize===8,"cannot arm unique original IL2CPP runtime");
      const base=images[0].base,layout=initOffsets();
      need(layout.cachedPtr===0x10,"original managed object fields differ");
      for(const window of pins) {
        const data=base.add(window.offset).readByteArray(window.bytes.length/2);
        const encoded=Array.from(new Uint8Array(data),byte=>byte.toString(16).padStart(2,"0")).join("");
        need(encoded===window.bytes,"original clip clone instruction pin differs");
      }
      episode=Object.freeze(Object.fromEntries(fields.map(key=>[key,value[key]])));
      records=[];stack=[];failure=null;
      try {
        hooks.push(Interceptor.attach(base.add(SITE.create),{
          onEnter(args) {
            if(failure||this.threadId!==main||!this.returnAddress.equals(base.add(SITE.createReturn)))return;
            try {
              need(stack.length<8&&records.length<512,"clip ownership observation budget");
              const clip=pointerStamp(this.context.x21,layout);
              const prefab=pointerStamp(args[2],layout);
              const row={clip,prefab,clones:[]};
              stack.push(row);
              this.clipRow=row;
            } catch(error) { failed(error); }
          },
          onLeave() {
            const row=this.clipRow;
            if(!row||failure)return;
            try {
              need(stack.pop()===row&&row.clones.length===1,"incomplete same-invocation prefab initialization");
              records.push({clip:row.clip,prefab:row.prefab,result:row.clones[0]});
            } catch(error) { failed(error); }
          },
        }));
        hooks.push(Interceptor.attach(base.add(SITE.initialize),{
          onEnter(args) {
            if(failure||this.threadId!==main||!this.returnAddress.equals(base.add(SITE.initializeReturn))||!stack.length)return;
            try {
              const row=stack[stack.length-1];
              if(!equal(row.prefab,pointerStamp(args[1],layout)))return;
              this.ownerRow=row;
              this.behaviour=args[0];
            } catch(error) { failed(error); }
          },
          onLeave() {
            const row=this.ownerRow;
            if(!row||failure)return;
            try {
              need(stack[stack.length-1]===row&&row.clones.length===0,"reentrant stock prefab clone ownership");
              const clone=pointerStamp(this.behaviour.add(0x10).readPointer(),layout);
              need(!equal(clone,row.prefab),"authored prefab aliased its active clone");
              row.clones.push(clone);
            } catch(error) { failed(error); }
          },
        }));
      } catch(error) {
        detach();episode=null;records=[];failure=null;
        throw error;
      }
      return {armed:true};
    }
    function match(value,clip,prefab) {
      currentMain();
      need(accepts(value),"pre-graph epoch unavailable");
      const layout=initOffsets(),clipStamp=pointerStamp(clip.handle,layout),prefabStamp=pointerStamp(prefab.handle,layout);
      need(iid(clip)===clipStamp.instance&&iid(prefab)===prefabStamp.instance,"authored managed and native object IIDs differ");
      const matches=[];
      for(const row of records) {
        if(!equal(row.clip,clipStamp)||!equal(row.prefab,prefabStamp))continue;
        // The capture owns IDs, not managed handles across frames. Re-prove
        // the object at its current address on main before constructing a wrapper.
        let live;
        try { live=pointerStamp(ptr(row.result.managed),layout); } catch(_) { continue; }
        if(equal(live,row.result)) {
          const object=new Il2Cpp.Object(ptr(live.managed));
          if(alive(object)&&iid(object)===live.instance)matches.push(object);
        }
      }
      return matches;
    }
    function close() {
      detach();episode=null;records=[];failure=null;
      return true;
    }
    function status() { return {armed:episode!==null,observed:records.length,failure}; }
    return Object.freeze({attach,accepts,match,close,status});
  }
