#include <sys/stat.h>
#if defined(ELICHIKA_COSTUME_HOST_TEST)
#include <thread>
#include "SIFASCostumeReceiver.hpp"
static int probeFd=-2,probePort=0;
#endif
// D88's renderer code, frame by frame, against fake_unity.h.
//
//   render_test bindings                      every bind function and every thunk signature
//   render_test faces <runtime>              facial mesh preparation and recovery
//   render_test rules                         stock songs, failures, director changes
//   render_test faults <runtime> <st011.scene> <song>  every game call fails once in turn
//   render_test stage <runtime> <st003.scene> [song] one real stage body, played and exported
//   render_test menu                          the song list shows the picture of the SIFAC stage
#define SIFAC_RENDER_HOST_TEST 1
#if !defined(SIFAC_DEVICE)
#define SIFAC_DEVICE 16      // GraphicsDeviceType.Metal; 11, OpenGLES3, for D88's own headers
#endif
#include <algorithm>
#include <atomic>
#include <cmath>
#include <initializer_list>
#include <string>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include "../../../../ios/native/SIFASMVHandGaze.hpp"
#include "../render/sifac_render.h"
#include "../sifac_cue_player.h"
#include "fake_unity.h"
#include "test_input.h"

// The part of SIFASMVExportBindings.mm the renderer stands on.
namespace {
using std::isfinite;
struct StaticClass { const char *name; uintptr_t raw_type; bool value_type; };
using NativeCall=void (*)(void *,void **,void *);
struct Method;struct Field;
struct RenderTargetIdentifier {alignas(8) uint8_t data[40];};
struct Vec3 { float x,y,z; };
struct AmvGameConfig { uint32_t width,height,fps; bool bestQuality=false; } config;
struct Engine {
    uint32_t gchandle_new(void *object,uint8_t) {
        auto &h=unity::world->handles;
        for(size_t i=1;i<h.size();i++)if(!h[i]) { h[i]=object;return uint32_t(i); }
        h.push_back(object);return uint32_t(h.size()-1);
    }
    void *gchandle_get_target(uint32_t handle) {
        auto &h=unity::world->handles;
        if(!handle || handle>=h.size() || !h[handle])unity::stop("read of a freed handle");
        return h[handle];
    }
    void gchandle_free(uint32_t handle) { gchandle_get_target(handle);unity::world->handles[handle]=nullptr; }
    int32_t string_length(void *string) { return int32_t(unity::world->text(string).size()); }
    const uint16_t *string_chars(void *string) { return reinterpret_cast<const uint16_t *>(static_cast<char *>(string)+20); }
} e;
template<class T>T load(void *p,size_t offset) { T v;std::memcpy(&v,static_cast<char *>(p)+offset,sizeof(v));return v; }
void *managed_type(const StaticClass *type) { return unity::world->typeOf(unity::klass(type->name)); }
bool static_instance(void *object,const StaticClass *type) { return unity::is(object,type->name); }
uint32_t root(void *object) { return object?e.gchandle_new(object,0):0; }
void release(uint32_t *handle) { if(*handle)e.gchandle_free(*handle);*handle=0; }
uint32_t length(void *array,uint32_t max) { uintptr_t n=0;if(array)std::memcpy(&n,static_cast<uint8_t *>(array)+24,8);return n<=max?static_cast<uint32_t>(n):UINT32_MAX; }
void *element(void *array,uint32_t index) { return load<void *>(array,32+static_cast<size_t>(index)*8); }
double wall=1;
double now() { return wall; }
std::atomic<bool> active{false};
bool runtime_ready=true,runtime_rejected,advancing,awaiting_capture,pending_pixels;
#if defined(SIFAS_MV_JP)
constexpr uint32_t game_region=2;
#else
constexpr uint32_t game_region=1;
#endif
uint32_t region=game_region,observed_director_root,simulation_hz;
uint64_t tick;
void *director,*members,*camera_manager,*internal_targets[4],*rt;
bool pinned_code=true;      // what comparing the image with the static profile gives
bool queueEnsureRuntime() {
    if(!runtime_ready && !runtime_rejected) { runtime_ready=pinned_code;runtime_rejected=!pinned_code; }
    return runtime_ready;
}

// native<F>(address) ends in dispatch() with the arguments exactly as declared by F.
uintptr_t current;
const void *pinned_head(uintptr_t address);
void dispatch(const std::string &signature,void *const *slots,int count,void *out);
template<class T>char kind() {
    if constexpr(std::is_void_v<T>)return 'v';
    else if constexpr(std::is_pointer_v<T>)return 'p';
    else if constexpr(std::is_same_v<T,uint8_t>)return 'b';
    else if constexpr(std::is_same_v<T,int32_t>)return 'i';
    else if constexpr(std::is_same_v<T,uintptr_t>)return 'n';
    else if constexpr(std::is_same_v<T,float>)return 'f';
    else if constexpr(std::is_same_v<T,double>)return 'd';
    else if constexpr(std::is_same_v<T,RenderTargetIdentifier>)return 'r';
    else { static_assert(alignof(T)==4 && sizeof(T)%4==0);return sizeof(T)==64?'m':char('0'+sizeof(T)/4); }
}
template<class F>struct Thunk;
template<class R,class...A>struct Thunk<R (*)(A...)> {
    static R call(A...a) {
        void *slots[]={&a...};
        const std::string signature={kind<R>(),kind<A>()...};
        if constexpr(std::is_void_v<R>)dispatch(signature,slots,sizeof...(A),nullptr);
        else { R result{};dispatch(signature,slots,sizeof...(A),&result);return result; }
    }
};
void *test_texture_backing(void *object) {
    auto &t=*static_cast<unity::Texture *>(object);
    if(t.noBacking)return nullptr;
    t.sampler.mode=t.filter;
    t.sampler.wrap=t.wrap;
    return &t.sampler;
}
void *fail_level=nullptr;
bool wrong_sampler=false;
void test_level(void *object,int32_t level) {
    auto &s=*static_cast<unity::Texture::Sampler *>(object);
    if(fail_level==object) { fail_level=nullptr;return; }
    s.level=level;
    ++s.writes;
}
template<class F>F native(uintptr_t address) {
    if constexpr(std::is_same_v<F,const void *>)return pinned_head(address);
    else if constexpr(std::is_same_v<F,void (*)(void *,int32_t)>)return test_level;
    else { current=address;return Thunk<F>::call; }
}

std::string runtime;
std::vector<std::pair<int,std::string>> lines;
bool echo;
namespace sifacRender {
void report(int level,const char *line) { lines.push_back({level,line});if(echo)printf("  %d %s\n",level,line); }
}
namespace sifacCues {
sifac_mobile::EffectPool effects;
uint64_t modelRevision,folderStamp,stampReads;
uint64_t stamp() { ++stampReads;return folderStamp; }
std::string folder() { return runtime; }
struct { void *manager;double seconds; } frame{};
}
#include "../render/sifac_render.inc"
using namespace sifacRender;

constexpr size_t calls_size=sizeof(table::bindings)/sizeof(Binding);
size_t binding_at(uintptr_t address) {
    static std::map<uintptr_t,size_t> all;
    if(all.empty())for(size_t i=0;i<calls_size;i++)CHECK(all.emplace(table::bindings[i].address,i).second);
    auto at=all.find(address);CHECK(at!=all.end());return at->second;
}
bool spoil_code;
const void *pinned_head(uintptr_t address) {
    static const uint8_t other[32]{};
    if(address==table::set_aniso)return wrong_sampler?other:table::aniso_head;
    return spoil_code?other:table::bindings[binding_at(address)].head;
}
char kind_of(const std::string &type) {
    static const std::map<std::string,char> values={{"System.Void",'v'},{"System.Boolean",'b'},{"System.Int32",'i'},
        {"System.IntPtr",'n'},{"System.Single",'f'},{"System.Double",'d'},{"UnityEngine.Vector2",'2'},{"UnityEngine.Vector3",'3'},
        {"UnityEngine.Vector4",'4'},{"UnityEngine.Quaternion",'4'},{"UnityEngine.Color",'4'},{"UnityEngine.Rect",'4'},
        {"UnityEngine.Matrix4x4",'m'},{"UnityEngine.Rendering.RenderTargetIdentifier",'r'}};
    static const std::set<std::string> enums={"UnityEngine.CameraClearFlags","UnityEngine.DepthTextureMode","UnityEngine.FilterMode",
        "UnityEngine.HideFlags","UnityEngine.RenderTextureFormat","UnityEngine.RenderTextureReadWrite","UnityEngine.RenderingPath",
        "UnityEngine.TextureFormat","UnityEngine.TextureWrapMode","UnityEngine.Rendering.BuiltinRenderTextureType",
        "UnityEngine.Rendering.CameraEvent","UnityEngine.Rendering.GraphicsDeviceType","LLAS.DM.Dbapi.SceneId"};
    auto at=values.find(type);
    return at!=values.end()?at->second:enums.count(type)?'i':'p';
}
std::string expected_signature(const Binding &b) {
    std::string s(1,kind_of(b.result)),part;
    if(!b.is_static)s+='p';
    std::stringstream types(b.parameters);
    while(std::getline(types,part,','))s+=kind_of(part);
    return s+'p';   // the unused MethodInfo
}
std::string key(const Binding &b) { return std::string(b.owner->type.name)+"."+b.name+"("+b.parameters+")"; }

const void *throw_receiver; // restrict the next exception to this instance when set
const char *throw_in;       // the next call of this method raises a managed exception
size_t broken=SIZE_MAX;     // every call of this binding does
bool probing;
std::string probed;
void dispatch(const std::string &signature,void *const *slots,int count,void *out) {
    const size_t index=binding_at(current);
    const Binding &b=table::bindings[index];
    if(probing) { probed=signature;return; }
    static std::vector<const unity::Handler *> found(calls_size);
    if(!found[index]) {
        if(signature!=expected_signature(b))unity::stop("wrong signature",key(b)+" "+signature);
        auto at=unity::handlers().find(key(b));
        static const unity::Handler link{false,unity::link};
        found[index]=at!=unity::handlers().end()?&at->second:!strncmp(b.owner->type.name,"LLAS.",5)?&link:nullptr;
        if(!found[index])unity::stop("no handler for",key(b));
    }
    CHECK(!*static_cast<void *const *>(slots[count-1]));
    auto &w=*unity::world;
    w.calls.resize(calls_size);++w.calls[index];
    if(w.tracing)w.trail.push_back(key(b));
    w.writes+=found[index]->writes;
    void *receiver=b.is_static?nullptr:*static_cast<void *const *>(slots[0]);
    if(throw_in && (!throw_receiver || throw_receiver==receiver) && !strcmp(throw_in,b.name)) {
        throw_receiver=nullptr;throw_in=nullptr;throw unity::ManagedException{};
    }
    if(index==broken) { w.faults=true;throw unity::ManagedException{}; }
    unity::Call call{b.owner->type.name,b.name,receiver,slots+!b.is_static,out};
    try { found[index]->run(call); }
    catch(unity::ManagedException &) { ++w.exceptions;if(!w.faults)fprintf(stderr,"exception in %s\n",key(b).c_str());throw; }
}

// ---- a live scene ----------------------------------------------------------
size_t offset(const char *owner,const char *name) {
    for(auto &f:table::fields)if(!strcmp(f.owner->type.name,owner) && !strcmp(f.name,name))return f.offset;
    unity::stop("no field",name);
}
using unity::Game;
struct Performer { unity::GameObject *model;Game *member;std::map<std::string,unity::Transform *> bones;std::vector<unity::Renderer *> feet; };
struct Stage {
    unity::GameObject *body=nullptr;
    Game *pathVO=nullptr;
    Game *live,*manager,*cameras,*core,*stages,*stage,*model,*music,*state,*mv;
    unity::Camera *camera;unity::Player *clock;
    unity::CommandBuffer *stock;
    unity::Texture *before,*after,*depth;
    std::vector<Performer> performers;
    int32_t width,height;
};
Game *game(const std::string &type,unity::GameObject *go=nullptr) {
    auto *g=unity::world->make<Game>(type,type);
    if(go) { g->go=go;go->components.push_back(g); }
    return g;
}
unity::Texture *target(int w,int h,int format) {
    auto *t=unity::world->make<unity::Texture>("UnityEngine.RenderTexture","game target");
    t->width=w;t->height=h;t->format=format;t->created=true;return t;
}
unity::Material *material(unity::Shader *shader,const std::string &name) {
    auto *m=unity::world->make<unity::Material>("UnityEngine.Material",name);m->shader=shader;return m;
}
unity::Shader *shader(const std::string &name,std::initializer_list<const char *> properties,std::initializer_list<const char *> passes={""}) {
    auto *s=unity::world->make<unity::Shader>("UnityEngine.Shader",name);
    for(auto *p:properties)s->properties.insert(p);
    for(auto *p:passes)s->passes.push_back(p);
    return unity::world->shaders[name]=s;
}
std::vector<std::string> split(const std::string &line,char by) {
    std::vector<std::string> out;size_t at=0;
    for(size_t next;(next=line.find(by,at))!=std::string::npos;at=next+1)out.push_back(line.substr(at,next-at));
    out.push_back(line.substr(at));return out;
}
std::vector<float> floats(const std::string &text) {
    std::vector<float> out;const char *p=text.c_str();char *end;
    for(float v=strtof(p,&end);end!=p;v=strtof(p,&end)) { out.push_back(v);p=end; }
    return out;
}
// The text of stage_dump.py. An empty path gives a stock stage without any SIFAC part.
unity::GameObject *read_body(const std::string &path) {
    auto &w=*unity::world;
    if(path.empty()) {
        auto *body=w.gameObject("bg0006_01_mdl"),*ground=w.gameObject("ground",body->transform);
        w.component<unity::Renderer>(ground,"UnityEngine.MeshRenderer")->materials={material(shader("external",{"_MainTex"}),"stock_mt")};
        return body;
    }
    std::ifstream file(path);std::string line;unity::GameObject *body=nullptr;
    std::map<int,unity::Object *> made;
    auto at=[&](const std::string &id) { auto i=made.find(std::stoi(id));return i==made.end()?nullptr:i->second; };
    CHECK(file);
    while(std::getline(file,line)) {
        auto f=split(line,'\t');const int id=std::stoi(f[1]);
        // A shader of the game's own packs is not in the dump. It is assumed to
        // have what its materials store for it.
        if(strchr("TVN",f[0][0])) { auto *s=static_cast<unity::Material *>(made.at(id))->shader;if(s->name=="external")s->properties.insert(f[2]); }
        switch(f[0][0]) {
        case 'S': { auto *s=w.make<unity::Shader>("UnityEngine.Shader",f[2]);s->queue=std::stoi(f[3]);s->passes=split(f[4],';');
            for(auto &p:split(f[5],';'))s->properties.insert(p);
            made[id]=s;break; }
        case 'X': { auto *t=w.make<unity::Texture>("UnityEngine.Texture2D",f[2]);t->width=std::stoi(f[3]);t->height=std::stoi(f[4]);t->created=true;made[id]=t;break; }
        case 'M': { auto *m=material(static_cast<unity::Shader *>(at(f[3])),f[2]);m->queue=std::stoi(f[4]);
            for(auto &k:split(f[5],' '))if(!k.empty())m->keywords.push_back(k);
            made[id]=m;break; }
        case 'T': { auto &v=static_cast<unity::Material *>(made.at(id))->values[f[2]];v.texture=static_cast<unity::Texture *>(at(f[3]));
            v.scale={std::stof(f[4]),std::stof(f[5])};v.offset={std::stof(f[6]),std::stof(f[7])};break; }
        case 'V':static_cast<unity::Material *>(made.at(id))->values[f[2]].v={std::stof(f[3]),std::stof(f[4]),std::stof(f[5]),std::stof(f[6])};break;
        case 'N':static_cast<unity::Material *>(made.at(id))->values[f[2]].f=std::stof(f[3]);break;
        case 'G': { auto *m=w.make<unity::Mesh>("UnityEngine.Mesh",f[2]);m->readable=f[3]=="1";m->data=f[4]=="1";made[id]=m;break; }
        case 'P': { auto v=floats(f[2]);auto &out=static_cast<unity::Mesh *>(made.at(id))->vertices;for(size_t i=0;i+2<v.size();i+=3)out.push_back({v[i],v[i+1],v[i+2]});break; }
        case 'U': { auto v=floats(f[2]);auto &out=static_cast<unity::Mesh *>(made.at(id))->uv;for(size_t i=0;i+1<v.size();i+=2)out.push_back({v[i],v[i+1]});break; }
        case 'C': { auto v=floats(f[2]);auto &out=static_cast<unity::Mesh *>(made.at(id))->colors;for(size_t i=0;i+3<v.size();i+=4)out.push_back({uint8_t(v[i]),uint8_t(v[i+1]),uint8_t(v[i+2]),uint8_t(v[i+3])});break; }
        case 'O': { auto *parent=static_cast<unity::GameObject *>(at(f[2]));auto *go=w.gameObject(f[3],parent?parent->transform:nullptr);
            go->active=f[4]=="1";go->layer=std::stoi(f[5]);auto v=floats(f[6]);CHECK(v.size()==10);
            go->transform->position={v[0],v[1],v[2]};go->transform->rotation={v[3],v[4],v[5],v[6]};go->transform->scale={v[7],v[8],v[9]};
            if(!parent) { CHECK(!body);body=go; }
            made[id]=go;break; }
        case 'R': { auto *r=w.component<unity::Renderer>(static_cast<unity::GameObject *>(made.at(id)),"UnityEngine."+f[2]);r->enabled=f[3]=="1";
            r->mesh=static_cast<unity::Mesh *>(at(f[4]));for(auto &m:split(f[5],' '))if(!m.empty())r->materials.push_back(static_cast<unity::Material *>(at(m)));break; }
        case 'F':w.component<unity::MeshFilter>(static_cast<unity::GameObject *>(made.at(id)),"UnityEngine.MeshFilter")->mesh=static_cast<unity::Mesh *>(at(f[2]));break;
        default:unity::stop("scene line",line);
        }
    }
    CHECK(body);return body;
}
Performer performer(int slot) {
    auto &w=*unity::world;Performer p;
    p.model=w.gameObject("member"+std::to_string(slot));p.model->layer=16;
    auto *at=p.model->transform;
    auto add=[&](unity::Transform *parent,const std::string &name) { return p.bones[name]=w.gameObject(name,parent)->transform; };
    for(const char *name:{"Reference","Move","Hips_Position","Hips","Spine","Spine1","Spine2"})at=add(at,name);
    for(const std::string side:{"Left","Right"}) {
        auto *shoulder=add(at,side+"Shoulder"),*arm=add(shoulder,side+"Arm"),*fore=add(arm,side+"ForeArm"),*hand=add(fore,side+"Hand");
        add(arm,side+"ArmRoll");add(fore,side+"ForeArmRoll");
        for(const char *digit:{"Index","Middle","Ring","Pinky","Thumb"}) { auto *t=hand;for(int k=1;k<4;k++)t=add(t,side+"Hand"+digit+std::to_string(k)); }
    }
    auto *as=w.shaders["AS/Member"];
    if(!as)as=shader("AS/Member",{"_MainTex","_TintColor"},{"MAIN","OUTLINE","DEPTH"});
    auto *skin=material(as,mvglint::heads[0]);skin->keywords={"_RIMLIGHT"};
    auto *eyes=skin->values["_MainTex"].texture=w.make<unity::Texture>("UnityEngine.Texture2D",mvglint::heads[0]);
    eyes->width=eyes->height=1024;eyes->created=true;
    auto draw=[&](const char *name,std::vector<unity::Material *> m) {
        auto *r=w.component<unity::Renderer>(w.gameObject(name,p.model->transform),"UnityEngine.SkinnedMeshRenderer");r->materials=std::move(m);return r; };
    draw("Body",{material(as,"body_mt"),material(as,"hair_mt")});
    auto *face=draw("CombineFace",{skin});
    face->mesh=w.make<unity::Mesh>("UnityEngine.Mesh","face");face->mesh->vertices.resize(12);
    for(const char *n:{"001","005","012","013","014","015","016","017","019"}) {
        unity::Shape s;s.name=std::string("EyeBlendShape.eye_facial_")+n;s.delta[0].resize(12);face->mesh->shapes.push_back(s); }
    auto *body=game("LLAS.Components.Members.BodyPartManager",p.model);
    body->links["get_Animator"]=game("UnityEngine.Animator",p.model);
    auto *shadow=game("LLAS.Components.Members.ShadowComponent",p.model);
    for(const char *name:{"shadowL","shadowR"}) {
        auto *anchor=w.gameObject(name,p.model->transform);
        p.feet.push_back(w.component<unity::Renderer>(w.gameObject("quad",anchor->transform),"UnityEngine.MeshRenderer"));
        unity::field(shadow,offset("LLAS.Components.Members.ShadowComponent",name),static_cast<unity::Object *>(anchor->transform)); }
    p.member=game("LLAS.Scene.Live.Components.LiveCoreMember",p.model);
    p.member->links={{"get_BodyParts",body},{"get_Shadow",shadow}};
    auto *info=game("LLAS.Scene.Live.LiveMemberInfo");
    unity::field(info,offset("LLAS.Scene.Live.LiveMemberInfo","<FormationPosition>k__BackingField"),int32_t(slot));
    unity::field(p.member,offset("LLAS.Scene.Live.Components.LiveCoreMember","memberInfo"),static_cast<unity::Object *>(info));
    return p;
}
Stage build(const std::string &scene,int32_t song,const std::string &path,int formation,int width,int height) {
    using namespace unity;
    auto &w=*world;Stage s;s.width=width;s.height=height;
    auto component=[&](const char *type) { return game(std::string("LLAS.Scene.Live.")+type,w.gameObject(type)); };
    auto link=[&](void *object,const char *owner,const char *name,Object *value) { field(object,offset(owner,name),value); };
    s.live=component("LiveDirector");s.manager=component("Components.LiveCoreMemberManager");
    s.cameras=component("Components.LiveCoreCameraManager");s.core=component("Components.LiveCoreCamera");
    s.stages=component("Components.LiveCoreStageManager");s.stage=component("Components.LiveCoreStage");s.music=component("Components.LiveMusicMachine");
    s.clock=w.component<Player>(s.live->go,"UnityEngine.Playables.PlayableDirector");
    s.live->links={{"get_CameraManager",s.cameras},{"get_MemberManager",s.manager},{"get_MusicMachine",s.music},{"get_StageManager",s.stages},{"get_TimelineDirector",s.clock}};
    field(s.live,offset("LLAS.Scene.Live.LiveDirectorBase","isInitialized"),uint8_t(1));
    field(s.music,offset("LLAS.Scene.Live.Components.LiveMusicMachine","<MusicLength>k__BackingField"),int32_t(120000));
    s.body=read_body(scene);
    s.model=game("LLAS.Scene.Live.Components.LiveCoreStageModel",s.body);
    s.stages->links["get_MainStage"]=s.stage;s.stage->links["get_StageModel"]=s.model;
    // Cameras: the main one, and a split effect whose four cameras are off.
    s.camera=w.component<Camera>(s.core->go,"UnityEngine.Camera");s.camera->width=width;s.camera->height=height;
    s.core->go->transform->position={0,1.2f,-9};
    s.core->links["get_Camera"]=s.camera;s.cameras->links["get_MainCamera"]=s.core;
    s.stock=w.make<CommandBuffer>("UnityEngine.Rendering.CommandBuffer","stock");field(s.stock,16,uintptr_t(0x99));
    s.camera->buffers[20]={s.stock};
    auto *list=game("System.Collections.Generic.List`1[UnityEngine.Rendering.CommandBuffer]");
    field(list,table::list_items_offset,w.array("UnityEngine.Rendering.CommandBuffer",1,&s.stock,true));field(list,table::list_size_offset,int32_t(1));
    link(s.core,"LLAS.Scene.Live.Components.LiveCoreCamera","commandBuffers",list);
    link(s.core,"LLAS.Scene.Live.Components.LiveCoreCamera","liveQualitySetting",game("LLAS.DM.ValueObject.LiveQualitySettingVO"));
    auto *effect=component("Components.LiveSplitScreenEffect");Object *views[4];
    for(auto &v:views) { auto *c=w.component<Camera>(w.gameObject("split"),"UnityEngine.Camera");c->enabled=false;v=c; }
    field(effect,offset("LLAS.Scene.Live.Components.LiveSplitScreenEffect","cameras"),w.array("UnityEngine.Camera",4,views,true));
    link(effect,"LLAS.Scene.Live.Components.LiveSplitScreenEffect","mainCamera",s.core);
    link(s.cameras,"LLAS.Scene.Live.Components.LiveCoreCameraManager","<SplitScreenEffect>k__BackingField",effect);
    s.before=target(width,height,22);s.after=target(width,height,0);s.depth=target(width,height,1);
    link(s.cameras,"LLAS.Scene.Live.Components.LiveCoreCameraManager","beforePostprocessingBuffer",s.before);
    link(s.cameras,"LLAS.Scene.Live.Components.LiveCoreCameraManager","afterPostprocessingBuffer",s.after);
    w.globals[w.property("_CameraDepthTexture")]=s.depth;
    // What was chosen: song, stage model and scene.
    s.state=game("DotUnder.StateObject");s.mv=game("DotUnder.Structure.LiveMv");
    link(s.state,"DotUnder.StateObject","<LiveMv>k__BackingField",s.mv);
    field(s.mv,offset("DotUnder.Structure.LiveMv","<LiveMasterId>k__BackingField"),song);
    w.state=s.state;
    auto *asset=game("LLAS.DM.ValueObject.Live3DAssetVO"),*chosen=game("LLAS.DM.ValueObject.LiveStage3DAssetVO"),*pack=game("LLAS.DM.ValueObject.StageModelPathVO");
    link(s.live,"LLAS.Scene.Live.LiveDirector","asset",asset);
    link(asset,"LLAS.DM.ValueObject.Live3DAssetVO","<MainStage>k__BackingField",chosen);
    link(chosen,"LLAS.DM.ValueObject.LiveStage3DAssetVO","<ModelAsset>k__BackingField",pack);
    field(chosen,offset("LLAS.DM.ValueObject.LiveStage3DAssetVO","<SceneName>k__BackingField"),w.string("bg0006_01_s1",true));
    s.pathVO=pack;
    field(pack,offset("LLAS.DM.ValueObject.StageModelPathVO","<Pavement>k__BackingField"),w.string(path,true));
    for(int i=1;i<=formation;i++) {
        s.performers.push_back(performer(i));
        char name[8];snprintf(name,sizeof(name),"%02d",i);s.manager->links[name]=s.performers.back().member; }
    return s;
}
Stage open(const std::string &scene,int32_t song,const std::string &path,int formation=9,int width=1280,int height=720) {
    if(!unity::world) { unity::world=new unity::World;unity::world->auxiliary=[] {return drawing(nullptr);};unity::world->device=SIFAC_DEVICE; }
    Stage s=build(scene,song,path,formation,width,height);
    // observe() of the .mm
    if(director!=s.live) { forget("director-replaced");release(&observed_director_root);observed_director_root=root(s.live); }
    director=s.live;members=s.manager;camera_manager=s.cameras;internal_targets[0]=s.before;internal_targets[1]=s.after;
    return s;
}
void render(Stage &s) {
    for(int event:{16,17,20})for(auto *b:s.camera->buffers[event])unity::world->run(*b);
    unity::world->active=nullptr;
    // Every material a visible renderer shows must still exist. Without the calls
    // that read and write a renderer's list nobody could put one back.
    if(broken<calls_size && strstr(table::bindings[broken].name,"_sharedMaterials"))return;
    std::vector<unity::Object *> all;unity::gather(*s.body,"UnityEngine.Renderer",false,all);
    for(auto *o:all) { auto *r=static_cast<unity::Renderer *>(o);
        if(r->enabled)for(auto *m:r->materials)if(!m || !m->alive || !m->shader)unity::stop("a visible renderer lost its material:",r->go->name); }
}
std::function<void(double)> animate;     // the game's own Timeline, between Update and LateUpdate
void play(Stage &s,double seconds) {
    sifacRender::time();
    sifacRender::live(s.live);
    s.clock->time=seconds;
    if(animate)animate(seconds);
    sifacRender::late(s.manager);
    render(s);
    unity::world->endFrame();wall+=1./60;
}
struct Export { unity::Texture *target;uint64_t frames=0;bool prepared=false; };
Export begin(Stage &s,uint32_t fps,bool best=false) {
    config={uint32_t(s.width),uint32_t(s.height),fps,best};simulation_hz=fps<60?60:fps;tick=0;
    offline(true);
    active=true;s.clock->time=0;
    Export x{target(s.width,s.height,0)};rt=x.target;
    x.prepared=prepare(rt,s.width,s.height);
    unity::world->endFrame();
    return x;
}
void *frame(Stage &s,Export &x,uint64_t at,bool capture=true) {
    step();sifacRender::time();
    tick=at;advancing=true;awaiting_capture=capture;s.clock->time=double(at)/simulation_hz;
    if(animate)animate(s.clock->time);
    sifacRender::late(s.manager);
    void *image=x.target;
    if(capture) { render(s);image=compose(x.target,true);++x.frames; }
    advancing=awaiting_capture=false;
    unity::world->endFrame();wall+=1./60;
    return image;
}
void finish(Stage &) { active=false;offline(false);unity::world->endFrame(); }
void close(Stage &s) {     // the song ends: Unity destroys the scene, then a stock director appears
    std::vector<unity::GameObject *> gone={s.live->go,s.body,s.core->go};
    for(auto &p:s.performers)gone.push_back(p.model);
    for(auto *go:gone)unity::destroy(go);
    unity::world->endFrame();
    sifacRender::time();
    unity::world->endFrame();
}
size_t logged(int level,const char *text="") {
    return size_t(std::count_if(lines.begin(),lines.end(),[&](auto &l) { return l.first==level && l.second.find(text)!=std::string::npos; }));
}
// Everything the renderer made is gone again.
void check_clean() {
    for(auto *o:unity::world->objects)if(o->ours && o->alive) {
        if(unity::is(o,"UnityEngine.Rendering.CommandBuffer") && static_cast<unity::CommandBuffer *>(o)->disposed)continue;
        if(!unity::is(o,"UnityEngine.Object") && !unity::is(o,"UnityEngine.Rendering.CommandBuffer"))continue;
        unity::stop("left behind:",o->type->name+" "+o->name);
    }
}
// Every stage value the renderer may touch, to compare before and after.
std::string snapshot(Stage &s) {
    std::vector<unity::Object *> all;std::ostringstream out;
    unity::gather(*s.body,"UnityEngine.Component",true,all);
    for(auto &p:s.performers)unity::gather(*p.model,"UnityEngine.Component",true,all);
    for(auto *o:all) {
        // The jet and crowd nodes exist only for this renderer and are hidden again.
        // D88 leaves their last size or place, which it always writes and never reads.
        const std::string name=unity::is(o,"UnityEngine.Transform")?static_cast<unity::Transform *>(o)->go->name:"";
        if(!name.empty() && name.compare(0,12,"ElichikaFx6_")!=0 && name.compare(0,15,"ElichikaCrowd7_")!=0) { auto &t=*static_cast<unity::Transform *>(o);
            out<<t.go->name<<" "<<t.position.x+0.f<<" "<<t.position.y+0.f<<" "<<t.position.z+0.f<<" "<<t.rotation.x<<" "<<t.rotation.y<<" "<<t.rotation.z<<" "<<t.rotation.w<<" "<<t.scale.x<<" "<<t.scale.y<<" "<<t.scale.z<<"\n"; }
        if(unity::is(o,"UnityEngine.Renderer")) { auto &r=*static_cast<unity::Renderer *>(o);
            out<<r.go->name<<" "<<r.enabled<<" "<<r.mesh;
            for(auto *m:r.materials) { out<<" "<<m<<" "<<m->name<<" "<<m->shader->name<<" "<<(m->queue<0?m->shader->queue:m->queue);for(auto &k:m->keywords)out<<" "<<k; }
            out<<"\n"; }
    }
    return out.str();
}

// ---- tests -----------------------------------------------------------------
void test_bindings() {
    // The generated casts and the metadata types agree, argument by argument.
    char room[256]{};void *args[8];for(auto &a:args)a=room;
    probing=true;
    for(auto &b:table::bindings) {
        char out[256];b.call(room,args,out);
        if(probed!=expected_signature(b))unity::stop("wrong signature",key(b)+": "+probed+" for "+expected_signature(b));
        CHECK(b.reference==(kind_of(b.result)=='p') && (b.reference?b.size==8:true));
    }
    probing=false;
    unity::world=new unity::World;
    spoil_code=true;CHECK(!bind_runtime());           // other code at one address: nothing is used
    CHECK(logged(ANDROID_LOG_ERROR,"is not the pinned code")==1);
    printf("%zu thunks match their metadata\n",calls_size);
}
// Exercise the real mesh scheduler and pinned call wrappers with synthetic
// wink deltas and the nine simultaneous cues in the shipped timeline.
void test_face_preparation() {
    namespace bp=brow_playback;
    for(const auto &lane:mvbrow::lanes) {
        CHECK(lane.first>=0 && lane.count>0 && lane.first+lane.count<=2337);
        for(int i=1;i<lane.count;i++)CHECK(mvbrow::cues[lane.first+i-1].start<=mvbrow::cues[lane.first+i].start);
    }
    auto stage=open("",93450,test_input::st003);
    CHECK(usable() && bp::bind());
    auto &session=member_lighting::session;
    CHECK(session.owner.retain(director));
    session.status=member_lighting::Status::ready;
    auto &world=*unity::world;
    unity::Renderer *draw[9]{};
    unity::Mesh *stock[9]{};
    for(int j=0;j<9;j++) {
        auto *model=stage.performers[j].model;
        CHECK(session.models[j].retain(model));
        std::vector<unity::Object *> parts;
        unity::gather(*model,"UnityEngine.SkinnedMeshRenderer",true,parts);
        for(auto *obj:parts) {
            auto *r=static_cast<unity::Renderer *>(obj);
            if(r->mesh)draw[j]=r;
        }
        CHECK(draw[j]);
        auto *mesh=stock[j]=draw[j]->mesh;
        CHECK(mesh->shapes.size()==9);
        mesh->vertices.resize(64);
        for(auto &shape:mesh->shapes)shape.delta[0].resize(64);
        for(int i=0;i<64;i++) {
            mesh->vertices[i].x=i<32?.02f:-.02f;
            mesh->shapes[0].delta[0][i].y=.004f;
        }
        draw[j]->weights[2]=float(50+j);
        draw[j]->weights[3]=float(10+j);
    }
    auto held=[&]{return world.rooted();};
    auto count=[&](const char *name){
        uint64_t n=0;
        for(size_t i=0;i<world.calls.size();i++)if(!strcmp(table::bindings[i].name,name))n+=world.calls[i];
        return n;
    };
    const auto roots=held();
    auto reset=[&]{
        bp::clear();world.endFrame();
        for(int j=0;j<9;j++) {
            CHECK(draw[j]->mesh==stock[j] && draw[j]->weights[2]==50+j && draw[j]->weights[3]==10+j);
            CHECK(stock[j]->shapes.size()==9);
        }
        CHECK(held()==roots);
        check_clean();
    };
    auto step=[&](double seconds){
        bp::apply(93450,seconds);
        world.endFrame();
    };
    auto prepare=[&](int frames){
        for(int i=0;i<frames;i++) {
            const auto start=count("AddBlendShapeFrame");
            const auto before=count("set_sharedMesh");
            const double t=70.63+i/120.;
            step(t);
            const auto end=count("AddBlendShapeFrame");
            step(t); // repeated callbacks for one timestamp cannot advance a draft
            CHECK(end-start<=1 && count("AddBlendShapeFrame")==end);
            CHECK(count("set_sharedMesh")==before);
            for(int j=0;j<9;j++)CHECK(draw[j]->mesh==stock[j] && draw[j]->weights[2]==50+j);
        }
    };
    auto cue=[&] {
        const auto start=count("AddBlendShapeFrame");
        step(71.2);
        for(int j=0;j<9;j++) {
            auto *mesh=draw[j]->mesh;
            const int base=int(stock[j]->shapes.size());
            CHECK(mesh!=stock[j] && mesh->shapes.size()==size_t(base+2));
            CHECK(draw[j]->weights[base]==50+j && draw[j]->weights[base+1]==0 && draw[j]->weights[3]==10+j);
            for(int side=0;side<2;side++)for(int i=0;i<64;i++)
                CHECK(mesh->shapes[base+side].delta[0][i].y==(i/32==side?.004f:0.f));
        }
        return count("AddBlendShapeFrame")-start;
    };
    const auto cold=cue();CHECK(cold==18);reset();
    prepare(64);
    const auto warmed=cue();CHECK(warmed==0);reset();
    // Interrupt every step of the first two faces, both before and after a cue.
    for(int n=1;n<=12;n++) {
        prepare(n);reset();
        prepare(n);cue();reset();
    }
    prepare(64);
    step(70.625); // backward seek
    CHECK(cue()==18);reset();
    prepare(64);
    step(599.0); // skip the remaining cues entirely
    CHECK(held()==roots);reset();
    prepare(64);
    bp::apply(10001,71.1);
    CHECK(held()==roots && cue()==18);reset();
    prepare(64);
    session.models[0].reset();
    step(71.18);
    CHECK(session.models[0].retain(stage.performers[0].model));
    CHECK(cue()==2);reset();
    prepare(64);
    auto *old=stock[0];
    auto *replacement=world.make<unity::Mesh>("UnityEngine.Mesh","replacement");
    replacement->vertices=old->vertices;replacement->shapes=old->shapes;
    stock[0]=draw[0]->mesh=replacement;
    CHECK(cue()==2);reset();
    prepare(64);
    stock[1]->shapes.push_back(unity::Shape{"later",100,{}});
    CHECK(cue()==2);
    bp::clear();stock[1]->shapes.pop_back();
    reset();
    prepare(64);
    active=true;offline(true);
    CHECK(held()==roots);
    prepare(64);CHECK(cue()==18);
    active=false;offline(false);reset();
    for(auto *failure:{"get_vertices","GetBlendShapeFrameVertices","Instantiate","AddBlendShapeFrame"}) {
        throw_in=failure;prepare(64);CHECK(!throw_in);
        CHECK(cue()==2);reset();
    }
    printf("PASS region %u: nine simultaneous winks, additions at cue %llu -> %llu, seek, mesh change, MP4, faults, weights and handles restored\n",
        game_region,(unsigned long long)cold,(unsigned long long)warmed);
}

void test_stock_projection() {
    auto s=open("",10001,"abc",3);
    play(s,0);
    auto &w=*unity::world;
    namespace shadow=performer_shadow;
    CHECK(!shadow::cache.visible && s.performers[0].feet[0]->enabled);
    auto *floor=unity::shadowPrefab=w.gameObject("projection",nullptr);
    auto *marker=w.gameObject("ElichikaMemberShadow",floor->transform);
    auto *markerDraw=w.component<unity::Renderer>(marker,"UnityEngine.MeshRenderer");
    markerDraw->enabled=false;
    auto *cast=material(shader("Hidden/Elichika/MemberShadow/Cast",{}),"cast");
    auto *receive=material(shader("Hidden/Elichika/MemberShadow/Receive",{"_MainTex","_TintColor"}),"receive");
    markerDraw->materials={cast,receive};
    w.component<unity::Renderer>(floor,"UnityEngine.MeshRenderer")->materials={receive};
    stockShadowMode.fetch_or(1u);
    for(int i=0;i<30;i++)play(s,(i+1)/60.);
    CHECK(shadow::stock::bank.phase==3);
    CHECK(shadow::cache.visible && shadow::stock::usingRig);
    CHECK(!shadow::stock::enabled(93510));
    CHECK(!s.performers[0].feet[0]->enabled && !s.performers[2].feet[1]->enabled);
    CHECK(shadow::stock::cast.count==9);
    auto *mat=static_cast<unity::Material *>(shadow::stock::cast.materials[0].get());
    CHECK(mat->casterTag=="Member" && mat->shader->name=="AS/Member");
    auto *hand=w.gameObject("umbrella",s.performers[0].model->transform);
    game("LLAS.Scene.Live.Components.LiveMemberPropUmbrella",hand);
    auto *held=w.component<unity::Renderer>(hand,"UnityEngine.SkinnedMeshRenderer");
    auto *prop=material(shader("AS/MemberProp",{}),"held");
    auto *grip=material(shader("AS/PropOpaque",{}),"handle");
    auto *custom=material(shader("Elichika/MemberProp/custom",{}),"edited");
    auto *foreign=material(grip->shader,"keep");foreign->casterTag="Other";
    held->materials={prop,grip,custom,foreign};
    auto *stand=w.gameObject("moving stand",s.stage->go->transform);
    game("LLAS.Scene.Live.Components.LivePropBasic",stand);
    auto *mesh=w.component<unity::Renderer>(stand,"UnityEngine.MeshRenderer");
    auto *stageMat=material(shader("AS/Rimlight/Opaque",{}),"stand");
    auto *fx=material(grip->shader,"glow");fx->queue=3000;
    auto *wall=material(stageMat->shader,"wall");
    w.component<unity::Renderer>(s.stage->go,"UnityEngine.MeshRenderer")->materials={wall};
    mesh->materials={stageMat,fx};
    auto visible=[](unity::Renderer *d){
        return d->enabled && unity::activeInHierarchy(d->go) && d->materials.at(0)->casterTag=="Member";};
    play(s,.52);
    CHECK(visible(held) && visible(mesh) && grip->casterTag=="Member" && custom->casterTag=="Member");
    CHECK(foreign->casterTag=="Other" && fx->casterTag.empty() && wall->casterTag.empty());
    auto *swap=material(stageMat->shader,"swap");
    mesh->materials[0]=swap;
    held->enabled=false;stand->active=false;play(s,.53);
    CHECK(!visible(held) && !visible(mesh) && stageMat->casterTag.empty());
    held->enabled=true;stand->active=true;play(s,.54);
    CHECK(visible(held)&&visible(mesh));
    auto x=begin(s,60);CHECK(x.prepared);
    for(int i=0;i<10;i++){
        stand->transform->position.x=float(i);
        held->enabled=i%2==0;stand->active=i%3!=0;
        mesh->materials[0]=i<4?swap:stageMat;
        CHECK(frame(s,x,i)==x.target);CHECK(shadow::cache.visible);
        CHECK(visible(held)==(i%2==0) && visible(mesh)==(i%3!=0));
        CHECK(stand->transform->position.x==float(i));
        CHECK((i<4?stageMat:swap)->casterTag.empty());
    }
    finish(s);
    stockShadowMode.fetch_and(~1u);
    play(s,1);
    CHECK(!shadow::cache.visible && s.performers[0].feet[0]->enabled && mat->casterTag.empty());
    CHECK(!shadow::stock::cast.rig.get());
    CHECK(prop->casterTag.empty()&&grip->casterTag.empty()&&custom->casterTag.empty()&&stageMat->casterTag.empty());
    CHECK(foreign->casterTag=="Other");
    close(s);
    printf("PASS regular MV, three members, MP4, SIFAC exclusion, cleanup\n");
}

void test_rules() {
    // A stock song on a stock stage: the renderer looks, and changes nothing.
    auto s=open("",10001,"abc");
    std::string before=snapshot(s);
    for(int i=0;i<90;i++)play(s,i/60.);
    unity::world->writes=0;
    for(int i=90;i<300;i++)play(s,i/60.);
    CHECK(unity::world->writes==0 && lines.empty() && snapshot(s)==before);
    CHECK(!describe().bound && describe().parts.empty());
    auto x=begin(s,30);
    CHECK(x.prepared);
    for(uint64_t t=0;t<40;t++)CHECK(frame(s,x,t)==x.target);
    finish(s);
    CHECK(describe().mp4.empty());
    CHECK(lines.empty() && unity::world->writes==0 && snapshot(s)==before && unity::world->exceptions==0);
    // The generated tables hold the SIFAC songs; one of them on a stage without
    // any SIFAC part must stop once and leave the picture alone.
    test_input::reference(runtime);
    close(s);
    s=open("",93220,test_input::st003);before=snapshot(s);
    for(int i=0;i<120;i++)play(s,i/60.);
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==1 && snapshot(s)==before);
    CHECK(!describe().bound && describe().parts.empty() && !describe().problem.rfind("SIFAC D8 0220/st003 connect",0));
    x=begin(s,60);
    for(uint64_t t=0;t<30;t++)CHECK(frame(s,x,t)==x.target);
    finish(s);
    CHECK(logged(ANDROID_LOG_ERROR,"MP4 setup SIFAC D8 0220/st003 connect")==1);
    CHECK(logged(ANDROID_LOG_ERROR,"the original stage continues")==1);
    CHECK(!describe().mp4.rfind("MP4 setup SIFAC D8 0220/st003 connect",0)); // the finished MP4 has no SIFAC stage
    CHECK(!describe().bound && !describe().problem.rfind("SIFAC D8 0220/st003 connect",0));
    CHECK(snapshot(s)==before && unity::world->exceptions==0);
    // MP4 setup retries the initial rejection exactly once.
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==2);
    // Same retained stage body and live ID, different model path. With no
    // real body, the new attempt must fail once and name the right stage.
    field(s.pathVO,offset("LLAS.DM.ValueObject.StageModelPathVO","<Pavement>k__BackingField"),
          unity::world->string(test_input::st011,true));
    ++sifacCues::modelRevision;
    for(int i=0;i<120;i++)play(s,i/60.);
    CHECK(!describe().bound && !describe().problem.rfind("SIFAC D8 0220/st011 connect",0));
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==3);
    CHECK(snapshot(s)==before && unity::world->exceptions==0);
    // The standalone downloader or the integrated server repaired files,
    // leaving the folder, scene, stage body and model path unchanged.
    CHECK(independent::sf59::bank.phase==bank_missing);
    const auto warnings=logged(ANDROID_LOG_WARN,"sf59-ios.unity");
    ++sifacCues::folderStamp;
    const auto reads=sifacCues::stampReads;
    for(int i=0;i<150;i++)play(s,3+i/60.);
    CHECK(sifacCues::stampReads>reads && sifacCues::stampReads<=reads+3);
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==4);
    CHECK(logged(ANDROID_LOG_WARN,"sf59-ios.unity")==warnings+1);
    CHECK(snapshot(s)==before && unity::world->exceptions==0);
    // A repair during MP4 must wait until normal playback resumes.
    x=begin(s,60);
    ++sifacCues::folderStamp;
    const auto attempts=logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220");
    const auto misses=logged(ANDROID_LOG_WARN,"sf59-ios.unity");
    const auto exportReads=sifacCues::stampReads;
    for(uint64_t t=0;t<130;t++)CHECK(frame(s,x,t)==x.target);
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==attempts);
    CHECK(logged(ANDROID_LOG_WARN,"sf59-ios.unity")==misses);
    CHECK(sifacCues::stampReads==exportReads);
    finish(s);
    for(int i=0;i<150;i++)play(s,6+i/60.);
    CHECK(logged(ANDROID_LOG_ERROR,"Independent stage binding failed for live 93220")==attempts+1);
    CHECK(logged(ANDROID_LOG_WARN,"sf59-ios.unity")==misses+1);
    CHECK(snapshot(s)==before && unity::world->exceptions==0);
    close(s);check_clean();
    // An exception from the game ends one call, one from our side the renderer.
    s=open("",10001,"abc");play(s,0);
    throw_in="get_StageManager";play(s,.1);play(s,.2);
    CHECK(logged(ANDROID_LOG_ERROR,"get_StageManager: managed exception")==1 && !failed_runtime);
    guarded("late",[] { throw 1; });
    CHECK(failed_runtime && logged(ANDROID_LOG_ERROR,"renderer off: exception in late")==1);
    CHECK(!describe().bound && describe().problem=="renderer off" && describe().mp4=="renderer off");
    unity::world->calls.assign(calls_size,0);const size_t said=lines.size();
    for(int i=0;i<10;i++)play(s,i);
    x=begin(s,60);CHECK(frame(s,x,0)==x.target);finish(s);
    for(auto n:unity::world->calls)CHECK(!n);
    CHECK(lines.size()==said);
    printf("stock songs stay untouched, failures end in the stock picture\n");
}

