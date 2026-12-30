// D88's native client, whole and unchanged, built for this machine so its stage
// renderer can be asked what it would do. Only the parts below are ever called;
// they repeat the order of amv_game_time_update, _live_update, _member_late_update,
// begin and restore_scene without the queue, the encoder and the D62 gaze change.
// Built like the original: no exceptions, no RTTI. The il2cpp functions it looks
// up with dlsym come from compare_test.cpp.
#include <dlfcn.h>
#include <time.h>
#include <GLES3/gl3.h>
namespace {
void *(*find_symbol)(const char *);
double menu_time=-1;        // D88 reads the clock itself; the song list gets the time of the test
int read_clock_of(clockid_t clock,timespec *t) {
    if(menu_time<0)return clock_gettime(clock,t);
    t->tv_sec=time_t(menu_time);t->tv_nsec=long((menu_time-double(t->tv_sec))*1e9);return 0;
}
}
#define dlsym(library,name) find_symbol(name)
#define clock_gettime read_clock_of
#include "android_mv_game_bindings.cpp"
#undef clock_gettime
#undef dlsym
#include "d88_reference.h"

extern "C" int __android_log_print(int level,const char *,const char *format,...) {
    char line[512];
    va_list list;
    va_start(list,format);
    vsnprintf(line,sizeof(line),format,list);
    va_end(list);
    reinterpret_cast<void (*)(int,const char *)>(find_symbol("log"))(level,line);
    return 0;
}

