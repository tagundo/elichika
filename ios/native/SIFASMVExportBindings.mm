#include <sys/stat.h>
#import <UIKit/UIApplication.h>
#include "MVRenderPlan.hpp"
#include "SIFASMVHandGaze.hpp"
#include "SIFASCostumeReceiver.hpp"
#include "SIFASMVExportLanguage.hpp"
#import "SIFASMVExportBindings.h"
#import "SIFASMVDeviceCheck.h"
#import <CoreFoundation/CoreFoundation.h>
#include <dispatch/dispatch.h>
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#include <pthread.h>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <climits>
#include <cstdarg>
#include <initializer_list>
#include <atomic>
#include "SIFASMVRegion.h"
#include "MVPixelConvert.hpp"
#include "MVPixelBufferPool.hpp"
#import "ElichikaMVEncoder.h"
#if defined(ELICHIKA_UNIFIED_MV_EXPORT)
#include "android_mv_audio_provider.h"
#include "mv_capture_camera.h"
#include "mv_particle_culling.h"
#else
#include "../../ci/sifas_mv_export/android/android_mv_audio_provider.h"
#include "../../ci/sifas_mv_export/android/mv_capture_camera.h"
#include "../../ci/sifas_mv_export/android/mv_particle_culling.h"
#endif
#include "../../sifas-client/ci/sifas_mv_export/sifac/sifac_cue_player.h"
#define SIFAC_RENDER_DIR "../../sifas-client/ci/sifas_mv_export/sifac/render/"
#include "../../sifas-client/ci/sifas_mv_export/sifac/render/sifac_render.h"
#import "SIFASMVExportLog.h"
namespace {
using std::isfinite;
enum Slot { TIME,LIVE,MUSIC,MEMBER,OVERLAY,WIDTH,HEIGHT,LATE,POST,SLOTS };
intptr_t slide;
struct StaticClass { const char *name; uintptr_t raw_type; bool value_type; };
using NativeCall=void (*)(void *,void **,void *);
struct Method { const char *name; const StaticClass *owner; size_t result_size; bool reference_result,is_static; NativeCall call; };
struct Field { size_t offset; const StaticClass *owner; size_t size; };
struct Rect { float x,y,width,height; };
struct RenderTargetIdentifier {alignas(8) uint8_t data[40];};
struct Vec3 { float x,y,z; };
struct Quat { float x,y,z,w; };
struct NativeArray { void *data; int32_t length; uint32_t allocator; };
struct Bone { void *bone,*transform,*child;uint32_t bone_root,transform_root,child_root; uint8_t scalar[128]; Quat rotation; };
struct Manager { void *object,*array;uint32_t object_root,array_root; uint8_t paused; };
struct Methods {
    Method hook[9],alive,find_objects,timeline,time_get,time_set,mode_get,mode_set,state_get,play,stop,pause,evaluate;
    Method camera_manager,member_manager,music_machine,final_overlay,reset_components,resize_cameras;
    Method rt_constructor,rt_create,rt_release,rt_active_get,rt_active_set,texture_constructor;
    Method read_pixels,image_pointer,image_size,blit,destroy,job_complete,apply_transform,request_safe;
    Method manager_bones,manager_pause_get,manager_pause_set,position,rotation_get,rotation_set;
    Method sound_pause,sound_paused;
    Method overlay_camera,behaviour_enabled,behaviour_set_enabled,overlay_paused,camera_target,camera_set_target,camera_width,camera_height;
    Method camera_update,camera_resume,core_camera,cutin_camera,quality_get,quality_set,quality_post_effect,rt_created;
    Method command_clear,command_blit,command_target,target_identifier,builtin_identifier,camera_commands,camera_clear_get,camera_clear_set;
    Method camera_render;
    Method resume_broadcast,resume_dispatch,pause_broadcast,pause_dispatch,pause_se_voices;
    Method dm_pause_get,dm_pause_set,dm_wait_get,dm_wait_set;
    Method state_instance,live_state;
    Method texture_width,texture_height;
    Method cri_sheet,cri_waveform;
    Method component_gameobject,gameobject_scene,active_scene,stage_manager,stage_roots,find_all_particles,particle_time;
} m;
struct Fields {
    Field loading,music_time,length,gain,sound,cue,cue_sheet,cue_name;
    Field playing,pausing,paused,finished;
    Field managers,bone_array,collider_array,job_index,safety,knee_l,knee_r,jobs_a,jobs_b;
    Field child,transform,scalar_first,scalar_end,current_tip,previous_tip,correct_adjust,ratio;
    Field scene_pre_final,scene_post_final,scene_paused,overlay_blur;
    Field camera_quality,camera_buffers[4],camera_list,camera_cutin,camera_current_width,camera_current_height;
    Field camera_split,split_cameras,particle_native;
    Field camera_overlay,camera_cutin_overlay,core_command_buffers,core_quality;
    Field camera_pause_step,camera_live_blur,camera_skill_pause,camera_msaa_changed,camera_buffer_write;
    Field scene_mediator,mediator_state,mediator_pause_bus,mediator_resume_bus;
    Field cri_acb,cri_acb_path,cri_awb_path,wave_id,wave_rate,wave_channels,wave_samples,wave_streaming;
} f;
struct Original { uintptr_t entry[9]; } original;
SIFASMVBindingOriginals queueOriginals;
struct AmvGameConfig { uint32_t width,height,outputWidth,outputHeight,fps,sample_rate,channels; uint64_t video_frames,audio_frames,song_fingerprint; bool bestQuality; uint32_t samples,panelSamples; };
struct AmvGameStatus { uint32_t installed,ready,active,region; int32_t music_length_ms,current_time_ms; float gain; uint64_t simulation_tick,accepted_video_frames; char cue_sheet[256],cue_name[256],phase[80],failure[256]; uint64_t song_fingerprint,source_samples; uint32_t wave_id,streaming,source_rate,source_channels; char acb_path[AMV_AUDIO_PATH_CAP],awb_path[AMV_AUDIO_PATH_CAP]; };
struct Request { AmvGameConfig config; SIFASMVBindingCallbacks sink; uint32_t samples; };
pthread_mutex_t guard=PTHREAD_MUTEX_INITIALIZER;
pthread_t unity_thread;
bool thread_known,installed,runtime_ready,runtime_rejected,advancing,awaiting_capture,have_tick,finishing,abandoned,request_busy;
bool resolution_ready,render_state_saved,render_chain_rebuilt,cameras_suspended;
std::atomic<bool> scoped_render_dimensions{false};
bool quarantined;
std::atomic<bool> active{false};
constexpr uint32_t game_region=kSIFASMVRegion;     // the only region this build works in
uint32_t region=game_region,reentry;

void *director,*overlay,*timeline,*music,*members,*camera_manager,*session_overlay,*mv_scene,*clock_manager;
void *rt,*texture,*sound,*overlay_camera;
void *resolveTarget=nullptr;
uint32_t resolveRoot=0;
uint32_t observed_director_root,observed_overlay_root,scene_root,texture_root,rt_root;
uint32_t session_director_root,session_overlay_root;
uint32_t overlay_camera_root;
uint32_t timeline_root,music_root,members_root,camera_manager_root,sound_root,managers_array_root;
void *managers_array;
uint8_t clock_snapshot[0xe0];
double clock_epoch,unscaled_epoch,saved_time,wall_start;
int32_t saved_mode,saved_state,saved_music_time;
int32_t saved_width,saved_height;
uint8_t saved_music_flags[4],saved_sound_pause;
NativeArray saved_bones,saved_colliders;
void *bone_bytes,*collider_bytes;
Bone *bones; Manager *managers; uint32_t manager_count,bone_count;
int32_t saved_job_index,saved_safety;
uint8_t saved_knees[24];
uint8_t *pixels;
elichika::MVPixelBufferPool capture_pool;
uint64_t tick,accepted_frames,audio_index,pending_frame;
uint32_t simulation_hz;
bool capture_after_overlay;
char setup_failure[256];
bool pending_pixels,frame_ready;
struct CameraSnapshot {void *camera;uint32_t handle;uint8_t enabled,render_enabled;bool stage_source;};
void *pause_mediator,*pause_bus,*resume_bus;uint32_t pause_mediator_root,pause_bus_root,resume_bus_root;
int32_t saved_pause_state;uint8_t saved_dm_pause,saved_tutorial_wait;bool common_resume_sent;
void *pause_state_owner,*pause_live_state;uint32_t pause_state_owner_root,pause_live_state_root;
char managed_failure[192];
CameraSnapshot render_cameras[sifas_mv_capture_camera_capacity];uint32_t render_camera_count;
void *quality,*saved_capture,*saved_final_target,*internal_targets[4];
void *split_effect_snapshot,*split_camera_array_snapshot,*split_camera_snapshot[4];
// The original core cameras come first in render_cameras. A cut-in or split view is not one.
uint32_t core_camera_count;
uint32_t split_effect_root,split_camera_array_root;
#if SIFAC_RENDER
sifacRender::splitMSAA::Session panelSession;
bool refreshPanels;
#endif
uint32_t quality_root,saved_capture_root,saved_final_target_root,internal_roots[4];
int32_t saved_quality_resolution,saved_camera_pause_step,saved_manager_width,saved_manager_height,saved_overlay_clear;
uint8_t saved_scene_paused,saved_overlay_blur,saved_overlay_effect,saved_camera_live_blur,saved_camera_skill_pause,saved_camera_msaa_changed,saved_buffer_write;
AmvGameConfig config;
SIFASMVBindingCallbacks sink;
AmvGameStatus cached;
int64_t requested_capture=-1;
template<class F>F native(uintptr_t address) { return reinterpret_cast<F>(address+slide); }
void *managed_type(const StaticClass *type) { return type ? native<void *(*)(const void *,const void *)>(kTypeFromHandle)(reinterpret_cast<const void *>(type->raw_type+slide),nullptr) : nullptr; }
bool static_instance(void *object,const StaticClass *type) {
    if(!object||!type)return false;
    if(type->value_type)return true; // Unboxed JobHandle storage is supplied explicitly.
    void *reflection=managed_type(type);
    return reflection&&native<uint8_t (*)(void *,void *,const void *)>(kIsInstance)(reflection,object,nullptr);
}
struct Engine {
    uint32_t gchandle_new(void *object,[[maybe_unused]] uint8_t pinned) { return native<uint32_t (*)(void *,const void *)>(kGCHandleAlloc)(object,nullptr); }
    void *gchandle_get_target(uint32_t handle) { return handle ? native<void *(*)(int32_t,const void *)>(kGCHandleGetTarget)(handle,nullptr):nullptr; }
    void gchandle_free(uint32_t handle) { native<void (*)(int32_t,const void *)>(kGCHandleFree)(handle,nullptr); }
    int32_t string_length(void *string) { int32_t n=0;if(string)std::memcpy(&n,static_cast<uint8_t *>(string)+16,4);return n; }
    const uint16_t *string_chars(void *string) { return string?reinterpret_cast<const uint16_t *>(static_cast<uint8_t *>(string)+20):nullptr; }
    void *object_new(const StaticClass *type);
} e;
static inline void amv_restore_offline_clock(void *manager,const uint8_t *snapshot,double elapsed,int same_scene,int32_t owned_capture_fps) {
    if(!same_scene){int32_t capture_fps=0;memcpy(&capture_fps,(uint8_t *)manager+0xd8,4);
        if(capture_fps==owned_capture_fps)memcpy((uint8_t *)manager+0xd8,snapshot+0xd8-0x30,4);
        return;}
    static const size_t doubles[]={0x60,0x68,0x70,0x90,0x98,0xa0};
    static const size_t singles[]={0x78,0x7c,0xa8,0xac};
    for(size_t i=0;i<sizeof(doubles)/sizeof(doubles[0]);i++)
        memcpy((uint8_t *)manager+doubles[i],snapshot+doubles[i]-0x30,8);
    for(size_t i=0;i<sizeof(singles)/sizeof(singles[0]);i++)
        memcpy((uint8_t *)manager+singles[i],snapshot+singles[i]-0x30,4);
    memcpy((uint8_t *)manager+0xd8,snapshot+0xd8-0x30,4);memcpy((uint8_t *)manager+0xfc,snapshot+0xfc-0x30,4);
    for(size_t offset=0xe0;offset<=0xe8;offset+=8){double origin=0;memcpy(&origin,snapshot+offset-0x30,8);origin+=elapsed;memcpy((uint8_t *)manager+offset,&origin,8);}
}
double now() { return native<double (*)()>(kClockNow)(); }
bool setup_rejected(const char *format,...) {
    va_list args;va_start(args,format);vsnprintf(setup_failure,sizeof(setup_failure),format,args);va_end(args);
    return false;
}
uint32_t simulation_rate(uint32_t fps) { return fps==120?120:60; }
template<class T>T load(void *p,size_t off) { T v; memcpy(&v,(uint8_t *)p+off,sizeof(v)); return v; }
template<class T>void put(void *p,size_t off,T v) { memcpy((uint8_t *)p+off,&v,sizeof(v)); }
void phase(const char *text) { pthread_mutex_lock(&guard); snprintf(cached.phase,sizeof(cached.phase),"%s",text); pthread_mutex_unlock(&guard); }
void publish() {
    pthread_mutex_lock(&guard); cached.installed=installed; cached.region=region; cached.active=active;
    cached.simulation_tick=have_tick?tick:0; cached.accepted_video_frames=accepted_frames;
    pthread_mutex_unlock(&guard);
}
void record_failure(const char *text) {
    pthread_mutex_lock(&guard); snprintf(cached.failure,sizeof(cached.failure),"%s",text); cached.ready=0; pthread_mutex_unlock(&guard);
    NSLog(@"[SIFAS MP4] %s",text);
}
bool own_thread() {
    const pthread_t current=pthread_self();
    pthread_mutex_lock(&guard);
    if (!thread_known) { unity_thread=current; thread_known=true; }
    bool same=pthread_equal(unity_thread,current)!=0;
    pthread_mutex_unlock(&guard); return same;
}
bool field_object(void *object,const Field &field) { return static_instance(object,field.owner); }
struct Result { bool ok; void *value; };
Result invoke(const Method &method,void *self,void **args=nullptr) {
    if(!method.call||(!method.is_static&&((&method==&m.pause_broadcast||&method==&m.pause_dispatch)?self!=pause_bus:!static_instance(self,method.owner))))return {false,nullptr};
    if(method.result_size&&!method.reference_result)return {false,nullptr};
    void *output=nullptr;
    try { method.call(self,args,&output);return {true,output}; }
    catch (...) { if(!managed_failure[0])snprintf(managed_failure,sizeof(managed_failure),"%s rejected its native call",method.name); return {false,nullptr}; }
}
bool invoke_void(const Method &method,void *self,void **args=nullptr) { Result result=invoke(method,self,args);return result.ok&&!result.value; }
template<class T>bool value(const Method &method,void *self,T *out,void **args=nullptr) {
    if(!method.call||method.result_size!=sizeof(T)||(!method.is_static&&((&method==&m.pause_broadcast||&method==&m.pause_dispatch)?self!=pause_bus:!static_instance(self,method.owner))))return false;
    try { method.call(self,args,out);return true; }catch (...) { return false; }
}
void *reference(const Method &method,void *self,void **args=nullptr) { Result result=invoke(method,self,args);return result.ok?result.value:nullptr; }
bool alive(void *object) { return object&&native<uint8_t (*)(void *,const void *)>(kObjectAlive)(object,nullptr); }
uint32_t root(void *object) { return object?e.gchandle_new(object,0):0; }
void release(uint32_t *handle) { if(*handle)e.gchandle_free(*handle);*handle=0; }
uint32_t length(void *array,uint32_t max) { uintptr_t n=0;if(array)std::memcpy(&n,static_cast<uint8_t *>(array)+24,8);return n<=max?static_cast<uint32_t>(n):UINT32_MAX; }
void *element(void *array,uint32_t index) { return load<void *>(array,32+static_cast<size_t>(index)*8); }
bool original_call(Slot slot,void *self,void **args=nullptr) { const uint32_t bit=1u<<slot;reentry|=bit;bool ok=invoke_void(m.hook[slot],self,args);reentry&=~bit;return ok; }
#if defined(SIFAS_MV_JP)
#include "SIFASMVStaticBindingsJP.hpp"
#else
#include "SIFASMVStaticBindings.hpp"
#endif
void *Engine::object_new(const StaticClass *type) {
    void *sample=nullptr;
    if(type==m.texture_constructor.owner)sample=native<void *(*)(const void *)>(kWhiteTexture)(nullptr);
    else if(type==m.rt_constructor.owner&&camera_manager)sample=load<void *>(camera_manager,f.camera_buffers[0].offset);
    return sample?native<void *(*)(void *)>(kObjectNew)(load<void *>(sample,0)):nullptr;
}
bool init_runtime() { if(runtime_ready)return true; if(!loadStaticProfile())return false; runtime_ready=true;return true; }
bool complete_jobs() {
    if (!members) return false;
    const Field *fields[]={&f.jobs_a,&f.jobs_b};
    for (const Field *field:fields) {
        void *array=load<void *>(members,field->offset);
        if (!array) { if (!load<NativeArray>(members,f.bone_array.offset).length) continue; return false; }
        if (length(array,2)!=2) return false;
        for (uint32_t i=0;i<2;i++) {
            // Value-type self is unboxed storage. Original engine invocation
            // contains managed exceptions; no second C++ runtime is used.
            if(!invoke_void(m.job_complete,static_cast<uint8_t *>(array)+32+i*16))return false;
        }
    }
    return true;
}
void release_pause_snapshot();
bool restore_pause_state();
void free_snapshot() {
    release_pause_snapshot();
    for(uint32_t i=0;i<bone_count;i++){release(&bones[i].bone_root);release(&bones[i].transform_root);release(&bones[i].child_root);}
    for(uint32_t i=0;i<manager_count;i++)if(managers){release(&managers[i].object_root);release(&managers[i].array_root);}
    release(&managers_array_root);managers_array=nullptr;
    free(bones); free(managers); free(bone_bytes); free(collider_bytes); free(pixels);
    bones=nullptr; managers=nullptr; bone_bytes=collider_bytes=nullptr; pixels=nullptr;capture_pool.reset();
    bone_count=manager_count=0;
}
bool snapshot_springs() {
    if (!complete_jobs()) return setup_rejected("Original member swing/transform jobs could not complete before the snapshot");
    saved_bones=load<NativeArray>(members,f.bone_array.offset);
    saved_colliders=load<NativeArray>(members,f.collider_array.offset);
    if (saved_bones.length<0 || saved_bones.length>100000 || saved_colliders.length<0 || saved_colliders.length>100000 ||
        (saved_bones.length&&!saved_bones.data) || (saved_colliders.length&&!saved_colliders.data))
        return setup_rejected("Original spring NativeArray descriptors are invalid (bones=%d, colliders=%d)",saved_bones.length,saved_colliders.length);
    size_t bone_size=(size_t)saved_bones.length*96,collider_size=(size_t)saved_colliders.length*64;
    if (bone_size+collider_size>32*1024*1024)return setup_rejected("Original spring buffers exceed the 32 MiB snapshot limit");
    void *array=load<void *>(members,f.managers.offset);uint32_t count_managers=length(array,128);
    if (count_managers==UINT32_MAX || (!array&&saved_bones.length))return setup_rejected("Original spring manager array is missing or exceeds 128 managers");
    manager_count=count_managers;
    managers_array=array;managers_array_root=root(array);if(array&&!managers_array_root)return false;
    bones=(Bone *)calloc(saved_bones.length?saved_bones.length:1,sizeof(Bone));
    managers=(Manager *)calloc(manager_count?manager_count:1,sizeof(Manager));
    bone_bytes=malloc(bone_size?bone_size:1); collider_bytes=malloc(collider_size?collider_size:1);
    if (!bones || !managers || !bone_bytes || !collider_bytes)return setup_rejected("Not enough memory to snapshot %d spring bones and %d colliders",saved_bones.length,saved_colliders.length);
    saved_job_index=load<int32_t>(members,f.job_index.offset); saved_safety=load<int32_t>(members,f.safety.offset);
    memcpy(saved_knees,(uint8_t *)members+f.knee_l.offset,24);
    for (uint32_t i=0;i<manager_count;i++) {
        void *manager=element(array,i); if (!manager)return setup_rejected("Spring manager %u is null",i);
        uint8_t paused=0; if (!value(m.manager_pause_get,manager,&paused))return setup_rejected("Spring manager %u could not report its pause state",i);
        managers[i].object=manager;managers[i].paused=paused;managers[i].object_root=root(manager);
        if(!managers[i].object_root)return false;
        void *list=reference(m.manager_bones,manager); uint32_t count=length(list,saved_bones.length);
        if (count==UINT32_MAX || count>(uint32_t)saved_bones.length-bone_count)return setup_rejected("Spring manager %u bone count exceeds the original native buffer",i);
        managers[i].array=list;managers[i].array_root=root(list);if(list&&!managers[i].array_root)return false;
        for (uint32_t j=0;j<count;j++) {
            Bone &item=bones[bone_count++]; item.bone=element(list,j);
            if (!field_object(item.bone,f.transform))return setup_rejected("Spring manager %u bone %u is not a valid SwingBone",i,j);
            item.bone_root=root(item.bone);item.transform=load<void *>(item.bone,f.transform.offset);
            item.child=load<void *>(item.bone,f.child.offset);item.transform_root=root(item.transform);item.child_root=root(item.child);
            if (!item.bone_root||!item.transform_root||!item.child_root||!alive(item.transform)||!alive(item.child)||
                !value(m.rotation_get,item.transform,&item.rotation))return setup_rejected("Spring manager %u bone %u has a missing transform/child or unreadable rotation",i,j);
            memcpy(item.scalar,(uint8_t *)item.bone+f.scalar_first.offset,f.scalar_end.offset-f.scalar_first.offset);
        }
    }
    if (bone_count!=(uint32_t)saved_bones.length)return setup_rejected("Spring manager/native bone counts disagree (%u versus %d)",bone_count,saved_bones.length);
    if(bone_size)memcpy(bone_bytes,saved_bones.data,bone_size);
    if(collider_size)memcpy(collider_bytes,saved_colliders.data,collider_size);
    return true;
}
// Immediate seeking is confined to fresh-graph initialization/restoration.
// Output frames use the original playing graph and controlled engine clock.
bool set_time(double seconds) { void *args[]={&seconds}; return invoke_void(m.time_set,timeline,args)&&invoke_void(m.evaluate,timeline); }
bool restart_timeline_graph() {
    // No-seek mixers keep started/completed clip indices across backward time
    // assignments. Stop destroys that graph; Play constructs fresh mixers with
    // their original -1 index sentinels. Reset the baseline before constructing
    // the new graph, so authored tracks reapply camera/member/stage values.
    uint8_t no=0;void *reset[]={&no};
    return invoke_void(m.stop,timeline)&&invoke_void(m.reset_components,director,reset)&&invoke_void(m.play,timeline);
}
bool reset_springs() {
    uint8_t no=0; void *unpause[]={&no};
    for (uint32_t i=0;i<manager_count;i++) if (!invoke_void(m.manager_pause_set,managers[i].object,unpause)) return false;
    for (uint32_t i=0;i<bone_count;i++) { void *args[]={bones[i].scalar}; if (!invoke_void(m.rotation_set,bones[i].transform,args)) return false; }
    if (!set_time(0) || !invoke_void(m.apply_transform,members)) return false;
    for (uint32_t i=0;i<bone_count;i++) {
        Vec3 tip{}; if (!value(m.position,load<void *>(bones[i].bone,f.child.offset),&tip)) return false;
        put<Vec3>(saved_bones.data,(size_t)i*96+72,tip); put<Vec3>(saved_bones.data,(size_t)i*96+84,tip);
        put<Vec3>(bones[i].bone,f.current_tip.offset,tip); put<Vec3>(bones[i].bone,f.previous_tip.offset,tip);
        put<uint8_t>(bones[i].bone,f.correct_adjust.offset,0); put<float>(bones[i].bone,f.ratio.offset,0);
    }
    return invoke_void(m.request_safe,members);
}
bool scene_valid() {
    return session_director_root && session_overlay_root && scene_root &&
        e.gchandle_get_target(session_director_root)==director && e.gchandle_get_target(session_overlay_root)==session_overlay &&
        e.gchandle_get_target(scene_root)==mv_scene && timeline_root&&e.gchandle_get_target(timeline_root)==timeline&&
        music_root&&e.gchandle_get_target(music_root)==music&&members_root&&e.gchandle_get_target(members_root)==members&&
        camera_manager_root&&e.gchandle_get_target(camera_manager_root)==camera_manager&&sound_root&&e.gchandle_get_target(sound_root)==sound&&
        alive(director)&&alive(timeline)&&alive(music)&&alive(members)&&alive(session_overlay)&&alive(mv_scene)&&
        !load<uint8_t>(mv_scene,f.scene_pre_final.offset)&&!load<uint8_t>(mv_scene,f.scene_post_final.offset)&&
        reference(m.timeline,director)==timeline && reference(m.member_manager,director)==members &&
        reference(m.music_machine,director)==music && reference(m.camera_manager,director)==camera_manager&&
        reference(m.final_overlay,camera_manager)==session_overlay && !load<uint8_t>(music,f.loading.offset)&&
        load<void *>(music,f.sound.offset)==sound&&
        overlay_camera_root&&e.gchandle_get_target(overlay_camera_root)==overlay_camera&&alive(overlay_camera)&&
        reference(m.overlay_camera,session_overlay)==overlay_camera&&pause_mediator_root&&pause_bus_root&&resume_bus_root&&
        e.gchandle_get_target(pause_mediator_root)==pause_mediator&&e.gchandle_get_target(pause_bus_root)==pause_bus&&
        e.gchandle_get_target(resume_bus_root)==resume_bus&&load<void *>(mv_scene,f.scene_mediator.offset)==pause_mediator&&
        load<void *>(pause_mediator,f.mediator_pause_bus.offset)==pause_bus&&load<void *>(pause_mediator,f.mediator_resume_bus.offset)==resume_bus;
}
bool spring_owners_valid() {
    NativeArray b=load<NativeArray>(members,f.bone_array.offset),c=load<NativeArray>(members,f.collider_array.offset);
    if(b.data!=saved_bones.data||b.length!=saved_bones.length||c.data!=saved_colliders.data||c.length!=saved_colliders.length||
        load<void *>(members,f.managers.offset)!=managers_array||
        (managers_array&&e.gchandle_get_target(managers_array_root)!=managers_array)||length(managers_array,128)!=manager_count)return false;
    uint32_t flat=0;
    for(uint32_t i=0;i<manager_count;i++){
        Manager &manager=managers[i];
        if(e.gchandle_get_target(manager.object_root)!=manager.object||element(managers_array,i)!=manager.object||
            reference(m.manager_bones,manager.object)!=manager.array||
            (manager.array&&e.gchandle_get_target(manager.array_root)!=manager.array))return false;
        uint32_t n=length(manager.array,bone_count);if(n==UINT32_MAX||n>bone_count-flat)return false;
        for(uint32_t j=0;j<n;j++,flat++){
            Bone &bone=bones[flat];
            if(element(manager.array,j)!=bone.bone||e.gchandle_get_target(bone.bone_root)!=bone.bone||
                e.gchandle_get_target(bone.transform_root)!=bone.transform||e.gchandle_get_target(bone.child_root)!=bone.child||
                load<void *>(bone.bone,f.transform.offset)!=bone.transform||load<void *>(bone.bone,f.child.offset)!=bone.child||
                !alive(bone.transform)||!alive(bone.child))return false;
        }
    }
    return flat==bone_count;
}
struct ParticleSnapshot {void *object;uint32_t handle;sifas_mv_particles::Policy policy;};
ParticleSnapshot particle_snapshots[2048];uint32_t particle_count;
int32_t particle_scene_handles[18];uint32_t particle_scene_count;
void add_particle_scene(int32_t handle) {
    if(!handle)return;
    for(uint32_t i=0;i<particle_scene_count;i++)if(particle_scene_handles[i]==handle)return;
    if(particle_scene_count<18)particle_scene_handles[particle_scene_count++]=handle;
}
bool add_particle_component_scene(void *component) {
    void *go=reference(m.component_gameobject,component);int32_t handle=0;
    if(!go||!value(m.gameobject_scene,go,&handle))return false;
    add_particle_scene(handle);return true;
}
bool particle_in_owned_scene(void *object) {
    void *go=reference(m.component_gameobject,object);int32_t handle=0;
    if(!go||!value(m.gameobject_scene,go,&handle)||!handle)return false;
    for(uint32_t i=0;i<particle_scene_count;i++)if(particle_scene_handles[i]==handle)return true;
    return false;
}
void particle_uncull(void *object) { native<void (*)(void *)>(kParticleWake)(object); }
bool snapshot_particle_culling() {
    // One bounded discovery after graph construction includes inactive future
    // PrefabControlPlayable roots. Serialized source prefabs have scene 0 and
    // are excluded. Per-frame validation visits only this rooted cache.
    particle_count=particle_scene_count=0;int32_t active_scene=0;
    if(!value(m.active_scene,nullptr,&active_scene)||!active_scene||!add_particle_component_scene(director))
        return setup_rejected("Could not identify the loaded MV particle scenes");
    add_particle_scene(active_scene);
    void *stage=reference(m.stage_manager,director),*stages=stage?reference(m.stage_roots,stage):nullptr;
    uint32_t stages_handle=root(stages),n=length(stages,16);
    bool ok=stage&&(!stages||stages_handle)&&n!=UINT32_MAX;
    for(uint32_t i=0;ok&&i<n;i++){void *item=element(stages,i);if(alive(item))ok=add_particle_component_scene(item);}
    release(&stages_handle);
    if(!ok)return setup_rejected("Could not retain the MV stage particle owners");
    void *type=managed_type(m.particle_time.owner);void *args[]={type};
    void *array=type?reference(m.find_all_particles,nullptr,args):nullptr;
    uint32_t handle=root(array),count=length(array,4096);
    if(!array||!handle||count==UINT32_MAX){release(&handle);return setup_rejected("MV particle discovery exceeded its bounded owner list");}
    for(uint32_t i=0;i<count&&ok;i++){
        void *object=element(array,i);
        if(!alive(object)||!particle_in_owned_scene(object))continue;
        void *native_object=load<void *>(object,f.particle_native.offset);
        sifas_mv_particles::Policy policy{};
        if(!sifas_mv_particles::snapshot(policy,native_object)){ok=false;break;}
        if(policy.original==3)continue;
        if(particle_count==2048){ok=false;break;}
        // Some closed clips can share their instance. Never restore the same
        // policy twice, and never touch the source prefab's parameters.
        bool duplicate=false;
        for(uint32_t j=0;j<particle_count;j++)if(particle_snapshots[j].object==object){duplicate=true;break;}
        if(duplicate)continue;
        uint32_t object_handle=root(object);if(!object_handle){ok=false;break;}
        ParticleSnapshot &entry=particle_snapshots[particle_count++];entry={object,object_handle,policy};
    }
    release(&handle);
    if(ok)for(uint32_t i=0;i<particle_count;i++)sifas_mv_particles::apply(particle_snapshots[i].policy,particle_uncull);
    return ok?true:setup_rejected("Could not safely retain the original MV particle culling policies");
}
bool particle_owners_valid() {
    for(uint32_t i=0;i<particle_count;i++){
        ParticleSnapshot &entry=particle_snapshots[i];
        if(!entry.handle)continue;
        if(e.gchandle_get_target(entry.handle)!=entry.object)
            return setup_rejected("MV particle managed owner changed at cached index %u",i);
        // Stop/Play queues old PrefabControlPlayable clones for deferred
        // Destroy. They can be discovered during setup and vanish at the end
        // of the first frame. Retire them exactly as restoration does; never
        // read their now-destroyed native parameter or simulation blocks.
        if(!alive(entry.object)){release(&entry.handle);entry={};continue;}
        void *object=load<void *>(entry.object,f.particle_native.offset);
        if(!sifas_mv_particles::valid(entry.policy,object)){
            const char *reason=object!=entry.policy.native?"native owner":
                load<void *>(object,0x40)!=entry.policy.parameters?"parameter block":
                load<void *>(object,0x48)!=entry.policy.state?"simulation state":"culling policy";
            return setup_rejected("MV particle %s changed at cached index %u",reason,i);
        }
    }
    return true;
}

bool restore_particle_culling() {
    bool ok=true;
    for(uint32_t i=0;i<particle_count;i++){
        ParticleSnapshot &entry=particle_snapshots[i];
        // Native Destroy is independent of managed GC. A destroyed instance
        // needs no restoration; never follow a cached native pointer then.
        if(e.gchandle_get_target(entry.handle)==entry.object&&alive(entry.object))
            ok=sifas_mv_particles::restore(entry.policy,load<void *>(entry.object,f.particle_native.offset))&&ok;
        release(&entry.handle);entry={};
    }
    particle_count=particle_scene_count=0;return ok;
}

bool warmup_springs() {
    if (!clock_manager || (simulation_hz!=60 && simulation_hz!=120) ||
        !spring_owners_valid() || !complete_jobs()) return false;
    // Settle three seconds of the original spring path against the already
    // evaluated first pose. No PlayerLoop, graph seek, or music/particle tick
    // runs here; only spring transforms and their native buffers may advance.
    const double dt=1.0/simulation_hz;
    const double previous=load<double>(clock_manager,0x68),render_previous=load<double>(clock_manager,0x98);
    const size_t delta_offsets[]={0x78,0x7c,0xa8,0xac};
    float deltas[4];
    for (uint32_t i=0;i<4;i++) {
        deltas[i]=load<float>(clock_manager,delta_offsets[i]);
        put<float>(clock_manager,delta_offsets[i],(float)dt);
    }
    put<double>(clock_manager,0x68,load<double>(clock_manager,0x60)-dt);
    put<double>(clock_manager,0x98,load<double>(clock_manager,0x90)-dt);
    bool ok=true;
    for (uint32_t step=0;step<simulation_hz*3u && ok;step++) {
        ok=original_call(MEMBER,members);
        // Drain even when an invocation fails after scheduling some jobs.
        if (!complete_jobs()) ok=false;
        if (ok) ok=original_call(LATE,members);
        if (ok) ok=invoke_void(m.apply_transform,members);
        if (!complete_jobs() || !spring_owners_valid()) ok=false;
    }
    // Restore only our temporary delta fields. Fixed-step caches, absolute
    // time, frame counters, export indices, and the original bone snapshot
    // retain their values; recorded frame zero still uses the initial pose.
    put<double>(clock_manager,0x68,previous);put<double>(clock_manager,0x98,render_previous);
    for (uint32_t i=0;i<4;i++) put<float>(clock_manager,delta_offsets[i],deltas[i]);
    return ok;
}
void release_session_roots(){release(&timeline_root);release(&music_root);release(&members_root);release(&camera_manager_root);release(&sound_root);}
void freeze() {
    advancing=false;
    if (clock_manager) for (size_t offset:{size_t(0x78),size_t(0x7c),size_t(0xa8),size_t(0xac)}) put<float>(clock_manager,offset,0);
}
bool restore_render_state();
void release_render_state();
namespace sifacCues { void forget(const char *);void exportStarted();void exportEnded(bool); }
#include "SIFASMVFrameCameras.hpp"
#include "SIFASMVAppPause.hpp"
bool restore_scene() {
    bool safe=!abandoned&&scene_valid(),ok=safe;
    active=false; advancing=false;
    if (safe && (!spring_owners_valid()||!complete_jobs())) {
        // Do not race worker jobs with snapshot writes. Retain this one bounded
        // owner/snapshot set and disable further exports instead of guessing
        // that a failed completion means the native buffers are idle.
        safe=false;ok=false;quarantined=true;
    }
#if SIFAC_RENDER
    // Revert the retained effect before re-evaluating the stock timeline.
    // When scene ownership is lost, do not run a camera rebuild on a new scene.
    refreshPanels=false;
    if(panelSession.owner) {
        void *held=split_effect_root?e.gchandle_get_target(split_effect_root):nullptr;
        bool returned=panelSession.restore(held);
        refreshPanels=safe && returned;
        ok=returned && ok;
    }
#endif
    sifacCues::exportEnded(safe);
    sifacRender::offline(false);
    if (clock_manager) {
        double elapsed=now()-wall_start;
        // Restore only fields explicitly controlled by offline simulation.
        // Engine frame counters (+c8/+d0), one-shot flags (+c0/+c1) and other
        // normal Update state must keep advancing; rewinding them invalidates
        // gaze/lighting frame caches after returning to regular MV playback.
        amv_restore_offline_clock(clock_manager,clock_snapshot,elapsed,safe,(int32_t)simulation_hz);
        // Verified startup-wallclock anchors: prevent the next normal frame
        // from absorbing all encoder wall time as one simulation delta.
    }
    ok=restore_particle_culling()&&ok;
    if (safe) {
        // The export graph has completed the song. A backward restore on that
        // graph would skip the original MV's earlier lip/light/effect clips.
        ok=restart_timeline_graph()&&ok;
        ok=set_time(saved_time)&&ok;
        NativeArray current=load<NativeArray>(members,f.bone_array.offset),colliders=load<NativeArray>(members,f.collider_array.offset);
        if (current.data!=saved_bones.data || current.length!=saved_bones.length ||
            colliders.data!=saved_colliders.data || colliders.length!=saved_colliders.length) ok=false;
        else {
            if(saved_bones.length)memcpy(saved_bones.data,bone_bytes,(size_t)saved_bones.length*96);
            if(saved_colliders.length)memcpy(saved_colliders.data,collider_bytes,(size_t)saved_colliders.length*64);
            put<int32_t>(members,f.job_index.offset,saved_job_index); put<int32_t>(members,f.safety.offset,saved_safety);
            memcpy((uint8_t *)members+f.knee_l.offset,saved_knees,24);
            for (uint32_t i=0;i<bone_count;i++) {
                memcpy((uint8_t *)bones[i].bone+f.scalar_first.offset,bones[i].scalar,f.scalar_end.offset-f.scalar_first.offset);
                void *args[]={&bones[i].rotation}; ok=invoke_void(m.rotation_set,bones[i].transform,args)&&ok;
            }
            for (uint32_t i=0;i<manager_count;i++) { void *args[]={&managers[i].paused}; ok=invoke_void(m.manager_pause_set,managers[i].object,args)&&ok; }
        }
        void *mode[]={&saved_mode}; ok=invoke_void(m.mode_set,timeline,mode)&&ok;
        ok=invoke_void(saved_state==1?m.play:m.pause,timeline)&&ok;
        put<int32_t>(music,f.music_time.offset,saved_music_time);
        const Field *flags[]={&f.playing,&f.pausing,&f.paused,&f.finished};
        for (unsigned i=0;i<4;i++) put<uint8_t>(music,flags[i]->offset,saved_music_flags[i]);
        void *paused[]={&saved_sound_pause}; ok=invoke_void(m.sound_pause,sound,paused)&&ok;
        ok=restore_pause_state()&&ok;
        // Timeline evaluation can change camera tracks. Restore the original
        // paused camera/blur/enabled state only after that evaluation.
        ok=restore_render_state()&&ok;
    }
    appPause::restore();
    if (rt) { ok=invoke_void(m.rt_release,rt)&&ok; void *args[]={rt}; ok=invoke_void(m.destroy,nullptr,args)&&ok; }
    if (texture) { void *args[]={texture}; ok=invoke_void(m.destroy,nullptr,args)&&ok; }
    if(resolveTarget) {
        ok=invoke_void(m.rt_release,resolveTarget)&&ok;
        void *args[]={resolveTarget}; ok=invoke_void(m.destroy,nullptr,args)&&ok;
        resolveTarget=nullptr;
    }
    release(&resolveRoot);
    release(&rt_root); release(&texture_root);
    rt=texture=nullptr;
    if(!quarantined){release(&session_director_root); release(&session_overlay_root); release(&scene_root);release(&overlay_camera_root);
        release_session_roots();session_overlay=mv_scene=nullptr;free_snapshot();release_render_state();}
    pending_pixels=awaiting_capture=finishing=frame_ready=false; publish(); return ok;
}
bool finishFailure(const char *message,bool retryTarget) {
    SIFASMVBindingCallbacks done=sink;
    bool restored=true;
    if(active)restored=restore_scene();else {release(&session_director_root);release(&session_overlay_root);release(&scene_root);release(&overlay_camera_root);release_session_roots();free_snapshot();release_render_state();}
    if(!restored&&quarantined)message="MV spring jobs did not complete safely; restart the game before another export";
    const bool retry=elichika::mvCanRetryTarget(config.bestQuality,retryTarget,restored && !quarantined,
        {{config.outputWidth,config.outputHeight},{config.width,config.height},config.samples});
    record_failure(message);phase(restored?"failed":"restore-incomplete");sink={};
    if(!retry && done.failed)done.failed(done.context,[NSString stringWithUTF8String:message]);
    publish();
    return retry;
}
void fail(const char *message) { finishFailure(message,false); }
bool managed_string(void *string,char *out,size_t capacity) {
    if (!string || !capacity) return false;
    int32_t count=e.string_length(string); const uint16_t *chars=e.string_chars(string);
    if (count<1 || count>255 || !chars) return false;
    // Cue identifiers in the actual catalogs are ASCII; never silently mangle
    // another Unicode cue into a different asset lookup.
    if ((size_t)count>=capacity) return false;
    for (int32_t i=0;i<count;i++) { if (chars[i]<32||chars[i]>126)return false; out[i]=(char)chars[i]; }
    out[count]=0; return true;
}
bool utf8_string(void *string,char *out,size_t capacity,bool optional=false) {
    if(!capacity)return false;out[0]=0;if(!string)return optional;
    int32_t count=e.string_length(string);const uint16_t *chars=e.string_chars(string);
    if(count<0||!chars)return false;size_t at=0;
    for(int32_t i=0;i<count;i++){
        uint32_t code=chars[i];
        if(code>=0xd800&&code<=0xdbff){if(++i>=count||chars[i]<0xdc00||chars[i]>0xdfff)return false;code=0x10000+((code-0xd800)<<10)+(chars[i]-0xdc00);}
        else if(code>=0xdc00&&code<=0xdfff)return false;
        if(!code)return false;uint8_t bytes[4];unsigned n=0;
        if(code<0x80){bytes[n++]=(uint8_t)code;}else if(code<0x800){bytes[n++]=0xc0|(code>>6);bytes[n++]=0x80|(code&63);}
        else if(code<0x10000){bytes[n++]=0xe0|(code>>12);bytes[n++]=0x80|((code>>6)&63);bytes[n++]=0x80|(code&63);}
        else{bytes[n++]=0xf0|(code>>18);bytes[n++]=0x80|((code>>12)&63);bytes[n++]=0x80|((code>>6)&63);bytes[n++]=0x80|(code&63);}
        if(n>=capacity-at)return false;for(unsigned j=0;j<n;j++)out[at++]=(char)bytes[j];
    }
    out[at]=0;return optional||at>0;
}
bool audio_selection(AmvGameStatus *status,AmvAudioSelection *selection) {
    if(!runtime_ready||!director||!observed_director_root||e.gchandle_get_target(observed_director_root)!=director||!alive(director))return false;
    void *machine=reference(m.music_machine,director);
    if(!alive(machine)||load<uint8_t>(machine,f.loading.offset))return false;
    void *cue=load<void *>(machine,f.cue.offset);if(!cue)return false;
    if(!field_object(cue,f.cue_sheet))return false;
    void *sheet_name=load<void *>(cue,f.cue_sheet.offset),*cue_name=load<void *>(cue,f.cue_name.offset);
    if(!managed_string(sheet_name,status->cue_sheet,sizeof(status->cue_sheet))||
        !managed_string(cue_name,status->cue_name,sizeof(status->cue_name)))return false;
    void *sheet_args[]={sheet_name};void *sheet=reference(m.cri_sheet,nullptr,sheet_args);
    if(!sheet||!field_object(sheet,f.cri_acb))return false;
    void *acb=load<void *>(sheet,f.cri_acb.offset);if(!acb)return false;
    if(!utf8_string(load<void *>(sheet,f.cri_acb_path.offset),status->acb_path,sizeof(status->acb_path))||
        !utf8_string(load<void *>(sheet,f.cri_awb_path.offset),status->awb_path,sizeof(status->awb_path),true))return false;
    alignas(8) uint8_t info[40]={};uint8_t found=0;void *wave_args[]={cue_name,info};
    if(!value(m.cri_waveform,acb,&found,wave_args)||!found)return false;
    int32_t rate=load<int32_t>(info,f.wave_rate.offset-16),channels=load<int32_t>(info,f.wave_channels.offset-16);
    int64_t samples=load<int64_t>(info,f.wave_samples.offset-16);uint32_t wave=load<uint32_t>(info,f.wave_id.offset-16);
    uint32_t streaming=load<uint8_t>(info,f.wave_streaming.offset-16);
    if(rate<8000||rate>96000||channels<1||channels>2||samples<=0||streaming>1||(streaming&&!status->awb_path[0]))return false;
    status->source_rate=(uint32_t)rate;status->source_channels=(uint32_t)channels;status->source_samples=(uint64_t)samples;
    status->wave_id=wave;status->streaming=streaming;
    status->music_length_ms=load<int32_t>(machine,f.length.offset);status->current_time_ms=load<int32_t>(machine,f.music_time.offset);
    status->gain=load<float>(machine,f.gain.offset);if(status->music_length_ms<=0||!isfinite(status->gain)||status->gain<0)return false;
    *selection={};selection->abi_version=AMV_AUDIO_ABI;selection->wave_id=wave;selection->streaming=streaming;
    selection->sample_rate=rate;selection->channels=channels;selection->source_samples=samples;selection->gain=status->gain;
    selection->music_length_ms=status->music_length_ms;
    // Android LoadMusic/SetMusicStartTime/SeekMusic zero-start chains are part
    // of the source audit. No speaker/audio-wallclock capture is used.
    selection->start_time_ms=0;selection->source_offset_ms=0;
    memcpy(selection->acb_path,status->acb_path,sizeof(selection->acb_path));memcpy(selection->awb_path,status->awb_path,sizeof(selection->awb_path));
    uint64_t fingerprint=1469598103934665603ULL;uint32_t gain_bits=0;memcpy(&gain_bits,&selection->gain,4);
    // C struct padding is not identity. Hash canonical strings and scalar
    // values only so query and Begin can compare exactly the same selection.
    const uint64_t numbers[]={wave,streaming,(uint32_t)rate,(uint32_t)channels,(uint64_t)samples,
        (uint32_t)selection->music_length_ms,(uint32_t)selection->start_time_ms,(uint32_t)selection->source_offset_ms,gain_bits};
    const uint8_t *parts[]={ (const uint8_t *)status->cue_sheet,(const uint8_t *)status->cue_name,
        (const uint8_t *)selection->acb_path,(const uint8_t *)selection->awb_path,(const uint8_t *)numbers };
    size_t sizes[]={strlen(status->cue_sheet)+1,strlen(status->cue_name)+1,strlen(selection->acb_path)+1,
        strlen(selection->awb_path)+1,sizeof(numbers)};
    for(unsigned p=0;p<5;p++)for(size_t i=0;i<sizes[p];i++){fingerprint^=parts[p][i];fingerprint*=1099511628211ULL;}
    status->song_fingerprint=fingerprint?fingerprint:1;return true;
}
namespace editorPlayback { namespace lens { void restore(); void clear(); } }
void observe(void *value) {
    if (director!=value) {
        editorPlayback::lens::clear();
        sifacCues::forget("director-replaced");
        sifacRender::forget("director-replaced");
        release(&observed_director_root); release(&observed_overlay_root);
        observed_director_root=root(value); director=observed_director_root?value:nullptr; overlay=nullptr;
    }
    AmvGameStatus snapshot{}; snapshot.installed=installed; snapshot.region=region;
    if (runtime_ready&&director&&alive(director)) {
        void *machine=reference(m.music_machine,director),*manager=reference(m.camera_manager,director);
        void *final=manager?reference(m.final_overlay,manager):nullptr;
        if (machine&&alive(machine)&&!load<uint8_t>(machine,f.loading.offset)) {
            snapshot.music_length_ms=load<int32_t>(machine,f.length.offset);
            snapshot.current_time_ms=load<int32_t>(machine,f.music_time.offset); snapshot.gain=load<float>(machine,f.gain.offset);
            void *cue=load<void *>(machine,f.cue.offset);
            if (cue) {
                if(field_object(cue,f.cue_sheet)) {
                    managed_string(load<void *>(cue,f.cue_sheet.offset),snapshot.cue_sheet,sizeof(snapshot.cue_sheet));
                    managed_string(load<void *>(cue,f.cue_name.offset),snapshot.cue_name,sizeof(snapshot.cue_name));
                }
            }
            snapshot.ready=!quarantined&&observed_overlay_root&&overlay==final&&snapshot.music_length_ms>0&&snapshot.cue_sheet[0]&&snapshot.cue_name[0];
            AmvAudioSelection selection{};if(!audio_selection(&snapshot,&selection))snapshot.ready=0;
        }
    }
    pthread_mutex_lock(&guard);
    snprintf(snapshot.phase,sizeof(snapshot.phase),"%s",cached.phase);
    snprintf(snapshot.failure,sizeof(snapshot.failure),"%s",cached.failure); cached=snapshot;
    pthread_mutex_unlock(&guard);
}
void release_pause_snapshot() {
    release(&pause_mediator_root);release(&pause_bus_root);release(&resume_bus_root);
    release(&pause_state_owner_root);release(&pause_live_state_root);pause_state_owner=pause_live_state=nullptr;
    pause_mediator=pause_bus=resume_bus=nullptr;common_resume_sent=false;
}
bool snapshot_pause_state() {
    pause_mediator=load<void *>(mv_scene,f.scene_mediator.offset);pause_mediator_root=root(pause_mediator);
    if(!pause_mediator_root||!field_object(pause_mediator,f.mediator_state))return setup_rejected("Could not retain the current MV pause mediator");
    saved_pause_state=load<int32_t>(pause_mediator,f.mediator_state.offset);
    if(saved_pause_state!=0&&saved_pause_state!=2)return setup_rejected("The MV pause/resume transition is still in progress (state %d); wait for it to finish before exporting",saved_pause_state);
    pause_bus=load<void *>(pause_mediator,f.mediator_pause_bus.offset);resume_bus=load<void *>(pause_mediator,f.mediator_resume_bus.offset);
    pause_bus_root=root(pause_bus);resume_bus_root=root(resume_bus);
    if(!pause_bus_root||!resume_bus_root)return setup_rejected("Could not retain the current MV registered pause/resume buses");
    if(!preparePauseMethods(pause_bus))return setup_rejected("The original MV pause-message methods could not be retained");
    if(!value(m.dm_pause_get,nullptr,&saved_dm_pause)||!value(m.dm_wait_get,nullptr,&saved_tutorial_wait))
        return setup_rejected("Could not snapshot the current MV pause/tutorial state");
    Result state=invoke(m.state_instance,nullptr);if(!state.ok||!state.value)return setup_rejected("The current MV has no readable DotUnder state owner");
    pause_state_owner=state.value;pause_state_owner_root=root(pause_state_owner);
    Result live=invoke(m.live_state,pause_state_owner);if(!live.ok)return setup_rejected("Could not inspect whether a gameplay LiveState exists for tutorial flags");
    pause_live_state=live.value;pause_live_state_root=root(pause_live_state);
    if(!pause_state_owner_root||(pause_live_state&&!pause_live_state_root))return setup_rejected("Could not retain the current MV/gameplay state ownership");
    if(!pause_live_state&&saved_tutorial_wait)return setup_rejected("Tutorial waiting is set without a gameplay LiveState");
    return true;
}
bool set_waiting_flag(uint8_t *waiting) {
    // Original getter treats absent gameplay LiveState as false; its setter
    // dereferences that state unconditionally. MV-only scenes have no such
    // state to mutate. Never create a gameplay state just to write this flag.
    if(!pause_live_state)return true;
    Result state=invoke(m.state_instance,nullptr),live=state.ok&&state.value==pause_state_owner?invoke(m.live_state,state.value):Result{false,nullptr};
    if(!state.ok||state.value!=pause_state_owner||!live.ok||live.value!=pause_live_state||
       e.gchandle_get_target(pause_state_owner_root)!=pause_state_owner||e.gchandle_get_target(pause_live_state_root)!=pause_live_state){
        if(!managed_failure[0])snprintf(managed_failure,sizeof(managed_failure),"SetWaitingTutorialAction: original gameplay LiveState ownership changed");return false;}
    void *args[]={waiting};return invoke_void(m.dm_wait_set,nullptr,args);
}
bool restore_pause_flags() {
    void *paused[]={&saved_dm_pause};
    bool ok=invoke_void(m.dm_pause_set,nullptr,paused);
    return set_waiting_flag(&saved_tutorial_wait)&&ok;
}
bool resume_pause_state() {
    if(saved_pause_state!=2)return true;
    // Use this MV's original registered receiver graph, including stage cameras,
    // mixers, heads/eyes, shafts, thread sleeper, SE/voices and time-scale owner.
    // Broadcast is deferred, so synchronously drain this same retained bus.
    common_resume_sent=true;
    uint8_t no=0;void *clear_flags[]={&no};
    bool cleared=invoke_void(m.dm_pause_set,nullptr,clear_flags);
    cleared=set_waiting_flag(&no)&&cleared;
    if(!cleared){restore_pause_flags();return setup_rejected("Could not clear the current MV pause/tutorial flags before resuming its receivers");}
    if(!invoke_void(m.resume_broadcast,resume_bus)||!invoke_void(m.resume_dispatch,resume_bus)||
       load<int32_t>(pause_mediator,f.mediator_state.offset)!=0){restore_pause_flags();return setup_rejected("The current MV registered resume handlers did not complete");}
    uint8_t yes=1;void *args[]={&yes};
    if(!invoke_void(m.pause_se_voices,music)||!invoke_void(m.sound_pause,sound,args)){
        restore_pause_flags();return setup_rejected("Could not silence the original MV music/SE/voices after resuming its render components");}
    return true;
}
bool restore_pause_state() {
    if(!common_resume_sent)return true;
    if(!restore_pause_flags())return false;
    uint8_t message=saved_tutorial_wait;void *args[]={&message};
    bool restored=invoke_void(m.pause_broadcast,pause_bus,args)&&invoke_void(m.pause_dispatch,pause_bus)&&
       load<int32_t>(pause_mediator,f.mediator_state.offset)==saved_pause_state;
    return restore_pause_flags()&&restored;
}
bool remember_camera(void *camera,bool stage_source=false) {
    if(!alive(camera))return false;
    for(uint32_t i=0;i<render_camera_count;i++)if(render_cameras[i].camera==camera){
        render_cameras[i].stage_source=render_cameras[i].stage_source||stage_source;return true;}
    if(render_camera_count>=sizeof(render_cameras)/sizeof(render_cameras[0]))return false;
    CameraSnapshot &item=render_cameras[render_camera_count++];item={};item.camera=camera;item.handle=root(camera);item.stage_source=stage_source;
    return item.handle&&value(m.behaviour_enabled,camera,&item.enabled);
}
// The original split effect owns four serialized cameras even while their
// GameObjects are inactive. Full-split clips disable the base camera, so these
// callbacks must also acknowledge the output frame and obey backpressure.
bool snapshot_split_cameras() {
    split_effect_snapshot=load<void *>(camera_manager,f.camera_split.offset);
    if(!split_effect_snapshot)return true;
    if(!alive(split_effect_snapshot)||!field_object(split_effect_snapshot,f.split_cameras))
        return setup_rejected("The original MV split-screen effect has an invalid owner");
    split_camera_array_snapshot=load<void *>(split_effect_snapshot,f.split_cameras.offset);
    if(length(split_camera_array_snapshot,4)!=4)
        return setup_rejected("The original MV split-screen camera array must contain four cameras");
    split_effect_root=root(split_effect_snapshot);split_camera_array_root=root(split_camera_array_snapshot);
    if(!split_effect_root||!split_camera_array_root)
        return setup_rejected("Could not retain the original MV split-screen camera owners");
    for(uint32_t i=0;i<4;i++) {
        split_camera_snapshot[i]=element(split_camera_array_snapshot,i);
        if(!remember_camera(split_camera_snapshot[i],true))
            return setup_rejected("Could not snapshot original MV split-screen camera %u",i);
    }
    return true;
}
bool split_camera_owners_valid() {
    if(load<void *>(camera_manager,f.camera_split.offset)!=split_effect_snapshot)return false;
    if(!split_effect_snapshot)return true;
    if(!split_effect_root||e.gchandle_get_target(split_effect_root)!=split_effect_snapshot||
        !alive(split_effect_snapshot)||!split_camera_array_root||
        e.gchandle_get_target(split_camera_array_root)!=split_camera_array_snapshot||
        load<void *>(split_effect_snapshot,f.split_cameras.offset)!=split_camera_array_snapshot||
        length(split_camera_array_snapshot,4)!=4)return false;
    for(uint32_t i=0;i<4;i++)
        if(element(split_camera_array_snapshot,i)!=split_camera_snapshot[i]||!alive(split_camera_snapshot[i]))return false;
    return true;
}
bool suspend_rendering(bool suspend) {
    if(suspend && !sifacRender::pauseShadow())return false;
    if(suspend==cameras_suspended)return true;
    bool ok=true;
    for(uint32_t i=0;i<render_camera_count;i++){
        CameraSnapshot &item=render_cameras[i];uint8_t enabled=suspend?0:item.render_enabled;
        if(suspend)ok=value(m.behaviour_enabled,item.camera,&item.render_enabled)&&ok;
        void *args[]={&enabled};ok=invoke_void(m.behaviour_set_enabled,item.camera,args)&&ok;
    }
    cameras_suspended=suspend;return ok;
}
void release_render_state() {
    scoped_render_dimensions=false;
    if(render_chain_rebuilt&&saved_capture&&alive(saved_capture)){
        invoke_void(m.rt_release,saved_capture);void *args[]={saved_capture};invoke_void(m.destroy,nullptr,args);
    }
    for(uint32_t i=0;i<render_camera_count;i++)release(&render_cameras[i].handle);
    for(uint32_t i=0;i<4;i++){release(&internal_roots[i]);internal_targets[i]=nullptr;}
    release(&quality_root);release(&saved_capture_root);release(&saved_final_target_root);
    release(&split_effect_root);release(&split_camera_array_root);
    split_effect_snapshot=split_camera_array_snapshot=nullptr;
    for(void *&camera:split_camera_snapshot)camera=nullptr;
    render_camera_count=core_camera_count=0;quality=saved_capture=saved_final_target=nullptr;
    render_state_saved=render_chain_rebuilt=cameras_suspended=resolution_ready=false;
}
bool snapshot_render_state() {
    quality=load<void *>(camera_manager,f.camera_quality.offset);quality_root=root(quality);
    if(!quality_root||!value(m.quality_get,quality,&saved_quality_resolution))return setup_rejected("Could not retain the original MV rendering quality");
    Result target=invoke(m.camera_target,overlay_camera);if(!target.ok)return setup_rejected("Could not read the original final MV camera target");
    saved_final_target=target.value;saved_final_target_root=root(saved_final_target);
    if(saved_final_target&&!saved_final_target_root)return setup_rejected("Could not retain the original final MV target texture");
    if(!value(m.camera_clear_get,overlay_camera,&saved_overlay_clear))return setup_rejected("Could not snapshot final MV camera clear flags");
    saved_capture=load<void *>(camera_manager,f.camera_buffers[3].offset);saved_capture_root=root(saved_capture);
    if(saved_capture&&!saved_capture_root)return setup_rejected("Could not retain the original paused MV frame");
    saved_scene_paused=load<uint8_t>(mv_scene,f.scene_paused.offset);saved_overlay_blur=load<uint8_t>(session_overlay,f.overlay_blur.offset);
    if(!value(m.behaviour_enabled,session_overlay,&saved_overlay_effect))return setup_rejected("Could not snapshot the original MV compositor enabled state");
    saved_camera_pause_step=load<int32_t>(camera_manager,f.camera_pause_step.offset);
    saved_camera_live_blur=load<uint8_t>(camera_manager,f.camera_live_blur.offset);
    saved_camera_skill_pause=load<uint8_t>(camera_manager,f.camera_skill_pause.offset);
    saved_camera_msaa_changed=load<uint8_t>(camera_manager,f.camera_msaa_changed.offset);
    saved_buffer_write=load<uint8_t>(camera_manager,f.camera_buffer_write.offset);
    saved_manager_width=load<int32_t>(camera_manager,f.camera_current_width.offset);
    saved_manager_height=load<int32_t>(camera_manager,f.camera_current_height.offset);
    void *list=load<void *>(camera_manager,f.camera_list.offset);uint32_t count=length(list,128);
    if(count==UINT32_MAX)return setup_rejected("MV camera list exceeds the verified camera snapshot bounds");
    for(uint32_t i=0;i<count;i++)if(!remember_camera(reference(m.core_camera,element(list,i)),true))return setup_rejected("Could not snapshot MV camera %u",i);
    core_camera_count=render_camera_count;
    void *cutin=load<void *>(camera_manager,f.camera_cutin.offset);
    if(alive(cutin)&&!remember_camera(reference(m.cutin_camera,cutin),true))return setup_rejected("Could not snapshot the MV cut-in camera");
    const Field *overlays[]={&f.camera_overlay,&f.camera_cutin_overlay};
    for(const Field *field:overlays){void *item=load<void *>(camera_manager,field->offset);
        if(alive(item)&&!remember_camera(reference(m.overlay_camera,item)))return setup_rejected("Could not snapshot an MV overlay camera");}
    if(!remember_camera(overlay_camera))return setup_rejected("Could not snapshot the final MV camera");
    if(!snapshot_split_cameras())return false;
    render_state_saved=true;return true;
}

bool target_allocated(void *target) {
    int32_t width=0,height=0;uint8_t created=0;
    return alive(target)&&value(m.texture_width,target,&width)&&value(m.texture_height,target,&height)&&
        width==(int32_t)config.width&&height==(int32_t)config.height&&value(m.rt_created,target,&created)&&created;
}
bool render_targets_valid() {
    uint8_t created=0;
    if(!resolution_ready||!rt_root||e.gchandle_get_target(rt_root)!=rt||!value(m.rt_created,rt,&created)||!created)return false;
    Result target=invoke(m.camera_target,overlay_camera);if(!target.ok||target.value!=rt)return false;
    for(uint32_t i=0;i<4;i++)if(load<void *>(camera_manager,f.camera_buffers[i].offset)!=internal_targets[i]||
        (internal_targets[i]&&(!internal_roots[i]||e.gchandle_get_target(internal_roots[i])!=internal_targets[i])))return false;
#if SIFAC_RENDER
    if(!panelSession.valid())return false;
#endif
    return split_camera_owners_valid();
}
bool route_final_blits() {
    RenderTargetIdentifier destination{},current{};void *target_args[]={rt};
    int32_t current_active=1;void *builtin_args[]={&current_active};
    if(!value(m.target_identifier,nullptr,&destination,target_args)||!value(m.builtin_identifier,nullptr,&current,builtin_args))
        return setup_rejected("Unity could not construct the owned MV target and original CurrentActive identifier");
    void *select_target[]={&destination};
    void *list=load<void *>(camera_manager,f.camera_list.offset);uint32_t count=length(list,128);
    if(count==UINT32_MAX)return setup_rejected("Original MV camera list changed during target construction");
    for(uint32_t i=0;i<count;i++){
        void *core=element(list,i),*commands=field_object(core,f.core_command_buffers)?load<void *>(core,f.core_command_buffers.offset):nullptr;
        const Field &items=list_items,&size=list_size;
        if(!commands||load<int32_t>(commands,size.offset)!=1)
            return setup_rejected("MV camera %u does not expose its original single final-blit command buffer",i);
        void *array=load<void *>(commands,items.offset);uint32_t capacity=length(array,UINT32_MAX-1);
        if(capacity==UINT32_MAX||!capacity)return setup_rejected("MV camera %u final command-buffer list is empty",i);
        void *core_settings=load<void *>(core,f.core_quality.offset);uint8_t post_effect=0;
        if(!value(m.quality_post_effect,core_settings,&post_effect))return setup_rejected("Could not read MV camera %u original post-effect setting",i);
        void *buffer=element(array,0),*source=internal_targets[post_effect?1:0];
        if(!source)return setup_rejected("MV camera %u original %s output texture is missing",i,post_effect?"post-effect":"color");
        void *args[]={source,&current};
        // Preserve the original final-copy command sequence and active target
        // state; redirect only its destination from the screen to our target.
        if(!invoke_void(m.command_clear,buffer)||!invoke_void(m.command_target,buffer,select_target)||!invoke_void(m.command_blit,buffer,args))
            return setup_rejected("Could not route MV camera %u final post-processing output to the owned target",i);
    }
    void *cutin=load<void *>(camera_manager,f.camera_cutin.offset);
    if(alive(cutin)){
        void *camera=reference(m.cutin_camera,cutin);int32_t after_everything=20;void *event_args[]={&after_everything};
        void *array=reference(m.camera_commands,camera,event_args);
        if(length(array,2)!=1)return setup_rejected("MV cut-in camera does not have its original single final-blit command buffer");
        void *args[]={internal_targets[0],&current};void *buffer=element(array,0);
        if(!invoke_void(m.command_clear,buffer)||!invoke_void(m.command_target,buffer,select_target)||!invoke_void(m.command_blit,buffer,args))return setup_rejected("Could not route the original MV cut-in output to the owned target");
    }
    return true;
}
bool allocate_scene_target(void *target,bool &refused) {
    uint8_t created=0;
    if(!value(m.rt_create,target,&created))return false;
    refused=!created;
    return created;
}
#if SIFAC_RENDER
// The manager has created its export chain. Rebuild only the fresh color
// and depth targets. The post-FX, pause, final and CPU targets stay as-is.
bool sample_stage_pair(uint32_t samples,void *const (&original)[4],bool &refused) {
    if(!samples || !elichika::mvFreshPair(original,internal_targets) || !sifacRender::msaa::bind())return true;
    void *list=load<void *>(camera_manager,f.camera_list.offset);
    uint32_t count=length(list,128);
    if(!count || count>128 || count!=core_camera_count)return true;
    void *cutin=load<void *>(camera_manager,f.camera_cutin.offset);
    if(cutin && !alive(cutin))return true;
    // Check every camera against the snapshots before detaching the first.
    void *owners[129]{},*cameras[129]{};
    for(uint32_t i=0;i<count+uint32_t(cutin!=nullptr);++i) {
        owners[i]=i==count?cutin:element(list,i);
        if(!alive(owners[i]))return true;
        cameras[i]=reference(i==count?m.cutin_camera:m.core_camera,owners[i]);
        if(i>=render_camera_count || !alive(cameras[i]) || cameras[i]!=render_cameras[i].camera ||
           !render_cameras[i].handle || e.gchandle_get_target(render_cameras[i].handle)!=cameras[i])return true;
    }
    config.samples=samples;
    return elichika::mvApplySamples(samples,count,cutin!=nullptr,
        [&](uint32_t i){
            void *none[]={nullptr};
            return invoke_void(m.camera_set_target,cameras[i],none);
        },
        [&](uint32_t index,uint32_t n){
            void *target=internal_targets[index];
            return invoke_void(m.rt_release,target) && sifacRender::msaa::set(target,int32_t(n)) &&
                   allocate_scene_target(target,refused) && target_allocated(target);
        },
        [&](uint32_t i,bool isCutin){
            return sifacRender::msaa::attach(owners[i],internal_targets[0],internal_targets[1],internal_targets[2],isCutin);
        });
}
#endif
bool create_render_targets(bool &refused,uint32_t samples) {
#if SIFAC_RENDER
    void *original[4]{};
    if(samples)for(unsigned i=0;i<4;++i)original[i]=load<void *>(camera_manager,f.camera_buffers[i].offset);
#else
    (void)samples;
#endif
    put<uint8_t>(mv_scene,f.scene_paused.offset,0);put<uint8_t>(session_overlay,f.overlay_blur.offset,0);
    put<uint8_t>(camera_manager,f.camera_live_blur.offset,0);put<uint8_t>(camera_manager,f.camera_skill_pause.offset,0);
    if(!invoke_void(m.camera_resume,camera_manager))return setup_rejected("The original MV camera manager could not resume its cameras for offline rendering");
    // Retain the original pause-frame texture instead of releasing its pixels.
    // The original manager creates/wires the entire stage/post-FX/depth chain.
    put<void *>(camera_manager,f.camera_buffers[3].offset,nullptr);render_chain_rebuilt=true;
    int32_t height=config.height;void *quality_args[]={&height};
    if(!invoke_void(m.quality_set,quality,quality_args))return setup_rejected("Could not set the offline MV intermediate render height");
    put<int32_t>(camera_manager,f.camera_current_width.offset,-1);put<int32_t>(camera_manager,f.camera_current_height.offset,-1);
    scoped_render_dimensions=true;bool rebuilt=invoke_void(m.camera_update,camera_manager);scoped_render_dimensions=false;
    void *restore_quality[]={&saved_quality_resolution};bool restored=invoke_void(m.quality_set,quality,restore_quality);
    // Normal game/UI Screen queries remain real. Prevent automatic per-frame
    // reconstruction of these verified offline targets at the device size.
    put<int32_t>(camera_manager,f.camera_current_width.offset,saved_width);put<int32_t>(camera_manager,f.camera_current_height.offset,saved_height);
    if(!rebuilt||!restored)return setup_rejected("Original MV stage/post-processing render-target construction failed");
    for(uint32_t i=0;i<4;i++){
        internal_targets[i]=load<void *>(camera_manager,f.camera_buffers[i].offset);internal_roots[i]=root(internal_targets[i]);
        if(internal_targets[i]){uint8_t created=0;
            if(!value(m.rt_created,internal_targets[i],&created)||(!created&&!allocate_scene_target(internal_targets[i],refused)))
                return setup_rejected("Unity could not create MV intermediate target %u at %u x %u",i,config.width,config.height);}
        if((i!=1||internal_targets[i])&&(!internal_roots[i]||!target_allocated(internal_targets[i])))
            return setup_rejected("MV intermediate target %u was not actually allocated at %u x %u",i,config.width,config.height);
    }
#if SIFAC_RENDER
    if(!sample_stage_pair(samples,original,refused))
        return setup_rejected("Unable to prepare the multisampled MV camera buffers");
#endif
    int32_t width=config.width,depth=24,format=0,read_write=0;void *args[]={&width,&height,&depth,&format,&read_write};
    rt=e.object_new(m.rt_constructor.owner);rt_root=root(rt);
    if(!rt_root||!invoke_void(m.rt_constructor,rt,args)||!allocate_scene_target(rt,refused)||!target_allocated(rt))
        return setup_rejected("Unity could not allocate the independent %u x %u final MV RenderTexture",config.width,config.height);
    if(!route_final_blits())return false;
    void *target[]={rt};if(!invoke_void(m.camera_set_target,overlay_camera,target))return setup_rejected("Could not attach the independent final MV RenderTexture");
#if SIFAC_RENDER
    // The split correction depends on the final overlay target, not on
    // the physical screen. Do this only after the main pair was accepted.
    if(config.samples && config.panelSamples && split_effect_snapshot &&
       (!split_camera_owners_valid() ||
        !panelSession.start(camera_manager,split_effect_snapshot,config.panelSamples)))
        return setup_rejected("Could not rebuild the original MV split-screen panels");
#endif
    int32_t do_not_clear=4;void *clear_args[]={&do_not_clear};
    if(!invoke_void(m.camera_clear_set,overlay_camera,clear_args))return setup_rejected("Could not preserve the composed MV pixels for its final overlay camera");
    // A targetTexture camera can run in Unity's offscreen-camera phase before
    // the base cameras' final copies. Compose this original stage-overlay
    // camera explicitly after the completed base frame, exactly once.
    uint8_t disabled=0;void *disable_args[]={&disabled};
    if(!invoke_void(m.behaviour_set_enabled,overlay_camera,disable_args))
        return setup_rejected("Could not reserve the original stage-overlay camera for final composition");
    uint8_t effect=0;if(!value(m.behaviour_enabled,session_overlay,&effect))return setup_rejected("Could not read the original MV compositor after target construction");
    capture_after_overlay=effect!=0;resolution_ready=true;return true;
}
bool restore_render_state() {
    if(!render_state_saved)return true;
    scoped_render_dimensions=false;bool ok=true;void *target[]={saved_final_target};
    ok=invoke_void(m.camera_set_target,overlay_camera,target)&&ok;
    void *clear_args[]={&saved_overlay_clear};ok=invoke_void(m.camera_clear_set,overlay_camera,clear_args)&&ok;
    if(render_chain_rebuilt){
        void *quality_args[]={&saved_quality_resolution};ok=invoke_void(m.quality_set,quality,quality_args)&&ok;
        put<uint8_t>(camera_manager,f.camera_live_blur.offset,0);put<int32_t>(camera_manager,f.camera_pause_step.offset,0);
        put<int32_t>(camera_manager,f.camera_current_width.offset,-1);put<int32_t>(camera_manager,f.camera_current_height.offset,-1);
        bool rebuilt=invoke_void(m.camera_update,camera_manager);
        ok=rebuilt&&ok;
#if SIFAC_RENDER
        if(refreshPanels) {
            refreshPanels=false;
            if(!rebuilt || !split_camera_owners_valid() ||
               !sifacRender::splitMSAA::refresh(camera_manager,split_effect_snapshot))ok=false;
        }
#endif
        // Do not retry if a camera buffer still references the modified pair.
        if(config.samples)for(unsigned i=0;i<4;++i){
            void *restored=load<void *>(camera_manager,f.camera_buffers[i].offset);
            if((!restored && (i==0 || i==2)) || restored==internal_targets[0] || restored==internal_targets[2])ok=false;
        }
        void *capture=load<void *>(camera_manager,f.camera_buffers[3].offset);
        if(saved_capture&&alive(saved_capture)&&alive(capture)){void *args[]={saved_capture,capture};ok=invoke_void(m.blit,nullptr,args)&&ok;}
    }
    put<uint8_t>(mv_scene,f.scene_paused.offset,saved_scene_paused);put<uint8_t>(session_overlay,f.overlay_blur.offset,saved_overlay_blur);
    void *effect[]={&saved_overlay_effect};ok=invoke_void(m.behaviour_set_enabled,session_overlay,effect)&&ok;
    put<int32_t>(camera_manager,f.camera_pause_step.offset,saved_camera_pause_step);
    put<uint8_t>(camera_manager,f.camera_live_blur.offset,saved_camera_live_blur);put<uint8_t>(camera_manager,f.camera_skill_pause.offset,saved_camera_skill_pause);
    put<uint8_t>(camera_manager,f.camera_msaa_changed.offset,saved_camera_msaa_changed);put<uint8_t>(camera_manager,f.camera_buffer_write.offset,saved_buffer_write);
    put<int32_t>(camera_manager,f.camera_current_width.offset,saved_manager_width);put<int32_t>(camera_manager,f.camera_current_height.offset,saved_manager_height);
    for(uint32_t i=0;i<render_camera_count;i++){void *args[]={&render_cameras[i].enabled};ok=invoke_void(m.behaviour_set_enabled,render_cameras[i].camera,args)&&ok;}
    cameras_suspended=false;return ok;
}
bool begin(const Request &begin_request,bool &refused) {
    setup_failure[0]=0;managed_failure[0]=0;
    config=begin_request.config; sink=begin_request.sink;
    if (!runtime_ready) return setup_rejected("MV export interfaces have not initialized; reopen a 3D MV");
    if (!director || !observed_director_root) return setup_rejected("No loaded 3D MV director is available");
    if (!observed_overlay_root) return setup_rejected("The MV final camera has not rendered yet; resume the MV and try again");
    if (!clock_manager) return setup_rejected("Unity has not supplied the MV clock");
    editorPlayback::lens::restore();
    sifacRender::offline(true);
    timeline=reference(m.timeline,director); music=reference(m.music_machine,director); members=reference(m.member_manager,director);
    camera_manager=reference(m.camera_manager,director); session_overlay=reference(m.final_overlay,camera_manager);
    if (!alive(timeline)) return setup_rejected("The loaded MV timeline is missing or was destroyed");
    if (!alive(music)) return setup_rejected("The loaded MV music player is missing or was destroyed");
    if (!alive(members)) return setup_rejected("The loaded MV member manager is missing or was destroyed");
    if (!alive(session_overlay)||session_overlay!=overlay) return setup_rejected("The MV final camera changed while preparing audio; try again");
    if (load<uint8_t>(music,f.loading.offset)) return setup_rejected("The MV music is still loading; wait for playback before exporting");
    overlay_camera=reference(m.overlay_camera,session_overlay);uint8_t effect=1;
    Result custom=invoke(m.camera_target,overlay_camera);
    if(!alive(overlay_camera))return setup_rejected("The final MV overlay has no live Unity camera");
    if(!value(m.behaviour_enabled,session_overlay,&effect))return setup_rejected("Unity could not read the final MV compositor state");
    if(!custom.ok)return setup_rejected("Unity could not read the final MV camera target");
    // enabled is the normal image compositor, not the pause flag. Run its
    // original OnRenderImage and capture that output; never bypass its effects.
    capture_after_overlay=effect!=0;
    using Dimension=int32_t(*)(const void *);
    saved_width=((Dimension)original.entry[WIDTH])(nullptr);saved_height=((Dimension)original.entry[HEIGHT])(nullptr);
    if(saved_width<=0||saved_height<=0)return setup_rejected("Unity reported an invalid screen size (%d x %d)",saved_width,saved_height);
    resolution_ready=false;
    int32_t duration=load<int32_t>(music,f.length.offset);
    AmvGameStatus current{};AmvAudioSelection selected{};
    if(!audio_selection(&current,&selected))return setup_rejected("The selected MV cue or source audio is no longer loaded");
    if(current.song_fingerprint!=config.song_fingerprint)return setup_rejected("The MV song changed while decoding its audio; prepare this song again");
    if (duration<=0 || config.video_frames!=((uint64_t)duration*config.fps+999)/1000 ||
        config.audio_frames!=(config.video_frames*config.sample_rate+config.fps-1)/config.fps)
        return setup_rejected("MV duration/frame counts disagree: duration=%d ms, fps=%u, video=%llu, audio=%llu",duration,config.fps,
            (unsigned long long)config.video_frames,(unsigned long long)config.audio_frames);
    void *type=managed_type(f.scene_pre_final.owner); void *args[]={type};
    void *scenes=type?reference(m.find_objects,nullptr,args):nullptr; uint32_t count=length(scenes,16);
    uint32_t scenes_root=root(scenes);if(scenes&&!scenes_root)return setup_rejected("Could not retain the MV scene search results");
    mv_scene=nullptr;
    bool duplicate_scene=false;
    for (uint32_t i=0;i<count&&count!=UINT32_MAX;i++) {
        void *item=element(scenes,i);
        if (alive(item)&&!load<uint8_t>(item,f.scene_pre_final.offset)&&!load<uint8_t>(item,f.scene_post_final.offset)) {
            if (mv_scene){duplicate_scene=true;break;} mv_scene=item;
        }
    }
    scene_root=root(mv_scene);release(&scenes_root);
    if (duplicate_scene)return setup_rejected("More than one live MV scene is loaded; exit and reopen the MV");
    if (!mv_scene||!scene_root)return setup_rejected("No active LiveMvScene could be retained (scene count=%u)",count);
    if (!value(m.time_get,timeline,&saved_time))return setup_rejected("Unity could not read the MV timeline position");
    if (!value(m.state_get,timeline,&saved_state))return setup_rejected("Unity could not read the MV timeline play state");
    // The managed update-mode getter is stripped. The native setter's actual
    // Android chain and +0x48 field require the profile proof checked at bind.
    void *native_timeline=load<void *>(timeline,0x10);
    if(!native_timeline)return setup_rejected("The MV timeline has no native PlayableDirector");
    saved_mode=load<int32_t>(native_timeline,0x48);
    if(saved_mode<0||saved_mode>3)return setup_rejected("PlayableDirector update mode is outside the verified ABI range (%d)",saved_mode);
    sound=load<void *>(music,f.sound.offset);
    if (!sound||!value(m.sound_paused,sound,&saved_sound_pause))return setup_rejected("The original MV SoundPlayer could not report its pause state");
    timeline_root=root(timeline);music_root=root(music);members_root=root(members);camera_manager_root=root(camera_manager);sound_root=root(sound);
    if(!timeline_root||!music_root||!members_root||!camera_manager_root||!sound_root)return setup_rejected("Could not retain one or more MV timeline/music/member/camera objects");
    saved_music_time=load<int32_t>(music,f.music_time.offset);
    const Field *flags[]={&f.playing,&f.pausing,&f.paused,&f.finished};
    for(unsigned i=0;i<4;i++) saved_music_flags[i]=load<uint8_t>(music,flags[i]->offset);
    if (!snapshot_springs()) return setup_failure[0]?false:setup_rejected("Could not snapshot original MV spring jobs or bone buffers");
    if (!snapshot_render_state())return false;
    if (!snapshot_pause_state())return false;
    session_director_root=root(director); session_overlay_root=root(session_overlay);overlay_camera_root=root(overlay_camera);
    if (!session_director_root||!session_overlay_root||!scene_root||!overlay_camera_root)return setup_rejected("Could not retain the final MV render session");
    memcpy(clock_snapshot,(uint8_t *)clock_manager+0x30,sizeof(clock_snapshot));
    clock_epoch=load<double>(clock_manager,0x60); unscaled_epoch=load<double>(clock_manager,0x70); wall_start=now();
    if (!isfinite(clock_epoch)||!isfinite(unscaled_epoch))return setup_rejected("Unity's MV clock contains a non-finite time value");
    active=true; abandoned=false; have_tick=false; accepted_frames=audio_index=0;
    advancing=awaiting_capture=finishing=pending_pixels=frame_ready=false;
    frameCameras::begin();appPause::hold();
    if(!resume_pause_state())return false;
    // Preserve normal Unity playback evaluation for control/particle/stage
    // effects. The owned native TimeManager supplies deterministic game time;
    // encoder backpressure freezes that same clock instead of seeking clips.
    int32_t game_time=1; void *mode[]={&game_time};
    if (!invoke_void(m.mode_set,timeline,mode))return setup_rejected("Unity rejected the fixed-clock MV playback mode");
    if (!restart_timeline_graph())return setup_rejected("Could not rebuild the MV timeline and reset its original lip/light/effect clip progression");
    if (!reset_springs())return setup_rejected("The original MV spring reset/initial timeline evaluation failed");
    simulation_hz=simulation_rate(config.fps);
    if (!warmup_springs())return setup_rejected("The original MV springs could not settle safely at the initial pose");
    if(!snapshot_particle_culling())return false;
    // Build/reroute targets only after the original baseline reset and fresh
    // track initialization; a later full reset would clear the routed state.
    if(!create_render_targets(refused,begin_request.samples))return false;
    sifacRender::prepare(rt,config.width,config.height);
    uint8_t yes=1,no=0; void *pause_sound[]={&yes};
    if (!invoke_void(m.sound_pause,sound,pause_sound))return setup_rejected("The original SoundPlayer could not pause live audio for offline export");
    put<uint8_t>(music,f.playing.offset,yes); put<uint8_t>(music,f.pausing.offset,no);
    put<uint8_t>(music,f.paused.offset,no); put<uint8_t>(music,f.finished.offset,no);
    int32_t width=config.outputWidth,height=config.outputHeight;
    if(config.width!=config.outputWidth){
        // Unity's Metal backend handles the final bilinear resolve with Graphics.Blit.
        int32_t depth=0,format=0,readWrite=0; uint8_t created=0;
        void *args[]={&width,&height,&depth,&format,&readWrite};
        resolveTarget=e.object_new(m.rt_constructor.owner);resolveRoot=root(resolveTarget);
        int32_t actualWidth=0,actualHeight=0;
        if(!resolveRoot||!invoke_void(m.rt_constructor,resolveTarget,args)||
           !value(m.rt_create,resolveTarget,&created)||!created||
           !value(m.texture_width,resolveTarget,&actualWidth)||actualWidth!=width||
           !value(m.texture_height,resolveTarget,&actualHeight)||actualHeight!=height)
            return setup_rejected("Could not allocate the MP4 downsampling target");
    }
    texture=e.object_new(m.texture_constructor.owner); texture_root=root(texture);
    int32_t rgba=4; void *texargs[]={&width,&height,&rgba,&no};
    if (!texture_root||!invoke_void(m.texture_constructor,texture,texargs))return setup_rejected("Unity could not allocate the %u x %u RGBA readback texture",config.outputWidth,config.outputHeight);

    if(capture_pool.create(config.outputWidth,config.outputHeight)!=kCVReturnSuccess)
        return setup_rejected("Could not create the bounded BGRA export pixel-buffer pool");
    // Keep the original fixedDeltaTime/cache (+48/+50/+58). Unity's built-in
    // FixedUpdate/PhysX retains its configured rate; custom spring invocation
    // follows the original variable-frame path at 60 or 120 Hz below.
    put<int32_t>(clock_manager,0xd8,(int32_t)simulation_hz); put<float>(clock_manager,0xfc,1.f); freeze();
    pthread_mutex_lock(&guard);cached.failure[0]=0;pthread_mutex_unlock(&guard);
    exportGaze={};
    sifacCues::exportStarted();
    phase("rendering independent MV targets"); publish(); return true;
}
// A composed SIFAC frame is a target of its own. The overlay camera visits it for
// this one render, on a fresh depth plane, and always returns to the export target.
bool render_final_overlay(void *target) {
    if(target==rt)return frameCameras::renderOverlay();
    int32_t depth_only=3,preserve=4;
    void *attach[]={target},*detach[]={rt},*depth_args[]={&depth_only},*preserve_args[]={&preserve};
    bool ok=invoke_void(m.camera_set_target,overlay_camera,attach)&&invoke_void(m.camera_clear_set,overlay_camera,depth_args)&&
        invoke_void(m.camera_render,overlay_camera);
    if(!active)return false; // A nested callback already restored the scene.
    ok=invoke_void(m.camera_clear_set,overlay_camera,preserve_args)&&ok;
    return invoke_void(m.camera_set_target,overlay_camera,detach)&&ok;
}
void capture_frame(void *target) {
    uint8_t effect=0,paused=0;int32_t width=0,height=0;
    Result custom=invoke(m.camera_target,overlay_camera);
    if(!scene_valid()||!spring_owners_valid()||!complete_jobs()||!resolution_ready){fail("Final MV scene/spring ownership changed before readback");return;}
    if(!value(m.behaviour_enabled,session_overlay,&effect)||(effect!=0)!=capture_after_overlay){fail("The final MV compositor was enabled/disabled during export");return;}
    if(!value(m.overlay_paused,session_overlay,&paused)||paused||load<uint8_t>(session_overlay,f.overlay_blur.offset)){
        fail("MV was paused or blurred during export; resume it before starting another export");return;}
    if(!custom.ok||custom.value!=rt||target!=rt||!render_targets_valid()){fail("The independent MV target or intermediate allocation changed during export");return;}
    if(!value(m.camera_width,overlay_camera,&width)||!value(m.camera_height,overlay_camera,&height)||
        width<=0||height<=0||width>(int32_t)config.width||height>(int32_t)config.height){fail("Final MV camera viewport does not fit the requested frame");return;}
    if(target&&(!value(m.texture_width,target,&width)||!value(m.texture_height,target,&height)||
        width!=(int32_t)config.width||height!=(int32_t)config.height)){
        fail("Final MV compositor output texture does not match the requested frame size");return;}
    double actual_time=0,expected_time=(double)pending_frame/config.fps;
    if(!value(m.time_get,timeline,&actual_time)||!isfinite(actual_time)){
        fail("The playing MV timeline could not report its rendered frame time");return;}
    if(fabs(actual_time-expected_time)>0.002){
        char reason[256];snprintf(reason,sizeof(reason),
            "MV playback frame time mismatch: rendered %.6f s, requested %.6f s (frame %llu); frame was not encoded",
            actual_time,expected_time,(unsigned long long)pending_frame);fail(reason);return;
    }
    // Reserve storage before composition/readback. Pool pressure holds this
    // exact simulation tick while the writer retains all three buffers. The
    // cameras stay on: composing needs their current colour and depth.
    CVPixelBufferRef pixel=nullptr;CVReturn allocation=capture_pool.acquire(&pixel);
    if(allocation==kCVReturnWouldExceedAllocationThreshold){freeze();return;}
    if(allocation!=kCVReturnSuccess||!pixel){if(pixel)CVPixelBufferRelease(pixel);fail("Could not allocate an owned BGRA export pixel buffer");return;}
    ELMVPixelFrame *image=[[ELMVPixelFrame alloc] initWithPixelBuffer:pixel];CVPixelBufferRelease(pixel);
    if(!image){fail("Could not retain the owned BGRA export pixel buffer");return;}
    // This callback runs at the next native frame boundary, after all core
    // post-FX/final-copy commands. Render the existing overlay camera now,
    // outside every camera callback, so stage layer 20 cannot be overwritten.
    target=sifacRender::compose(target,frameCameras::coreOutput());
    if(!render_final_overlay(target)){
        if(active)fail("The original stage-overlay camera failed during final MV composition");
        return;
    }
    Result old=invoke(m.rt_active_get,nullptr);void *previous=old.value;
    bool scaled=true;
    if(config.width!=config.outputWidth){
        void *args[]={target,resolveTarget};uint8_t created=0;
        scaled=old.ok && resolveRoot && e.gchandle_get_target(resolveRoot)==resolveTarget &&
               value(m.rt_created,resolveTarget,&created) && created && invoke_void(m.blit,nullptr,args);
        target=resolveTarget;
    }
    void *select[]={target};bool selected=old.ok&&scaled&&invoke_void(m.rt_active_set,nullptr,select);
    Rect rect{0,0,(float)config.outputWidth,(float)config.outputHeight};int32_t zero=0;uint8_t no=0;
    void *readargs[]={&rect,&zero,&zero,&no};bool read=selected&&invoke_void(m.read_pixels,texture,readargs);
    void *restore[]={previous};bool restored=!old.ok||invoke_void(m.rt_active_set,nullptr,restore);
    int64_t bytes=0;uintptr_t pointer=0;void *mip[]={&zero};
    if(!read||!restored||!value(m.image_size,texture,&bytes)||!value(m.image_pointer,texture,&pointer,mip)||
        !pointer||bytes!=(int64_t)config.outputWidth*config.outputHeight*4){fail("Unity returned an unexpected MV readback layout");return;}
    const NSUInteger row_bytes=image.rowBytes;
    elichika::MVPixelBufferLock mapped(image.pixelBuffer);
    if(!mapped.locked()||!elichika::rgbaToOpaqueBGRA(reinterpret_cast<const uint8_t *>(pointer),static_cast<size_t>(bytes),
            config.outputWidth,config.outputHeight,static_cast<uint8_t *>(CVPixelBufferGetBaseAddress(image.pixelBuffer)),
            CVPixelBufferGetDataSize(image.pixelBuffer),row_bytes)){
        mapped.unlock();fail("The complete MV frame could not be written into its owned BGRA pixel buffer");return;
    }
    mapped.unlock();
    awaiting_capture=false;frame_ready=false;
    sink.frame(sink.context,image,row_bytes,static_cast<int64_t>(pending_frame));
}

#include "SIFASMVQueueBindings.inc"
#include "../../sifas-client/ci/sifas_mv_export/sifac/sifac_ios_cues.inc"
#include "../../sifas-client/ci/sifas_mv_export/sifac/render/sifac_render.inc"
static bool queueStageValid(const QueuedSelection &selection) {
#if SIFAC_RENDER
    namespace choice=sifacRender::stageChoice;
    return choice::slotSuffix(selection.stage) && choice::compatible(selection.liveMaster,selection.sifacStage);
#else
    (void)selection;return false;
#endif
}
static bool queuePacksMissing(const QueuedSelection &selection){
#if SIFAC_RENDER
    namespace guard=sifacRender::mv_download;
    namespace choice=sifacRender::stageChoice;
    const int n=selection.sifacStage;
    if(n && !choice::installed(selection.liveMaster,n))return true;
    return guard::bound() && guard::check(selection.liveMaster,selection.stage,n?choice::base+n:0)!=guard::Ready;
#else
    (void)selection;return false;
#endif
}
#include "SIFASMVEditorPlayback.hpp"
bool editorPlaybackReadyForNavigation() {
    editorPlayback::Loaded loaded;
    return editorPlayback::readLoaded(loaded, true) == editorPlayback::Readiness::Ready;
}
}
#include "SIFASMVDeviceCheckBindings.hpp"
#include "SIFASMVStageSlots.hpp"