// Whatever one game call does wrong, the picture and the song continue. Every
// fault gets its own process: the renderer remembers what it gave up on.
struct Fault { size_t lines,calls;bool finished;char last[160]; };
void fault(const std::string &path,int song,const std::string &label,size_t which,int from,Fault &out) {
    auto s=open(path,93000+song,label);
    for(int n=0;n<66;n++) { auto *p=shader("Hidden/Elichika/SF59/"+std::to_string(n),{});p->any=true;unity::world->bank.push_back(p); }
    unity::world->calls.assign(calls_size,0);
    int at=0;
    auto on=[&](int frames) { for(int k=0;k<frames;k++,at++) { if(at==from)broken=which;play(s,40+at/60.); } };
    on(60);
    auto x=begin(s,60);
    for(uint64_t k=0;k<30;k++) {
        auto *image=static_cast<unity::Texture *>(frame(s,x,k));
        if(!image || !image->alive || image->width!=s.width)unity::stop("no picture after a fault in",key(table::bindings[which]));
    }
    finish(s);on(20);
    out.lines=lines.size();out.calls=unity::world->calls[which];
    if(!lines.empty())snprintf(out.last,sizeof(out.last),"%s",lines.back().second.c_str());
    close(s);                 // and the next song still opens
    s=open("",10001,"abc");
    for(int k=0;k<5;k++)play(s,k/60.);
    out.finished=true;
}
void test_faults(const std::string &path,int song) {
    std::string label;const std::string code=path.substr(path.rfind("st"),5);
    { std::ifstream file(runtime+"/client.idx",std::ios::binary);std::string all{std::istreambuf_iterator<char>(file),{}};
      const size_t at=all.find("sfbody_"+code+"_");CHECK(at!=std::string::npos);label=all.c_str()+at; }
    auto *out=static_cast<Fault *>(mmap(nullptr,sizeof(Fault),PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANONYMOUS,-1,0));
    CHECK(out!=MAP_FAILED);
    size_t used=0,most=0,bad=0;std::string worst;
    for(size_t i=0;i<calls_size;i++)for(int from:{0,20}) {
        *out={};
        const pid_t child=fork();CHECK(child>=0);
        if(!child) { fault(path,song,label,i,from,*out);_exit(0); }
        int status=0;CHECK(waitpid(child,&status,0)==child);
        if(status || !out->finished) { ++bad;printf("fault in %s from frame %d: status %d\n",key(table::bindings[i]).c_str(),from,status); }
        used+=from && out->calls;
        if(getenv("SIFAC_RENDER_LOG"))printf("%s from %d: %zu calls, %zu lines, %s\n",key(table::bindings[i]).c_str(),from,out->calls,out->lines,out->last);
        if(out->lines>most) { most=out->lines;worst=key(table::bindings[i]); }
    }
    printf("%zu of %zu calls failed in turn, %zu without a picture; at most %zu log lines (%s)\n",used,calls_size,bad,most,worst.c_str());
    CHECK(!bad && used>100);
}

