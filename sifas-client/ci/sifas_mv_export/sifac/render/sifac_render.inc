// D88's renderer, behind the hooks sifac_render.h declares. See that file.
namespace sifacRender {
#if SIFAC_RENDER
#if !defined(SIFAC_RENDER_HOST_TEST)
void report(int,const char *line) { NSLog(@"[SIFAC] %s",line); }
#endif
auto &outer_engine=e;
#include "sifac_engine.inc"

// These methods are looked up in the regional table only when the exporter
// needs a multisampled camera pair. No writes to global QualitySettings.
namespace msaa {
struct { Method samples, core, cutin; bool ready; } api;
bool bind() {
    if(api.ready)return true;
    const char *count[]={"System.Int32"};
    const char *targets[]={"UnityEngine.RenderTexture","UnityEngine.RenderTexture","UnityEngine.RenderTexture"};
    api.ready=method(&api.samples,klass("UnityEngine","RenderTexture"),"set_antiAliasing",false,"System.Void",1,count) &&
        method(&api.core,klass("LLAS.Scene.Live.Components","LiveCoreCamera"),"SetRenderTextures",false,"System.Void",3,targets) &&
        method(&api.cutin,klass("LLAS.Components.SkillCutin","SkillCutinCamera"),"SetRenderTextures",false,"System.Void",2,targets);
    return api.ready;
}
bool set(void *target,int32_t count) {
    void *args[]={&count};
    return api.ready && invoke_void(api.samples,target,args);
}
bool attach(void *owner,void *color,void *post,void *depth,bool cutin) {
    void *all[]={color,post,depth},*pair[]={color,depth};
    return api.ready && invoke_void(cutin?api.cutin:api.core,owner,cutin?pair:all);
}
} // namespace msaa

// The members of D88's Methods and Fields that its renderer uses.
struct Methods {
    Method alive,destroy,find_objects,component_gameobject,position,rotation_get,rotation_set,behaviour_active,behaviour_set_enabled;
    Method camera_manager,member_manager,music_machine,stage_manager,timeline,time_get,state_instance;
    Method core_camera,quality_post_effect,camera_target,camera_set_target,camera_commands;
    Method command_clear,command_target,target_identifier,builtin_identifier,screen_identifier;
    Method texture_width,texture_height,texture_constructor;
    Method rt_constructor,rt_create,rt_created,rt_active_get,rt_active_set;
} m;
struct Fields {
    Field loading,length,camera_buffers[2],camera_split,split_cameras,split_main_camera;
    Field camera_live_blur,camera_skill_pause,core_command_buffers,core_quality;
} f;
bool bind_runtime() {
    static bool tried,ready;
    if(tried)return ready;
    tried=true;
    void *ld=klass("LLAS.Scene.Live","LiveDirectorBase"),*mu=klass("LLAS.Scene.Live.Components","LiveMusicMachine");
    void *cm=klass("LLAS.Scene.Live.Components","LiveCoreCameraManager"),*core=klass("LLAS.Scene.Live.Components","LiveCoreCamera");
    void *split=klass("LLAS.Scene.Live.Components","LiveSplitScreenEffect");
    void *tr=klass("UnityEngine","Transform"),*behaviour=klass("UnityEngine","Behaviour"),*camera=klass("UnityEngine","Camera");
    void *buffer=klass("UnityEngine.Rendering","CommandBuffer"),*target=klass("UnityEngine.Rendering","RenderTargetIdentifier");
    void *tex=klass("UnityEngine","Texture"),*render=klass("UnityEngine","RenderTexture"),*obj=klass("UnityEngine","Object");
    const char *b[]={"System.Boolean"},*q[]={"UnityEngine.Quaternion"},*uobj[]={"UnityEngine.Object"};
    const char *rtarg[]={"UnityEngine.RenderTexture"},*texture_arg[]={"UnityEngine.Texture"};
    const char *event_arg[]={"UnityEngine.Rendering.CameraEvent"},*target_arg[]={"UnityEngine.Rendering.RenderTargetIdentifier"};
    const char *builtin_arg[]={"UnityEngine.Rendering.BuiltinRenderTextureType"},*screen_arg[]={"System.Int32"};
    const char *type_arg[]={"System.Type"};
    const char *rctor[]={"System.Int32","System.Int32","System.Int32","UnityEngine.RenderTextureFormat","UnityEngine.RenderTextureReadWrite"};
    const char *tctor[]={"System.Int32","System.Int32","UnityEngine.TextureFormat","System.Boolean"};
    uint32_t alignment=0;
    return ready=open_doors() && e.class_value_size(target,&alignment)==sizeof(RenderTargetIdentifier) &&
        method(&m.alive,obj,"op_Implicit",true,"System.Boolean",1,uobj) &&
        method(&m.destroy,obj,"Destroy",true,"System.Void",1,uobj) &&
        method(&m.find_objects,obj,"FindObjectsOfType",true,"UnityEngine.Object[]",1,type_arg) &&
        method(&m.component_gameobject,klass("UnityEngine","Component"),"get_gameObject",false,"UnityEngine.GameObject",0) &&
        method(&m.position,tr,"get_position",false,"UnityEngine.Vector3",0) &&
        method(&m.rotation_get,tr,"get_localRotation",false,"UnityEngine.Quaternion",0) &&
        method(&m.rotation_set,tr,"set_localRotation",false,"System.Void",1,q) &&
        method(&m.behaviour_active,behaviour,"get_isActiveAndEnabled",false,"System.Boolean",0) &&
        method(&m.behaviour_set_enabled,behaviour,"set_enabled",false,"System.Void",1,b) &&
        method(&m.camera_manager,ld,"get_CameraManager",false,"LLAS.Scene.Live.Components.LiveCoreCameraManager",0) &&
        method(&m.member_manager,ld,"get_MemberManager",false,"LLAS.Scene.Live.Components.LiveCoreMemberManager",0) &&
        method(&m.music_machine,ld,"get_MusicMachine",false,"LLAS.Scene.Live.Components.LiveMusicMachine",0) &&
        method(&m.stage_manager,ld,"get_StageManager",false,"LLAS.Scene.Live.Components.LiveCoreStageManager",0) &&
        method(&m.timeline,ld,"get_TimelineDirector",false,"UnityEngine.Playables.PlayableDirector",0) &&
        method(&m.time_get,klass("UnityEngine.Playables","PlayableDirector"),"get_time",false,"System.Double",0) &&
        method(&m.state_instance,klass("DotUnder","State"),"get_Inst",true,"DotUnder.StateObject",0) &&
        method(&m.core_camera,core,"get_Camera",false,"UnityEngine.Camera",0) &&
        method(&m.quality_post_effect,klass("LLAS.DM.ValueObject","LiveQualitySettingVO"),"get_PostEffect",false,"System.Boolean",0) &&
        method(&m.camera_target,camera,"get_targetTexture",false,"UnityEngine.RenderTexture",0) &&
        method(&m.camera_set_target,camera,"set_targetTexture",false,"System.Void",1,rtarg) &&
        method(&m.camera_commands,camera,"GetCommandBuffers",false,"UnityEngine.Rendering.CommandBuffer[]",1,event_arg) &&
        method(&m.command_clear,buffer,"Clear",false,"System.Void",0) &&
        method(&m.command_target,buffer,"SetRenderTarget",false,"System.Void",1,target_arg) &&
        method(&m.target_identifier,target,"op_Implicit",true,"UnityEngine.Rendering.RenderTargetIdentifier",1,texture_arg) &&
        method(&m.builtin_identifier,target,"op_Implicit",true,"UnityEngine.Rendering.RenderTargetIdentifier",1,builtin_arg) &&
        method(&m.screen_identifier,target,"op_Implicit",true,"UnityEngine.Rendering.RenderTargetIdentifier",1,screen_arg) &&
        method(&m.texture_width,tex,"get_width",false,"System.Int32",0) &&
        method(&m.texture_height,tex,"get_height",false,"System.Int32",0) &&
        method(&m.texture_constructor,klass("UnityEngine","Texture2D"),".ctor",false,"System.Void",4,tctor) &&
        method(&m.rt_constructor,render,".ctor",false,"System.Void",5,rctor) &&
        method(&m.rt_create,render,"Create",false,"System.Boolean",0) &&
        method(&m.rt_created,render,"IsCreated",false,"System.Boolean",0) &&
        method(&m.rt_active_get,render,"get_active",true,"UnityEngine.RenderTexture",0) &&
        method(&m.rt_active_set,render,"set_active",true,"System.Void",1,rtarg) &&
        field(&f.loading,mu,"isLoading","System.Boolean",1) &&
        field(&f.length,mu,"<MusicLength>k__BackingField","System.Int32",4) &&
        field(&f.camera_buffers[0],cm,"beforePostprocessingBuffer","UnityEngine.RenderTexture",8) &&
        field(&f.camera_buffers[1],cm,"afterPostprocessingBuffer","UnityEngine.RenderTexture",8) &&
        field(&f.camera_split,cm,"<SplitScreenEffect>k__BackingField","LLAS.Scene.Live.Components.LiveSplitScreenEffect",8) &&
        field(&f.split_cameras,split,"cameras","UnityEngine.Camera[]",8) &&
        field(&f.split_main_camera,split,"mainCamera","LLAS.Scene.Live.Components.LiveCoreCamera",8) &&
        field(&f.camera_live_blur,cm,"isLiveEndBlur","System.Boolean",1) &&
        field(&f.camera_skill_pause,cm,"isSkillCutinPause","System.Boolean",1) &&
        field(&f.core_command_buffers,core,"commandBuffers",nullptr,8) &&
        field(&f.core_quality,core,"liveQualitySetting","LLAS.DM.ValueObject.LiveQualitySettingVO",8);
}

bool alive(void *object) { uint8_t yes=0; void *args[]={object}; return object && value(m.alive,nullptr,&yes,args) && yes; }
bool managed_string(void *string,char *out,size_t capacity) {
    if(!string || !capacity)return false;
    const int32_t count=e.string_length(string);
    const uint16_t *chars=e.string_chars(string);
    if(count<1 || count>255 || size_t(count)>=capacity || !chars)return false;
    for(int32_t i=0;i<count;i++) { if(chars[i]<32 || chars[i]>126)return false; out[i]=char(chars[i]); }
    out[count]=0;
    return true;
}
namespace queue {
constexpr int32_t music_menu=0x14;      // SceneId.LiveMusicSelect; build_bindings.py compares it with the image
void *field_ref(void *owner,const Field &member) {
    return field_object(owner,member)?load<void *>(owner,member.offset):nullptr;
}
void *unique_object(void *owner) {
    void *args[]={type_object(known(owner))};
    void *array=args[0]?reference(m.find_objects,nullptr,args):nullptr,*found=nullptr;
    const uint32_t count=length(array,8);
    if(count==UINT32_MAX)return nullptr;
    for(uint32_t i=0;i<count;i++) {
        void *object=element(array,i);
        if(!alive(object))continue;
        if(found)return nullptr;
        found=object;
    }
    return found;
}
}
// iOS has no window surface to lose and no editor camera of its own.
std::atomic<uint64_t> surface_revision{0};
constexpr bool editor_diffusion_bound=false;
char sifac_root[1024];
pthread_mutex_t sifac_mutex=PTHREAD_MUTEX_INITIALIZER;

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-function"
#include "d88/android_mv_source_diffusion.h"
namespace glint_playback { void record(void*,int); void release(); }
#include "d88/android_mv_member_lighting.h"
#include "sifac_fabric.h"
#include "d88/android_mv_glint.h"
#include "d88/android_mv_near_clip.h"
#include "d88/android_mv_brow.h"
#include "d88/android_mv_contact.h"
#include "d88/android_mv_foot.h"
#include "d88/android_mv_performer_shadow.h"
#include "d88/android_sifac_screen.inc"
#include "d88/android_hand_fan.h"
#include "d88/android_stage_preview.inc"
#pragma clang diagnostic pop

bool failed_runtime,failed_effects,managed_code;
// Only the menu writes this after launch. All shader changes stay on Unity's thread.
std::atomic<bool> playback_outlines{false};
void *folder_model;
int32_t folder_live;
uint64_t folder_revision;
bool usable() {
    if(region!=game_region || !runtime_ready || failed_runtime)return false;
    if(!bind_runtime()) {
        failed_runtime=true;
        report(ANDROID_LOG_ERROR,"renderer off: this image does not have the pinned interfaces");
    }
    return !failed_runtime;
}
// Unity calls already turn a managed exception into a failed call. Anything else
// that is thrown ends the renderer, not the song or the export.
template<class F>void guarded(const char *step,F run) {
    if(!usable())return;
    try { run(); }
    catch(...) {
        failed_runtime=true;
        __android_log_print(ANDROID_LOG_ERROR,"SIFAS-MV","renderer off: exception in %s",step);
    }
}
#include "sifac_eyes.h"
#include "sifac_panels.h"
#include "sifac_stage_choice.h"
#include "sifac_costume.h"
#include "sifac_stance.h"
int32_t loaded_live() {
    if(!contact_playback::bind_scene())return 0;
    void *live=queue::field_ref(reference(m.state_instance,nullptr),contact_playback::mv_state);
    return field_object(live,contact_playback::live_id)?load<int32_t>(live,contact_playback::live_id.offset):0;
}
// A repair can replace files and "current" without changing the set name.
// Sample the revision at the same interval as the folder, even if the cue
// evaluator has no asset ID yet. An export holds both until playback resumes.
uint64_t runtime_stamp;
constexpr unsigned bank_missing=31;     // our own number beside D88's failure steps
bool use_folder(const std::string &folder) {
    if(folder.size()>=sizeof(sifac_root))return false;
    const uint64_t stamp=sifacCues::stamp();
    if(folder==sifac_root && runtime_stamp==stamp)return false;
    runtime_stamp=stamp;
    pthread_mutex_lock(&sifac_mutex);
    snprintf(sifac_root,sizeof(sifac_root),"%s",folder.c_str());
    pthread_mutex_unlock(&sifac_mutex);
    if(independent::sf59::bank.phase==bank_missing)independent::sf59::bank.phase=0;
    return true;
}
// Looked up when a song or stage starts and once a second in playback, where a
// finished download may bring another set. An export keeps the one it started with.
void choose_folder(int32_t live,bool again) {
    static unsigned frames;
    if(!sifac_cues::Player::accepts(live))return;
    void *model=diffusion::prepared_model(director);
    const bool same=folder_live==live && folder_model==model,look=!active && ++frames%60==0;
    const bool changed=folder_revision!=sifacCues::modelRevision;
    if(!model || (same && !again && !look && !changed))return;
    folder_live=live;folder_model=model;folder_revision=sifacCues::modelRevision;
    // D88 keys a binding by body and live only. Drop the old effects even
    // when the same Unity body now points to a different stage model.
    const bool swapped=(!active || !same || again) && use_folder(sifacCues::folder());
    if(same && (swapped || changed))independent::clear();
}
// D88 loads its bank with every song. Here a SIFAC song starts it.
void load_bank(int32_t live) {
    auto &bank=independent::sf59::bank;
    if(bank.phase>=3 || (!bank.phase && !sifac_cues::Player::accepts(live)))return;
    if(!bank.phase) {
        if(!*sifac_root)use_folder(sifacCues::folder());
        if(const char *why=sifac_bank::open(sifac_root,bank.payload)) {
            bank.phase=bank_missing;
            __android_log_print(ANDROID_LOG_WARN,"SIFAS-MV","%s: %s; stages keep the surface shaders of their packs",sifac_bank::name,why);
            return;
        }
    }
    bank.tick();
    if(bank.phase>3)
        __android_log_print(ANDROID_LOG_ERROR,"SIFAS-MV","%s failed at step %u; stages keep the surface shaders of their packs",sifac_bank::name,bank.phase);
}
char last_failure[160];          // where the loaded stage was refused
void keep_failure(contact_playback::Clock clock) {
    independent::trace.describe(last_failure,sizeof(last_failure),clock,tick,simulation_hz,config.fps);
}
// The effects that the last MP4 lacks. Its export goes on without them, so the
// device check asks here. Every reason is added once at most.
std::string mp4_failure;
void mp4_lacks(const char *why) { mp4_failure+=(mp4_failure.empty()?"":"; ")+std::string(why); }
void mp4_report(int level,const char *line) { mp4_lacks(line);report(level,line); }
void describe_failure(const char *when,contact_playback::Clock clock) {
    char detail[160];
    independent::trace.describe(detail,sizeof(detail),clock,tick,simulation_hz,config.fps);
    if(independent::scene.rejected)keep_failure(clock);
    mp4_lacks((std::string(when)+" "+detail).c_str());
    __android_log_print(ANDROID_LOG_ERROR,"SIFAS-MV","%s %s; the original stage continues",when,detail);
}

void attached() { managed_code=true; }
void time() {
    guarded("time",[] {
        if(!active)source_clip::restore();
        // Back in the menu no director replaces this one: give up its copies now.
        if(!active && folder_live && director && !alive(director))forget("director-gone");
        fabric::sweep();
        member_lighting::sweep();
        performer_shadow::sweep();
        diffusion::sweep();
        independent::sweep();
        if(independent::sf59::bank.phase<3)load_bank(loaded_live());
    });
    // The song list opens before the first live, whose director otherwise checks the pinned code.
    if(managed_code && region==game_region && !active && queueEnsureRuntime())guarded("song list",[] { stage_preview::tick(stageChoice::artwork); });
}
void step() { guarded("step",[] { source_clip::restore(); }); }
void live(void *self) {
    guarded("live",[self] {
        diffusion::update(self);
        member_lighting::update(self,diffusion::prepared_model(self));
        fabric::update(self,false);
    });
}
void update_outlines(int live) {
    const bool enabled=active ? config.bestQuality : playback_outlines.load(std::memory_order_relaxed);
    member_lighting::outline::update(enabled && sifac_cues::Player::accepts(live));
}
void late(void *manager) {
    guarded("late",[manager] {
        const bool read=sifacCues::frame.manager==manager;
        const auto sample=contact_playback::read_clock(manager,read?&sifacCues::frame.seconds:nullptr);
        if(sample.foreign)return;
        choose_folder(sample.live,false);
        stance::apply(manager,sample);
        contact_playback::apply(sample);
        handfan_gl::update(manager,sample);
        performer_shadow::update(manager,sample.issue?0:sample.live);
        update_outlines(sample.live);
        if(active)fabric::update(director,true);
        if(!active) {
            // The first SIFAC song of a run can be ready before its shader bank.
            const auto &surface=independent::scene.surface;
            const unsigned bank=independent::sf59::bank.phase;
            // This stage was bound without the bank, and now it is there.
            if(bank==3 && independent::scene.stream.bound && !surface.stage && !surface.error)independent::clear();
            const bool rejected=independent::scene.rejected;
            if((bank>=3 || !sifac_cues::Player::accepts(sample.live)) && !independent::update(sample,false) &&
               !rejected && independent::scene.rejected)keep_failure(sample);
            diffusion::late_update();
            return;
        }
        diffusion::OfflineLighting lighting;
        if(!independent::update(sample,true) && !failed_effects) {
            failed_effects=true;
            describe_failure("MP4",sample);
        }
    });
}
void forget(const char *) {
    folder_live=0;folder_model=nullptr;last_failure[0]=0;
    guarded("forget",[] {
        eyes::clear();
        source_clip::restore();
        performer_shadow::clear();
        fabric::clear();
        member_lighting::outline::update(false);
        glint_playback::clear();
        brow_playback::clear();
        handfan_gl::clear();
        stance::clear();
        contact_playback::clear();
        independent::clear();
    });
}
bool drawing(void *camera) {
    return performer_shadow::cache.drawing ||
        (performer_shadow::order.configured && camera && camera == performer_shadow::cache.camera.get());
}
bool pauseShadow() { return performer_shadow::order.pause(); }
void offline(bool enabled) {
    failed_effects=false;
    if(enabled)mp4_failure.clear();
    guarded("offline",[enabled] {
        eyes::clear();
        // Never carry normal playback settings into a standard MP4, or
        // the export's per-material override back to normal playback.
        fabric::clear();
        member_lighting::outline::update(false);
        if(!enabled) {
            source_clip::restore();diffusion::release_export();return;
        }
        // MP4 renders on its own clock. Do not carry speculative work
        // or retained mesh copies across the change of playback mode.
        brow_playback::drop_all();
        // Silent when it cannot be detached, so the export's own final copies stay in order.
        if(!diffusion::stop_rendering())report(ANDROID_LOG_WARN,"could not detach the live camera effects before the MP4");
    });
}
bool prepare(void *target,int32_t width,int32_t height) {
    bool ok=false;
    guarded("prepare",[&] {
        ok=diffusion::prepare_export(director,target,width,height);
        if(!ok) {
            diffusion::release_export();
            mp4_report(ANDROID_LOG_ERROR,"camera effects unavailable; this MP4 uses the original image");
        }
        const auto clock=contact_playback::read_clock(members);
        choose_folder(clock.live,true);
        if(independent::sf59::bank.phase<3 && sifac_cues::Player::accepts(clock.live))
            mp4_report(ANDROID_LOG_WARN,"the stage shaders are still loading; this MP4 keeps those of the stage pack");
        {
            diffusion::OfflineLighting lighting;
            if(!independent::update(clock,true,true)) { ok=false;failed_effects=true;describe_failure("MP4 setup",clock); }
        }
        const auto lighting=member_lighting::update(director,diffusion::prepared_model(director),true);
        fabric::update(director,true);
        if(lighting!=member_lighting::Status::absent && lighting!=member_lighting::Status::ready) {
            ok=false;mp4_report(ANDROID_LOG_ERROR,"performer lighting unavailable for this MP4");
        }
    });
    return ok;
}
void *compose(void *target,bool core_output) {
    void *result=target;
    guarded("compose",[&] {
        diffusion::SceneView view{};
        if(!core_output || !diffusion::offline_view(view))return;
        Result before=invoke(m.rt_active_get,nullptr);
        void *image=target,*restore[]={before.value};
        const bool ok=before.ok && diffusion::dof::capture_depth(false) && diffusion::apply_export(&image,view.post!=0);
        if((before.ok && !invoke_void(m.rt_active_set,nullptr,restore)) || !ok) {
            // The rest of the file keeps one look.
            diffusion::release_export();
            mp4_report(ANDROID_LOG_ERROR,"camera effects failed; the rest of this MP4 uses the original image");
            return;
        }
        result=image;
    });
    return result;
}
// For the device check: is this stage running, and how much of each part is
// attached and shown now. Counts that the renderer keeps anyway. mp4: what the
// last MP4 lacks.
struct Part { const char *name;size_t shown,all; };
struct Report { bool tables,bound;std::string problem;std::vector<Part> parts;std::string mp4; };
Report describe() {
    const auto &s=independent::scene;
    const unsigned bank=independent::sf59::bank.phase;
    Report r{true,s.stream.bound && !s.rejected && !failed_runtime,{},{},failed_runtime?"renderer off":mp4_failure};
    if(failed_runtime)r.problem="renderer off";
    else if(s.rejected)r.problem=*last_failure?last_failure:"stage refused";
    else if(!r.bound)r.problem=bank==bank_missing || bank>=3?"no SIFAC stage loaded":"stage shaders loading, step "+std::to_string(bank);
    auto part=[&](const char *name,size_t all,auto shown) {
        size_t n=0;
        for(size_t i=0;i<all;i++)n+=bool(shown(i));
        if(all)r.parts.push_back({name,n,all});
    };
    if(s.stream.bound) {
        const size_t screens=s.stream.pathCount,lamps=s.stream.lenses.count;
        part("screens",screens,[&](size_t i) { return s.draws[i].installed; });
        part("lamps",lamps,[&](size_t i) { return s.draws[screens+i].installed; });
        part("materials",s.stream.materials.size,[&](size_t i) { return s.draws[screens+lamps+i].installed; });
        part("moving parts",s.bindings.count,[&](size_t i) { return s.bindings.poses[i].dirty; });
    }
    part("lights",s.lighting.count,[&](size_t i) { return s.lighting.nodes[i].active; });
    part("beams",s.beams.count,[&](size_t i) { return s.beams.entries[i].tick>=0; });
    part("lanes",s.lanes.count,[&](size_t i) { return s.lanes.nodes[i].on; });
    part("jets",s.particles.count,[&](size_t i) { return s.particles.nodes[i].active; });
    part("panels",s.panels7.count,[&](size_t i) { return s.panels7.nodes[i].on; });
    part("monitors",s.monitors.count,[&](size_t i) { return s.monitors.nodes[i].installed; });
    part("stage surfaces",s.surface.size,[&](size_t) { return s.surface.installed; });
    part("performer materials",member_lighting::session.count,[](size_t) { return member_lighting::session.status==member_lighting::Status::ready; });
    part("performer shadow",performer_shadow::cache.visible,[](size_t) { return true; });
    size_t props=0;
    for(const auto &prop:handfan_gl::props)props+=prop.shown;
    part("hand props",props,[](size_t) { return true; });
    return r;
}
#else
struct Part { const char *name;size_t shown,all; };
struct Report { bool tables,bound;std::string problem;std::vector<Part> parts;std::string mp4; };
Report describe() { return {false,false,"this build has no renderer tables",{},"this build has no renderer tables"}; }
void attached() {}
void live(void *) {
    static bool said;
    if(!said)NSLog(@"[SIFAC] this build has no renderer tables (render/build_data.py)");
    said=true;
}
void time() {}
void step() {}
void late(void *) {}
void forget(const char *) {}
bool drawing(void *) { return false; }
bool pauseShadow() { return true; }
void offline(bool) {}
bool prepare(void *,int32_t,int32_t) { return true; }
void *compose(void *target,bool) { return target; }
#endif
}
