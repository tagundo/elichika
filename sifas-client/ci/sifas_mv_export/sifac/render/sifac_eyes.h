// BTL op21/22. Apply a transient point to the eye mixer, leaving the live
// timeline, camera, animation clips and hand transforms unchanged.
namespace eyes {
#include "sifac_up.h"
struct Timeline {
    Field asset,timeline,file,path;
    bool bound=false;
    bool matches(const straight_up::Route &route) {
        if(!bound)bound=
          field(&asset,klass("LLAS.Scene.Live","LiveDirector"),"asset","LLAS.DM.ValueObject.Live3DAssetVO",8) &&
          field(&timeline,klass("LLAS.DM.ValueObject","Live3DAssetVO"),"<Timeline>k__BackingField","LLAS.DM.ValueObject.LiveTimelineAssetVO",8) &&
          field(&file,klass("LLAS.DM.ValueObject","LiveTimelineAssetVO"),"<Asset>k__BackingField","LLAS.DM.ValueObject.LiveTimelinePathVO",8) &&
          field(&path,klass("LLAS.DM.ValueObject","LiveTimelinePathVO"),"<Pavement>k__BackingField","System.String",8);
        if(!bound)return false;
        auto track=queue::field_ref(queue::field_ref(director,asset),timeline);
        char key[9]{};
        return managed_string(queue::field_ref(queue::field_ref(track,file),path),key,sizeof(key)) &&
            !memcmp(key,route.path,sizeof(key));
    }
} timelineKey;
namespace ml=member_lighting;
struct Api {
    Field clips,face,paused,kind,rate,info,position,id;
    Method ctor,set,reset,calc,apply,restore;
    void *eyeType,*transformType;
    bool ready;
    bool bind() {
        if(ready)return true;
        auto eye=klass("LLAS.Scene.Live.Components","LiveMemberEyeContact");
        auto clip=klass("LLAS.Scene.Live.Components","LiveMemberEyeContact/TimelineClipData");
        const char *args[]={"LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData"};
        const char *vec[]={"UnityEngine.Vector3"};
        eyeType=e.type_get_object(e.class_get_type(eye));
        transformType=e.type_get_object(e.class_get_type(klass("UnityEngine","Transform")));
        return ready=eyeType && transformType &&
            field(&clips,eye,"timelineClipDatas","LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData[]",8) &&
            field(&face,eye,"faceTransform","UnityEngine.Transform",8) &&
            field(&paused,eye,"<Paused>k__BackingField","System.Boolean",1) &&
            field(&kind,clip,"<TargetType>k__BackingField","LLAS.Components.Timeline.MemberGazeClip/GazingTarget",4) &&
            field(&rate,clip,"<TransitionRate>k__BackingField","System.Single",4) &&
            field(&info,klass("LLAS.Scene.Live.Components","LiveCoreMember"),"memberInfo","LLAS.Scene.Live.LiveMemberInfo",8) &&
            field(&position,klass("LLAS.Scene.Live","LiveMemberInfo"),"<FormationPosition>k__BackingField","System.Int32",4) &&
            field(&id,klass("LLAS.Components.Members","MemberInfo"),"<MasterId>k__BackingField","System.Int32",4) &&
            method(&ctor,clip,".ctor",false,"System.Void",0) &&
            method(&set,clip,"set_GazePosition",false,"System.Void",1,vec) &&
            method(&reset,eye,"ResetAllAnimationWeight",false,"System.Void",0) &&
            method(&calc,eye,"CalcWeight",false,"System.Void",1,args) &&
            method(&apply,eye,"ApplyAll",false,"System.Void",0) &&
            method(&restore,eye,"LateUpdate",false,"System.Void",0);
    }
} api;

constexpr const char *paths[]={
 "Reference/Move/Hips_Position/Hips/Spine/Spine1/Spine2/RightShoulder/RightArm/RightForeArm/RightHand/RightHandIndex1/RightHandIndex2/RightHandIndex3/RightHandIndex4",
 "Reference/Move/Hips_Position/Hips/Spine/Spine1/Spine2/LeftShoulder/LeftArm/LeftForeArm/LeftHand/LeftHandIndex1/LeftHandIndex2/LeftHandIndex3/LeftHandIndex4"
};

bool valid(Vec3 p) { return isfinite(p.x) && isfinite(p.y) && isfinite(p.z); }
struct Owner {
    diffusion::Retained model,face,mixer;
    bool dirty=false,needsRestore=false;
    bool restore() {
        auto obj=mixer.get();
        if(dirty && alive(obj) && alive(face.get()) && load<void *>(obj,api.face.offset)==face.get() &&
           !invoke_void(api.restore,obj)) {
            needsRestore=true;
            return false;
        }
        needsRestore=false;
        dirty=false;
        mixer.reset();face.reset();model.reset();
        return true;
    }
    void *rootFor(void *body) {
        if(model.get()==body && alive(face.get()))return face.get();
        if(!restore())return nullptr;
        ml::ScopedRef all;
        if(!all.retain(ml::components(body,api.transformType)))return nullptr;
        const auto n=length(all.get(),1024);
        if(!n || n>1024)return nullptr;
        void *found=nullptr;
        for(unsigned i=0;i<n;++i) {
            auto t=element(all.get(),i);
            char name[128];
            if(!alive(t) || !ml::name_of(t,name,sizeof(name)) || strcmp(name,"Eye_Root"))continue;
            if(found)return nullptr;
            found=t;
        }
        return found && model.retain(body) && face.retain(found)?found:nullptr;
    }
} owners[11];
void clear() { for(auto &o:owners)o.restore(); }

struct Frame {
    ml::ScopedRef cast,all;
    void *bySlot[11]{};
    bool prepare(void *manager,int live) {
        if(!director || reference(m.member_manager,director)!=manager || !ml::bind() ||
           !diffusion::discovery_api() || !diffusion::renderer_api() || !api.bind())return false;
        diffusion::MainView view{};
        if(diffusion::single_view(reference(m.camera_manager,director),view))return false;
        if(!cast.retain(reference(ml::api.members,manager)))return false;
        auto n=length(cast.get(),ml::max_members);
        if(!n || n>ml::max_members)return false;
        for(unsigned i=0;i<n;++i) {
            auto member=element(cast.get(),i);
            if(!member)continue;
            if(!alive(member) || !field_object(member,api.info))return false;
            auto info=load<void *>(member,api.info.offset);
            if(!field_object(info,api.id) || !field_object(info,api.position))return false;
            int slot=load<int32_t>(info,api.position.offset),id=load<int32_t>(info,api.id.offset);
            if(!straight_up::slotAllowed(live,slot))continue;
            // Resolve the model from this exact cast entry. A later get_Members
            // can return a different order during a formation change.
            uint8_t initialized=0;
            if(id<=0 || id>=999999 || bySlot[slot-1] ||
               !value(ml::api.initialized,member,&initialized) || !initialized)return false;
            auto animator=reference(ml::api.animator,reference(ml::api.parts,member));
            auto model=reference(m.component_gameobject,animator);
            if(!alive(model))return false;
            bySlot[slot-1]=model;
        }
        auto go=reference(m.component_gameobject,director);
        return alive(go) && all.retain(ml::components(go,api.eyeType));
    }
    void *findMixer(Owner &o,void *actor,void *&face) {
        face=o.rootFor(actor);void *obj=nullptr;
        auto count=length(all.get(),ml::max_members);
        if(!face || !count || count>ml::max_members)return nullptr;
        for(unsigned i=0;i<count;++i) {
            auto p=element(all.get(),i);
            if(!alive(p) || !field_object(p,api.face) || load<void *>(p,api.face.offset)!=face)continue;
            if(obj)return nullptr;
            obj=p;
        }
        uint8_t enabled=0;
        if(!obj || load<uint8_t>(obj,api.paused.offset) || !value(m.behaviour_active,obj,&enabled) || !enabled)return nullptr;
        return obj;
    }
    bool sendUp(Owner &o,int live,const straight_up::Cue &cue,double seconds) {
        auto actor=bySlot[cue.pos-1];
        void *face=nullptr;
        auto obj=actor?findMixer(o,actor,face):nullptr;
        if(!obj)return false;
        auto clips=load<void *>(obj,api.clips.offset);
        unsigned n=length(clips,64),used=0;
        if(!n || n>64)return false;
        int kind[2]{};
        float weight[2]{};
        void *lane[2]{};
        for(unsigned i=0;i<n;i++){
            auto c=element(clips,i);
            if(!c)continue;
            if(!field_object(c,api.kind))return false;
            int k=load<int32_t>(c,api.kind.offset);
            if(!k)continue;
            if(used>=2 || c==lane[0])return false;
            kind[used]=k;
            weight[used]=load<float>(c,api.rate.offset);
            lane[used++]=c;
        }
        unsigned mask=straight_up::mix(live,cue,seconds,kind,weight,used);
        if(!mask)return false;
        ml::ScopedRef refs[2];
        for(unsigned i=0;i<used;i++)if(mask&(1u<<i)){
            if(!refs[i].retain(e.object_new(api.ctor.owner)))return false;
            auto c=refs[i].get();
            if(!invoke_void(api.ctor,c) || !field_object(c,api.kind))return false;
            memcpy(static_cast<char *>(c)+api.kind.offset,kind+i,sizeof(int32_t));
            memcpy(static_cast<char *>(c)+api.rate.offset,weight+i,sizeof(float));
            lane[i]=c;
        }
        if(o.mixer.get() && o.mixer.get()!=obj)return false;
        if(!o.mixer.get() && !o.mixer.retain(obj))return false;
        o.dirty=true;
        if(!invoke_void(api.reset,obj))return false;
        for(unsigned i=0;i<used;i++)if(!invoke_void(api.calc,obj,lane+i))return false;
        return invoke_void(api.apply,obj);
    }
    bool send(Owner &o,const hand_gaze::Cue &cue,double at) {
        if(!cue.dest || cue.dest>9 || !cue.part || cue.part>2)return false;
        auto actor=bySlot[cue.slot-1],dest=bySlot[cue.dest-1];
        if(!actor || !dest)return false;
        void *face=nullptr;
        auto obj=findMixer(o,actor,face);
        if(!obj)return false;
        auto clips=load<void *>(obj,api.clips.offset);
        auto n=length(clips,64);
        if(!n || n>64)return false;
        hand_gaze::Input input;
        void *prior=nullptr;
        for(unsigned i=0;i<n;++i) {
            auto c=element(clips,i);
            if(!field_object(c,api.kind))return false;
            int kind=load<int32_t>(c,api.kind.offset);
            input.observe(kind,load<float>(c,api.rate.offset));
            if(kind)prior=c;
        }
        float weight=input.resolve(cue,at);
        if(!weight)return false;
        auto parent=reference(ml::api.model_transform,dest);
        auto tip=alive(parent)?contact_playback::find(parent,paths[cue.part-1]):nullptr;
        Vec3 point{},origin{};
        if(!alive(tip) || !value(m.position,tip,&point) || !valid(point) ||
           !value(m.position,face,&origin) || !valid(origin) ||
           (point.x==origin.x && point.y==origin.y && point.z==origin.z))return false;

        ml::ScopedRef ref;
        if(!ref.retain(e.object_new(api.ctor.owner)))return false;
        auto clip=ref.get();
        if(!invoke_void(api.ctor,clip) || !field_object(clip,api.kind))return false;
        int32_t kind=21;
        memcpy(static_cast<char *>(clip)+api.kind.offset,&kind,sizeof(kind));
        memcpy(static_cast<char *>(clip)+api.rate.offset,&weight,sizeof(weight));
        void *pos[]={&point},*old[]={prior},*args[]={clip};
        if(!invoke_void(api.set,clip,pos))return false;
        if(o.mixer.get() && o.mixer.get()!=obj)return false;
        if(!o.mixer.get() && !o.mixer.retain(obj))return false;
        // From the first write on, a failed call must replay the untouched timeline.
        o.dirty=true;
        return invoke_void(api.reset,obj) &&
            (cue.slot!=cue.dest || !prior || invoke_void(api.calc,obj,old)) &&
            invoke_void(api.calc,obj,args) && invoke_void(api.apply,obj);
    }
};

void tick(void *manager,hand_gaze::Targets &targets) {
    guarded("hand gaze",[&] {
        Frame frame;
        const double seconds=(targets.tick-1e-7)/3000.;
        auto route=straight_up::song(targets.live);
        bool up=false;
        if(route && targets.mp4==active && director){
            for(unsigned j=route->first;j<route->end;j++){
                if(straight_up::active_at(straight_up::cues[j],seconds)){
                    up=timelineKey.matches(*route);
                    break;
                }
            }
        }
        bool ready=(targets.count || up) && targets.mp4==active && frame.prepare(manager,targets.live);
        for(unsigned i=0;i<11;++i) {
            auto &o=owners[i];
            auto cue=targets.forSlot(i+1);
            if(o.needsRestore && !o.restore()){++targets.restoreFailures;continue;}
            if(ready && cue && cue->slot==i+1 && frame.send(o,*cue,targets.tick)) {
                targets.submitted(*cue);
                continue;
            }
            if(ready && !cue && up){
                auto adjust=straight_up::current(*route,i+1,seconds);
                if(adjust && frame.sendUp(o,targets.live,*adjust,seconds))continue;
            }
            if(!o.restore())++targets.restoreFailures;
        }
    });
}
} // namespace eyes