// ---- a real body -----------------------------------------------------------
struct Arms {            // the two or more arms of a contact window, as the game's motion has them
    struct Pose { unity::Transform *bone;mvcontact::Q base,wanted;bool moved; };
    std::vector<Pose> poses;unsigned moved=0;
    void set(Stage &s,int live,double t) {
        const double at=t*120;poses.clear();
        const int one=mvcontact::scale(1,1,1);CHECK(one>=0);
        const char *names[]={"Shoulder","Arm","ForeArm","Hand","ArmRoll","ForeArmRoll"};
        for(auto &w:mvcontact::windows)if(mvcontact::inside(w,live,at))for(int j=0;j<12;j++) {
            mvcontact::Q base{},delta{};
            if(!mvcontact::sample(w,at,one,one,j,base,delta))unity::stop("contact sample");
            auto *bone=s.performers[size_t(w.slot[j/6]-1)].bones.at(std::string(w.right[j/6]?"Right":"Left")+names[j%6]);
            std::memcpy(static_cast<void *>(&bone->rotation),&base,16);
            const bool move=delta.x!=0 || delta.y!=0 || delta.z!=0;
            poses.push_back({bone,base,move?mvcontact::product(base,delta):base,move});
        }
    }
    void check() {
        for(auto &p:poses) {
            mvcontact::Q now;std::memcpy(static_cast<void *>(&now),&p.bone->rotation,16);
            if(std::fabs(mvcontact::dot(now,p.wanted))<.99999f)unity::stop("a hand did not reach its contact pose:",p.bone->go->name);
            moved+=p.moved;
        }
    }
};
struct Row { uint32_t type,id,size,crc;char key[256]; };
std::vector<Row> installed() {
    std::ifstream file(runtime+"/client.idx",std::ios::binary);uint32_t head[4]{};
    CHECK(file.read(reinterpret_cast<char *>(head),16) && head[1]==sizeof(Row));
    std::vector<Row> rows(head[2]);CHECK(file.read(reinterpret_cast<char *>(rows.data()),long(rows.size()*sizeof(Row))));
    return rows;
}
void test_stage(const std::string &path,int only) {
    const auto rows=installed();const size_t at=path.rfind("st");CHECK(at!=std::string::npos);
    const std::string code=path.substr(at,5);const int stage=std::stoi(code.substr(2));
    std::string label;std::vector<int> songs;
    for(auto &r:rows) {
        if(r.type==2 && !strncmp(r.key,("sfbody_"+code+"_").c_str(),13))label=r.key;
        if(r.type==1 && (r.id>=1000)==(stage>=100))songs.push_back(int(r.id));
    }
    CHECK(!label.empty() && !songs.empty());
    // Without a song: one of this generation, a different one for every stage.
    if(!only) { std::sort(songs.begin(),songs.end());only=songs[size_t(stage)*7%songs.size()]; }
    using namespace independent;
    if(unity::world)unity::stop("one stage per run");
    const int live=93000+only;
    auto s=open(path,live,label,12);
    for(int i=0;i<66;i++) { auto *p=shader("Hidden/Elichika/SF59/"+std::to_string(i),{});p->any=true;unity::world->bank.push_back(p); }
    shader("Unlit/Texture",{"_MainTex"});     // the hand props' material
    const std::string rest=snapshot(s);
    Arms arms;animate=[&](double t) { arms.set(s,live,t); };
    unsigned glints=0,clipped=0,mist=0,fans=0,screens=0,drawn=0;std::set<std::string> focus,lights;
    auto look=[&] {
        arms.check();
        for(auto &p:s.performers) {
            for(auto *c:p.model->transform->children) { auto *r=static_cast<unity::Renderer *>(componentOf(*c->go,unity::world->typeOf(unity::klass("UnityEngine.Renderer"))));
                if(r)for(auto *m:r->materials) { auto v=m->values.find("_SifacGlint");if(v!=m->values.end() && (v->second.v.x!=0 || v->second.v.y!=0 || v->second.v.z!=0 || v->second.v.w!=0))++glints; } } }
        clipped+=s.camera->nearClip==.01f;
        // Soft mist gets the camera of this very frame, and only while it draws.
        bool soft=false;
        for(size_t i=0;i<scene.particles.count;i++)soft|=scene.particles.nodes[i].active && scene.particles.nodes[i].soft;
        for(size_t i=0;i<scene.particles.copies;i++)soft|=scene.particles.tails[i].node.active && scene.particles.tails[i].node.soft;
        auto &on=s.camera->buffers[16],&off=s.camera->buffers[17];
        if(on.size()!=soft || off.size()!=soft)unity::stop("soft mist guard",std::to_string(soft205::guard.failed));
        if(soft) { ++mist;
            CHECK(on[0]->list.size()==1 && off[0]->list.size()==1);
            const auto a=on[0]->list[0].v,b=off[0]->list[0].v;
            CHECK(a.x==s.width && a.y==s.height && a.z==s.camera->nearClip && a.w==s.camera->farClip && b.x==0 && b.y==0 && b.z==0 && b.w==0); }
        for(auto &p:handfan_gl::props)fans+=p.shown;
        for(size_t i=0;i<scene.lighting.count;i++)drawn+=scene.lighting.nodes[i].active;
        for(size_t i=0;i<scene.particles.count;i++)screens+=scene.particles.nodes[i].active;
    };
    // Normal playback: the bank loads, the stage binds, then a few seeks.
    int first=-1;
    for(int i=0;i<180;i++) { play(s,i/60.);look();if(first<0 && scene.stream.bound)first=i; }
    if(scene.rejected || !scene.stream.bound)unity::stop("the stage did not bind:",lines.empty()?"":lines.back().second);
    // The stage waits for a pinned bank and does without a missing one.
    sifac_mobile::Map file;
    const bool pinned=!sifac_bank::open(runtime.c_str(),file);
    CHECK(sf59::bank.phase==(pinned?3:bank_missing) && first>=pinned && first<20 && scene.surface.installed==pinned);
    CHECK(member_lighting::session.status==member_lighting::Status::ready);
    CHECK(performer_shadow::cache.visible);
    CHECK(pauseShadow());
    const auto seen=describe();
    CHECK(seen.tables && seen.bound && seen.problem.empty() && seen.parts.size()>3);
    for(auto &part:seen.parts)CHECK(part.shown<=part.all && part.all);
    for(double t:{61.3,12.1,47.25,83.,20.02,5.})for(int i=0;i<12;i++) {
        play(s,t+i/60.);look();
        auto &post=s.camera->buffers[20];
        CHECK(post.size()==2 && post[0]==s.stock && post[1]==diffusion::session.commands.get());
    }
    CHECK(static_cast<unity::Texture *>(diffusion::session.target[2].get())->last.shader=="Hidden/Elichika/SifacDiffusion/FilterY");
    const auto *screen=&static_cast<unity::Texture *>(diffusion::session.dof.output.get())->last;
    CHECK(!diffusion::session.dof_carrier.get() || (screen->shader=="Hidden/Elichika/SifacDepthOfField/Composite" && screen->values.at("_SifacDofCamera").v.z==1));
    // The whole song as MP4: 60 Hz ticks, every second one captured. D88's own
    // read-only checks compare renderer, material and texture state per frame.
    auto x=begin(s,30);
    CHECK(x.prepared && diffusion::session.commands.get()==nullptr && s.camera->buffers[20].size()==1);
    const unsigned end=unsigned(scene.stream.duration*30);
    for(unsigned f=0;f<end;f++) {
        void *image=frame(s,x,2*f);look();
        CHECK(image==diffusion::export_passes.output.get() && image!=x.target);
        auto &last=static_cast<unity::Texture *>(image)->last;
        CHECK(last.shader=="Hidden/Elichika/SifacDiffusion/Composite" && last.values.at("_SifacBlurred").texture==diffusion::export_passes.target[2].get());
        if(auto *output=diffusion::export_passes.dof.output.get()) {
            CHECK(last.source==output && diffusion::depth_copied);
            auto &blend=static_cast<unity::Texture *>(output)->last;
            CHECK(blend.shader=="Hidden/Elichika/SifacDepthOfField/Composite" && blend.values.at("_SifacDofDepth").texture==diffusion::export_passes.depth_snapshot.get());
            auto n=blend.values.at("_SifacDofNear").v;focus.insert(std::to_string(n.x)+" "+std::to_string(n.y)+" "+std::to_string(n.z));
        }
        bankProof.sample(f,30,unsigned(only),unsigned(trace.stage),scene);
        atlasProof.sample(f,30,unsigned(only),unsigned(trace.stage),scene);
        monitorProof.sample(f,30,unsigned(only),unsigned(trace.stage),scene.monitors);
        fogProof.sample(f,30,unsigned(only),unsigned(trace.stage),scene,0);
        frame(s,x,2*f+1,false);
        if(f%60==0)CHECK(describe().bound && describe().mp4.empty());
    }
    finish(s);
    CHECK(describe().bound && describe().mp4.empty());
    CHECK(!diffusion::export_passes.commands.get() && x.frames==end);
    if(bankProof.bits || atlasProof.bits || monitorProof.bits || fogProof.bits) {
        printf("%s panels %u from %u, atlas %u from %u, monitors %u from %u (edge %u, first film %u), mist %u from %u\n",code.c_str(),bankProof.bits,bankProof.bad,
               atlasProof.bits,atlasProof.firstBad,monitorProof.bits,monitorProof.firstBad,monitorProof.edge,monitorProof.firstFilm,fogProof.bits,fogProof.firstBad);
        unity::stop("D88's own frame check failed");
    }
    int beams=0,usable=0;
    for(size_t i=0;i<scene.lighting.count;i++)usable+=scene.lighting.nodes[i].usable;
    for(size_t i=0;i<scene.beams.count;i++)beams+=scene.beams.entries[i].mesh.handle!=0;
    printf("%s song %04d: %zu screens, %zu lamps, %zu materials, %d/%zu lights, %zu jets, %zu panels, %d beams, %u extra, %u monitors, "
           "%u surfaces/%u shaders; %u frames, %zu focus states, %u contacts, %u glints, %u near, %u mist, %u fans, lights on %u, jets on %u\n",
           code.c_str(),only,size_t(scene.stream.pathCount),size_t(scene.stream.lenses.count),size_t(scene.stream.materials.size),usable,size_t(scene.lighting.count),
           size_t(scene.particles.count),size_t(scene.panels7.count),beams,scene.lanes.count,scene.monitors.count,scene.surface.size,scene.surface.used,
           end,focus.size(),arms.moved,glints,clipped,mist,fans,drawn,screens);
    // The next MP4 loses its stage and then its camera effects. It is finished on
    // the game's own picture, and that can be seen while it runs and afterwards.
    const auto said=lines;
    x=begin(s,30);frame(s,x,0);
    CHECK(x.prepared && describe().bound && describe().mp4.empty());
    trace.at("test");scene.reject();frame(s,x,1);
    CHECK(!describe().bound && describe().mp4.rfind("MP4 SIFAC D8 ",0)==0 && describe().mp4==[&] { frame(s,x,2);return describe().mp4; }());
    diffusion::destroy(diffusion::export_passes.material[0]);
    CHECK(frame(s,x,3)==x.target && describe().mp4.find("; camera effects failed")!=std::string::npos);
    finish(s);
    CHECK(!describe().mp4.empty() && describe().problem.rfind("SIFAC D8 ",0)==0);
    x=begin(s,30);frame(s,x,0);finish(s);
    CHECK(describe().bound && describe().mp4.empty());        // and the one after it is whole again
    lines=said;
    // Back to playback, then the song is closed with the stage still there:
    // every value of the game is what it was.
    animate=nullptr;
    play(s,1);
    CHECK(s.camera->buffers[20].size()==2);
    forget("director-replaced");diffusion::clear_stage();member_lighting::clear();
    unity::world->endFrame();
    CHECK(!describe().bound && describe().parts.empty());   // nothing of SIFAC is left
    CHECK(s.camera->buffers[20].size()==1 && s.camera->nearClip==.3f);
    for(auto &p:s.performers)for(auto &b:p.bones)b.second->rotation={0,0,0,1};
    const std::string after=snapshot(s);
    if(after!=rest) {
        auto a=split(rest,'\n'),b=split(after,'\n');
        for(size_t i=0;i<std::min(a.size(),b.size());i++)if(a[i]!=b[i])unity::stop("not restored:",a[i]+"\n   "+b[i]);
        unity::stop("not restored");
    }
    for(auto &v:unity::world->stray)for(auto &name:v.second)printf("  no property %s on %s\n",name.c_str(),v.first->name.c_str());
    close(s);check_clean();
    for(auto &l:lines)if(l.first!=ANDROID_LOG_INFO)printf("  log %d %s\n",l.first,l.second.c_str());
    CHECK(unity::world->exceptions==0 && !logged(ANDROID_LOG_ERROR));
}
void test_outlines() {
    namespace ml=member_lighting;
    namespace ol=ml::outline;
    auto stage=open("",93450,test_input::st003,2,3840,2160);
    CHECK(usable() && ml::bind() && diffusion::renderer_api() && ol::bind());
    auto &world=*unity::world;
    auto &session=ml::session;
    auto *stock=world.shaders.at("AS/Member");
    auto *lit=shader("Elichika/Member/stage_3450_0123456789abcdef_balanced",
                     {"_MainTex","_TintColor"},{"MAIN","OUTLINE","DEPTH"});
    CHECK(session.owner.retain(director) && session.stage.retain(stage.model) && session.shader.retain(lit));
    auto *body=material(stock,"body"),*shared=material(stock,"shared");
    body->queue=2222;body->keywords={"TEST"};
    CHECK(ml::add(body,stock,0) && ml::add(shared,stock,0) && ml::add(shared,stock,1));
    CHECK(session.count==2 && session.slots[1].owners==3);
    for(int i=0;i<2;i++)CHECK(session.models[i].retain(stage.performers[i].model) && ml::apply(session.slots[i]));
    session.status=ml::Status::ready;
    auto *a=stage.performers[0].bones.at("Hips"),*b=stage.performers[1].bones.at("Hips");
    const auto original=[&] { return !body->values.count(ol::uniform) && !shared->values.count(ol::uniform); };
    const auto thin=[&] { return body->values.at(ol::uniform).v.y; };
    const auto state=[&] { return body->queue==2222 && body->keywords==std::vector<std::string>{"TEST"}; };
    b->position.z=-7;
    ol::View view{};CHECK(ol::view(view));CHECK(ol::demand(0,view)<2160 && ol::demand(1,view)==2160);
    ol::update(false);CHECK(original());
    ol::update(true);
    CHECK(body->values.count(ol::uniform) && !shared->values.count(ol::uniform));
    const float far=thin();
    CHECK(far>0 && far<2160 && state());
    b->position.z=-4;ol::update(true);
    CHECK(shared->values.at(ol::uniform).v.y>far && thin()==far);
    a->position.z=-7;ol::update(true);CHECK(original() && state());
    a->position.z=0;ol::update(true);CHECK(thin()==far);
    stage.camera->ortho=true;ol::update(true);CHECK(original());
    stage.camera->ortho=false;ol::update(true);CHECK(thin()==far);
    auto *effect=load<void *>(stage.cameras,sifacRender::f.camera_split.offset);
    auto *views=load<void *>(effect,sifacRender::f.split_cameras.offset);
    auto *panel=static_cast<unity::Camera *>(element(views,0));
    // An active camera with no completed target must not leave a thinner
    // line behind. An inactive, uninitialised panel does not prevent export.
    panel->enabled=true;ol::update(true);CHECK(original());
    panel->enabled=false;ol::update(true);CHECK(thin()==far);
    unity::Camera *p[4]{};
    for(int i=0;i<4;++i) {
        p[i]=static_cast<unity::Camera *>(element(views,i));
        p[i]->width=3840;p[i]->height=2160;
        p[i]->target=target(3840,2160,0);
        p[i]->go->transform->position={0,1.2f,-9};
    }
    const auto matrices=[&] {
        uint64_t n=0;
        for(size_t i=0;i<world.calls.size();++i)
            if(!strcmp(table::bindings[i].name,"get_localToWorldMatrix"))n+=world.calls[i];
        return n;
    };
    world.split=true;
    for(int mask=0;mask<32;++mask) {
        int eyes=mask&1;
        stage.camera->enabled=eyes!=0;
        for(int i=0;i<4;++i) {
            p[i]->enabled=(mask&(2<<i))!=0;
            eyes+=int(p[i]->enabled);
        }
        const auto start=matrices();
        ol::update(true);
        if(!eyes) { CHECK(original());continue; }
        CHECK(thin()==far && matrices()-start==uint64_t(eyes+2)); // once per camera and member
        CHECK(shared->values.at(ol::uniform).v.y>far && state());
        const auto written=world.writes;
        ol::update(true);
        CHECK(world.writes==written);
    }
    p[3]->go->transform->position.z=-2;
    ol::update(true);CHECK(original() && state()); // close in the last panel
    p[3]->go->transform->position.z=2;
    ol::update(true);CHECK(thin()==far); // the performer is behind this panel
    p[1]->go->transform->position.z=-5;
    ol::update(true);
    const float medium=thin();
    CHECK(medium>far && medium<2160 && !shared->values.count(ol::uniform));
    p[1]->go->transform->position.z=-9;
    p[2]->go->transform->position.z=-2;
    p[2]->height=1080;p[2]->width=1920;
    ol::update(true);CHECK(thin()==1080); // stock in the short panel
    p[2]->enabled=false;
    ol::update(true);CHECK(thin()==far);
    stage.camera->enabled=false;
    p[0]->enabled=p[1]->enabled=false;
    ol::update(true);CHECK(original()); // active view has both members behind it
    panel->enabled=true;ol::update(true);CHECK(thin()==far);
    panel->target->created=false;ol::update(true);CHECK(original());
    panel->target->created=true;ol::update(true);CHECK(thin()==far);
    panel->target->height=720;ol::update(true);CHECK(original());
    panel->target->height=2160;ol::update(true);CHECK(thin()==far);
    p[3]->ortho=true;ol::update(true);CHECK(original());
    p[3]->ortho=false;ol::update(true);CHECK(thin()==far);
    p[3]->go->transform->scale.y=2;ol::update(true);CHECK(original());
    p[3]->go->transform->scale.y=1;ol::update(true);CHECK(thin()==far);
    field(stage.cameras,sifacRender::f.camera_live_blur.offset,uint8_t(1));ol::update(true);CHECK(original());
    field(stage.cameras,sifacRender::f.camera_live_blur.offset,uint8_t(0));ol::update(true);CHECK(thin()==far);
    // Duplicate cameras, a panel aliasing the main camera, stale targets
    // and malformed arrays must all restore the original material.
    unity::field(views,32+3*8,p[0]);ol::update(true);CHECK(original());
    unity::field(views,32+3*8,p[3]);ol::update(true);CHECK(thin()==far);
    unity::field(views,32+3*8,stage.camera);ol::update(true);CHECK(original());
    unity::field(views,32+3*8,p[3]);ol::update(true);CHECK(thin()==far);
    unity::field(views,24,uintptr_t(3));ol::update(true);CHECK(original());
    unity::field(views,24,uintptr_t(4));ol::update(true);CHECK(thin()==far);
    active=true;
    internal_targets[0]=stage.after;ol::update(true);CHECK(original());
    internal_targets[0]=stage.before;ol::update(true);CHECK(thin()==far);
    active=false;offline(false);CHECK(original() && state());
    for(auto *camera:p)camera->enabled=false;
    stage.camera->enabled=true;world.split=false;
    ol::update(true);CHECK(thin()==far);
    printf("PASS all 32 view masks, mixed heights, invalid panels and full-split rollback\n");
    field(stage.cameras,sifacRender::f.camera_skill_pause.offset,uint8_t(1));ol::update(true);CHECK(original());
    field(stage.cameras,sifacRender::f.camera_skill_pause.offset,uint8_t(0));ol::update(true);CHECK(thin()==far);
    stage.camera->enabled=false;ol::update(true);CHECK(original());
    stage.camera->enabled=true;a->position.z=-10;ol::update(true);CHECK(original());
    a->position.z=0;lit->properties.insert(ol::uniform);ol::update(true);CHECK(original());
    lit->properties.erase(ol::uniform);ol::update(true);CHECK(thin()==far);
    offline(false);offline(false);CHECK(original() && state() && body->shader==lit);
    // In playback, the export camera snapshot may be absent or stale.
    // Only the director's current target matters. The preference defaults
    // to off and must not carry over into a standard-quality MP4.
    CHECK(!active && !playback_outlines.load());
    camera_manager=nullptr;internal_targets[0]=nullptr;
    auto tickLive=[&] { sifacRender::late(stage.manager); };
    tickLive();CHECK(original() && !session.resolution.handle);
    playback_outlines=true;
    tickLive();CHECK(thin()==far && state());
    stage.before->created=false;
    tickLive();CHECK(original());
    stage.before->created=true;
    tickLive();CHECK(thin()==far);
    stage.camera->enabled=false;world.split=true;panel->enabled=true;
    tickLive();CHECK(thin()==far);
    panel->go->transform->position.z=-1;
    tickLive();CHECK(original());
    panel->go->transform->position.z=-9;
    tickLive();CHECK(thin()==far);
    panel->enabled=false;world.split=false;stage.camera->enabled=true;
    update_outlines(10001);CHECK(original() && !session.resolution.handle);
    tickLive();CHECK(thin()==far);
    offline(true);CHECK(original() && !session.resolution.handle);
    camera_manager=stage.cameras;internal_targets[0]=stage.before;
    active=true;config.bestQuality=false;
    update_outlines(93450);CHECK(original());
    playback_outlines=false;config.bestQuality=true;
    update_outlines(93450);CHECK(thin()==far);
    camera_manager=nullptr;update_outlines(93450);CHECK(original());
    camera_manager=stage.cameras;update_outlines(93450);CHECK(thin()==far);
    active=false;offline(false);
    tickLive();CHECK(original() && !session.resolution.handle);
    for(int cycle=0;cycle<20;++cycle) {
        playback_outlines=true;
        tickLive();CHECK(thin()==far && session.resolution.handle);
        playback_outlines=false;
        tickLive();CHECK(original() && state() && !session.resolution.handle);
        CHECK(!session.hips[0].handle && !session.hips[1].handle);
        const auto calls=world.calls;
        update_outlines(93450);CHECK(calls==world.calls);
    }
    playback_outlines=true;tickLive();CHECK(thin()==far);
    forget("director-replaced");CHECK(original() && !session.resolution.handle);
    playback_outlines=false;
    printf("PASS live preference, 20 toggles, split, stale targets, standard and best export isolation\n");
    ol::update(true);CHECK(thin()==far);
    CHECK(world.exceptions==0 && !logged(ANDROID_LOG_ERROR));
    // Fail a single Unity call during a transition back to the stock
    // outline. Preserve the exact state from before the shader reset,
    // including material changes made after the lighting session began.
    for(const char *method:{"get_shader","get_shaderKeywords","get_renderQueue",
                             "set_shader","set_renderQueue","set_shaderKeywords"}) {
        body->queue=2456;body->keywords={"NEW"};
        ol::update(true);CHECK(thin()==far);
        const auto errors=logged(ANDROID_LOG_ERROR);
        throw_in=method;
        ol::update(false);
        CHECK(!throw_in && logged(ANDROID_LOG_ERROR)==errors+1 && session.resolution.handle);
        ol::update(false);
        CHECK(original() && body->queue==2456 && body->keywords==std::vector<std::string>{"NEW"});
        CHECK(!session.resolution.handle && !session.hips[0].handle && !session.hips[1].handle);
    }
    CHECK(logged(ANDROID_LOG_ERROR)==6);
    printf("PASS 6 managed failures, restored pre-toggle queue and keywords\n");
    ml::clear();CHECK(original() && state() && body->shader==stock && shared->shader==stock);
    CHECK(!session.resolution.handle && !session.hips[0].handle && !session.hips[1].handle);
    close(stage);check_clean();
    CHECK(world.exceptions==0 && logged(ANDROID_LOG_ERROR)==6);
    printf("PASS shared outlines, near, split, skill, invalid camera, rollback\n");
}