namespace {
// Use the same verified scene, tab, and stage accessors as queueBeginningPicker.
// Only synchronous calls here. Never retain Unity objects across a UI interaction.
struct SifacDeckPicker {
    elichika::stageSlots::Picker state;
    void *picker=nullptr;
    int deck=0;
    bool read() {
        if(!queueOnUnityThread()||!queueEnsureRuntime()||!queueReadyForBindings()||
                queueNavigation.phase!=QueueNavigationPhase::Idle)return false;
#if SIFAC_RENDER
        if(sifacRender::mv_download::popupCovered())return false;
#endif
        void *manager=queueSceneManager();
        if(!manager||native<uint8_t (*)(void *,const void *)>(kQueueSceneTransitioning)(manager,nullptr))return false;
        void *scene=queueFindUniqueUnityObject(queueDeckSceneClass);
        if(!scene)return false;
        picker=load<void *>(scene,0x40);
        if(!alive(picker)||!static_instance(picker,&queueDeckRootClass))return false;
        void *vo=load<void *>(picker,0x98);
        if(!vo||load<uint8_t>(vo,0x28)||load<uint8_t>(vo,0x29))return false;
        state.live=load<int32_t>(vo,0x10);
        if(state.live<93001||state.live>94999)return false;
        state.identity=native<int32_t (*)(void *,const void *)>(kObjectInstanceID)(picker,nullptr);
        void *tabs=load<void *>(picker,0x20);
        void *tab=tabs?native<void *(*)(void *,const void *)>(kQueueGetTab)(tabs,nullptr):nullptr;
        if(!tab||load<int32_t>(tab,0x10)!=state.live)return false;
        deck=queueNullableValue(load<uint64_t>(tab,0x14));
        if(deck!=1&&deck!=2)return false;
        void *stageVO=load<void *>(vo,0x18);
        void *stages=stageVO?load<void *>(stageVO,0x10):nullptr;
        void *selected=load<void *>(picker,0x78);
        if(!stages||!selected||length(stages,64)!=3)return false;
        for(int i=0;i<3;i++) {
            void *row=element(stages,i);
            if(!row||!state.row(load<int32_t>(row,0x10),i,load<uint8_t>(row,0x20)!=0,row==selected))return false;
        }
        return state.valid();
    }
    NSDictionary *snapshot() const {
        int models[3]={},saved=0,assigned[3]={};
#if SIFAC_RENDER
        for(int i=0;i<3;i++)assigned[i]=sifacRender::stageChoice::remembered(state.live,elichika::stageSlots::suffix[i]);
        saved=sifacRender::stageChoice::remembered(state.live,sifacRender::stageChoice::slotSuffix(state.current));
        if(sifacRender::managed_code && !active && !runtime_rejected && sifacRender::usable())
            for(int i=0;i<3;i++)
                models[i]=sifacRender::stage_preview::deckModel(state.live,elichika::stageSlots::suffix[i]);
#endif
        return @{@"live":@(state.live),@"screen":@(state.identity),@"current":@(state.current),
                 @"available":@(state.available),@"deck":@(deck),@"remembered":@(saved),
                 @"savedModels":@[@(assigned[0]),@(assigned[1]),@(assigned[2])],
                 @"models":@[@(models[0]),@(models[1]),@(models[2])]};
    }
};
}
#if SIFAC_RENDER
static NSString *const ELPlaybackOutlineKey=@"SIFASMVPlaybackThinOutlines";
static NSString *const ELPlaybackFabricKey=@"SIFASMVPlaybackFabric";
#endif
NSNumber *SIFASMVBindingsPlaybackOutlines(void) {
#if SIFAC_RENDER
    if(installed)return @(sifacRender::playback_outlines.load(std::memory_order_relaxed));
#endif
    return nil;
}
void SIFASMVBindingsSetPlaybackOutlines(BOOL enabled) {
#if SIFAC_RENDER
    if(!installed)return;
    [NSUserDefaults.standardUserDefaults setBool:enabled forKey:ELPlaybackOutlineKey];
    sifacRender::playback_outlines.store(enabled,std::memory_order_relaxed);
#else
    (void)enabled;
#endif
}
NSNumber *SIFASMVBindingsPlaybackFabric(void) {
#if SIFAC_RENDER
    if(installed)return @(sifacRender::fabric::playback.load(std::memory_order_relaxed));
#endif
    return nil;
}
void SIFASMVBindingsSetPlaybackFabric(BOOL enabled) {
#if SIFAC_RENDER
    if(!installed)return;
    [NSUserDefaults.standardUserDefaults setBool:enabled forKey:ELPlaybackFabricKey];
    sifacRender::fabric::playback.store(enabled,std::memory_order_relaxed);
#else
    (void)enabled;
#endif
}
#if SIFAC_RENDER
namespace {
elichika::costume::PreviewQueue<sifacRender::wardrobe::Session> homePreview;
bool previewRevoked=false;
bool previewForeground(bool starting=false) {
    UIApplicationState state=UIApplication.sharedApplication.applicationState;
    bool visible=state==UIApplicationStateActive;
#ifdef ELICHIKA_UNIFIED_MV_EXPORT
    (void)starting;
#else
    // Switching focus to the editor can make PlayCover inactive.
    if(!starting && state==UIApplicationStateInactive)visible=true;
#endif
    return queueReadyForBindings() && !runtime_rejected && sifacRender::managed_code &&
           queueNavigation.phase==QueueNavigationPhase::Idle && visible;
}
}
#endif