namespace {
bool bind_reference(void *(*symbol)(const char *),const char *runtime) {
    find_symbol=symbol;
    snprintf(sifac_root,sizeof(sifac_root),"%s",runtime);
    if(!exports(nullptr))return false;
    void *ld=klass("LLAS.Scene.Live","LiveDirectorBase"),*cm=klass("LLAS.Scene.Live.Components","LiveCoreCameraManager");
    void *core=klass("LLAS.Scene.Live.Components","LiveCoreCamera"),*split=klass("LLAS.Scene.Live.Components","LiveSplitScreenEffect");
    void *mu=klass("LLAS.Scene.Live.Components","LiveMusicMachine"),*tr=klass("UnityEngine","Transform"),*camera=klass("UnityEngine","Camera");
    void *render=klass("UnityEngine","RenderTexture"),*tex=klass("UnityEngine","Texture"),*obj=klass("UnityEngine","Object");
    void *buffer=klass("UnityEngine.Rendering","CommandBuffer"),*id=klass("UnityEngine.Rendering","RenderTargetIdentifier");
    const char *b[]={"System.Boolean"},*q[]={"UnityEngine.Quaternion"},*uobj[]={"UnityEngine.Object"},*rtarg[]={"UnityEngine.RenderTexture"};
    const char *event[]={"UnityEngine.Rendering.CameraEvent"},*target[]={"UnityEngine.Rendering.RenderTargetIdentifier"};
    const char *texture_arg[]={"UnityEngine.Texture"},*builtin[]={"UnityEngine.Rendering.BuiltinRenderTextureType"};
    const char *rctor[]={"System.Int32","System.Int32","System.Int32","UnityEngine.RenderTextureFormat","UnityEngine.RenderTextureReadWrite"};
    const char *tctor[]={"System.Int32","System.Int32","UnityEngine.TextureFormat","System.Boolean"};
    // The lines of init_runtime the renderer needs.
#define M(dst,owner,name,stat,ret,n,args) if(!method(&m.dst,owner,name,stat,ret,n,args))return false
    M(alive,obj,"op_Implicit",true,"System.Boolean",1,uobj);
    M(destroy,obj,"Destroy",true,"System.Void",1,uobj);
    const char *type[]={"System.Type"};
    M(find_objects,obj,"FindObjectsOfType",true,"UnityEngine.Object[]",1,type);
    M(behaviour_active,klass("UnityEngine","Behaviour"),"get_isActiveAndEnabled",false,"System.Boolean",0,nullptr);
    M(behaviour_set_enabled,klass("UnityEngine","Behaviour"),"set_enabled",false,"System.Void",1,b);
    M(camera_target,camera,"get_targetTexture",false,"UnityEngine.RenderTexture",0,nullptr);
    M(camera_set_target,camera,"set_targetTexture",false,"System.Void",1,rtarg);
    M(camera_commands,camera,"GetCommandBuffers",false,"UnityEngine.Rendering.CommandBuffer[]",1,event);
    M(texture_width,tex,"get_width",false,"System.Int32",0,nullptr);
    M(texture_height,tex,"get_height",false,"System.Int32",0,nullptr);
    M(core_camera,core,"get_Camera",false,"UnityEngine.Camera",0,nullptr);
    M(quality_post_effect,klass("LLAS.DM.ValueObject","LiveQualitySettingVO"),"get_PostEffect",false,"System.Boolean",0,nullptr);
    M(command_clear,buffer,"Clear",false,"System.Void",0,nullptr);
    M(command_target,buffer,"SetRenderTarget",false,"System.Void",1,target);
    M(builtin_identifier,id,"op_Implicit",true,"UnityEngine.Rendering.RenderTargetIdentifier",1,builtin);
    M(target_identifier,id,"op_Implicit",true,"UnityEngine.Rendering.RenderTargetIdentifier",1,texture_arg);
    M(state_instance,klass("DotUnder","State"),"get_Inst",true,"DotUnder.StateObject",0,nullptr);
    M(component_gameobject,klass("UnityEngine","Component"),"get_gameObject",false,"UnityEngine.GameObject",0,nullptr);
    M(stage_manager,ld,"get_StageManager",false,"LLAS.Scene.Live.Components.LiveCoreStageManager",0,nullptr);
    M(timeline,ld,"get_TimelineDirector",false,"UnityEngine.Playables.PlayableDirector",0,nullptr);
    M(camera_manager,ld,"get_CameraManager",false,"LLAS.Scene.Live.Components.LiveCoreCameraManager",0,nullptr);
    M(member_manager,ld,"get_MemberManager",false,"LLAS.Scene.Live.Components.LiveCoreMemberManager",0,nullptr);
    M(music_machine,ld,"get_MusicMachine",false,"LLAS.Scene.Live.Components.LiveMusicMachine",0,nullptr);
    M(time_get,klass("UnityEngine.Playables","PlayableDirector"),"get_time",false,"System.Double",0,nullptr);
    M(rt_constructor,render,".ctor",false,"System.Void",5,rctor);
    M(rt_create,render,"Create",false,"System.Boolean",0,nullptr);
    M(rt_created,render,"IsCreated",false,"System.Boolean",0,nullptr);
    M(rt_active_get,render,"get_active",true,"UnityEngine.RenderTexture",0,nullptr);
    M(rt_active_set,render,"set_active",true,"System.Void",1,rtarg);
    M(texture_constructor,klass("UnityEngine","Texture2D"),".ctor",false,"System.Void",4,tctor);
    M(position,tr,"get_position",false,"UnityEngine.Vector3",0,nullptr);
    M(rotation_get,tr,"get_localRotation",false,"UnityEngine.Quaternion",0,nullptr);
    M(rotation_set,tr,"set_localRotation",false,"System.Void",1,q);
#undef M
#define F(dst,owner,name,type,sz) if(!field(&f.dst,owner,name,type,sz))return false
    F(loading,mu,"isLoading","System.Boolean",1);F(length,mu,"<MusicLength>k__BackingField","System.Int32",4);
    F(camera_split,cm,"<SplitScreenEffect>k__BackingField","LLAS.Scene.Live.Components.LiveSplitScreenEffect",8);
    F(split_cameras,split,"cameras","UnityEngine.Camera[]",8);
    F(split_main_camera,split,"mainCamera","LLAS.Scene.Live.Components.LiveCoreCamera",8);
    F(camera_buffers[0],cm,"beforePostprocessingBuffer","UnityEngine.RenderTexture",8);
    F(camera_buffers[1],cm,"afterPostprocessingBuffer","UnityEngine.RenderTexture",8);
    F(core_command_buffers,core,"commandBuffers",nullptr,8);F(core_quality,core,"liveQualitySetting",nullptr,8);
    F(camera_live_blur,cm,"isLiveEndBlur","System.Boolean",1);F(camera_skill_pause,cm,"isSkillCutinPause","System.Boolean",1);
#undef F
    region=1;
    return runtime_ready=true;
}
void forget_scene() {
    source_clip::restore();
    performer_shadow::clear();
    glint_playback::clear();
    brow_playback::clear();
    handfan_gl::clear();
    contact_playback::clear();
    independent::clear();
}
void observe_scene(void *value,void *manager,void *cameras) {
    if(director!=value) {
        forget_scene();
        release(&observed_director_root);
        observed_director_root=root(value);director=observed_director_root?value:nullptr;
    }
    members=manager;camera_manager=cameras;
}
void time_step() {
    if(!active)source_clip::restore();
    member_lighting::sweep();
    performer_shadow::sweep();
    diffusion::sweep();
    independent::sweep();
    independent::sf59::bank.tick();
}
void live_step(void *self) {
    diffusion::update(self);
    member_lighting::update(self,diffusion::prepared_model(self));
}
bool late_step(void *self) {
    const auto sample=contact_playback::read_clock(self);
    if(sample.foreign)return true;
    contact_playback::apply(sample);
    handfan_gl::update(self,sample);
    performer_shadow::update(self);
    if(active)return offline_stage(sample);
    const bool ok=independent::update(sample,false);
    diffusion::late_update();
    return ok;
}
bool begin_export(void *target,int32_t width,int32_t height,uint32_t fps,void *before,void *after) {
    if(!diffusion::stop_rendering())return false;
    active=true;tick=0;
    config={};config.width=uint32_t(width);config.height=uint32_t(height);config.fps=fps;
    simulation_hz=simulation_rate(fps);
    internal_targets[0]=before;internal_targets[1]=after;rt=target;
    if(!diffusion::prepare_export(director,rt,config.width,config.height))return false;
    if(!offline_stage(contact_playback::read_clock(members),true))return false;
    const auto lighting=member_lighting::update(director,diffusion::prepared_model(director),true);
    return lighting==member_lighting::Status::absent || lighting==member_lighting::Status::ready;
}
void step_export(uint64_t next) { source_clip::restore();tick=next; }
void *compose_export(void *target,bool core_output) {
    diffusion::SceneView view{};
    if(!core_output || !diffusion::offline_view(view))return target;
    Result before=invoke(m.rt_active_get,nullptr);
    void *restore[]={before.value};
    const bool ok=before.ok && diffusion::dof::capture_depth(false) && diffusion::apply_export(&target,view.post!=0);
    return invoke_void(m.rt_active_set,nullptr,restore) && ok?target:nullptr;
}
void end_export(double saved) {
    active=false;
    source_clip::restore();
    diffusion::release_export();
    independent::restore(saved);
}
}
extern "C" __attribute__((visibility("default"))) const D88Reference *d88_reference() {
    static const D88Reference all={bind_reference,observe_scene,time_step,live_step,late_step,begin_export,step_export,compose_export,end_export,
        [] { return performer_shadow::cache.drawing; },[] { forget_scene();diffusion::clear_stage();member_lighting::clear(); },
        [] { return independent::sf59::bank.phase; },
        [](double seconds) { menu_time=seconds;stage_preview::tick();menu_time=-1; },
        []() -> const unsigned * { return &stage_preview::receipt.menu; }};
    return &all;
}