void test_displays() {
    using namespace independent;
    auto stage=open("",94210,"sfbody_st101_0123456789abcdef",1);
    CHECK(usable() && contact_playback::bind() && diffusion::renderer_api());
    auto &w=*unity::world;
    auto *rig=w.gameObject("ElichikaStageRig",stage.body->transform);
    auto *screen=shader("Display",{"_MainTex"});
    trace.stage=101;
    auto *axis=w.gameObject("bml_axisNode",rig->transform);
    auto *root=w.gameObject("LiveStage_root",axis->transform);
    auto *floorNode=w.gameObject("monitor_002",root->transform);
    auto *floor=w.component<unity::Renderer>(floorNode,"UnityEngine.MeshRenderer");
    auto *floorMat=material(screen,"monitor_001_floor");
    auto *standby=target(64,64,0);
    floorMat->values["_MainTex"].texture=standby;
    floor->materials={floorMat};
    unity::Renderer *draw[3]{};
    unity::Material *stock[3]{};
    sifac_mobile::Entry paths[3]{};
    for(unsigned i=0;i<3;i++){
        snprintf(paths[i].key,sizeof paths[i].key,"screen%u",i+1);
        paths[i].size=i+1;
        auto *node=i?w.gameObject(paths[i].key,rig->transform):w.gameObject("monitor_001",root->transform);
        if(!i)strcpy(paths[i].key,DisplayCompanion::links[0].sourcePath);
        draw[i]=w.component<unity::Renderer>(node,"UnityEngine.MeshRenderer");
        stock[i]=material(screen,i?paths[i].key:"monitor_001");
        stock[i]->values["_MainTex"].texture=standby;
        draw[i]->materials={stock[i]};
    }
    auto &s=scene.stream;
    auto attach=[&]{
        s.channels=14;s.pathCount=3;
        s.pixels=static_cast<uint8_t*>(calloc(1,sifac_panel::bytes));CHECK(s.pixels);
        for(unsigned i=0;i<3;i++)s.paths[i]=&paths[i];
        s.count=6;s.events=static_cast<sifac_stream::Event*>(calloc(s.count,sizeof(*s.events)));CHECK(s.events);
        for(unsigned i=0;i<s.count;i++){
            auto &v=s.events[i];
            v.screen=1+i%3;v.opcode=208;v.effect=184;v.call.slot=v.screen;
            v.call.onset3000=i<3?0:3000;v.untilUs=i<3?500000:2000000;
        }
        // The third display looks the same at first but resumes on a different slot.
        s.events[5].call.slot=7;
        s.pairDisplays();
        CHECK(s.twin[1]==1 && s.twin[2]==1 && s.twin[3]==3);
        CHECK(scene.connect(stage.model) && scene.companion.target.channel==1);
    };
    const auto roots=w.rooted();
    attach();
    CHECK(!scene.texture[2].handle && scene.pageTexture(1)==scene.pageTexture(2));
    auto *first=static_cast<unity::Texture*>(scene.pageTexture(1));
    auto *third=static_cast<unity::Texture*>(scene.pageTexture(3));
    CHECK(first && third && first!=third);
    Page page{184,0,1.25f,-4096.f};
    auto show=[&](bool upload){
        for(unsigned ch=1;ch<=3;ch++){
            CHECK(scene(ch,page,upload?s.pixels:nullptr));
            s.current[ch]=page;
        }
    };
    show(true);
    CHECK(floor->materials[0]!=floorMat && floor->materials[0]->values.at("_MainTex").texture==first);
    AtlasProof proof{};
    proof.sample(0,60,94210,101,scene);
    CHECK(proof.bits==0 && proof.floorHits==1 && proof.lit==4);
    CHECK(first->applied==1 && third->applied==1);
    CHECK(draw[0]->materials[0]!=draw[1]->materials[0]);
    CHECK(draw[1]->materials[0]->values.at("_MainTex").texture==first);
    // Updating just a cell must not re-upload the page. A stale slot or texture
    // on one display can be repaired without taking the other display offline.
    page.cell=2.5f;show(false);
    auto *second=draw[1]->materials[0];
    CHECK(second->values.at("_MainTex").offset.x==2.5f);
    second->values["_MainTex"].texture=nullptr;
    draw[1]->materials[0]=stock[1];
    CHECK(AtlasSlot::maintain(scene.draws[1],page,scene.pageTexture(2)));
    CHECK(draw[1]->materials[0]==second && second->values.at("_MainTex").texture==first);
    CHECK(first->uploads==1 && third->uploads==1);
    s.pixels[0]=71;page.page=1;show(true);
    CHECK(first->uploads==2 && first->pixels==unity::fnv(s.pixels,sifac_panel::bytes));
    CHECK(third->uploads==2 && third->pixels==first->pixels);
    CHECK(scene(2,{},nullptr));
    CHECK(draw[1]->materials[0]==stock[1] && draw[0]->materials[0]!=stock[0]);
    CHECK(scene(2,page,s.pixels) && first->uploads==2);
    auto *other=material(screen,"external");
    draw[2]->materials[0]=other;
    second->alive=false;draw[1]->materials.clear();
    scene.clear();w.endFrame();
    CHECK(draw[0]->materials[0]==stock[0] && draw[1]->materials.size()==1 && draw[1]->materials[0]==stock[1]);
    CHECK(floor->materials[0]==floorMat && floorMat->values.at("_MainTex").texture==standby);
    CHECK(draw[2]->materials[0]==other && !first->alive && !third->alive);
    CHECK(s.twin[2]==2 && w.rooted()==roots);
    // A null list from a failed read and a new multi-slot renderer must
    // both survive cleanup even if the old copies have expired.
    draw[2]->materials[0]=stock[2];
    attach();show(true);
    draw[0]->materials[0]->alive=false;draw[0]->materials={other};
    draw[1]->materials[0]->alive=false;draw[1]->materials={other,stock[1]};
    throw_in="get_sharedMaterials";
    scene.clear();w.endFrame();
    CHECK(!throw_in && draw[0]->materials[0]==other && draw[1]->materials.size()==2);
    CHECK(draw[1]->materials[0]==other && draw[1]->materials[1]==stock[1]);
    CHECK(w.rooted()==roots);
    draw[0]->materials={stock[0]};draw[1]->materials={stock[1]};
    draw[2]->materials[0]=stock[2];
    attach();show(true);
    static_cast<unity::Texture*>(scene.pageTexture(1))->alive=false;
    CHECK(!scene(2,page,s.pixels) && scene.expired);
    scene.clear();w.endFrame();
    for(unsigned i=0;i<3;i++)CHECK(draw[i]->materials[0]==stock[i]);
    CHECK(w.rooted()==roots);
    puts("PASS shared display pages, independent UV and restoration, divergent history, expired texture");
}