BOOL SIFASMVBindingsCanPreviewHome(void) {
#if SIFAC_RENDER
    return queueOnUnityThread() && !homePreview.pending() && sifacRender::managed_code &&
        queueEnsureRuntime() && previewForeground() && sifacRender::usable() &&
        sifacRender::wardrobe::api.bind();
#else
    return NO;
#endif
}
BOOL SIFASMVBindingsPreviewActive(void) {
#if SIFAC_RENDER
    return queueOnUnityThread() && !previewRevoked && homePreview.authorized();
#else
    return NO;
#endif
}
void SIFASMVBindingsStopPreview(void) {
#if SIFAC_RENDER
    if(!queueOnUnityThread())return;
    previewRevoked=true;
    if(homePreview.pending())homePreview.frame(false,now());
#endif
}

// Native host only. The host must transfer ownership of the private peer
// or supply its loopback port, with a fresh ticket for this compiled region.
BOOL SIFASMVBindingsConnectCostume(int fd,int port,NSData *ticket) {
#if SIFAC_RENDER
    using namespace elichika::costume;
#ifdef ELICHIKA_UNIFIED_MV_EXPORT
    const bool local=fd>=0 && port==0;
#else
    const bool local=fd==-1 && port>=1024 && port<=65535 && ticket.length==32 &&
                     queueOnUnityThread() && queueEnsureRuntime();
#endif
    if(local && ticket.length==32 && previewForeground(true) && sifacRender::usable() &&
       sifacRender::wardrobe::api.bind() && homePreview.begin()) {
        previewRevoked=false;
#ifndef ELICHIKA_UNIFIED_MV_EXPORT
        static dispatch_once_t observe;
        dispatch_once(&observe,^{
            [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidEnterBackgroundNotification
                object:nil queue:NSOperationQueue.mainQueue usingBlock:^(__unused NSNotification *note){
                    SIFASMVBindingsStopPreview();
                }];
        });
#endif
        Key key{};
        memcpy(key.data(),ticket.bytes,key.size());
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            receive(fd,port,key,homePreview);
            homePreview.end();
        });
        return YES;
    }