void test_gaze() {
    auto s=open("",93150,"abc",11);
    auto &world=*unity::world;
    auto &api=eyes::api;
    const char *type="LLAS.Scene.Live.Components.LiveMemberEyeContact";
    const char *clip="LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData";
    CHECK(api.bind());
    Game *eye[11],*original[11];
    void *info[11];
    for(unsigned i=0;i<11;++i) {
        auto &p=s.performers[i];
        info[i]=load<void *>(p.member,api.info.offset);
        unity::field(info[i],api.id.offset,int32_t(100+i));
        auto face=world.gameObject("Eye_Root",p.model->transform)->transform;
        for(const std::string side:{"Right","Left"}) {
            auto tip=world.gameObject(side+"HandIndex4",p.bones.at(side+"HandIndex3"))->transform;
            tip->position={float(i+1),side=="Right"?1.f:2.f,3.f};
        }
        eye[i]=game(type,s.live->go);
        original[i]=game(clip);
        unity::field(eye[i],api.face.offset,face);
        unity::field(eye[i],api.clips.offset,world.array(clip,1,&original[i],true));
    }
    // Deliberately different cast order from the one-based formation.
    std::swap(s.manager->links.at("01"),s.manager->links.at("02"));
    std::swap(s.manager->links.at("07"),s.manager->links.at("08"));
    hand_gaze::Targets targets;
    unsigned checked=0;
    auto clear=[&] { targets={};eyes::tick(s.manager,targets); };

    // Validate the same mixer path used after Unity's own live and export updates.
    auto asset=load<void *>(s.live,offset("LLAS.Scene.Live.LiveDirector","asset"));
    auto track=game("LLAS.DM.ValueObject.LiveTimelineAssetVO");
    auto path=game("LLAS.DM.ValueObject.LiveTimelinePathVO");
    unity::field(asset,offset("LLAS.DM.ValueObject.Live3DAssetVO","<Timeline>k__BackingField"),track);
    unity::field(track,offset("LLAS.DM.ValueObject.LiveTimelineAssetVO","<Asset>k__BackingField"),path);
    auto pavement=offset("LLAS.DM.ValueObject.LiveTimelinePathVO","<Pavement>k__BackingField");
    for(bool mp4:{false,true}) {
        active=mp4;
        for(auto live:{94320,94430,94380,94930}) {
            auto route=eyes::straight_up::song(live);CHECK(route);
            unsigned covered=0;
            for(unsigned j=route->first;j<route->end;j++) {
                const auto &cue=eyes::straight_up::cues[j];
                unsigned i=cue.pos-1;
                double t=(cue.begin+cue.end)*.5;
                targets.sample(live,1,2,3,mp4,t);
                if(targets.forSlot(i+1)){clear();continue;}
                unity::field(path,pavement,world.string("deadbeef",true));
                unity::field(original[i],api.kind.offset,int32_t(31));
                unity::field(original[i],api.rate.offset,.6f);
                eyes::tick(s.manager,targets);CHECK(!eye[i]->current);
                unity::field(path,pavement,world.string(route->path,true));
                eyes::tick(s.manager,targets);
                auto adjusted=eye[i]->current;
                double factor=eyes::straight_up::factor(cue,t);
                if(factor<1.) {
                    CHECK(adjusted && adjusted!=original[i]);
                    CHECK(load<int32_t>(adjusted,api.kind.offset)==31);
                    CHECK(fabs(load<float>(adjusted,api.rate.offset)-.6*factor)<1e-6);
                    CHECK(load<float>(original[i],api.rate.offset)==.6f);
                    ++covered;
                }
                unity::field(original[i],api.kind.offset,int32_t(38));
                eyes::tick(s.manager,targets);CHECK(!eye[i]->current);
                unity::field(original[i],api.kind.offset,int32_t(0));
                clear();
            }
            CHECK(covered>0);
        }
    }
    for(bool mp4:{false,true}) {
        active=mp4;
        for(const auto &cue:hand_gaze::cues) {
            auto i=cue.slot-1;
            int32_t kind=cue.slot==cue.dest?0:int32_t(cue.dest);
            unity::field(original[i],api.kind.offset,kind);
            unity::field(original[i],api.rate.offset,.4f);
            targets.sample(cue.live,1,2,3,mp4,cue.begin/3000.);
            eyes::tick(s.manager,targets);
            auto &o=*eye[i];
            auto copy=o.current;
            CHECK(copy && copy!=original[i] && copy->point.x==cue.dest && copy->point.y==cue.part);
            CHECK(load<int32_t>(copy,api.kind.offset)==21 && load<int32_t>(original[i],api.kind.offset)==kind);
            float rate=load<float>(copy,api.rate.offset);
            CHECK(rate>0 && rate<=1 && (!kind || rate==.4f));
            CHECK(targets.sent[&cue-hand_gaze::cues]);
            auto seen=targets.sentCount;
            eyes::tick(s.manager,targets);
            CHECK(targets.sentCount==seen && o.current && load<float>(o.current,api.rate.offset)==rate);
            clear();CHECK(!o.current && !eyes::owners[i].dirty);
            unity::field(original[i],api.kind.offset,int32_t(0));
            ++checked;
        }
    }
    active=false;
    auto &first=hand_gaze::cues[0];
    auto send=[&] { targets.sample(first.live,1,2,3,false,first.begin/3000.);eyes::tick(s.manager,targets); };
    // The other simultaneous target has an easing tail. Keep its old clip.
    auto &second=hand_gaze::cues[1];
    unity::field(original[3],api.kind.offset,int32_t(second.previous));
    unity::field(original[3],api.rate.offset,.25f);
    send();CHECK(eye[3]->previous==original[3] && eye[3]->current && eye[1]->current);
    clear();
    unity::field(original[3],api.kind.offset,int32_t(0));
    for(auto name:{"set_GazePosition","ResetAllAnimationWeight","CalcWeight","ApplyAll"}) {
        throw_in=name;send();CHECK(!throw_in && !eye[1]->current && !targets.sent[0]);clear();
    }
    unity::field(original[1],api.kind.offset,int32_t(33));send();CHECK(!eye[1]->current);clear();
    unity::field(original[1],api.kind.offset,int32_t(0));
    unity::field(info[0],api.position.offset,int32_t(2));send();CHECK(!eye[1]->current);clear();
    unity::field(info[0],api.position.offset,int32_t(1));
    unity::field(eye[1],api.paused.offset,uint8_t(1));send();CHECK(!eye[1]->current);clear();
    unity::field(eye[1],api.paused.offset,uint8_t(0));
    send();CHECK(eye[1]->current);
    throw_in="LateUpdate";clear();CHECK(!throw_in && targets.restoreFailures==1 && eyes::owners[1].dirty);
    throw_in="LateUpdate";send();CHECK(!throw_in && !targets.sent[0] && eyes::owners[1].dirty);
    clear();CHECK(!eye[1]->current && !eyes::owners[1].dirty);
    send();CHECK(eye[1]->current);
    unity::field(info[0],api.position.offset,int32_t(2));
    unity::field(info[1],api.position.offset,int32_t(1));
    send();CHECK(!eye[1]->current && eye[0]->current && eye[0]->current->point.x==1);
    s.camera->enabled=false;send();CHECK(!eye[0]->current);
    s.camera->enabled=true;
    unity::field(info[0],api.position.offset,int32_t(1));
    unity::field(info[1],api.position.offset,int32_t(2));
    auto tip=s.performers[1].bones.at("RightHandIndex3")->children.front();
    auto position=tip->position;
    tip->position.x=NAN;send();CHECK(!eye[1]->current);
    tip->position=position;tip->alive=false;send();CHECK(!eye[1]->current);tip->alive=true;
    send();offline(true);CHECK(!eye[1]->current);offline(false);
    send();forget("director-replaced");CHECK(!eye[1]->current);
    CHECK(checked==184);
    puts("184 hand gaze submissions, restoration, conflicts and retries");
}