#else
    (void)port;(void)ticket;
#endif
    if(fd>=0)::close(fd);
    return NO;
}

NSData *SIFASMVBindingsStagePicture(int number) {
#if SIFAC_RENDER
    // Reuse the pinned PNG range already used by the song list. No Unity
    // texture, filesystem access or server-provided byte offset is involved.
    for(const auto &entry:mvcontact::previews)if(entry.id-1900000000==number) {
        auto *bytes=reinterpret_cast<const unsigned char *>(mv_contact_data)+entry.offset;
        return [NSData dataWithBytes:bytes length:entry.size];
    }
#endif
    return nil;
}
NSDictionary *SIFASMVBindingsStageChoices(NSDictionary *expected,int number,BOOL remember) {
#if SIFAC_RENDER
    namespace choice=sifacRender::stageChoice;
    try {
        SifacDeckPicker before;
        if(!expected||!before.read()||![expected isEqualToDictionary:before.snapshot()])return nil;
        auto &p=choice::pending;
        const auto &s=before.state;
        const int i=elichika::stageSlots::slot(s.current);
        if(i<0||!(s.available&(1<<i)))return nil;
        if(remember && number>=0) {
            if(!choice::remember(s.live,elichika::stageSlots::suffix[i],number))return nil;
            p={};
            return @{};
        }
        const int original=[expected[@"models"][i] intValue];
        if(!choice::compatible(s.live,original)||!choice::api.bind())return nil;
        const double time=now();
        if(!p.matches(s.live,s.current,before.deck,time)||p.screen!=s.identity||p.original!=original)p={};
        if(number==0){p={};return @{};}
        if(number>0) {
            if((number==original && !choice::remembered(s.live,elichika::stageSlots::suffix[i])) || !choice::installed(s.live,number,false))return nil;
            p={s.live,s.current,before.deck,s.identity,elichika::stageSlots::suffix[i],original,number,time+120};
            return @{};
        }
        if(number!=-1)return nil;
        NSMutableArray *list=[NSMutableArray new];
        const int saved=choice::remembered(s.live,elichika::stageSlots::suffix[i]);
        for(int n=1;n<=112;++n)
            if((remember || saved || n!=original) && choice::installed(s.live,n,false))[list addObject:@(n)];
        if(p.chosen&&![list containsObject:@(p.chosen)])p={};
        return @{@"stages":list,@"next":@(p.chosen),@"remembered":@(saved)};
    } catch (...) { return nil; }
#else
    (void)expected;(void)number;(void)remember;return nil;
#endif
}
NSDictionary *SIFASMVBindingsStagePicker(NSDictionary *expected,int requested) {
    try {
        SifacDeckPicker before;
        if(!before.read())return nil;
        if(!expected)return requested==0?before.snapshot():nil;
        if(![expected isEqualToDictionary:before.snapshot()])return nil;
        const int index=before.state.target([expected[@"live"] intValue],[expected[@"screen"] intValue],
                                            [expected[@"current"] intValue],requested);
        if(index<0)return nil;
#if SIFAC_RENDER
        sifacRender::stageChoice::pending={};
#endif
        native<void (*)(void *,int32_t,const void *)>(kQueueChangeStage)(before.picker,index,nullptr);
        SifacDeckPicker after;
        if(!after.read()||after.state.identity!=before.state.identity||after.state.live!=before.state.live||
                after.deck!=before.deck||after.state.current!=requested)return nil;
        NSDictionary *result=after.snapshot();
        if(after.state.available!=before.state.available||![result[@"models"] isEqual:expected[@"models"]])return nil;
        return result;
    } catch (...) { return nil; }
}