void test_costume() {
    auto scene=open("",10001,"abc",2);(void)scene;
    auto &w=*unity::world;
    auto &q=w.costume;
    auto &a=wardrobe::api;
    CHECK(usable() && a.bind());
    auto make=[&](const char *name){return game(name,w.gameObject(name));};
    make("LLAS.SceneManager");make("LLAS.LoadingManager");w.menu.scene=12;
    auto *home=make("LLAS.Scene.EntryPoint.HomeScene"),*navi=make("LLAS.Components.Navi.NaviHome");
    auto *core=make("LLAS.Components.Navi.NaviCore"),*model=make("LLAS.Components.Navi.NaviModel");
    auto *actor=make("LLAS.Components.Navi.NaviMember"),*anim=make("LLAS.Components.Navi.NaviAnimation");
    auto *effect=make("LLAS.NaviChangeEffect");effect->go->active=false;
    unity::field(home,a.navi.offset,navi);unity::field(home,a.effect.offset,effect);
    unity::field(navi,a.core.offset,core);unity::field(navi,a.state.offset,int32_t(2));
    unity::field(core,a.model.offset,model);unity::field(model,a.actor.offset,actor);
    unity::field(model,a.animation.offset,anim);unity::field(anim,a.shown.offset,actor);
    unity::field(model,a.camera.offset,make("UnityEngine.Camera"));unity::field(actor,a.memberId.offset,q.member);
    q.favorite=w.make<Game>("LLAS.DM.NaviDM/NaviMemberVO");
    q.favorite->links["get_SuitModelPathVO"]=w.make<Game>("LLAS.DM.ValueObject.MemberModelPathVO");
    auto buildSkin=[&](bool donor) {
        auto *part=make("LLAS.Components.Members.BodyPartManager");
        if(donor)q.models.push_back(part->go);else actor->links["get_BodyParts"]=part;
        auto *node=w.gameObject("Body",w.gameObject("mesh_body",part->go->transform)->transform);
        auto *skin=w.component<unity::Renderer>(node,"UnityEngine.SkinnedMeshRenderer");
        skin->mesh=w.make<unity::Mesh>("UnityEngine.Mesh");
        auto *mat=w.make<unity::Material>("UnityEngine.Material");mat->shader=w.make<unity::Shader>("UnityEngine.Shader");
        skin->materials.push_back(mat);
        auto *bone=w.gameObject("hip")->transform;bone->name="hip";q.bones[skin]={bone};
        return skin;
    };
    auto *body=buildSkin(false),*donor=buildSkin(true);
    auto *mesh=body->mesh;auto original=body->materials;
    wardrobe::Session session{};
    auto start=[&]{return session.start(901,211,"member/test","test",4);};
    auto wait=[&](bool cancel=false) -> char {
        for(int i=0;i<20;i++)if(char outcome=session.poll(cancel,1))return outcome;
        CHECK(false);return 0;
    };
    auto &v=wardrobe::mv;
    CHECK(v.bind());
    auto *movie=make("LLAS.Scene.EntryPoint.LiveMvScene");
    auto *asset=queue::field_ref(scene.live,v.asset);
    auto *actorMV=scene.performers[1].member;
    auto *info=queue::field_ref(actorMV,eyes::api.info);
    auto *row=game("LLAS.DM.ValueObject.LiveMember3DAssetVO");
    auto *extra=game("LLAS.DM.ValueObject.LiveMember3DAssetVO");
    auto setAssets=[&](std::vector<Game *> rows) {
        unity::field(asset,v.rows.offset,w.array("LLAS.DM.ValueObject.LiveMember3DAssetVO",rows.size(),rows.data(),true));
    };
    auto castMV=[&] {
        w.menu.scene=35;
        actorMV->links["get_BodyParts"]=actor->links["get_BodyParts"];
        unity::field(info,eyes::api.id.offset,q.member);
        unity::field(row,v.id.offset,q.member);
        unity::field(row,v.slot.offset,int32_t(2));
        unity::field(row,v.suit.offset,uint64_t(q.suit) | (uint64_t(1)<<32));
        unity::field(row,v.path.offset,q.favorite->links["get_SuitModelPathVO"]);
        setAssets({row});
    };
    auto roots=w.rooted();
    auto clean=[&]{CHECK(body->materials==original && body->mesh==mesh && w.rooted()==roots);};
#if defined(ELICHIKA_COSTUME_HOST_TEST)
    // The same controller as the native app. The scene is fake; the channel,
    // payload handoff and main/worker scheduling use the shipping code.
    if(probeFd!=-2) {
        using namespace elichika::costume;
        struct Receiver final:Adapter {
            PreviewQueue<wardrobe::Session> queue;
            int count=0;
            bool authorized() noexcept override {return queue.authorized();}
            bool restore() noexcept override {
                if(!queue.restore())return false;
                puts("restore");return true;
            }
            elichika::costume::Result apply(uint32_t s,uint32_t m,const std::string &key,
                                       const std::vector<unsigned char> &bytes) noexcept override {
                auto answer=queue.apply(s,m,key,bytes);
                if(answer==elichika::costume::Result::shown) {
                    ++count;puts("apply");
                    if(getenv("HOLD_COSTUME"))getchar();
                }
                return answer;
            }
        } receiver;
        q.member=101;q.suit=1;
        unity::field(actor,a.memberId.offset,q.member);
#ifdef SIFAS_MV_JP
        q.key="jpBody";
#else
        q.key="body";
#endif
        if(getenv("PREVIEW_MV"))castMV();
        Key key{};CHECK(fread(key.data(),1,key.size(),stdin)==key.size());
        CHECK(receiver.queue.begin() && !receiver.queue.begin());
        std::thread connection([&]{
            receive(probeFd,probePort,key,receiver);
            receiver.queue.end();
        });
        double time=0;
        bool shown=false;
        while(receiver.queue.pending()) {
            receiver.queue.frame(true,time);time+=.01;
            if(body->mesh==donor->mesh) {
                CHECK(body->materials==donor->materials && !w.bankFile.compare(0,7,"UnityFS"));
                shown=true;
            }
            usleep(1000);
        }
        connection.join();
        CHECK(shown==(receiver.count>0));clean();
        printf("end %d\n",receiver.count);
        return;
    }
#endif
    w.menu.scene=1;CHECK(start()=='F');w.menu.scene=12;
    q.loading=true;CHECK(start()=='F');q.loading=false;
    effect->go->active=true;CHECK(start()=='F');effect->go->active=false;
    unity::field(navi,a.guard.offset,uint8_t(1));CHECK(start()=='F');unity::field(navi,a.guard.offset,uint8_t(0));
    unity::field(navi,a.state.offset,int32_t(4));CHECK(start()=='F');unity::field(navi,a.state.offset,int32_t(3));
    q.suit++;CHECK(start()=='F');q.suit--;
    q.member++;CHECK(start()=='F');q.member--;
    q.key="different";CHECK(start()=='F');q.key="member/test";clean();
    for(int i=0;i<6;++i) {
        CHECK(!start());
        for(int j=0;j<i;j++)CHECK(!session.poll(false,0));
        CHECK(wait(true)=='R' && q.unloaded==i+1);clean();
    }
    CHECK(!start());q.suit++;CHECK(wait()=='F');q.suit--;clean();
    q.bones[donor][0]->name="other";CHECK(!start() && wait()=='M');q.bones[donor][0]->name="hip";clean();
    donor->mesh->shapes.resize(1);CHECK(!start() && wait()=='M');donor->mesh->shapes.clear();clean();
    donor->materials[0]->shader->supported=false;CHECK(!start() && wait()=='M');
    donor->materials[0]->shader->supported=true;clean();
    for(const char *call:{"set_sharedMesh","set_sharedMaterials"}) {
        CHECK(!start());throw_in=call;CHECK(wait()=='M' && !throw_in);clean();
    }
    CHECK(!start() && wait()=='S' && body->mesh==donor->mesh && body->materials==donor->materials);
    CHECK(start()=='U');throw_in="set_sharedMesh";CHECK(!session.poll(true,1));
    CHECK(wait(true)=='R');clean();
    CHECK(!start() && wait()=='S');w.menu.moving=true;CHECK(session.poll(false,2)=='F');w.menu.moving=false;clean();
    CHECK(!start() && wait()=='S');auto *other=w.make<unity::Mesh>("UnityEngine.Mesh");
    body->mesh=other;CHECK(wait(true)=='R' && body->mesh==other);body->mesh=mesh;clean();
    CHECK(!start() && wait()=='S');throw_in="Unload";CHECK(!session.poll(true,1) && body->mesh==mesh);
    CHECK(wait(true)=='R');clean();
    castMV();
    CHECK(!start() && wardrobe::busy && wait()=='S' && body->mesh==donor->mesh);
    CHECK(wait(true)=='R' && !wardrobe::busy);clean();
    // Saved ID, resolved path, formation position and on-screen member must agree.
    unity::field(row,v.suit.offset,uint64_t(q.suit));CHECK(start()=='F');
    unity::field(row,v.suit.offset,uint64_t(q.suit) | (uint64_t(2)<<32));CHECK(start()=='F');
    unity::field(row,v.suit.offset,uint64_t(q.suit+1) | (uint64_t(1)<<32));CHECK(start()=='F');
    castMV();q.key="different";CHECK(start()=='F');q.key="member/test";
    unity::field(row,v.slot.offset,int32_t(9));CHECK(start()=='F');
    castMV();unity::field(info,eyes::api.id.offset,int32_t(100));CHECK(start()=='F');
    castMV();setAssets({row,row});CHECK(start()=='F');
    unity::field(extra,v.slot.offset,int32_t(1));
    unity::field(extra,v.id.offset,q.member);
    unity::field(extra,v.suit.offset,uint64_t(q.suit) | (uint64_t(1)<<32));
    setAssets({row,extra});CHECK(start()=='F');
    castMV();scene.manager->links["extra"]=actorMV;CHECK(start()=='F');scene.manager->links.erase("extra");
    unity::field(movie,v.pre.offset,uint8_t(1));CHECK(start()=='F');unity::field(movie,v.pre.offset,uint8_t(0));
    q.loading=true;CHECK(start()=='F');q.loading=false;
    active=true;CHECK(start()=='U');active=false;clean();
    // Reusing the very same skin after a scene change must still roll back.
    CHECK(!start());w.menu.scene=12;CHECK(wait()=='F');clean();
    CHECK(!start());w.menu.scene=35;CHECK(wait()=='F');clean();
    CHECK(!start());unity::field(row,v.slot.offset,int32_t(1));CHECK(wait()=='F');clean();
    castMV();CHECK(!start() && wait()=='S');unity::field(movie,v.post.offset,uint8_t(1));
    CHECK(session.poll(false,2)=='F');unity::field(movie,v.post.offset,uint8_t(0));clean();
    CHECK(!start() && wait()=='S');active=true;CHECK(wait()=='R');active=false;clean();
    CHECK(!start() && wait()=='S');unity::field(scene.live,v.asset.offset,static_cast<void *>(nullptr));
    CHECK(session.poll(false,2)=='F' && !wardrobe::busy);clean();
    printf("PASS MV costume, formation, model, duplicates, loading, transition, export and rollback\n");
    printf("PASS home costume, six cancellation points, target and rig validation, rollback and unload retry\n");
}

void test_choice() {
    auto s=open("",93150,"abc",2);(void)s;
    CHECK(usable() && stage_preview::api.bind() && stageChoice::api.bind());
    auto &world=*unity::world;auto &q=world.choice;
    world.assetStages[q.asset]=1900000001;
    using namespace stageChoice;
    auto &session=temporary;
    auto pick=Request{93150,1000801,2,77,1,1,3,140};
    auto play=[&]{return session.apply(pick,93150,1000801,2,30);};
    auto model=[&]{return load<int32_t>(q.cached,32)-base;};
    CHECK(!compatible(93150,10) && !compatible(93150,101) && compatible(94210,101) && !compatible(94210,1));
    CHECK(!compatible(93222,1) && !installed(93150,1));
    char path[1024];snprintf(path,sizeof(path),"%s/local-stage-XXXXXX",runtime.c_str());
    int fd=mkstemp(path);CHECK(fd>=0);q.path=path;
    CHECK(!play() && !q.on);
    CHECK(ftruncate(fd,9)==0 && !installed(93150,3));
    CHECK(ftruncate(fd,10)==0 && installed(93150,3));
    q.head=-1;CHECK(!play());q.head=3;q.size=0;CHECK(!play());q.size=7;
    q.key="sfbody_st002_floor";CHECK(!play());q.key="sfbody_st003_floor";
    CHECK(!session.apply(pick,93150,1000801,2,140) && !session.apply(pick,93150,1000801,1,30));
    CHECK(!session.apply(pick,93150,1000702,2,30) && !session.apply(pick,93160,1000801,2,30));
    q.refuse=true;CHECK(!play());q.refuse=false;
    ++q.asset;CHECK(!play());--q.asset;
    for(int miss:{2,3}) {
        q.calls=0;q.miss=miss;
        CHECK(!play() && model()==1 && !session.row.handle);
    }
    q.miss=0;CHECK(play() && model()==3 && stage_preview::deckModel(93150,1)==3);
    session.restore();CHECK(model()==1 && !session.row.handle);
    CHECK(play());unity::field(q.cached,32,int32_t(base+4));session.restore();
    CHECK(model()==4 && !play() && model()==4);
    unity::field(q.cached,32,int32_t(base+1));
    // A song preference survives multiple manual plays, but never changes
    // master assignments or masks an explicit next-play request.
    auto saved=[&](Request once=Request{}){return manual(once,93150,1000801,2,1,30);};
    CHECK(!remembered(93150,1) && !saved().live);
    CHECK(!remember(93150,1,101) && !remember(93222,1,0) && !remember(93150,1,-1));
    CHECK(remember(93150,1,3) && remembered(93150,1)==3 && !remembered(93160,1));
    CHECK(artwork(9315001,base+1)==base+3 && artwork(9315002,base+1)==base+1);
    CHECK(artwork(9315001,base+101)==base+101 && artwork(9316001,base+2)==base+2);
    CHECK(!manual({},93150,1000801,3,1,30).live && !manual({},93150,1000801,2,0,30).live);
    for(int i=0;i<2;++i) {
        CHECK(session.apply(saved(),93150,1000801,2,30) && model()==3);
        session.restore();CHECK(model()==1 && !session.row.handle && remembered(93150,1)==3);
    }
    // Two queue entries can differ only in their actual model. Slot, deck,
    // and the manual preference must survive A -> B -> A and an aborted load.
    const int slot=1000801;
    CHECK(queueModel(93150,slot,"sfbody_st003_abcdef1234567890")==3);
    CHECK(queueModel(94210,1000702,"sfbody_st101_abcdef1234567890")==101);
    CHECK(!queueModel(93150,slot,"sfbody_st101_abcdef1234567890"));
    CHECK(!queueModel(93150,slot,"sfbody_st010_floor"));
    CHECK(!queueModel(93150,slot,"sfbody_st0034_floor"));
    CHECK(!queueModel(93150,slot,"sfbody_st003_"));
    CHECK(!queueModel(93150,slot,nullptr) && !queueModel(93150,42,"sfbody_st003_floor"));
    CHECK(!queueModel(12002,slot,"sfbody_st003_floor") && !queueSong(12002));
    for(int n : {3,1,3}) {
        q.stage=n;q.key=n==1?"sfbody_st001_floor":"sfbody_st003_floor";
        CHECK(currentSlotModel(93150,slot)==1);
        CHECK(applyQueued(93150,slot,2,n,30) && model()==n);
        session.restore();
        CHECK(model()==1 && !session.row.handle && remembered(93150,1)==3);
    }
    CHECK(!applyQueued(93150,slot,2,2,30) && model()==1);
    CHECK(!applyQueued(93150,slot,2,101,30) && model()==1);
    CHECK(!applyQueued(93150,slot,3,3,30) && model()==1);
    CHECK(!applyQueued(93150,1000601,2,3,30) && model()==1);
    CHECK(!applyQueued(93160,slot,2,3,30) && model()==1);
    CHECK(!applyQueued(12002,slot,2,3,30) && model()==1);
    CHECK(ftruncate(fd,9)==0 && !applyQueued(93150,slot,2,3,30));
    CHECK(model()==1 && remembered(93150,1)==3 && ftruncate(fd,10)==0);
    printf("PASS queue stage capture, repeated slot, missing pack, restore and preference isolation\n");
    Request once=pick;once.chosen=1;
    CHECK(saved(once).chosen==1 && !session.apply(saved(once),93150,1000801,2,30) && model()==1);
    once.expiry=30;CHECK(saved(once).chosen==3);
    auto stale=saved();unity::field(q.cached,32,int32_t(base+4));
    CHECK(!session.apply(stale,93150,1000801,2,30) && model()==4);
    CHECK(saved().original==4 && session.apply(saved(),93150,1000801,2,30) && model()==3);
    session.restore();CHECK(model()==4 && !session.row.handle);
    unity::field(q.cached,32,int32_t(base+1));
    world.assetStages[9315002]=base+4;
    CHECK(!manual({},93150,1000702,1,2,50).live);
    CHECK(!manual({},93150,1000702,1,1,50).live);
    CHECK(!remember(93150,0,3) && !remember(93150,4,3));
    CHECK(remember(93150,2,3));
    // This fake exposes one installed stage at a time.
    q.stage=1;q.key="sfbody_st001_floor";
    CHECK(remember(93150,3,1));
    CHECK(remembered(93150,3)==1 && remembered(93150,2)==3);
    CHECK(artwork(9315003,base+4)==base+1);
    q.stage=3;q.key="sfbody_st003_floor";
    CHECK(artwork(9315002,base+4)==base+3);
    CHECK(remember(93150,3,0) && !remembered(93150,3) && saved().chosen==3);
    auto other=manual({},93150,1000702,1,2,50);
    CHECK(other.chosen==3 && other.original==4 && other.suffix==2);
    CHECK(!manual({},93150,1000601,1,3,50).live);
    CHECK(remember(93150,2,0) && !remembered(93150,2) && saved().chosen==3);
    writeStage(93150,1,101);CHECK(!remembered(93150,1) && !saved().live);
    CHECK(remember(93150,1,3));
    CHECK(::close(fd)==0 && unlink(path)==0 && !play() && model()==1);
    CHECK(!session.apply(saved(),93150,1000801,2,30) && model()==1);
    // Light Download can save a known stage before its pack arrives.
    // Neither artwork nor playback may use the absent file.
    CHECK(!installed(93150,3) && installed(93150,3,false));
    CHECK(remember(93150,1,0) && !remembered(93150,1));
    CHECK(remember(93150,1,3) && remembered(93150,1)==3);
    CHECK(!session.apply(saved(),93150,1000801,2,30) && model()==1);
    q.key="sfbody_st002_floor";
    CHECK(!remember(93150,1,3) && remembered(93150,1)==3);
    q.key="sfbody_st003_floor";
    CHECK(artwork(9315001,base+1)==base+1);
    CHECK(remember(93150,1,0) && !saved().live && !remembered(93150,1));
    printf("PASS per-song stage, manual replay, temporary precedence, pack loss, reassignment and reset\n");
    printf("PASS local stage selection, file bounds, group, expiry, identity, short-life cache and rollback\n");
}
void test_panels() {
    auto s=open("",10001,"abc",2);
    auto &world=*unity::world;
    CHECK(usable() && splitMSAA::api.bind());
    auto *effect=load<void *>(s.cameras,sifacRender::f.camera_split.offset);
    auto *views=load<void *>(effect,sifacRender::f.split_cameras.offset);
    auto *aspect=game("LLAS.Scene.Live.Components.CameraAspectCorrector",world.gameObject("Aspect"));
    auto putLevel=[&](int32_t n){ unity::field(effect,splitMSAA::api.level.offset,n); };
    auto level=[&]{return load<int32_t>(effect,splitMSAA::api.level.offset);};
    splitMSAA::Session p;
    for(bool visible:{false,true})for(bool correct:{false,true}) {
        world.split=visible;
        unity::field(effect,splitMSAA::api.corrector.offset,correct?aspect:nullptr);
        for(int initial:{-1,0,1,2,3,4,8})for(unsigned wanted:{0,2,4,8}) {
            putLevel(initial);
            world.panelUpdates.clear();
            CHECK(p.start(s.cameras,effect,wanted) && p.valid());
            if(initial!=1 || wanted!=2) {
                CHECK(!p.owner && world.panelUpdates.empty() && level()==initial);
                continue;
            }
            std::string expected=correct?"AL":"L";
            if(visible)expected+="R";
            CHECK(p.owner==effect && level()==2 && world.panelUpdates==expected);
            CHECK(!p.start(s.cameras,effect,2)); // a second start cannot replace the saved value
            CHECK(p.restore(effect) && !p.owner && level()==initial);
            CHECK(splitMSAA::refresh(s.cameras,effect) && world.panelUpdates==expected+expected);
            CHECK(p.restore(nullptr) && level()==initial);
        }
    }
    for(auto name:{"UpdateCorrection","UpdateMaxRenderTextureSize","get_IsSplitScreenEnabled","UpdateRenderTextures"}) {
        putLevel(1);throw_in=name;
        CHECK(!p.start(s.cameras,effect,2) && !throw_in && p.owner==effect);
        CHECK(p.restore(effect) && level()==1);
        throw_in=name;
        CHECK(!splitMSAA::refresh(s.cameras,effect) && !throw_in && level()==1);
        CHECK(splitMSAA::refresh(s.cameras,effect));
    }
    // A stale camera array, vanished corrector or foreign owner never gets the override.
    auto last=element(views,3);
    unity::field(views,32+3*sizeof(void *),element(views,0));
    CHECK(p.start(s.cameras,effect,2) && !p.owner && level()==1);
    unity::field(views,32+3*sizeof(void *),last);
    aspect->alive=false;CHECK(p.start(s.cameras,effect,2) && !p.owner && level()==1);
    aspect->alive=true;
    CHECK(p.start(s.cameras,effect,2) && p.owner==effect);putLevel(4);
    CHECK(!p.valid() && !p.restore(effect) && level()==4);
    putLevel(1);CHECK(p.start(s.cameras,effect,2) && p.owner==effect);
    auto *other=game("LLAS.Scene.Live.Components.LiveSplitScreenEffect",s.live->go);
    unity::field(other,splitMSAA::api.level.offset,int32_t(8));
    unity::field(s.cameras,sifacRender::f.camera_split.offset,other);
    CHECK(!splitMSAA::refresh(s.cameras,effect));
    CHECK(p.restore(effect) && level()==1 && load<int32_t>(other,splitMSAA::api.level.offset)==8);
    CHECK(p.start(s.cameras,effect,2) && !p.owner && level()==1);
    unity::field(s.cameras,sifacRender::f.camera_split.offset,effect);
    CHECK(p.start(s.cameras,effect,2) && p.owner==effect);
    CHECK(!p.restore(other) && !p.owner && load<int32_t>(other,splitMSAA::api.level.offset)==8);
    putLevel(1);
    CHECK(p.start(s.cameras,effect,2) && p.owner==effect);
    putLevel(1);CHECK(p.restore(effect) && level()==1);
    puts("split MSAA: 112 settings, 8 call failures, changed owners and restoration");
}

void test_samples() {
    auto s=open("",10001,"abc",2);
    auto *cut=game("LLAS.Components.SkillCutin.SkillCutinCamera",unity::world->gameObject("CutIn"));
    CHECK(msaa::bind() && msaa::bind());
    for(int n:{2,4,8}) {
        CHECK(msaa::set(s.before,n) && msaa::set(s.depth,n));
        CHECK(s.before->samples==n && s.depth->samples==n && s.after->samples==1);
        CHECK(msaa::attach(s.core,s.before,s.after,s.depth,false));
        CHECK(s.core->links["color"]==s.before && s.core->links["post"]==s.after && s.core->links["depth"]==s.depth);
        CHECK(msaa::attach(cut,s.before,s.after,s.depth,true));
        CHECK(cut->links["color"]==s.before && cut->links["depth"]==s.depth && !cut->links.count("post"));
        CHECK(msaa::attach(s.core,s.before,nullptr,s.depth,false) && !s.core->links["post"]);
    }
    throw_in="set_antiAliasing";
    CHECK(!msaa::set(s.before,2) && !throw_in && s.before->samples==8);
    throw_in="SetRenderTextures";
    CHECK(!msaa::attach(cut,s.depth,nullptr,s.before,true) && !throw_in && cut->links["color"]==s.before);
    puts("MSAA color and depth, post-FX, cut-in and invocation failures");
}

void test_fabric_playback() {
    auto s=open("",10001,"abc",2);
    auto &w=*unity::world;
    auto *cloth=w.make<unity::Texture>("UnityEngine.Texture2D","coat");
    cloth->width=cloth->height=512;cloth->created=true;
    auto *mat=material(w.shaders.at("AS/Member"),"coat");
    mat->values["_MainTex"].texture=cloth;
    auto *go=w.gameObject("Coat",s.performers[0].model->transform);
    w.component<unity::Renderer>(go,"UnityEngine.MeshRenderer")->materials={mat};
    play(s,0);CHECK(cloth->filter==1 && !cloth->filterWrites);
    fabric::playback=true;play(s,.1);CHECK(cloth->filter==2 && cloth->sampler.level==8);
    auto standard=begin(s,30);
    CHECK(standard.prepared && cloth->filter==1);
    for(int i=0;i<70;++i) { frame(s,standard,i);CHECK(cloth->filter==1 && cloth->sampler.level==1); }
    finish(s);play(s,.2);CHECK(cloth->filter==2);
    fabric::playback=false;
    sifacRender::time();CHECK(cloth->filter==1);
    auto best=begin(s,60,true);
    CHECK(best.prepared && cloth->filter==2);
    for(int i=0;i<70;++i) { frame(s,best,i);CHECK(cloth->filter==2 && cloth->sampler.level==8); }
    finish(s);CHECK(cloth->filter==1);
    play(s,.3);CHECK(cloth->filter==1 && cloth->filterWrites==6 && cloth->sampler.level==1 && cloth->sampler.writes==6);
    close(s);CHECK(!fabric::state.count && !cloth->uploads && !cloth->applied);
}