BOOL SIFASMVBindingsInstallOriginals(const SIFASMVBindingOriginals *input,NSError **error) {
    if(!input){if(error)*error=[NSError errorWithDomain:@"ElichikaMV" code:1 userInfo:@{NSLocalizedDescriptionKey:@"Missing verified export shims"}];return NO;}
    const uintptr_t entries[]={reinterpret_cast<uintptr_t>(input->timeUpdate),reinterpret_cast<uintptr_t>(input->liveUpdate),reinterpret_cast<uintptr_t>(input->musicUpdate),reinterpret_cast<uintptr_t>(input->memberUpdate),reinterpret_cast<uintptr_t>(input->overlayRender),reinterpret_cast<uintptr_t>(input->screenWidth),reinterpret_cast<uintptr_t>(input->screenHeight),reinterpret_cast<uintptr_t>(input->memberLateUpdate),reinterpret_cast<uintptr_t>(input->cameraPostRender)};
    for(uintptr_t entry:entries)if(!entry)return NO;
    if(!input->queueMemberAssets||!input->queueMemberMap||!input->queueSuitMap||
       !input->queueViewStatus||!input->queueNextSceneData||!input->queueQuality||!input->queueLiveVO)return NO;
    if(installed)return std::memcmp(original.entry,entries,sizeof(entries))==0;
    slide=_dyld_get_image_vmaddr_slide(0);std::memcpy(original.entry,entries,sizeof(entries));
    queueOriginals=*input;
#if SIFAC_RENDER
    sifacRender::fabric::playback.store([NSUserDefaults.standardUserDefaults boolForKey:ELPlaybackFabricKey],
                                       std::memory_order_relaxed);
    sifacRender::playback_outlines.store([NSUserDefaults.standardUserDefaults boolForKey:ELPlaybackOutlineKey],
                                        std::memory_order_relaxed);
#endif
    installed=true;return YES;
}
NSDictionary *SIFASMVBindingsStatus(void) {
    return @{@"profile":@SIFASMV_PROFILE,@"installed":@(installed),@"active":@(active.load()),@"quarantined":@(quarantined),@"liveDirectorObserved":@(runtime_ready&&director&&observed_director_root),@"finalOverlayObserved":@(observed_overlay_root!=0),@"simulationTick":@(tick),@"phase":[NSString stringWithUTF8String:cached.phase],@"lastFailure":[NSString stringWithUTF8String:cached.failure]};
}
static BOOL queueOpenSelection(QueuedSelection selection, bool usePickerDeck, void (^completion)(NSString *));
static void attachEditorPlayback(const editorPlayback::Loaded &loaded) {
    editorPlayback::sessionDirector = loaded.directorId;
    editorPlayback::sessionState = loaded.stateId;
    editorPlayback::editorPaused = false;
}
static void reconcileEditorVisibility() {
    using namespace editorPlayback;
    if (!session || visibility == SIFASMVEditorVisible) return;
    if (visibility == SIFASMVEditorDetached && !editorPaused) {
        const bool cancelPicker = opening && queueOnUnityThread() && queueNavigation.usePickerDeck;
        clearSession();
        // Stop the editor-owned picker work without changing a transition the
        // game has already accepted. A late callback no longer owns a session.
        if (cancelPicker) queueCompleteNavigation(@"The original MV editor closed.");
        return;
    }
    if (opening || (visibility == SIFASMVEditorHidden && editorPaused)) return;
    Loaded loaded;
    const Readiness readiness = readLoaded(loaded);
    if (readiness == Readiness::Busy || readiness == Readiness::Unavailable) return;
    if (readiness != Readiness::Ready || !stableSession(loaded) || loaded.managerState != 1) {
        clearSession();
        return;
    }
    if (visibility == SIFASMVEditorDetached) {
        // The mediator may still be processing an editor pause. Restore it
        // only on the same scene and only after the native pause has settled.
        if (!readyToPlay(loaded)) return;
        using Resume = void (*)(void *, const void *);
        native<Resume>(profile.resume.address)(loaded.mediator, nullptr);
        clearSession();
    } else if (readyToPause(loaded)) {
        using Pause = void (*)(void *, uint16_t, const void *);
        native<Pause>(profile.pause.address)(loaded.mediator, 0, nullptr);
        editorPaused = true;
    }
}
void SIFASMVBindingsEditorSetVisibility(SIFASMVEditorVisibility next) {
    if (![NSThread isMainThread]) return;
    using namespace editorPlayback;
    try {
        if (visibility == SIFASMVEditorDetached && session && next != SIFASMVEditorDetached) {
            reconcileEditorVisibility();
            if (session) return;
        }
        if (next != SIFASMVEditorVisible) lens::restore();
        visibility = next;
        if (next == SIFASMVEditorVisible && session) lens::tick();
        reconcileEditorVisibility();
    } catch (...) { }
}
static BOOL editorNavigate(NSDictionary *target, const QueuedSelection &selection) {
    using namespace editorPlayback;
    NSString *nextSession = NSUUID.UUID.UUIDString;
    lens::restore();
    BOOL accepted = queueOpenSelection(selection, true, ^(NSString *failure) {
        if (![session isEqual:nextSession]) return;
        opening = false;
        Loaded next;
        if (!failure && readLoaded(next) == Readiness::Ready && sameTarget(target, next)) {
            attachEditorPlayback(next);
            reconcileEditorVisibility();
        } else {
            clearSession();
            openError = failure ?: @"The original game loaded a different MV, stage or timeline.";
        }
    });
    if (!accepted) return NO;
    clearSession();
    session = nextSession;
    opening = true;
    openError = nil;
    return YES;
}
NSDictionary *SIFASMVBindingsEditorCurrentTarget(void) {
    try {
        editorPlayback::Loaded loaded;
        return editorPlayback::readLoaded(loaded) == editorPlayback::Readiness::Ready ?
            editorPlayback::targetOf(loaded) : nil;
    } catch (...) { return nil; }
}
NSDictionary *SIFASMVBindingsEditorRequest(NSDictionary *request, NSString **error) {
    using namespace editorPlayback;
    auto reject = [&](NSString *message) -> NSDictionary * { if (error) *error = message; return nil; };
    if (![NSThread isMainThread] || ![request isKindOfClass:NSDictionary.class])
        return reject(@"Invalid original MV request.");
    NSString *command = request[@"command"];
    int32_t version;
    if (![command isKindOfClass:NSString.class] || command.length > 16 ||
        !queueSelectionInt(request[@"version"], 1, version) || version != 1)
        return reject(@"Invalid original MV request.");
    try {
        reconcileEditorVisibility();
        Loaded loaded;
        const Readiness readiness = readLoaded(loaded);
        if (!opening && readiness == Readiness::Ready && session && !stableSession(loaded)) clearSession();
        if ([command isEqual:@"status"]) return status(readiness, loaded);
        if ([command isEqual:@"open"]) {
            QueuedSelection selection{};
            id target = request[@"target"];
            if (!targetSelection(target, selection)) return reject(@"Invalid original MV target for this client region.");
            if (visibility != SIFASMVEditorVisible || opening || (readiness != Readiness::Idle && readiness != Readiness::Ready))
                return reject(@"The original game is not ready to change MVs.");
            openError = nil;
            if (readiness == Readiness::Ready && sameTarget(target, loaded)) {
                if (!stableSession(loaded)) {
                    clearSession();
                    session = NSUUID.UUID.UUIDString;
                    attachEditorPlayback(loaded);
                }
            } else if (!editorNavigate(target, selection)) {
                return reject(@"The original game could not open the selected MV picker.");
            }
            return status(readiness, loaded);
        }
        if (opening && queueNavigation.usePickerDeck && session && [command isEqual:@"close"] &&
            [session isEqual:request[@"session"]]) {
            // Invalidate the completion before releasing the picker. A scene
            // already accepted by Unity belongs to the game, not the editor.
            clearSession();
            queueCompleteNavigation(@"The original MV editor closed.");
            openError = nil;
            return status(Readiness::Idle, Loaded{}, true);
        }
        if (opening || readiness != Readiness::Ready)
            return reject(@"Wait for the original MV to finish loading.");
        if (!stableSession(loaded) || ![session isEqual:request[@"session"]])
            return reject(@"The original MV scene changed. Reconnect the preview.");
        if ([command isEqual:@"close"] && (!editorPaused || readyToPlay(loaded))) {
            if (editorPaused) {
                using Resume = void (*)(void *, const void *);
                native<Resume>(profile.resume.address)(loaded.mediator, nullptr);
            }
            clearSession();
            return status(readiness, loaded, true);
        }
        if (visibility != SIFASMVEditorVisible)
            return reject(@"The original MV editor is hidden.");
        if ([command isEqual:@"previewEdits"] && readyToSeek(loaded) && lens::supported()) {
            if (!lens::replace(request[@"edits"], loaded))
                return reject(@"Camera1 preview needs valid non-overlapping shots and a perspective camera.");
            return status(readiness, loaded);
        }
        if ([command isEqual:@"pause"] && readyToPause(loaded)) {
            // Two original bool fields: tutorial waiting and audio fade. The
            // original mediator queues the real stage/audio/animation pause.
            using Pause = void (*)(void *, uint16_t, const void *);
            native<Pause>(profile.pause.address)(loaded.mediator, 0, nullptr);
            editorPaused = true;
        } else if ([command isEqual:@"play"] && readyToPlay(loaded)) {
            // Reuse the stock mediated resume in an editor-owned pause.
            // The game manager is still in ordinary playback state.
            using Resume = void (*)(void *, const void *);
            native<Resume>(profile.resume.address)(loaded.mediator, nullptr);
            editorPaused = false;
        } else if ([command isEqual:@"seek"] && readyToSeek(loaded)) {
            id time = request[@"time"];
            if (![time isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)time) == CFBooleanGetTypeID())
                return reject(@"Invalid original MV position.");
            double seconds = [time doubleValue];
            if (!isfinite(seconds) || seconds < 0 || seconds > loaded.duration)
                return reject(@"Original MV position is outside the song.");
            int32_t ms = static_cast<int32_t>(llround(seconds * 1000));
            const int32_t last = static_cast<int32_t>(llround(loaded.duration * 1000)) - 1;
            if (ms > last) ms = last;
            // Stock SeekTime updates CRI, the timeline and its synchronization
            // baseline together, and evaluates the paused graph immediately.
            using Seek = void (*)(void *, int32_t, const void *);
            lens::restore();
            native<Seek>(profile.seek.address)(loaded.synchronizer, ms, nullptr);
            lens::tick();
        } else {
            return reject(@"This original MV action is unavailable in the current game state.");
        }
        Loaded updated;
        const auto updatedReadiness = readLoaded(updated);
        return status(updatedReadiness, updated);
    } catch (...) {
        return reject(@"The original game rejected the MV control.");
    }
}
NSDictionary *SIFASMVBindingsSongSnapshot(void) {
    if(![NSThread isMainThread]||active)return @{};
    AmvGameStatus status{};AmvAudioSelection selection{};
    if(!audio_selection(&status,&selection))return @{};
    int32_t identity=native<int32_t (*)(void *,const void *)>(kObjectInstanceID)(director,nullptr);
    return @{@"sheet":[NSString stringWithUTF8String:status.cue_sheet],@"cue":[NSString stringWithUTF8String:status.cue_name],@"scene_identity":@(identity),@"song_fingerprint":@(status.song_fingerprint),@"music_length_ms":@(status.music_length_ms),@"current_time_ms":@(status.current_time_ms),@"start_time_ms":@0,@"source_offset_ms":@0,@"gain":@(status.gain)};
}
NSDictionary *SIFASMVBindingsAudioSelection(void) {
    if(![NSThread isMainThread])return @{};
    AmvGameStatus status{};AmvAudioSelection selection{};if(!audio_selection(&status,&selection))return @{};
    return @{@"acb_path":[NSString stringWithUTF8String:selection.acb_path],@"awb_path":[NSString stringWithUTF8String:selection.awb_path],@"wave_id":@(selection.wave_id),@"streaming":@(selection.streaming),@"sample_rate":@(selection.sample_rate),@"channels":@(selection.channels),@"source_samples":@(selection.source_samples),@"gain":@(selection.gain),@"music_length_ms":@(selection.music_length_ms),@"start_time_ms":@(selection.start_time_ms),@"source_offset_ms":@(selection.source_offset_ms)};
}
static NSDictionary *queueSelectionResult(bool allowLive,NSString **check,NSString **detail,BOOL *transient) {
    QueueSelectionRead read{};
    bool ok=false;
    try {
        ok=queueReadSelection(read,allowLive);
#if SIFAC_RENDER
        namespace choice=sifacRender::stageChoice;
        auto &mv=read.selection;
        if(ok && choice::queueSong(mv.liveMaster)) {
            // Also re-read for confirmed loads: queueLoadedSelection is the
            // requested model, not proof of what reached the director.
            char model[64]{};
            const int n=sifacCues::readStageModel(model)?choice::queueModel(mv.liveMaster,mv.stage,model):0;
            if(!n)ok=queueRejected(read,"selection.stage",true,"the SIFAC stage model is not available");
            else mv.sifacStage=n;
        }
#endif
    }
    catch (...) {
        ok=queueRejected(read,"game.exception",false,"%s",managed_failure[0]?managed_failure:"a game call threw while reading the MV");
    }
    NSDictionary *result=ok?queueEncodeSelection(read.selection):nil;
    QueuedSelection decoded{};
    if(result&&!queueDecodeSelection(result,decoded)) {
        result=nil;
        ok=queueRejected(read,"selection.encode",false,"%s","the read MV selection would not reopen from the queue");
    }
    if(check)*check=ok?nil:[NSString stringWithUTF8String:read.check?read.check:"unknown"];
    if(detail)*detail=[NSString stringWithUTF8String:read.detail]?:@"";
    if(transient)*transient=!ok&&read.transient;
    return result;
}
NSDictionary *SIFASMVBindingsQueueSelectionChecked(NSString **check,NSString **detail,BOOL *transient) {
    return queueSelectionResult(true,check,detail,transient);
}
NSDictionary *SIFASMVBindingsQueueSelection(void) {
    return queueSelectionResult(false,nil,nil,nullptr);
}
NSString *SIFASMVBindingsQueueSelectionDefect(NSDictionary *input) {
    QueuedSelection selection{};
    bool legacySuit=false;
    if(queueDecodeSelection(input,selection,&legacySuit))return nil;
    return legacySuit?@"selection.legacy-suit":@"selection.invalid";
}
NSDictionary *SIFASMVBindingsResolveQueueStage(NSDictionary *input) {
#if SIFAC_RENDER
    // Old entries only recorded the slot. Resolve it once for this attempt
    // and keep the saved record unchanged, including on failure.
    QueuedSelection mv{};
    if(!queueDecodeSelection(input,mv))return nil;
    namespace choice=sifacRender::stageChoice;
    if(!mv.sifacStage && choice::queueSong(mv.liveMaster)) {
        if(!queueOnUnityThread() || !queueEnsureRuntime() || !queueReadyForBindings())return nil;
        int n=0;
        sifacRender::guarded("saved stage",[&]{ n=choice::currentSlotModel(mv.liveMaster,mv.stage); });
        if(!n)return nil;
        NSMutableDictionary *resolved=[input mutableCopy];
        resolved[@"sifac_stage"]=@(n);
        return [resolved copy];
    }
#endif
    return input;
}
static BOOL queueOpenSelection(QueuedSelection selection, bool usePickerDeck, void (^completion)(NSString *)) {
    if(!completion)return NO;
    if(!queueOnUnityThread()){queueLog("open rejected at thread.unity: not on the Unity main thread");return NO;}
    if(!queueEnsureRuntime()){queueLog("open rejected at runtime.rejected: the static export profile did not verify");return NO;}
    if(!queueReadyForBindings()){
        queueLog("open rejected at bindings.ready: installed=%d active=%d quarantined=%d",installed,active.load(),quarantined);
        return NO;
    }
    if(queueNavigation.phase!=QueueNavigationPhase::Idle){queueLog("open rejected at navigation.busy: phase %d",static_cast<int>(queueNavigation.phase));return NO;}
    try {
        void *manager=queueSceneManager();
        if(!manager){queueLog("open rejected at scene-manager: unavailable");return NO;}
        if(native<uint8_t (*)(void *,const void *)>(kQueueSceneTransitioning)(manager,nullptr)){queueLog("open rejected at scene-manager: a scene transition is in progress");return NO;}
        void *scene=queueFindUniqueUnityObject(*f.scene_pre_final.owner,true);
        if(scene&&!(queueNavigation.sourceScene=root(scene))){queueLog("open rejected at scene.retain: the loaded MV scene could not be retained");return NO;}
        queueNavigation.selection=selection;
        queueNavigation.usePickerDeck=usePickerDeck;
        queueNavigation.sourceDirector=director&&alive(director)?
            native<int32_t (*)(void *,const void *)>(kObjectInstanceID)(director,nullptr):0;
        void *transition=queueDeckTransition(selection);
        if(!transition) {
            queueLog("open rejected at deck-transition: live %d difficulty %d",selection.liveMaster,selection.difficulty);
            queueCompleteNavigation(nil);return NO;
        }
        if(scene) {
            queueNavigation.phase=QueueNavigationPhase::Leaving;
            native<void (*)(void *,const void *)>(kQueueLeaveScene)(scene,nullptr);
        } else {
            queueNavigation.phase=QueueNavigationPhase::Picker;
            native<void (*)(void *,void *,int32_t,const void *)>(kQueueChangeScene)(manager,transition,1,nullptr);
        }
        queueNavigationCompletion=[completion copy];
        queuePollNavigation(++queueNavigationGeneration,480);
        return YES;
    } catch (...) {
        queueLog("open rejected at game.exception: %s",managed_failure[0]?managed_failure:"a game call threw while opening the MV");
        queueCompleteNavigation(nil);return NO;
    }
}
BOOL SIFASMVBindingsQueueOpen(NSDictionary *input,void (^completion)(NSString *)) {
    QueuedSelection selection{};
    bool legacySuit=false;
    if(!queueDecodeSelection(input,selection,&legacySuit)){
        queueLog("open rejected at selection.decode: %s",legacySuit?
            "an earlier build saved the Nullable HasValue byte as the suit id (suit_id 1); register the MV again":
            "the saved selection is invalid");
        return NO;
    }
    return queueOpenSelection(selection, false, completion);
}
void SIFASMVBindingsQueueCancelNavigation(void) {
    if(queueOnUnityThread()&&queueNavigation.phase!=QueueNavigationPhase::Idle)
        queueCompleteNavigation(@"MV queue navigation was cancelled.");
}
BOOL SIFASMVBindingsBegin(SIFASMVBindingConfiguration requested,SIFASMVBindingCallbacks callbacks,NSError **error) {
    auto rejected=[&](NSString *message){if(error)*error=[NSError errorWithDomain:@"ElichikaMV" code:2 userInfo:@{NSLocalizedDescriptionKey:message}];return NO;};
    if(![NSThread isMainThread]||!thread_known||!pthread_equal(unity_thread,pthread_self()))return rejected(@"Export setup requires the original Unity main thread");
#if SIFAC_RENDER
    if(sifacRender::wardrobe::busy)return rejected(ELMVLanguageIndex()>=3 ?
        ELMVChineseScript(@"請還原預覽服裝，待還原完成後再匯出 MP4。") :
        ELMVText(@"Restore the original costume and wait for the preview to close before exporting MP4.",
                 @"미리보기 의상을 원래대로 돌리고 복원이 끝난 뒤 MP4를 내보내세요.",
                 @"プレビューの衣装を元に戻してからMP4を書き出してください。"));
#endif
    if(active||quarantined||!callbacks.nextStep||!callbacks.frame||!callbacks.failed||requested.width<16||requested.height<16||requested.width%2||requested.height%2||requested.width>INT32_MAX||requested.height>INT32_MAX||(requested.outputFps!=30&&requested.outputFps!=60&&requested.outputFps!=120)||requested.simulationHz!=simulation_rate(requested.outputFps))return rejected(@"Invalid export dimensions, frame rate or active render session");
    AmvGameStatus status{};AmvAudioSelection selection{};if(!audio_selection(&status,&selection))return rejected(@"Load a 3D MV before exporting; paused MVs are supported");
    const auto plan=elichika::mvExportPlan(requested.width,requested.height,requested.supersample,
        NSProcessInfo.processInfo.physicalMemory,requested.availableBytes,requested.maxRenderPixels);
    if(!plan.valid())return rejected(@"Invalid render dimensions. Choose an even resolution up to 8192 pixels per side.");
    if(requested.appliedSamples)*requested.appliedSamples=0;
    if(requested.appliedPanelSamples)*requested.appliedPanelSamples=0;
    Request request{};
    if(requested.supersample && elichika::mvSampleCount(requested.samples))
        request.samples=elichika::mvSamples(plan,requested.samples,NSProcessInfo.processInfo.physicalMemory,requested.availableBytes);
    request.config.panelSamples=elichika::mvPanelSamples(plan,request.samples,requested.sampleSupport,
        NSProcessInfo.processInfo.physicalMemory,requested.availableBytes);
    request.sink=callbacks;request.config.bestQuality=requested.supersample;request.config.width=plan.width;request.config.height=plan.height;
    request.config.outputWidth=requested.width;request.config.outputHeight=requested.height;request.config.fps=requested.outputFps;
    request.config.sample_rate=status.source_rate;request.config.channels=status.source_channels;request.config.song_fingerprint=status.song_fingerprint;
    request.config.video_frames=(static_cast<uint64_t>(status.music_length_ms)*requested.outputFps+999)/1000;
    request.config.audio_frames=(request.config.video_frames*status.source_rate+requested.outputFps-1)/requested.outputFps;
    bool ok=false,refused=false;try{ok=begin(request,refused);}catch(...){refused=false;snprintf(setup_failure,sizeof(setup_failure),"The pinned game rejected its offline render setup");}
    if(!ok) {
        const char *why=setup_failure[0]?setup_failure:"Offline render setup failed";
        NSString *message=[NSString stringWithUTF8String:why];
        const bool sampling=config.samples!=0;
        if(!finishFailure(why,refused && active && error))return rejected(message);
        *error=[NSError errorWithDomain:@"ElichikaMV" code:(sampling?SIFASMVSampleTargetRefused:SIFASMVScaledTargetRefused)
                              userInfo:@{NSLocalizedDescriptionKey:message}];
        return NO;
    }
    if(requested.appliedSamples)*requested.appliedSamples=config.samples;
#if SIFAC_RENDER
    if(requested.appliedPanelSamples && panelSession.owner)*requested.appliedPanelSamples=config.panelSamples;
#endif
    return YES;
}
void SIFASMVBindingsEnd(void) {
    if(![NSThread isMainThread])return;
    if(active&&!restore_scene()){record_failure("One or more MV resources rejected state restoration");phase("restore-incomplete");}
    sink={};
}
extern "C" void SIFASMVTimeUpdate(void *manager) {
    using Fn=void(*)(void *);Fn fallback=reinterpret_cast<Fn>(original.entry[TIME]);if(!fallback)return;
    if(!own_thread()){fallback(manager);return;}
#if SIFAC_RENDER
    sifacRender::stageChoice::temporary.restore();
    if(homePreview.pending())homePreview.frame(!previewRevoked && previewForeground(),now());
#endif
    if(active&&clock_manager!=manager){clock_manager=nullptr;abandoned=true;fail("Unity replaced its native clock during export");fallback(manager);return;}
    clock_manager=manager;
    if(deviceCheck::measuring)deviceCheck::frame();
    sifacRender::time();
#if SIFAC_RENDER
    namespace guard=sifacRender::mv_download;
    if(sifacRender::managed_code && queueReadyForBindings() && !runtime_rejected){
        sifacRender::guarded("MV formation",[]{
            auto &s=guard::state;
            if(queueNavigation.phase==QueueNavigationPhase::Idle)guard::poll();
            else if(s.owner.get())s.clear();
            guard::backdrop.update(s.background);
            static guard::FormationOverlay overlay;
            if(overlay.update(s.background,s.missing,now())){
                [SIFASMVDeviceCheckMenuProvider() updateFormation:overlay.stage?overlay.stage-sifacRender::stageChoice::base:0 missing:overlay.missing];
            }
        });
    }
#endif
    if(!active){sifacCues::sweep();fallback(manager);return;}
    if(!scene_valid()){abandoned=true;fail("MV scene changed during export");fallback(manager);return;}
    if(!spring_owners_valid()){fail("MV spring resource ownership changed during export");return;}
    if(!particle_owners_valid()){fail(setup_failure[0]?setup_failure:"MV particle validation failed during export");return;}
    using Dimension=int32_t(*)(const void *);
    const int32_t window_width=reinterpret_cast<Dimension>(original.entry[WIDTH])(nullptr),window_height=reinterpret_cast<Dimension>(original.entry[HEIGHT])(nullptr);
    if(!frameCameras::window(window_width,window_height)){freeze();return;}
    put<int32_t>(camera_manager,f.camera_current_width.offset,window_width);
    put<int32_t>(camera_manager,f.camera_current_height.offset,window_height);
    if(!render_targets_valid()){fail("Owned offline MV targets changed or lost their GPU allocation");return;}
    // Acknowledge completed core-camera rendering at the next native boundary.
    // OverlayCamera.Render happens exactly once here, after all original copies.
    if(awaiting_capture&&!frame_ready)frame_ready=frameCameras::ready();
    if(!active)return;
    if(awaiting_capture&&frame_ready){capture_frame(rt);if(!active)return;}
    if(awaiting_capture){freeze();return;}
    uint64_t next=0;int64_t capture=-1;
    if(!sink.nextStep(sink.context,&next,&capture)) {
        if(active){if(!suspend_rendering(true)){fail("Could not suspend owned MV cameras during encoder backpressure");return;}freeze();}
        else fallback(manager);
        return;
    }
    if(!active){fallback(manager);return;}
    if((have_tick&&next!=tick+1)||(!have_tick&&next!=0)||next>INT32_MAX*static_cast<uint64_t>(simulation_hz)/1000){fail("Offline MV tick sequence is invalid");return;}
    sifacRender::step();
    if(!suspend_rendering(false)){fail("Could not resume owned MV cameras for the next frame");return;}
    fallback(manager);tick=next;double dt=have_tick?1.0/simulation_hz:0;have_tick=true;
    double t=clock_epoch+static_cast<double>(tick)/simulation_hz,u=unscaled_epoch+static_cast<double>(tick)/simulation_hz;
    put<double>(manager,0x60,t);put<double>(manager,0x68,t-dt);put<double>(manager,0x70,u);
    put<double>(manager,0x90,t);put<double>(manager,0x98,t-dt);put<double>(manager,0xa0,u);
    for(size_t offset:{size_t(0x78),size_t(0x7c),size_t(0xa8),size_t(0xac)})put<float>(manager,offset,static_cast<float>(dt));
    put<int32_t>(music,f.music_time.offset,static_cast<int32_t>(tick*1000/simulation_hz));advancing=true;
    if(capture>=0){pending_frame=static_cast<uint64_t>(capture);awaiting_capture=true;frameCameras::expect();}
    publish();
}
extern "C" void SIFASMVLiveUpdate(void *self,const void *mi) {
    using Fn=void(*)(void*,const void*);Fn fallback=(Fn)original.entry[LIVE];if(!fallback)return;
    if(!own_thread()){fallback(self,mi);return;}
    if(reentry&(1u<<LIVE)){fallback(self,mi);return;}
    if(!runtime_ready){
        if(!runtime_rejected&&!init_runtime()){
            runtime_rejected=true;record_failure("This game client does not match the verified MV export interfaces");phase("unsupported MV interfaces");}
        if(!runtime_ready){fallback(self,mi);return;}
    }
    if(!active){
        observe(self);
        if ([NSThread isMainThread] && editorPlayback::visibility != SIFASMVEditorVisible) {
            try { reconcileEditorVisibility(); } catch (...) { }
        }
        editorPlayback::lens::restore();
        fallback(self,mi);sifacRender::live(self);
        editorPlayback::lens::tick();
        return;
    }
    if(self!=director){abandoned=true;fail("Different live director appeared during export");observe(self);fallback(self,mi);return;}
    if(advancing&&!original_call(LIVE,self))fail("MV beat/shader update failed");
}
extern "C" void SIFASMVMusicUpdate(void *self,const void *mi) {
    using Fn=void(*)(void*,const void*);Fn fallback=(Fn)original.entry[MUSIC];if(!fallback)return;
    if(!own_thread()){fallback(self,mi);return;}
    if(reentry&(1u<<MUSIC)){fallback(self,mi);return;}
    if(!active||self!=music)fallback(self,mi);
}
extern "C" void SIFASMVMemberUpdate(void *self,const void *mi) {
    using Fn=void(*)(void*,const void*);Fn fallback=(Fn)original.entry[MEMBER];if(!fallback)return;
    if(!own_thread()){fallback(self,mi);return;}
    if(reentry&(1u<<MEMBER)){fallback(self,mi);return;}
    if(!active||self!=members){fallback(self,mi);return;}
    if(!advancing||tick==0)return;
    if(!spring_owners_valid()||!complete_jobs()||!original_call(MEMBER,self)||!complete_jobs())fail("Original MV spring simulation/job completion failed");
}
extern "C" void SIFASMVMemberLateUpdate(void *self,const void *mi) {
    using Fn=void(*)(void*,const void*);Fn fallback=(Fn)original.entry[LATE];if(!fallback)return;
    if(!own_thread()){fallback(self,mi);return;}
    if(reentry&(1u<<LATE)){fallback(self,mi);return;}
    if(!active){
        fallback(self,mi);sifacCues::sample(self);sifacRender::late(self);
        editorPlayback::lens::tick();
        sampleHandGaze(sifacCues::evaluator,self,sifacCues::frame.manager,false);
#if SIFAC_RENDER
        if(self==sifacCues::frame.manager || !playbackGaze.live)sifacRender::eyes::tick(self,playbackGaze);
#endif
        return;
    }
    if(self!=members){fallback(self,mi);return;}
    if(advancing&&tick>0&&!original_call(LATE,self))fail("MV spring safety correction failed");
    // The offline clock is frozen while the encoder is waiting. Only a tick it
    // has advanced is evaluated, and always at the timeline's own time.
    if(active&&advancing)sifacCues::sample(self);
    if(active&&advancing){
        sifacRender::late(self);
        sampleHandGaze(sifacCues::evaluator,self,sifacCues::frame.manager,true);
#if SIFAC_RENDER
        if(self==sifacCues::frame.manager || !exportGaze.live)sifacRender::eyes::tick(self,exportGaze);
#endif
    }
}
extern "C" int32_t SIFASMVScreenWidth(const void *mi){using Fn=int32_t(*)(const void*);
    if(scoped_render_dimensions.load()&&thread_known&&pthread_equal(unity_thread,pthread_self()))return (int32_t)config.width;
    return original.entry[WIDTH]?((Fn)original.entry[WIDTH])(mi):0;}
extern "C" int32_t SIFASMVScreenHeight(const void *mi){using Fn=int32_t(*)(const void*);
    if(scoped_render_dimensions.load()&&thread_known&&pthread_equal(unity_thread,pthread_self()))return (int32_t)config.height;
    return original.entry[HEIGHT]?((Fn)original.entry[HEIGHT])(mi):0;}
extern "C" void SIFASMVOverlayRender(void *self,void *source,void *destination,const void *mi) {
    using Fn=void(*)(void*,void*,void*,const void*);Fn fallback=(Fn)original.entry[OVERLAY];if(!fallback)return;
    if(!own_thread()){fallback(self,source,destination,mi);return;}
    if(reentry&(1u<<OVERLAY)){fallback(self,source,destination,mi);return;}
    if(!active){fallback(self,source,destination,mi);return;}
    void *args[]={source,destination};
    if(!original_call(OVERLAY,self,args)){fail("MV overlay effect failed");return;}
}
extern "C" void SIFASMVCameraPostRender(void *camera,const void *mi) {
    using Fn=void(*)(void*,const void*);Fn fallback=(Fn)original.entry[POST];if(!fallback)return;
    if(!own_thread()){fallback(camera,mi);if(active)fail("Unity camera callback left the original render thread");return;}
    sifacRender::attached();
    if((reentry&(1u<<POST))||sifacRender::drawing(camera)){fallback(camera,mi);return;}
    if(!active){
        fallback(camera,mi);
        if(runtime_ready&&director&&alive(director)){
            void *manager=reference(m.camera_manager,director),*final=manager?reference(m.final_overlay,manager):nullptr;
            if(alive(final)&&reference(m.overlay_camera,final)==camera){uint8_t enabled=0;Result target=invoke(m.camera_target,camera);
                if(value(m.behaviour_enabled,final,&enabled)&&target.ok&&!target.value){
                    uint32_t retained=root(final);release(&observed_overlay_root);overlay=retained?final:nullptr;observed_overlay_root=retained;}}}
        return;
    }
    void *args[]={camera};
    if(!original_call(POST,nullptr,args)){fail("Original camera post-render delegate failed");return;}
    if(!awaiting_capture||pending_pixels)return;
    // Readback waits for the next boundary, after ALL cameras have finished;
    // the disabled overlay is composed once there, not used as readiness.
    frameCameras::rendered(camera);
}
extern "C" void *SIFASMVQueueMemberAssets(int32_t liveMaster,uint64_t deck,const void *mi) {
    const auto fallback=queueOriginals.queueMemberAssets;
    // This return address uniquely identifies the active 3D scene load.
    // The picker package query uses the same factory from another call site.
    const auto caller=reinterpret_cast<intptr_t>(__builtin_return_address(0));
    const bool sceneLoad=caller==kQueueAssetsCaller+slide;
    if(!queueOnUnityThread() || queueAssetScope)return fallback(liveMaster,deck,mi);
    if(queueNavigation.usePickerDeck || queueNavigation.phase!=QueueNavigationPhase::Playing ||
       queueNavigation.selection.liveMaster!=liveMaster || queueNavigation.selection.deck!=queueNullableValue(deck)) {
        void *assets=fallback(liveMaster,deck,mi);
        if(sceneLoad && queueObserved.stateId==queueLiveStateId() &&
           queueObserved.selection.liveMaster==liveMaster && queueObserved.selection.deck==queueNullableValue(deck)) {
            uint32_t retained=root(assets);
            try { queueObserved.hasFormation=retained && queueReadMembers(assets,queueObserved.selection,true); }
            catch (...) { queueObserved.hasFormation=false; }
            release(&retained);
        }
        return assets;
    }
    QueueAssetScope scope{queueNavigation.selection};
    // The scene load's formation now comes from the queued entry, whatever
    // the navigation does next. (The picker prefetch is not the scene.)
    if(sceneLoad)queueMarkOverriddenLoad(queueLiveStateId());
    try {
        if(queueGetDeckMaps(scope)) {
            struct RestoreScope { ~RestoreScope() { queueAssetScope=nullptr; } } restore;
            queueAssetScope=&scope;
            void *assets=fallback(liveMaster,deck,mi);
            uint32_t retained=root(assets);
            bool valid=false;
            try { valid=retained && scope.memberMapRead && scope.suitMapRead &&
                queueSameAssetSlots(scope.selection,assets); }
            catch (...) { release(&retained); throw; }
            release(&retained);
            if(!valid)queueNavigation.assetFailure=true;
            else if(sceneLoad)queueNavigation.consumedAssetSelection=true;
            return assets;
        }
    } catch (...) {
        queueNavigation.assetFailure=true;
        throw;
    }
    queueNavigation.assetFailure=true;
    return fallback(liveMaster,deck,mi);
}
extern "C" void *SIFASMVQueueMemberMap(void *liveMaster,uint64_t deck,const void *mi) {
    if(auto *scope=queueAssetScope;scope && !scope->memberMapRead &&
       scope->selection.deck==queueNullableValue(deck)) {
        scope->memberMapRead=true;
        return e.gchandle_get_target(scope->memberMap);
    }
    return queueOriginals.queueMemberMap(liveMaster,deck,mi);
}
extern "C" void *SIFASMVQueueSuitMap(void *liveMaster,uint64_t deck,const void *mi) {
    if(auto *scope=queueAssetScope;scope && !scope->suitMapRead &&
       scope->selection.deck==queueNullableValue(deck)) {
        scope->suitMapRead=true;
        return e.gchandle_get_target(scope->suitMap);
    }
    return queueOriginals.queueSuitMap(liveMaster,deck,mi);
}
extern "C" int32_t SIFASMVQueueViewStatus(void *member,const void *mi) {
    if(auto *scope=queueAssetScope;scope && member) {
        int32_t id=load<int32_t>(member,0x10);
        for(uint32_t i=0;i<scope->selection.count;i++)
            if(scope->selection.members[i].member==id)return scope->selection.members[i].view;
    }
    return queueOriginals.queueViewStatus(member,mi);
}
extern "C" void *SIFASMVQueueNextSceneData(void *scene,const void *mi) {
    const auto caller=reinterpret_cast<intptr_t>(__builtin_return_address(0));
    if(caller==kQueueNextSceneCaller+slide && queueOnUnityThread() && queueNavigation.phase==QueueNavigationPhase::Leaving &&
       scene==e.gchandle_get_target(queueNavigation.sourceScene)) {
        if(void *transition=e.gchandle_get_target(queueNavigation.transition)) {
            queueNavigation.phase=QueueNavigationPhase::Picker;
            return transition;
        }
    }
    return queueOriginals.queueNextSceneData(scene,mi);
}
extern "C" void *SIFASMVQueueLiveVO(const void *mi) {
    const auto caller=reinterpret_cast<intptr_t>(__builtin_return_address(0));
    void *liveVO=queueOriginals.queueLiveVO(mi);
    if(caller!=kQueueLiveVOCaller+slide || !queueOnUnityThread())return liveVO;
    sifacCues::observeLoad(liveVO);
    editorPlayback::observeLiveVO(liveVO);
    void *setting=static_instance(liveVO,&queueLiveVOClass)?load<void *>(liveVO,0x18):nullptr;
    if(queueApplyingSelection()) {
        queueMarkOverriddenLoad(queueLiveStateId());
        QueuedGraphics current{};
        if(queueReadSetting(setting,current)) {
            // This object was freshly constructed by GetLiveSettingVO
            // (or its fresh OverwriteLiveQualityMode replacement).
            const auto &saved=queueNavigation.selection.graphics;
            put<int32_t>(setting,0x10,saved.settingQuality);
            put<int32_t>(setting,0x30,saved.brightness);
            put<uint8_t>(setting,0x34,static_cast<uint8_t>(saved.screenRatio));
            queueNavigation.settingApplied=true;
        } else queueNavigation.assetFailure=true;
    } else {
        // A scene load without queue overrides: it replaces any earlier
        // overridden load, also one that kept the same LiveMv state.
        queueOverriddenLoad={};
        queueObserved={};
        queueObserved.stateId=queueLiveStateId();
        queueObserved.previousDirector=queueDirectorIdentity();
        queueObserved.hasSetting=queueReadLiveIdentity(queueObserved.selection) &&
            queueReadSetting(setting,queueObserved.selection.graphics);
    }
    return liveVO;
}
extern "C" void *SIFASMVQueueQuality(const void *mi) {
    const auto caller=reinterpret_cast<intptr_t>(__builtin_return_address(0));
    void *quality=queueOriginals.queueQuality(mi);
    if(caller!=kQueueQualityCaller+slide || !queueOnUnityThread())return quality;
#if SIFAC_RENDER
    // Only the verified OnEnter caller runs before the game resolves the 3D
    // asset. Consume the request even for a different song, 2D or queue.
    namespace choice=sifacRender::stageChoice;
    choice::temporary.restore();
    const auto pick=choice::pending;
    choice::pending={};
    if(queueNavigation.phase==QueueNavigationPhase::Idle && !active &&
       sifacRender::managed_code && !runtime_rejected && queueReadyForBindings()) {
        QueuedSelection live{};
        if(queueReadQuality(quality,live.graphics) && queueReadLiveIdentity(live)) {
            const int index=elichika::stageSlots::slot(live.stage);
            if(index>=0 && live.liveMaster>93000 && live.liveMaster<95000)
                sifacRender::guarded("manual stage",[&]{
                    const double time=now();
                    auto request=choice::manual(pick,live.liveMaster,live.stage,live.deck,
                                                elichika::stageSlots::suffix[index],time);
                    if(request.live)choice::temporary.apply(request,live.liveMaster,live.stage,live.deck,time);
                });
        }
    }
#endif
    if(queueApplyingSelection()) {
        queueMarkOverriddenLoad(queueLiveStateId());
        QueuedGraphics current{};
        if(queueReadQuality(quality,current)) {
            // CreateLiveQualitySettingVO returns a newly allocated object,
            // consumed by this single scene's initializer.
#if SIFAC_RENDER
            const auto &mv=queueNavigation.selection;
            if(mv.sifacStage) {
                bool applied=false;
                if(!active && sifacRender::managed_code && !runtime_rejected && queueReadyForBindings())
                    sifacRender::guarded("queued stage",[&]{
                        applied=choice::applyQueued(mv.liveMaster,mv.stage,mv.deck,mv.sifacStage,now());
                    });
                if(!applied)queueNavigation.assetFailure=true;
            }
#endif
            const auto &saved=queueNavigation.selection.graphics;
            put<int32_t>(quality,0x10,saved.quality);
            put<int32_t>(quality,0x18,saved.resolution);
            for(uint32_t i=0;i<22;i++)
                put<uint8_t>(quality,0x1c+i,(saved.flags>>i)&1);
            queueNavigation.qualityApplied=true;
        } else queueNavigation.assetFailure=true;
    } else if(queueObserved.hasSetting && queueObserved.stateId==queueLiveStateId()) {
        queueObserved.hasQuality=queueReadQuality(quality,queueObserved.selection.graphics);
    }
    return quality;
}