void test_shared_material_scan() {
    auto s=open("",93450,test_input::st003,2,3840,2160);
    CHECK(usable() && diffusion::discovery_api() && member_lighting::bind());
    auto &w=*unity::world;
    auto handles=w.rooted();
    auto *cloth=material(shader("AS/Member",{"_MainTex","_MatcapMaskTex","_EmissiveTex"}),"shared");
    auto *map=w.make<unity::Texture>("UnityEngine.Texture2D","shared");
    map->created=true;map->filter=1;cloth->values["_MainTex"].texture=map;
    auto draw=[&](int i) {
        auto *go=w.gameObject("Costume",s.performers[i%2].model->transform);
        return w.component<unity::Renderer>(go,"UnityEngine.MeshRenderer");
    };
    std::vector<unity::Renderer *> draws;
    for(int i=0;i<12;i++)draws.push_back(draw(i));
    auto scan=[&] { wall+=.6;fabric::update(director,false); };
    auto reads=[&] {
        size_t n=0;
        for(size_t i=0;i<w.calls.size();i++)if(!strcmp(table::bindings[i].name,"GetTexture"))n+=w.calls[i];
        return n;
    };
    fabric::playback=true;
    scan();
    size_t start=reads();scan();
    size_t unrelated=reads()-start;
    draws[0]->materials={cloth};
    start=reads();scan();size_t single=reads()-start-unrelated;
    CHECK(single==3 && map->filter==2 && map->filterWrites==1);
    auto retained=w.rooted();
    for(auto *d:draws)d->materials={cloth,nullptr,cloth};
    start=reads();scan();size_t shared=reads()-start-unrelated;
    printf("shared costume GetTexture calls per scan: single=%zu, 24 slots=%zu, other materials=%zu\n",single,shared,unrelated);
    CHECK(shared==single && map->filterWrites==1 && w.rooted()==retained);
    // Failure on the first reference must not hide a usable second one.
    for(const char *name:{"get_shader","HasProperty","GetTexture","GetInstanceID"}) {
        if(!strcmp(name,"GetInstanceID"))throw_receiver=map;
        else throw_receiver=cloth;
        throw_in=name;scan();
        CHECK(!throw_in && !throw_receiver && map->filter==2 && map->filterWrites==1 && w.rooted()==retained);
    }
    for(auto *d:draws)d->materials.clear();
    scan();CHECK(map->filter==1 && map->filterWrites==2);
    // Crossing the scratch limit must still process the last material.
    for(size_t i=0;i<fabric::capacity+1;++i) {
        auto *mat=material(cloth->shader,"other");
        draw(int(i))->materials={mat};
    }
    auto *last=draw(1);
    last->materials={cloth};scan();
    CHECK(map->filter==2 && map->filterWrites==3 && w.rooted()==retained);
    last->materials.clear();scan();
    CHECK(map->filter==1 && map->filterWrites==4);
    fabric::playback=false;fabric::clear();
    CHECK(w.rooted()==handles);
    close(s);
}

void test_fabric() {
    auto stage=open("",93450,test_input::st003,2,3840,2160);
    CHECK(usable() && diffusion::discovery_api() && member_lighting::bind());
    auto &world=*unity::world;
    const auto handles=world.rooted();
    auto texture=[&](int mode=1) {
        auto *t=world.make<unity::Texture>("UnityEngine.Texture2D","cloth");
        t->width=t->height=512;t->filter=mode;t->wrap=2;t->created=true;
        return t;
    };
    auto attach=[&](int member,const char *name) {
        auto *mat=material(shader(name,{"_MainTex","_MatcapMaskTex","_EmissiveTex","_Other"}),"costume");
        auto *go=world.gameObject("Costume",stage.performers[member].model->transform);
        world.component<unity::Renderer>(go,"UnityEngine.MeshRenderer")->materials={mat};
        return mat;
    };
    auto *a=attach(0,"Elichika/Member/test"),*b=attach(1,"AS/MemberProp"),*other=attach(0,"AS/MemberX");
    auto *shared=texture(),*mask=texture(),*point=texture(0),*tri=texture(2),*unrelated=texture();
    mask->sampler.level=16;
    tri->sampler.level=4;
    a->values["_MainTex"].texture=b->values["_MainTex"].texture=shared;
    a->values["_MatcapMaskTex"].texture=mask;
    a->values["_EmissiveTex"].texture=point;
    b->values["_EmissiveTex"].texture=tri;
    a->values["_Other"].texture=other->values["_MainTex"].texture=unrelated;
    auto scan=[&] { wall+=.6;fabric::update(director,false); };
    CHECK(!fabric::playback.load());scan();
    CHECK(shared->filter==1 && world.rooted()==handles);
    fabric::playback=true;scan();
    CHECK(shared->filter==2 && shared->filterWrites==1 && mask->filter==2 && mask->wrap==2);
    CHECK(shared->sampler.level==8 && shared->sampler.writes==1);
    CHECK(mask->sampler.level==16 && !mask->sampler.writes && tri->sampler.level==8);
    CHECK(!point->sampler.writes && !unrelated->sampler.writes);
    CHECK(point->filter==0 && !point->filterWrites && !tri->filterWrites && !unrelated->filterWrites);
    const auto retained=world.rooted();
    for(int i=0;i<80;++i)scan();
    CHECK(shared->filterWrites==1 && world.rooted()==retained && !shared->uploads && !mask->uploads);
    auto *swap=texture();
    a->values["_MainTex"].texture=swap;
    scan();CHECK(swap->filter==2 && shared->filter==2);
    b->values["_MainTex"].texture=target(128,128,0);
    scan();CHECK(shared->filter==1 && shared->filterWrites==2);
    // Preserve the game's later choice and leave a destroyed object alone.
    mask->filter=0;swap->alive=false;
    fabric::playback=false;fabric::sweep();
    CHECK(tri->sampler.level==4 && shared->sampler.level==1 && swap->sampler.writes==1);
    CHECK(!mask->filter && swap->filterWrites==1 && world.rooted()==handles);
    a->values["_MainTex"].texture=shared;
    fabric::playback=true;scan();CHECK(shared->filter==2);
    offline(true);CHECK(shared->filter==1);
    active=true;config.bestQuality=false;
    fabric::update(director,true);CHECK(shared->filter==1);
    config.bestQuality=true;fabric::playback=false;simulation_hz=60;
    fabric::update(director,true);CHECK(shared->filter==2);
    auto *late=texture();
    a->values["_MainTex"].texture=late;
    for(int i=0;i<30;++i)fabric::update(director,true);
    CHECK(late->filter==2 && shared->filter==1);
    active=false;offline(false);
    CHECK(late->filter==1 && !late->uploads && !late->applied && world.rooted()==handles);
    fabric::playback=true;scan();
    CHECK(late->filter==2);
    auto *last=late;throw_receiver=last;
    throw_in="set_filterMode";
    fabric::clear();
    CHECK(last->filter==2 && fabric::state.count==1 && fabric::state.entries[0].texture.get()==last);
    CHECK(fabric::state.entries[0].pending);
    fabric::sweep();CHECK(last->filter==1 && world.rooted()==handles);
    scan();
    throw_in="get_filterMode";
    fabric::clear();CHECK(fabric::state.count==1);
    fabric::sweep();CHECK(late->filter==1 && world.rooted()==handles);
    for(int i=0;i<100;++i) {
        scan();CHECK(late->filter==2 && late->sampler.level==8);
        forget("director-replaced");
        CHECK(late->filter==1 && !fabric::state.count && world.rooted()==handles);
    }
    scan();CHECK(late->filter==2 && late->sampler.level==8);
    late->sampler.level=12;
    fabric::clear();
    CHECK(late->filter==1 && late->sampler.level==12);
    late->sampler.level=1;
    wrong_sampler=true;
    scan();CHECK(late->filter==2 && late->sampler.level==1);
    fabric::clear();wrong_sampler=false;
    late->noBacking=true;
    scan();CHECK(late->filter==2 && late->sampler.level==1);
    fabric::clear();late->noBacking=false;
    late->sampler.bias=NAN;
    scan();CHECK(late->filter==2 && late->sampler.level==1);
    fabric::clear();late->sampler.bias=0;
    b->values["_EmissiveTex"].texture=nullptr;
    fail_level=&late->sampler;scan();
    CHECK(!fail_level && late->filter==1 && late->sampler.level==1);
    scan();CHECK(late->sampler.level==8);
    fail_level=&late->sampler;fabric::clear();
    CHECK(late->sampler.level==8 && fabric::state.count==1);
    fabric::sweep();CHECK(late->sampler.level==1 && late->filter==1);
    scan();CHECK(late->filter==2);
    close(stage);
    CHECK(late->sampler.level==1);
    printf("PASS 8x costume sampler, fallback, existing levels, failed write and restore retry\n");
    CHECK(late->filter==1 && !fabric::state.owner.handle && !fabric::state.count);
    printf("PASS costume filter, shared textures, replacement, playback, MP4 and restoration\n");
}

void test_prop_outlines() {
    namespace ml=member_lighting;
    namespace ol=ml::outline;
    auto stage=open("",93450,test_input::st003,2,3840,2160);
    CHECK(usable() && diffusion::discovery_api() && ml::bind());
    auto &world=*unity::world;
    const auto handles=world.rooted();
    auto &session=ml::session;
    auto &a=stage.performers[0],&b=stage.performers[1];
    auto add=[&](Performer &actor, const char *name, std::vector<unity::Material *> list) {
        auto *go=world.gameObject(name,actor.model->transform);
        auto *renderer=world.component<unity::Renderer>(go,"UnityEngine.MeshRenderer");
        renderer->materials=std::move(list);
        return renderer;
    };
    auto *stock=world.shaders.at("AS/Member");
    auto *base=shader("AS/MemberProp",{"_MainTex"},{"MAIN","OUTLINE","DEPTH"});
    auto *port=shader("Elichika/MemberProp/001_balanced",{"_MainTex"},{"MAIN","OUTLINE","DEPTH"});
    auto *dress=shader("Elichika/Member/0100_0123456789abcdef_balanced",{"_MainTex"},{"MAIN","OUTLINE","DEPTH"});
    auto *prop=material(base,"prop"),*held=material(stock,"held"),*old=material(dress,"old");
    auto *shared=material(port,"shared"),*lateProp=material(port,"late");
    auto *mainOnly=material(shader("Elichika/MemberProp/Fur",{"_MainTex"},{"MAIN"}),"fur");
    auto *other=material(shader("Unlit/Texture",{"_MainTex"},{"OUTLINE"}),"unlit");
    auto *lookalike=material(shader("AS/MemberPropX",{"_MainTex"},{"OUTLINE"}),"other");
    auto *unsupported=material(shader("Elichika/Member/X",{},{"OUTLINE"}),"unsupported");
    unsupported->shader->supported=false;
    auto *declared=material(shader("Elichika/Member/Y",{ol::uniform},{"OUTLINE"}),"declared");
    declared->values[ol::uniform].v={0,88,0,0};
    prop->queue=2401;prop->keywords={"KEEP"};
    auto *texture=target(512,512,0);
    prop->values["_MainTex"].texture=texture;
    auto *first=add(a,"ElichikaHandProp",{prop,shared,held,mainOnly,other,lookalike,unsupported,declared});
    add(a,"Costume",{old});
    auto *second=add(b,"ElichikaHandProp",{shared});
    b.bones.at("Hips")->position.z=-7;
    auto thin=[](unity::Material *mat) {
        auto it=mat->values.find(ol::uniform);
        return it!=mat->values.end() && it->second.v.y>0 && it->second.v.y<2160;
    };
    auto clear=[](unity::Material *mat) { return mat->values.count(ol::uniform)==0; };
    auto preserved=[&] {
        CHECK(prop->queue==2401 && prop->keywords==std::vector<std::string>{"KEEP"});
        CHECK(prop->shader==base && prop->values.at("_MainTex").texture==texture);
        CHECK(old->shader==dress && held->shader==stock && shared->shader==port);
        CHECK(clear(mainOnly) && clear(other) && clear(lookalike) && clear(unsupported));
        CHECK(declared->values.at(ol::uniform).v.y==88);
    };
    CHECK(ml::update(director,stage.model)==ml::Status::absent);
    auto frame=[] { update_outlines(93450); };
    frame();CHECK(!ol::extra.count && !session.models[0].handle && clear(prop));
    playback_outlines=true;frame();
    CHECK(session.status==ml::Status::absent && !session.count && thin(prop) && thin(old) && thin(held));
    CHECK(clear(shared));preserved();
    b.bones.at("Hips")->position.z=0;frame();CHECK(thin(shared));
    b.bones.at("Hips")->position.z=-7;frame();CHECK(clear(shared));
    second->materials.clear();first->materials.push_back(lateProp);
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(thin(shared) && thin(lateProp));preserved();
    first->materials.pop_back();
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(clear(lateProp) && thin(shared));
    // Outside code owns this material after a shader switch. Never write
    // its previous shader, keywords or queue back to the new owner.
    void *swap[]={other->shader};
    CHECK(invoke_void(ml::api.set_shader,shared,swap));
    shared->queue=3001;shared->keywords={"NEW"};
    playback_outlines=false;frame();
    CHECK(shared->shader==other->shader && shared->queue==3001 && shared->keywords==std::vector<std::string>{"NEW"});
    CHECK(!ol::extra.count && clear(prop) && clear(held) && clear(old) && !session.models[0].handle);
    swap[0]=port;CHECK(invoke_void(ml::api.set_shader,shared,swap));
    playback_outlines=true;frame();CHECK(thin(prop));
    // Replace a model under the same director. Release all its old
    // overrides, including those on inactive renderers, on the next scan.
    auto replacement=performer(1);
    stage.manager->links["01"]=replacement.member;
    add(replacement,"ElichikaHandProp",{lateProp});
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(clear(prop) && clear(old) && thin(lateProp));preserved();
    ml::clear();CHECK(clear(lateProp) && !ol::extra.count && world.rooted()==handles);
    stage.manager->links["01"]=a.member;
    // With a lighting carrier, AS/Member still takes the stage shader.
    // Existing lit costumes and props never join that shader replacement.
    auto *lit=shader("Elichika/Member/stage_3450_0123456789abcdef_balanced",{"_MainTex"},{"MAIN","OUTLINE","DEPTH"});
    auto *managed=material(stock,"body");
    add(a,"Body",{managed});
    CHECK(session.owner.retain(director) && session.stage.retain(stage.model) && session.shader.retain(lit));
    void *models[ml::max_members]={a.model,b.model};
    CHECK(ml::collect(models));
    for(size_t i=0;i<2;i++)CHECK(session.models[i].retain(models[i]));
    for(size_t i=0;i<session.count;i++)CHECK(ml::apply(session.slots[i]));
    session.status=ml::Status::ready;
    active=true;config.bestQuality=true;
    frame();CHECK(managed->shader==lit && thin(managed) && thin(held) && thin(old) && thin(prop));preserved();
    second->materials={managed,prop};
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(clear(managed) && clear(prop) && thin(old) && thin(held));
    second->materials.clear();
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(thin(managed) && thin(prop));preserved();
    // A malformed list on the second actor must not produce a partial
    // ownership map for the first actor, even on frames between scans.
    second->materials.assign(65,prop);
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(!ol::extra.count && clear(old) && clear(managed) && clear(prop));
    frame();CHECK(clear(managed) && clear(prop));
    second->materials.clear();
    for(unsigned k=0;k<ol::refresh_frames;++k)frame();
    CHECK(thin(old) && thin(managed) && thin(prop));preserved();
    config.bestQuality=false;frame();
    CHECK(clear(prop) && clear(held) && clear(old) && clear(managed) && !ol::extra.count);preserved();
    config.bestQuality=true;frame();CHECK(thin(prop));
    active=false;playback_outlines=false;
    ml::clear();CHECK(clear(prop) && clear(old) && clear(managed) && managed->shader==stock);preserved();
    CHECK(!ol::extra.count && world.rooted()==handles && !world.exceptions && !logged(ANDROID_LOG_ERROR));
    close(stage);check_clean();
    printf("PASS stock, pre-lit costumes, shared and late props, model swap, lighting isolation and rollback\n");
}

#include "effect_checks.h"
#include "menu_checks.h"
}

int main(int count,char **args) {
    setvbuf(stdout,nullptr,_IOLBF,0);
#if defined(ELICHIKA_COSTUME_HOST_TEST)
    if(count==3 && (args[1][0]=='-' || (args[1][0]>='0' && args[1][0]<='9'))) {
        probeFd=atoi(args[1]);probePort=atoi(args[2]);test_costume();return 0;
    }
#endif
    CHECK(count>=2);
    const std::string what=args[1];
    if(what=="bindings") { test_bindings();return 0; }
    if(what=="menu") { echo=getenv("SIFAC_RENDER_LOG");test_menu();return 0; }
    CHECK(count>=3);runtime=args[2];
    if(what=="displays") { test_displays();return 0; }
    if(what=="gaze") { test_gaze();return 0; }
    if(what=="costume") { test_costume();return 0; }
    if(what=="choice") { test_choice();return 0; }
    if(what=="panels") { test_panels();return 0; }
    if(what=="msaa") { test_samples();return 0; }
    if(what=="fabric") { test_fabric_playback();test_shared_material_scan();test_fabric();return 0; }
    if(what=="props") { test_prop_outlines();return 0; }
    if(what=="outlines") { test_outlines();return 0; }
    if(what=="faces") { test_face_preparation();return 0; }
    if(what=="stock-shadow") { test_stock_projection();return 0; }
    if(what=="rules") { test_rules();return 0; }
    echo=getenv("SIFAC_RENDER_LOG");
    if(what=="faults" && count>=5) { test_faults(args[3],atoi(args[4]));return 0; }
    if(what=="passes" && count>=6) { test_passes(args[3],atoi(args[4]),atof(args[5]));return 0; }
    if(what=="trace" && count>=5) { if(count>5)face_folder=args[5];test_trace(args[3],atoi(args[4]));return 0; }
    if(what=="effects" && count>=5) { if(count>5)face_folder=args[5];test_effects(args[3],atoi(args[4]));return 0; }
    if(what=="stage" && count>=4) { test_stage(args[3],count>4?atoi(args[4]):0);return 0; }
    return 1;
}
