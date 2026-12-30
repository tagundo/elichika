#pragma once
// Just enough Unity for the renderer's host test. Every pinned address leads to
// a handler of the same method name, called through the exact C++ signature of
// the generated thunk. No game code runs here.
//
// The rules a renderer can break are kept: a destroyed object is only gone at the
// end of the frame, a call on it throws, managed memory without a handle is freed
// between frames, and a command buffer reads its materials when it is executed.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <functional>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <vector>

namespace unity {
[[noreturn]] inline void stop(const char *why,const std::string &detail="") {
    fprintf(stderr,"fake engine: %s %s\n",why,detail.c_str());
    std::exit(1);
}
struct ManagedException {};

struct Klass { std::string name; const Klass *base; };
inline std::map<std::string,Klass *> &classes() { static std::map<std::string,Klass *> all;return all; }
inline const Klass *klass(const std::string &name) {
    static const std::map<std::string,const char *> bases={
        {"UnityEngine.Component","UnityEngine.Object"},{"UnityEngine.GameObject","UnityEngine.Object"},
        {"UnityEngine.Transform","UnityEngine.Component"},{"UnityEngine.Behaviour","UnityEngine.Component"},
        {"UnityEngine.Renderer","UnityEngine.Component"},{"UnityEngine.MeshRenderer","UnityEngine.Renderer"},
        {"UnityEngine.SkinnedMeshRenderer","UnityEngine.Renderer"},{"UnityEngine.MeshFilter","UnityEngine.Component"},
        {"UnityEngine.Camera","UnityEngine.Behaviour"},{"UnityEngine.Animator","UnityEngine.Behaviour"},
        {"UnityEngine.Playables.PlayableDirector","UnityEngine.Behaviour"},
        {"UnityEngine.Material","UnityEngine.Object"},{"UnityEngine.Shader","UnityEngine.Object"},
        {"UnityEngine.Mesh","UnityEngine.Object"},{"UnityEngine.Texture","UnityEngine.Object"},
        {"UnityEngine.Texture2D","UnityEngine.Texture"},{"UnityEngine.RenderTexture","UnityEngine.Texture"},
        {"UnityEngine.AssetBundle","UnityEngine.Object"},
        {"UnityEngine.AssetBundleCreateRequest","UnityEngine.AsyncOperation"},
        {"UnityEngine.AssetBundleRequest","UnityEngine.AsyncOperation"},
        {"LLAS.Scene.Live.LiveMemberInfo","LLAS.Components.Members.MemberInfo"},
        {"LLAS.Scene.Live.Components.LiveMemberEyeContact","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.LiveDirector","LLAS.Scene.Live.LiveDirectorBase"},
        {"LLAS.Scene.Live.LiveDirectorBase","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreMember","LLAS.Components.Members.CommonCoreMember"},
        {"LLAS.Components.Members.CommonCoreMember","UnityEngine.Behaviour"},
        {"LLAS.Components.Members.BodyPartManager","UnityEngine.Behaviour"},
        {"LLAS.Components.Members.ShadowComponent","UnityEngine.Behaviour"},
        {"LLAS.Components.SkillCutin.SkillCutinCamera","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreCamera","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreCameraManager","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreMemberManager","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LivePropBasic","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveMemberPropBase","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveMemberPropUmbrella","LLAS.Scene.Live.Components.LiveMemberPropBase"},
        {"LLAS.Scene.Live.Components.LiveCoreStage","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreStageManager","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveCoreStageModel","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveMusicMachine","UnityEngine.Behaviour"},
        {"LLAS.Scene.Live.Components.LiveSplitScreenEffect","UnityEngine.Behaviour"},
        {"UnityEngine.Canvas","UnityEngine.Behaviour"},{"UnityEngine.CanvasRenderer","UnityEngine.Component"},
        {"UnityEngine.UI.Graphic","UnityEngine.Behaviour"},{"UnityEngine.UI.RawImage","UnityEngine.UI.Graphic"},
        {"LLAS.Scene.EntryPoint.HomeScene","UnityEngine.Behaviour"},
        {"LLAS.LoadingManager","UnityEngine.Behaviour"},{"LLAS.NaviChangeEffect","UnityEngine.Behaviour"},
        {"LLAS.Components.Navi.NaviHome","LLAS.Components.Navi.NaviSceneControllerWithBarrierBase"},
        {"LLAS.Components.Navi.NaviSceneControllerWithBarrierBase","LLAS.Components.Navi.NaviSceneControllerAction"},
        {"LLAS.Components.Navi.NaviSceneControllerAction","LLAS.Components.Navi.NaviSceneControllerBase"},
        {"LLAS.Components.Navi.NaviSceneControllerBase","UnityEngine.Behaviour"},
        {"LLAS.Components.Navi.NaviMember","LLAS.Components.Members.CommonCoreMember"},
        {"LLAS.Components.Navi.NaviCore","UnityEngine.Behaviour"},
        {"LLAS.Components.Navi.NaviModel","UnityEngine.Behaviour"},
        {"LLAS.Components.Navi.NaviAnimation","UnityEngine.Behaviour"},
        {"LLAS.SceneManager","UnityEngine.Behaviour"},{"LLAS.Components.UI.AsyncImage","UnityEngine.Behaviour"},
        {"LLAS.Scene.LiveMusicSelect.LiveMusicSelectDifficultyInfo","UnityEngine.Behaviour"}};
    Klass *&entry=classes()[name];
    if(!entry) {
        entry=new Klass{name,nullptr};
        auto base=bases.find(name);
        if(name.size()>2 && name.substr(name.size()-2)=="[]")entry->base=klass("System.Array");
        else if(base!=bases.end())entry->base=klass(base->second);
        else if(name!="System.Object")entry->base=klass("System.Object");
    }
    return entry;
}
inline bool is(const void *object,const char *name) {
    if(!object)return false;
    for(auto *k=*static_cast<const Klass *const *>(object);k;k=k->base)if(k->name==name)return true;
    return false;
}

struct V2 { float x=0,y=0; };
struct V3 { float x=0,y=0,z=0; };
struct V4 { float x=0,y=0,z=0,w=0; };
struct RGBA { uint8_t r=0,g=0,b=0,a=0; };
struct Matrix { float m[16]; };

// `raw` holds the managed fields at their pinned offsets.
struct Object {
    const Klass *type;
    unsigned char raw[504]{};
    std::string name;
    bool alive=true,dying=false,constructed=true,ours=false;
    int32_t id=0,hide=0;
};
template<class T>void field(void *object,size_t offset,T v) { std::memcpy(static_cast<char *>(object)+offset,&v,sizeof(v)); }

struct Transform;struct Material;struct Texture;struct Mesh;
struct GameObject:Object { static constexpr const char *kind="UnityEngine.GameObject";
    bool active=true;int32_t layer=0;Transform *transform=nullptr;std::vector<Object *> components; };
struct Component:Object { static constexpr const char *kind="UnityEngine.Component";GameObject *go=nullptr; };
struct Behaviour:Component { static constexpr const char *kind="UnityEngine.Behaviour";bool enabled=true; };
struct Transform:Component { static constexpr const char *kind="UnityEngine.Transform";
    Transform *parent=nullptr;std::vector<Transform *> children;V3 position,scale{1,1,1};V4 rotation{0,0,0,1}; };
struct Renderer:Component { static constexpr const char *kind="UnityEngine.Renderer";
    bool enabled=true;std::vector<Material *> materials;Mesh *mesh=nullptr;std::map<int,float> weights; };
struct MeshFilter:Component { static constexpr const char *kind="UnityEngine.MeshFilter";Mesh *mesh=nullptr; };
struct Shader:Object { static constexpr const char *kind="UnityEngine.Shader";
    std::vector<std::string> passes;std::set<std::string> properties;bool supported=true,any=false;int32_t queue=2000;
    bool has(const std::string &p) const { return any || properties.count(p); } };
struct Shape { std::string name;float weight=100;std::vector<V3> delta[3]; };
struct Mesh:Object { static constexpr const char *kind="UnityEngine.Mesh";
    bool readable=true,data=true;int uploads=0;std::vector<V3> vertices,normals;std::vector<V2> uv;
    std::vector<RGBA> colors;std::vector<int32_t> triangles;std::vector<Shape> shapes; };
struct Value { V4 v;float f=0;Texture *texture=nullptr;V2 scale{1,1},offset; };
struct Material:Object { std::string casterTag; static constexpr const char *kind="UnityEngine.Material";
    Shader *shader=nullptr;int32_t queue=-1;std::vector<std::string> keywords;std::map<std::string,Value> values; };
struct Drawn { std::string shader;Texture *source=nullptr;std::map<std::string,Value> values;unsigned at=0; };
struct Texture:Object { static constexpr const char *kind="UnityEngine.Texture";
    struct alignas(8) Sampler {
        uint8_t prefix[56]{};
        int32_t mode=1,level=1;
        float bias=0;
        int32_t wrap=0;
        unsigned writes=0;
    } sampler;
    bool noBacking=false;
    int32_t samples=1,filter=1,wrap=0;unsigned filterWrites=0;
    int32_t width=0,height=0,format=0,depth=0;bool created=false;unsigned uploads=0,applied=0;uint32_t pixels=0;Drawn last; };
struct Identifier { int32_t builtin=0,name=0;Texture *texture=nullptr;uint8_t rest[24]{}; };
static_assert(sizeof(Identifier)==40);
struct Command { enum Kind { Blit,Target,Vector } kind;Texture *source=nullptr;Identifier target;Material *material=nullptr;int32_t id=0;V4 v; };
struct CommandBuffer:Object { static constexpr const char *kind="UnityEngine.Rendering.CommandBuffer";
    std::vector<Command> list;bool disposed=false; };
struct Camera:Behaviour { float maskDepth=0; static constexpr const char *kind="UnityEngine.Camera";
    float nearClip=.3f,farClip=500,size=5;bool ortho=false;int32_t depthMode=1,path=1,clear=1;Texture *target=nullptr;
    int32_t width=0,height=0;std::map<int32_t,std::vector<CommandBuffer *>> buffers;unsigned shaderRenders=0; };
struct Player:Behaviour { static constexpr const char *kind="UnityEngine.Playables.PlayableDirector";double time=0; };
struct Canvas:Behaviour { static constexpr const char *kind="UnityEngine.Canvas"; };
struct CanvasRenderer:Component { static constexpr const char *kind="UnityEngine.CanvasRenderer";bool cull=false;float alpha=1,inherited=1; };
struct RawImage:Behaviour { static constexpr const char *kind="UnityEngine.UI.RawImage";
    Texture *texture=nullptr;Canvas *canvas=nullptr;CanvasRenderer *renderer=nullptr;V4 color{1,1,1,1};unsigned sets=0; };
struct Type:Object { const Klass *of=nullptr; };
struct Operation:Object { static constexpr const char *kind="UnityEngine.AsyncOperation";int polls=0;Object *result=nullptr; };
// Plain game objects: their pinned getters return `links[getter name]`.
struct Game:Behaviour { static constexpr const char *kind="System.Object";std::map<std::string,Object *> links;V3 point;Game *current=nullptr,*previous=nullptr; };

struct World {
    struct Blob { size_t size;bool pinned; };
    std::map<void *,Blob> blobs;           // strings and arrays
    std::vector<Object *> objects;
    std::vector<void *> handles{nullptr};
    std::map<std::string,int32_t> ids;std::vector<std::string> names{""};
    std::map<int32_t,Texture *> globals;std::map<int32_t,V4> vectors;std::map<std::string,float> floats;
    std::map<std::string,std::vector<V4>> arrays;std::map<std::string,Shader *> shaders;
    std::map<const Klass *,Type *> types;std::map<Material *,std::set<std::string>> stray;
    Texture *active=nullptr;Drawn screen;Object *state=nullptr;bool faults=false;
    unsigned drawn=0,exceptions=0,writes=0;
    std::vector<uint64_t> calls;std::vector<std::string> trail;bool tracing=false;
    int32_t device=16;                     // GraphicsDeviceType.Metal
    std::string panelUpdates;
    bool split=false;                      // LiveCoreCameraManager.IsSplitScreenEnabled
    struct { bool initialized=true,moving=false;int32_t scene=1; } menu;     // LLAS.SceneManager
    struct {
        std::string path,key="sfbody_st003_floor";
        int head=3,size=7,asset=9315001,stage=3,calls=0,miss=0;
        bool on=false,refuse=false;
        void *cached=nullptr;
    } choice;
    std::map<int32_t,int32_t> assetStages; // m_live_3d_asset: id to live_stage_master_id, -1 for a row that cannot be read
    std::function<void(const Command &,const Texture *)> watch;   // sees every blit
    std::function<bool()> auxiliary;       // the hook that tells our own camera from the game's
    struct {
        Game *favorite=nullptr;
        std::string key="member/test";
        int32_t suit=901,member=211;
        int unloaded=0;
        bool loading=false;
        std::vector<GameObject *> models;
        std::map<void *,std::vector<Transform *>> bones;
    } costume;
    std::vector<Shader *> bank;std::string bankFile;     // what LoadAllAssets returns, and the bytes it came from

    template<class T>T *make(const std::string &type,const std::string &name="") {
        auto *o=new T;
        o->type=klass(type);o->name=name;o->id=int32_t(-2*int(objects.size())-10);
        objects.push_back(o);return o;
    }
    template<class T>T *component(GameObject *go,const std::string &type) {
        auto *c=make<T>(type,go->name);c->go=go;go->components.push_back(c);return c;
    }
    GameObject *gameObject(const std::string &name,Transform *parent=nullptr) {
        auto *go=make<GameObject>("UnityEngine.GameObject",name);
        dress(go);attach(go->transform,parent);return go;
    }
    void dress(GameObject *go) { go->transform=component<Transform>(go,"UnityEngine.Transform"); }
    static void attach(Transform *t,Transform *parent) {
        if(t->parent) { auto &c=t->parent->children;for(size_t i=0;i<c.size();i++)if(c[i]==t) { c.erase(c.begin()+long(i));break; } }
        t->parent=parent;if(parent)parent->children.push_back(t);
    }

    void *blob(const Klass *type,size_t size,bool pinned=false) {
        auto *p=static_cast<unsigned char *>(std::calloc(1,size));
        std::memcpy(p,&type,8);blobs[p]={size,pinned};return p;
    }
    void *string(const std::string &text,bool pinned=false) {
        auto *p=static_cast<char *>(blob(klass("System.String"),22+2*text.size(),pinned));
        field(p,16,int32_t(text.size()));
        for(size_t i=0;i<text.size();i++)field(p,20+2*i,uint16_t(static_cast<unsigned char>(text[i])));
        return p;
    }
    static size_t stride(const std::string &element) {
        static const std::map<std::string,size_t> sizes={{"System.Byte",1},{"System.Int32",4},{"UnityEngine.Color32",4},
            {"UnityEngine.Vector2",8},{"UnityEngine.Vector3",12},{"UnityEngine.Vector4",16}};
        auto at=sizes.find(element);return at==sizes.end()?8:at->second;
    }
    void *array(const std::string &element,size_t count,const void *data=nullptr,bool pinned=false) {
        const size_t bytes=count*stride(element);
        auto *p=static_cast<char *>(blob(klass(element+"[]"),32+bytes,pinned));
        field(p,24,uint64_t(count));
        if(data)std::memcpy(p+32,data,bytes);
        return p;
    }
    template<class T>void *array(const std::string &element,const std::vector<T> &list) {
        static_assert(sizeof(T)!=1);return array(element,list.size(),list.data());
    }
    std::string text(void *string) {
        if(!is(string,"System.String") || !blobs.count(string))stop("not a string");
        int32_t n;std::memcpy(&n,static_cast<char *>(string)+16,4);
        std::string s;for(int32_t i=0;i<n;i++)s+=static_cast<char *>(string)[20+2*i];
        return s;
    }
    template<class T>std::vector<T> list(void *array,const std::string &element) {
        if(!array)throw ManagedException{};
        if(!is(array,(element+"[]").c_str()) || !blobs.count(array))stop("wrong array, expected",element);
        uint64_t n;std::memcpy(&n,static_cast<char *>(array)+24,8);
        std::vector<T> v(n);if(n)std::memcpy(static_cast<void *>(v.data()),static_cast<char *>(array)+32,n*sizeof(T));
        return v;
    }
    int32_t property(const std::string &name) {
        auto at=ids.emplace(name,int32_t(names.size()));
        if(at.second)names.push_back(name);
        return at.first->second;
    }
    Type *typeOf(const Klass *k) {
        Type *&t=types[k];
        if(!t) { t=make<Type>("System.Type");t->of=k; }
        return t;
    }

    // Destroy takes effect here, then everything managed without a root goes.
    void endFrame() {
        for(auto *o:objects)if(o->dying) { o->alive=false;o->dying=false; }
        std::set<void *> kept;
        for(void *h:handles)if(h) {
            kept.insert(h);
            if(blobs.count(h) && is(h,"System.String[]"))for(void *s:list<void *>(h,"System.String"))kept.insert(s);
        }
        for(auto it=blobs.begin();it!=blobs.end();) {
            if(it->second.pinned || kept.count(it->first)) { ++it;continue; }
            std::memset(it->first,0xdd,it->second.size);std::free(it->first);it=blobs.erase(it);
        }
    }
    size_t rooted() const { size_t n=0;for(void *h:handles)n+=h!=nullptr;return n; }

    static V4 mul(V4 a,V4 b) {
        return {a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,a.w*b.y-a.x*b.z+a.y*b.w+a.z*b.x,
                a.w*b.z+a.x*b.y-a.y*b.x+a.z*b.w,a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z};
    }
    static Matrix local(const Transform &t) {
        const auto &q=t.rotation;const auto &s=t.scale;
        const float x=q.x,y=q.y,z=q.z,w=q.w;
        return {{(1-2*(y*y+z*z))*s.x,2*(x*y+z*w)*s.x,2*(x*z-y*w)*s.x,0,
                 2*(x*y-z*w)*s.y,(1-2*(x*x+z*z))*s.y,2*(y*z+x*w)*s.y,0,
                 2*(x*z+y*w)*s.z,2*(y*z-x*w)*s.z,(1-2*(x*x+y*y))*s.z,0,t.position.x,t.position.y,t.position.z,1}};
    }
    static Matrix world(const Transform &t) {
        Matrix out=local(t);
        for(auto *p=t.parent;p;p=p->parent) {
            const Matrix a=local(*p),b=out;
            for(int c=0;c<4;c++)for(int r=0;r<4;r++) {
                float sum=0;for(int k=0;k<4;k++)sum+=a.m[4*k+r]*b.m[4*c+k];
                out.m[4*c+r]=sum;
            }
        }
        return out;
    }

    void run(CommandBuffer &buffer) {
        for(auto &c:buffer.list) {
            if(c.kind==Command::Vector) { vectors[c.id]=c.v;continue; }
            if(c.kind==Command::Target) {
                // Without a texture only the screen is meant: -1 as a name (the stock final
                // copy and ours) or as a builtin type (D88 on Android).
                if(!c.target.texture && !(c.target.builtin==-4 && c.target.name==-1) && c.target.builtin!=-1)stop("unknown render target in",buffer.name);
                active=c.target.texture;continue; }
            if(!c.source || !c.source->alive || !c.source->created)stop("Blit from a dead texture in",buffer.name);
            if(!c.material || !c.material->alive || !c.material->shader)stop("Blit with a dead material in",buffer.name);
            if(c.target.texture && (!c.target.texture->alive || !c.target.texture->created))stop("Blit to a dead target in",buffer.name);
            for(auto &v:c.material->values)
                if(v.second.texture && !v.second.texture->alive)stop("Blit reads a dead texture:",v.first);
            if(!c.target.texture && c.target.builtin!=1)stop("Blit without a target in",buffer.name);
            auto *t=c.target.texture?c.target.texture:active;
            if(watch)watch(c,t);
            (t?t->last:screen)={c.material->shader->name,c.source,c.material->values,++drawn};
            if(c.target.texture)active=c.target.texture;
        }
    }
};
inline World *world;

template<class T>T &live(void *object) {
    if(!object)throw ManagedException{};
    if(!is(object,T::kind))stop("wrong object class, expected",T::kind);
    auto *o=static_cast<T *>(static_cast<Object *>(object));
    if(is(object,"UnityEngine.Object") && !o->alive)throw ManagedException{};
    if(!o->constructed) {     // no native object yet
        if(!world->faults)stop("object used before its constructor:",o->type->name);
        throw ManagedException{};
    }
    return *o;
}
template<class T>T *maybe(void *object) { return object?&live<T>(object):nullptr; }

struct Call {
    const char *owner,*name;void *self;void *const *arg;void *out;
    template<class T>T get(int i) const { T v;std::memcpy(static_cast<void *>(&v),arg[i],sizeof(T));return v; }
    void *ref(int i) const { return get<void *>(i); }
    std::string text(int i) const { void *s=ref(i);if(!s)throw ManagedException{};return world->text(s); }
    std::string property(int i) const {
        const int32_t id=get<int32_t>(i);
        if(id<=0 || size_t(id)>=world->names.size())stop("unknown property id in",name);
        return world->names[size_t(id)];
    }
    template<class T>void give(const T &v) const { std::memcpy(out,&v,sizeof(T)); }
    template<class T>T &me() const { return live<T>(self); }
    // A constructor runs once, on memory from GetUninitializedObject.
    template<class T>T &construct() const {
        auto *o=static_cast<T *>(static_cast<Object *>(self));
        if(o->constructed)stop("constructed twice:",o->type->name);
        o->constructed=true;return *o;
    }
};
struct Handler { bool writes;void (*run)(const Call &); };

inline Component *componentOf(GameObject &go,void *type) {
    for(auto *c:go.components)if(c->alive && is(c,static_cast<Type *>(type)->of->name.c_str()))return static_cast<Component *>(c);
    return nullptr;
}
inline void gather(GameObject &go,const std::string &type,bool inactive,std::vector<Object *> &out) {
    if(!go.active && !inactive)return;
    for(auto *c:go.components)if(c->alive && is(c,type.c_str()))out.push_back(c);
    for(auto *t:go.transform->children)gather(*t->go,type,inactive,out);
}
inline void destroy(Object *o) {
    o->dying=true;
    if(is(o,"UnityEngine.GameObject"))for(auto *t:static_cast<GameObject *>(o)->transform->children)destroy(t->go);
    if(is(o,"UnityEngine.GameObject"))for(auto *c:static_cast<GameObject *>(o)->components)c->dying=true;
}
inline GameObject *shadowPrefab=nullptr;
inline Object *cloneObject(Object *source) {
    if(is(source,"UnityEngine.Mesh")) { auto *m=world->make<Mesh>("UnityEngine.Mesh");const int id=m->id;*m=*static_cast<Mesh *>(source);m->id=id;m->name+="(Clone)";m->ours=true;return m; }
    if(is(source,"UnityEngine.Material")) { auto *m=world->make<Material>("UnityEngine.Material");const int id=m->id;*m=*static_cast<Material *>(source);m->id=id;m->name+="(Clone)";m->ours=true;return m; }
    if(!is(source,"UnityEngine.GameObject"))stop("cannot clone",source->type->name);
    auto &from=*static_cast<GameObject *>(source);
    auto *go=world->gameObject(from.name+"(Clone)",from.transform->parent);
    go->active=from.active;go->layer=from.layer;go->ours=true;
    go->transform->position=from.transform->position;go->transform->rotation=from.transform->rotation;go->transform->scale=from.transform->scale;
    for(auto *c:from.components) {
        if(is(c,"UnityEngine.Renderer")) { auto &r=*static_cast<Renderer *>(c);auto *n=world->component<Renderer>(go,c->type->name);n->enabled=r.enabled;n->materials=r.materials;n->mesh=r.mesh; }
        else if(is(c,"UnityEngine.MeshFilter"))world->component<MeshFilter>(go,"UnityEngine.MeshFilter")->mesh=static_cast<MeshFilter *>(c)->mesh;
        else if(!is(c,"UnityEngine.Transform"))stop("cannot clone component",c->type->name);
    }
    if(from.name=="projection") {
        auto *marker=from.transform->children.front()->go;
        auto *child=world->gameObject(marker->name,go->transform);
        auto *draw=world->component<Renderer>(child,"UnityEngine.MeshRenderer");
        draw->enabled=false;
        draw->materials=static_cast<Renderer *>(componentOf(*marker,world->typeOf(klass("UnityEngine.Renderer"))))->materials;
    } else if(!from.transform->children.empty())stop("clone of a parent object:",from.name);
    return go;
}
inline const Value &valueOf(const Call &c,const std::string &name) {
    static const Value none;
    auto &m=c.me<Material>();auto at=m.values.find(name);return at==m.values.end()?none:at->second;
}
inline Value &setValue(const Call &c,const std::string &name) {
    auto &m=c.me<Material>();
    if(!m.shader || !m.shader->has(name))world->stray[&m].insert(name);
    return m.values[name];
}
inline Texture &newTexture(const Call &c,bool render) {
    auto &t=c.construct<Texture>();t.width=c.get<int32_t>(0);t.height=c.get<int32_t>(1);
    t.format=c.get<int32_t>(render?3:2);t.created=!render;
    if(render)t.depth=c.get<int32_t>(2);
    if(t.width<1 || t.height<1 || t.width>8192 || t.height>8192)stop("bad texture size");
    return t;
}
inline void link(const Call &c) {
    auto &g=*static_cast<Game *>(static_cast<Object *>(c.self));
    auto at=g.links.find(c.name);
    if(at==g.links.end())stop("game object has no",std::string(c.owner)+"."+c.name);
    c.give<void *>(at->second);
}

inline uint32_t fnv(const void *data,size_t size) {
    uint32_t h=2166136261u;for(size_t i=0;i<size;i++)h=(h^static_cast<const uint8_t *>(data)[i])*16777619u;
    return h;
}
inline bool activeInHierarchy(const GameObject *go) { bool on=true;for(auto *t=go->transform;t;t=t->parent)on&=t->go->active;return on; }

#define READ {false,[](const Call &c)
#define WRITE {true,[](const Call &c)
inline const std::map<std::string,Handler> &handlers() {
    using std::string;
    static const std::map<string,Handler> all={
    {"System.Runtime.InteropServices.Marshal.PtrToStringAnsi(System.IntPtr)",READ { auto *p=c.get<const char *>(0);c.give<void *>(p?world->string(p):nullptr); }}},
    {"System.Runtime.Serialization.FormatterServices.GetUninitializedObject(System.Type)",READ {
        auto *k=static_cast<Type *>(c.ref(0))->of;Object *o;
        if(k->name=="UnityEngine.Material")o=world->make<Material>(k->name);
        else if(k->name=="UnityEngine.Texture2D" || k->name=="UnityEngine.RenderTexture")o=world->make<Texture>(k->name);
        else if(k->name=="UnityEngine.Rendering.CommandBuffer")o=world->make<CommandBuffer>(k->name);
        else if(k->name=="UnityEngine.GameObject")o=world->make<GameObject>(k->name);
        else if(k->name=="UnityEngine.Mesh")o=world->make<Mesh>(k->name);
        else if(k->name=="LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData")o=world->make<Game>(k->name);
        else stop("no memory layout for",k->name);
        o->constructed=false;o->ours=true;c.give<void *>(o); }}},
    {"System.Array.CreateInstance(System.Type,System.Int32)",READ { c.give(world->array(static_cast<Type *>(c.ref(0))->of->name,size_t(c.get<int32_t>(1)))); }}},
    {"System.Array.SetValue(System.Object,System.Int32)",READ {   // writes only the caller's own array
        uint64_t n;std::memcpy(&n,static_cast<char *>(c.self)+24,8);const int32_t i=c.get<int32_t>(1);
        if(i<0 || uint64_t(i)>=n)throw ManagedException{};
        field(c.self,32+8*size_t(i),c.ref(0)); }}},
    {"System.Object.GetType()",READ { c.give<void *>(world->typeOf(*static_cast<const Klass **>(c.self))); }}},

    {"UnityEngine.Object.op_Implicit(UnityEngine.Object)",READ { auto *o=static_cast<Object *>(c.ref(0));c.give<uint8_t>(o && o->constructed && o->alive); }}},
    {"UnityEngine.Object.Destroy(UnityEngine.Object)",WRITE { auto *o=static_cast<Object *>(c.ref(0));if(!o)return;
        if(!o->ours)stop("the renderer destroyed an object it did not make:",o->name);
        destroy(o); }}},
    {"UnityEngine.Object.FindObjectsOfType(System.Type)",READ {
        const string type=static_cast<Type *>(c.ref(0))->of->name;std::vector<Object *> found;
        for(auto *o:world->objects)if(o->alive && is(o,type.c_str()) && activeInHierarchy(static_cast<Component *>(o)->go))found.push_back(o);
        c.give(world->array("UnityEngine.Object",found)); }}},
    {"UnityEngine.Object.GetInstanceID()",READ { c.give(static_cast<Object *>(c.self)->id); }}},
    {"UnityEngine.Object.Instantiate(UnityEngine.Object)",WRITE { if(!c.ref(0))throw ManagedException{};c.give<void *>(cloneObject(static_cast<Object *>(c.ref(0)))); }}},
    {"UnityEngine.Object.get_name()",READ { auto *o=static_cast<Object *>(c.self);if(!o->alive)throw ManagedException{};c.give(world->string(o->name)); }}},
    {"UnityEngine.Object.set_name(System.String)",WRITE { static_cast<Object *>(c.self)->name=c.text(0); }}},
    {"UnityEngine.Object.set_hideFlags(UnityEngine.HideFlags)",WRITE { static_cast<Object *>(c.self)->hide=c.get<int32_t>(0); }}},

    {"UnityEngine.Component.GetComponent(System.Type)",READ { c.give<void *>(componentOf(*c.me<Component>().go,c.ref(0))); }}},
    {"UnityEngine.Component.get_gameObject()",READ { c.give<void *>(c.me<Component>().go); }}},
    {"UnityEngine.Component.get_transform()",READ { c.give<void *>(c.me<Component>().go->transform); }}},
    {"UnityEngine.GameObject..ctor(System.String)",WRITE { auto &go=c.construct<GameObject>();go.name=c.text(0);world->dress(&go);World::attach(go.transform,nullptr); }}},
    {"UnityEngine.GameObject.AddComponent(System.Type)",WRITE {
        auto &go=c.me<GameObject>();const string type=static_cast<Type *>(c.ref(0))->of->name;Component *n;
        if(type=="UnityEngine.Camera")n=world->component<Camera>(&go,type);
        else if(type=="UnityEngine.MeshFilter")n=world->component<MeshFilter>(&go,type);
        else if(type=="UnityEngine.MeshRenderer")n=world->component<Renderer>(&go,type);
        else stop("AddComponent",type);
        n->ours=true;c.give<void *>(n); }}},
    {"UnityEngine.GameObject.GetComponent(System.Type)",READ { c.give<void *>(componentOf(c.me<GameObject>(),c.ref(0))); }}},
    {"UnityEngine.GameObject.GetComponentsInChildren(System.Type,System.Boolean)",READ {
        const string type=static_cast<Type *>(c.ref(0))->of->name;std::vector<Object *> found;
        gather(c.me<GameObject>(),type,c.get<uint8_t>(1)!=0,found);c.give(world->array(type,found)); }}},
    {"UnityEngine.GameObject.get_activeInHierarchy()",READ { c.give<uint8_t>(activeInHierarchy(&c.me<GameObject>())); }}},
    {"UnityEngine.GameObject.get_layer()",READ { c.give(c.me<GameObject>().layer); }}},
    {"UnityEngine.GameObject.set_layer(System.Int32)",WRITE { c.me<GameObject>().layer=c.get<int32_t>(0); }}},
    {"UnityEngine.GameObject.get_transform()",READ { c.give<void *>(c.me<GameObject>().transform); }}},
    {"UnityEngine.Behaviour.get_isActiveAndEnabled()",READ { auto &b=c.me<Behaviour>();bool on=b.enabled;for(auto *t=b.go?b.go->transform:nullptr;t;t=t->parent)on&=t->go->active;c.give<uint8_t>(on); }}},
    {"UnityEngine.Behaviour.set_enabled(System.Boolean)",WRITE { c.me<Behaviour>().enabled=c.get<uint8_t>(0)!=0; }}},

    {"UnityEngine.Transform.Find(System.String)",READ {
        auto *at=&c.me<Transform>();std::stringstream path(c.text(0));string part;
        while(at && std::getline(path,part,'/')) { Transform *next=nullptr;for(auto *t:at->children)if(!next && t->alive && t->go->name==part)next=t;at=next; }
        c.give<void *>(at); }}},
    {"UnityEngine.Transform.SetParent(UnityEngine.Transform,System.Boolean)",WRITE { if(c.get<uint8_t>(1))stop("SetParent keeps the world pose");World::attach(&c.me<Transform>(),maybe<Transform>(c.ref(0))); }}},
    {"UnityEngine.Transform.get_parent()",READ { c.give<void *>(c.me<Transform>().parent); }}},
    {"UnityEngine.Transform.get_localPosition()",READ { c.give(c.me<Transform>().position); }}},
    {"UnityEngine.Transform.get_localRotation()",READ { c.give(c.me<Transform>().rotation); }}},
    {"UnityEngine.Transform.get_localScale()",READ { c.give(c.me<Transform>().scale); }}},
    {"UnityEngine.Transform.set_localPosition(UnityEngine.Vector3)",WRITE { c.me<Transform>().position=c.get<V3>(0); }}},
    {"UnityEngine.Transform.set_localRotation(UnityEngine.Quaternion)",WRITE { c.me<Transform>().rotation=c.get<V4>(0); }}},
    {"UnityEngine.Transform.set_localScale(UnityEngine.Vector3)",WRITE { c.me<Transform>().scale=c.get<V3>(0); }}},
    {"UnityEngine.Transform.get_localToWorldMatrix()",READ { c.give(World::world(c.me<Transform>())); }}},
    {"UnityEngine.Transform.get_position()",READ { auto m=World::world(c.me<Transform>());c.give(V3{m.m[12],m.m[13],m.m[14]}); }}},

    {"UnityEngine.Renderer.get_enabled()",READ { c.give<uint8_t>(c.me<Renderer>().enabled); }}},
    {"UnityEngine.Renderer.set_enabled(System.Boolean)",WRITE { c.me<Renderer>().enabled=c.get<uint8_t>(0)!=0; }}},
    {"UnityEngine.Renderer.get_sharedMaterial()",READ { auto &m=c.me<Renderer>().materials;c.give<void *>(m.empty()?nullptr:m[0]); }}},
    {"UnityEngine.Renderer.get_sharedMaterials()",READ { c.give(world->array("UnityEngine.Material",c.me<Renderer>().materials)); }}},
    {"UnityEngine.Renderer.set_sharedMaterial(UnityEngine.Material)",WRITE { auto &m=c.me<Renderer>().materials;if(m.empty())m.resize(1);m[0]=maybe<Material>(c.ref(0)); }}},
    {"UnityEngine.Renderer.set_sharedMaterials(UnityEngine.Material[])",WRITE { c.me<Renderer>().materials=world->list<Material *>(c.ref(0),"UnityEngine.Material"); }}},
    {"UnityEngine.SkinnedMeshRenderer.get_sharedMesh()",READ { c.give<void *>(c.me<Renderer>().mesh); }}},
    {"UnityEngine.SkinnedMeshRenderer.set_sharedMesh(UnityEngine.Mesh)",WRITE { auto &r=c.me<Renderer>();r.mesh=maybe<Mesh>(c.ref(0));r.weights.clear(); }}},
    {"UnityEngine.SkinnedMeshRenderer.GetBlendShapeWeight(System.Int32)",READ { c.give(c.me<Renderer>().weights[c.get<int32_t>(0)]); }}},
    {"UnityEngine.SkinnedMeshRenderer.SetBlendShapeWeight(System.Int32,System.Single)",WRITE { c.me<Renderer>().weights[c.get<int32_t>(0)]=c.get<float>(1); }}},
    {"UnityEngine.MeshFilter.get_sharedMesh()",READ { c.give<void *>(c.me<MeshFilter>().mesh); }}},
    {"UnityEngine.MeshFilter.set_sharedMesh(UnityEngine.Mesh)",WRITE { c.me<MeshFilter>().mesh=maybe<Mesh>(c.ref(0)); }}},

    {"UnityEngine.Mesh..ctor()",WRITE { c.construct<Mesh>(); }}},
    {"UnityEngine.Mesh.MarkDynamic()",WRITE { c.me<Mesh>(); }}},
    {"UnityEngine.Mesh.RecalculateBounds()",WRITE { c.me<Mesh>(); }}},
    {"UnityEngine.Mesh.get_isReadable()",READ { c.give<uint8_t>(c.me<Mesh>().readable); }}},
#define MESH_ARRAY(what,element,type) \
    {"UnityEngine.Mesh.get_" #what "()",READ { auto &m=c.me<Mesh>();if(!m.data)stop("no dumped data for mesh",m.name);c.give(world->array(element,m.what##_)); }}}, \
    {"UnityEngine.Mesh.set_" #what "(" element "[])",WRITE { auto &m=c.me<Mesh>();m.what##_=world->list<type>(c.ref(0),element);++m.uploads; }}}
#define vertices_ vertices
#define uv_ uv
#define colors32_ colors
    MESH_ARRAY(vertices,"UnityEngine.Vector3",V3),
    MESH_ARRAY(uv,"UnityEngine.Vector2",V2),
    MESH_ARRAY(colors32,"UnityEngine.Color32",RGBA),
#undef vertices_
#undef uv_
#undef colors32_
#undef MESH_ARRAY
    {"UnityEngine.Mesh.set_normals(UnityEngine.Vector3[])",WRITE { c.me<Mesh>().normals=world->list<V3>(c.ref(0),"UnityEngine.Vector3"); }}},
    {"UnityEngine.Mesh.get_triangles()",READ { c.give(world->array("System.Int32",c.me<Mesh>().triangles)); }}},
    {"UnityEngine.Mesh.set_triangles(System.Int32[])",WRITE { c.me<Mesh>().triangles=world->list<int32_t>(c.ref(0),"System.Int32"); }}},
    {"UnityEngine.Mesh.get_blendShapeCount()",READ { c.give(int32_t(c.me<Mesh>().shapes.size())); }}},
    {"UnityEngine.Mesh.GetBlendShapeName(System.Int32)",READ { c.give(world->string(c.me<Mesh>().shapes.at(size_t(c.get<int32_t>(0))).name)); }}},
    {"UnityEngine.Mesh.GetBlendShapeFrameCount(System.Int32)",READ { c.give(int32_t(1)); }}},
    {"UnityEngine.Mesh.GetBlendShapeFrameWeight(System.Int32,System.Int32)",READ { c.give(c.me<Mesh>().shapes.at(size_t(c.get<int32_t>(0))).weight); }}},
    {"UnityEngine.Mesh.GetBlendShapeFrameVertices(System.Int32,System.Int32,UnityEngine.Vector3[],UnityEngine.Vector3[],UnityEngine.Vector3[])",READ {
        auto &m=c.me<Mesh>();auto &s=m.shapes.at(size_t(c.get<int32_t>(0)));
        for(int i=0;i<3;i++) { if(world->list<V3>(c.ref(2+i),"UnityEngine.Vector3").size()!=m.vertices.size())throw ManagedException{};
            if(!s.delta[i].empty())std::memcpy(static_cast<char *>(c.ref(2+i))+32,s.delta[i].data(),12*s.delta[i].size()); } }}},
    {"UnityEngine.Mesh.AddBlendShapeFrame(System.String,System.Single,UnityEngine.Vector3[],UnityEngine.Vector3[],UnityEngine.Vector3[])",WRITE {
        Shape s;s.name=c.text(0);s.weight=c.get<float>(1);
        for(int i=0;i<3;i++)s.delta[i]=world->list<V3>(c.ref(2+i),"UnityEngine.Vector3");
        c.me<Mesh>().shapes.push_back(std::move(s)); }}},

    {"UnityEngine.Material..ctor(UnityEngine.Material)",WRITE { auto &from=live<Material>(c.ref(0));auto &m=c.construct<Material>();m.shader=from.shader;m.queue=from.queue;m.keywords=from.keywords;m.values=from.values;m.name=from.name; }}},
    {"UnityEngine.Material..ctor(UnityEngine.Shader)",WRITE { auto &s=live<Shader>(c.ref(0));auto &m=c.construct<Material>();m.shader=&s;m.name=s.name; }}},
    {"UnityEngine.Material.GetTag(System.String,System.Boolean,System.String)",READ { c.give(world->string(c.me<Material>().casterTag)); }}},
    {"UnityEngine.Material.SetOverrideTag(System.String,System.String)",WRITE { c.me<Material>().casterTag=c.text(1); }}},
    {"UnityEngine.Material.get_shader()",READ { c.give<void *>(c.me<Material>().shader); }}},
    {"UnityEngine.Material.set_shader(UnityEngine.Shader)",WRITE { auto &m=c.me<Material>();// Shader assignment rebuilds the sheet without undeclared overrides.
        if(m.shader && !m.shader->has("_RenderTextureResolution"))m.values.erase("_RenderTextureResolution");
        m.shader=&live<Shader>(c.ref(0));m.queue=-1;m.keywords.clear(); }}},
    {"UnityEngine.Material.get_passCount()",READ { c.give(int32_t(c.me<Material>().shader->passes.size())); }}},
    {"UnityEngine.Material.FindPass(System.String)",READ { auto &p=c.me<Material>().shader->passes;int32_t at=-1;const string name=c.text(0);for(size_t i=0;i<p.size();i++)if(at<0 && p[i]==name)at=int32_t(i);c.give(at); }}},
    {"UnityEngine.Material.get_renderQueue()",READ { auto &m=c.me<Material>();c.give(m.queue<0?m.shader->queue:m.queue); }}},
    {"UnityEngine.Material.set_renderQueue(System.Int32)",WRITE { c.me<Material>().queue=c.get<int32_t>(0); }}},
    {"UnityEngine.Material.get_shaderKeywords()",READ { std::vector<void *> s;for(auto &k:c.me<Material>().keywords)s.push_back(world->string(k));c.give(world->array("System.String",s)); }}},
    {"UnityEngine.Material.set_shaderKeywords(System.String[])",WRITE { std::vector<string> k;for(void *s:world->list<void *>(c.ref(0),"System.String"))k.push_back(world->text(s));c.me<Material>().keywords=k; }}},
    {"UnityEngine.Material.get_mainTexture()",READ { c.give<void *>(valueOf(c,"_MainTex").texture); }}},
    {"UnityEngine.Material.HasProperty(System.Int32)",READ { c.give<uint8_t>(c.me<Material>().shader->has(c.property(0))); }}},
    {"UnityEngine.Material.HasProperty(System.String)",READ { c.give<uint8_t>(c.me<Material>().shader->has(c.text(0))); }}},
    {"UnityEngine.Material.GetFloat(System.String)",READ { c.give(valueOf(c,c.text(0)).f); }}},
    {"UnityEngine.Material.GetVector(System.String)",READ { c.give(valueOf(c,c.text(0)).v); }}},
    {"UnityEngine.Material.GetTexture(System.Int32)",READ { c.give<void *>(valueOf(c,c.property(0)).texture); }}},
    {"UnityEngine.Material.GetTextureOffset(System.Int32)",READ { c.give(valueOf(c,c.property(0)).offset); }}},
    {"UnityEngine.Material.SetFloat(System.Int32,System.Single)",WRITE { setValue(c,c.property(0)).f=c.get<float>(1); }}},
    {"UnityEngine.Material.SetVector(System.String,UnityEngine.Vector4)",WRITE { auto v=c.get<V4>(1);if(!std::isfinite(v.x+v.y+v.z+v.w))stop("not finite:",c.text(0));setValue(c,c.text(0)).v=v; }}},
    {"UnityEngine.Material.SetTexture(System.Int32,UnityEngine.Texture)",WRITE { setValue(c,c.property(0)).texture=maybe<Texture>(c.ref(1)); }}},
    {"UnityEngine.Material.SetTexture(System.String,UnityEngine.Texture)",WRITE { setValue(c,c.text(0)).texture=maybe<Texture>(c.ref(1)); }}},
    {"UnityEngine.Material.SetTextureOffset(System.Int32,UnityEngine.Vector2)",WRITE { setValue(c,c.property(0)).offset=c.get<V2>(1); }}},
    {"UnityEngine.Material.SetTextureScale(System.Int32,UnityEngine.Vector2)",WRITE { setValue(c,c.property(0)).scale=c.get<V2>(1); }}},

    {"UnityEngine.Shader.Find(System.String)",READ { auto at=world->shaders.find(c.text(0));c.give<void *>(at==world->shaders.end()?nullptr:at->second); }}},
    {"UnityEngine.Shader.PropertyToID(System.String)",READ { c.give(world->property(c.text(0))); }}},
    {"UnityEngine.Shader.GetGlobalTexture(System.Int32)",READ { c.give<void *>(world->globals[c.get<int32_t>(0)]); }}},
    {"UnityEngine.Shader.SetGlobalVector(System.Int32,UnityEngine.Vector4)",WRITE { world->vectors[c.get<int32_t>(0)]=c.get<V4>(1); }}},
    {"UnityEngine.Shader.SetGlobalFloat(System.String,System.Single)",WRITE { world->floats[c.text(0)]=c.get<float>(1); }}},
    {"UnityEngine.Shader.SetGlobalVectorArray(System.String,UnityEngine.Vector4[])",WRITE { world->arrays[c.text(0)]=world->list<V4>(c.ref(1),"UnityEngine.Vector4"); }}},
    {"UnityEngine.Shader.get_isSupported()",READ { c.give<uint8_t>(c.me<Shader>().supported); }}},
    {"UnityEngine.SystemInfo.get_graphicsDeviceType()",READ { c.give(world->device); }}},

    {"UnityEngine.Texture.get_width()",READ { c.give(c.me<Texture>().width); }}},
    {"UnityEngine.Texture.get_height()",READ { c.give(c.me<Texture>().height); }}},
    {"UnityEngine.Texture.get_filterMode()",READ { c.give(c.me<Texture>().filter); }}},
    {"UnityEngine.Texture.get_wrapMode()",READ { c.give(c.me<Texture>().wrap); }}},
    {"UnityEngine.Texture.set_filterMode(UnityEngine.FilterMode)",WRITE {
        auto &t=c.me<Texture>();t.filter=c.get<int32_t>(0);++t.filterWrites; }}},
    {"UnityEngine.Texture.set_wrapMode(UnityEngine.TextureWrapMode)",WRITE { c.me<Texture>(); }}},
    {"UnityEngine.Texture2D..ctor(System.Int32,System.Int32,UnityEngine.TextureFormat,System.Boolean)",WRITE { newTexture(c,false); }}},
    {"UnityEngine.Texture2D.LoadRawTextureData(System.IntPtr,System.Int32)",WRITE {
        auto &t=c.me<Texture>();auto *p=c.get<const uint8_t *>(0);const int32_t n=c.get<int32_t>(1);
        if(!p || n!=t.width*t.height*4 || t.format!=4)throw ManagedException{};
        t.pixels=fnv(p,size_t(n));++t.uploads; }}},
    {"UnityEngine.Texture2D.Apply(System.Boolean,System.Boolean)",WRITE { c.me<Texture>().applied=c.me<Texture>().uploads; }}},
    {"UnityEngine.RenderTexture..ctor(System.Int32,System.Int32,System.Int32,UnityEngine.RenderTextureFormat,UnityEngine.RenderTextureReadWrite)",WRITE { newTexture(c,true); }}},
    {"UnityEngine.RenderTexture.set_antiAliasing(System.Int32)",WRITE { c.me<Texture>().samples=c.get<int32_t>(0); }}},
    {"LLAS.Scene.Live.Components.LiveCoreCamera.SetRenderTextures(UnityEngine.RenderTexture,UnityEngine.RenderTexture,UnityEngine.RenderTexture)",WRITE {
        auto &links=c.me<Game>().links;
        links["color"]=maybe<Texture>(c.ref(0));links["post"]=maybe<Texture>(c.ref(1));links["depth"]=maybe<Texture>(c.ref(2));
    }}},
    {"LLAS.Components.SkillCutin.SkillCutinCamera.SetRenderTextures(UnityEngine.RenderTexture,UnityEngine.RenderTexture)",WRITE {
        auto &links=c.me<Game>().links;
        links["color"]=maybe<Texture>(c.ref(0));links["depth"]=maybe<Texture>(c.ref(1));
    }}},
    {"UnityEngine.RenderTexture.Create()",WRITE { c.me<Texture>().created=true;c.give<uint8_t>(1); }}},
    {"UnityEngine.RenderTexture.IsCreated()",READ { c.give<uint8_t>(c.me<Texture>().created); }}},
    {"UnityEngine.RenderTexture.get_format()",READ { c.give(c.me<Texture>().format); }}},
    {"UnityEngine.RenderTexture.get_active()",READ { c.give<void *>(world->active); }}},
    {"UnityEngine.RenderTexture.set_active(UnityEngine.RenderTexture)",WRITE { world->active=maybe<Texture>(c.ref(0)); }}},

    {"UnityEngine.Rendering.RenderTargetIdentifier.op_Implicit(UnityEngine.Texture)",READ { Identifier id;id.texture=&live<Texture>(c.ref(0));c.give(id); }}},
    {"UnityEngine.Rendering.RenderTargetIdentifier.op_Implicit(UnityEngine.Rendering.BuiltinRenderTextureType)",READ { Identifier id;id.builtin=c.get<int32_t>(0);c.give(id); }}},
    {"UnityEngine.Rendering.RenderTargetIdentifier.op_Implicit(System.Int32)",READ { Identifier id;id.builtin=-4;id.name=c.get<int32_t>(0);c.give(id); }}},
    {"UnityEngine.Rendering.CommandBuffer..ctor()",WRITE { auto &b=c.construct<CommandBuffer>();static uintptr_t next=0x1000;field(&b,16,next+=16); }}},
    {"UnityEngine.Rendering.CommandBuffer.Dispose()",WRITE {   // also legal, as in its finalizer, when the constructor threw
        if(!c.self || !is(c.self,"UnityEngine.Rendering.CommandBuffer"))stop("Dispose");
        auto &b=*static_cast<CommandBuffer *>(static_cast<Object *>(c.self));b.disposed=true;b.list.clear();field(&b,16,uintptr_t(0)); }}},
    {"UnityEngine.Rendering.CommandBuffer.Clear()",WRITE { c.me<CommandBuffer>().list.clear(); }}},
    {"UnityEngine.Rendering.CommandBuffer.set_name(System.String)",WRITE { c.me<CommandBuffer>().name=c.text(0); }}},
    {"UnityEngine.Rendering.CommandBuffer.Blit(UnityEngine.Texture,UnityEngine.Rendering.RenderTargetIdentifier,UnityEngine.Material,System.Int32)",WRITE {
        Command d;d.kind=Command::Blit;d.source=maybe<Texture>(c.ref(0));d.target=c.get<Identifier>(1);d.material=maybe<Material>(c.ref(2));
        if(c.get<int32_t>(3)!=0)stop("Blit pass");
        c.me<CommandBuffer>().list.push_back(d); }}},
    {"UnityEngine.Rendering.CommandBuffer.SetRenderTarget(UnityEngine.Rendering.RenderTargetIdentifier)",WRITE { Command d;d.kind=Command::Target;d.target=c.get<Identifier>(0);c.me<CommandBuffer>().list.push_back(d); }}},
    {"UnityEngine.Rendering.CommandBuffer.SetGlobalVector(System.Int32,UnityEngine.Vector4)",WRITE { Command d;d.kind=Command::Vector;d.id=c.get<int32_t>(0);d.v=c.get<V4>(1);c.me<CommandBuffer>().list.push_back(d); }}},
    {"UnityEngine.Graphics.ExecuteCommandBuffer(UnityEngine.Rendering.CommandBuffer)",WRITE { world->run(live<CommandBuffer>(c.ref(0))); }}},

    {"UnityEngine.Camera.GetCommandBuffers(UnityEngine.Rendering.CameraEvent)",READ { c.give(world->array("UnityEngine.Rendering.CommandBuffer",c.me<Camera>().buffers[c.get<int32_t>(0)])); }}},
    {"UnityEngine.Camera.AddCommandBuffer(UnityEngine.Rendering.CameraEvent,UnityEngine.Rendering.CommandBuffer)",WRITE { c.me<Camera>().buffers[c.get<int32_t>(0)].push_back(&live<CommandBuffer>(c.ref(1))); }}},
    {"UnityEngine.Camera.RemoveCommandBuffer(UnityEngine.Rendering.CameraEvent,UnityEngine.Rendering.CommandBuffer)",WRITE {
        auto &l=c.me<Camera>().buffers[c.get<int32_t>(0)];auto *b=&live<CommandBuffer>(c.ref(1));
        for(size_t i=l.size();i--;)if(l[i]==b)l.erase(l.begin()+long(i)); }}},
    {"UnityEngine.Camera.RenderWithShader(UnityEngine.Shader,System.String)",WRITE {
        auto &cam=c.me<Camera>();live<Shader>(c.ref(0));
        if(!world->auxiliary || !world->auxiliary())stop("our shadow camera is not announced to the camera hook");
        if(!cam.target || !cam.target->created || cam.enabled)stop("shadow camera state");
        ++cam.shaderRenders;cam.target->last={"RenderWithShader",nullptr,{},++world->drawn};world->active=cam.target; }}},
    {"UnityEngine.Camera.get_actualRenderingPath()",READ { c.give(c.me<Camera>().path); }}},
    {"UnityEngine.Camera.get_depth()",READ { c.give(c.me<Camera>().maskDepth); }}},
    {"UnityEngine.Camera.set_depth(System.Single)",WRITE { c.me<Camera>().maskDepth=c.get<float>(0); }}},
    {"UnityEngine.Camera.SetReplacementShader(UnityEngine.Shader,System.String)",WRITE { live<Shader>(c.ref(0)); }}},
    {"UnityEngine.Camera.get_depthTextureMode()",READ { c.give(c.me<Camera>().depthMode); }}},
    {"UnityEngine.Camera.get_farClipPlane()",READ { c.give(c.me<Camera>().farClip); }}},
    {"UnityEngine.Camera.get_nearClipPlane()",READ { c.give(c.me<Camera>().nearClip); }}},
    {"UnityEngine.Camera.set_nearClipPlane(System.Single)",WRITE { c.me<Camera>().nearClip=c.get<float>(0); }}},
    {"UnityEngine.Camera.get_orthographic()",READ { c.give<uint8_t>(c.me<Camera>().ortho); }}},
    {"UnityEngine.Camera.set_orthographic(System.Boolean)",WRITE { c.me<Camera>().ortho=c.get<uint8_t>(0)!=0; }}},
    {"UnityEngine.Camera.set_orthographicSize(System.Single)",WRITE { c.me<Camera>().size=c.get<float>(0); }}},
    {"UnityEngine.Camera.set_clearFlags(UnityEngine.CameraClearFlags)",WRITE { c.me<Camera>().clear=c.get<int32_t>(0); }}},
    {"UnityEngine.Camera.set_backgroundColor(UnityEngine.Color)",WRITE { c.me<Camera>();c.get<V4>(0); }}},
    {"UnityEngine.Camera.set_useOcclusionCulling(System.Boolean)",WRITE { c.me<Camera>(); }}},
    {"UnityEngine.Camera.get_targetTexture()",READ { c.give<void *>(c.me<Camera>().target); }}},
    {"UnityEngine.Camera.set_targetTexture(UnityEngine.RenderTexture)",WRITE { c.me<Camera>().target=maybe<Texture>(c.ref(0)); }}},
    {"UnityEngine.Camera.get_pixelRect()",READ { auto &k=c.me<Camera>();c.give(V4{0,0,float(k.width),float(k.height)}); }}},
    {"UnityEngine.Camera.get_projectionMatrix()",READ { auto &k=c.me<Camera>();Matrix p{};const float f=1.f/std::tan(.35f);
        p.m[0]=f*float(k.height)/float(k.width);p.m[5]=f;p.m[10]=-(k.farClip+k.nearClip)/(k.farClip-k.nearClip);p.m[11]=-1;
        p.m[14]=-2*k.farClip*k.nearClip/(k.farClip-k.nearClip);c.give(p); }}},
    {"UnityEngine.UI.Graphic.get_canvas()",READ { c.give<void *>(c.me<RawImage>().canvas); }}},
    {"UnityEngine.UI.Graphic.get_canvasRenderer()",READ { c.give<void *>(c.me<RawImage>().renderer); }}},
    {"UnityEngine.UI.Graphic.get_color()",READ { c.give(c.me<RawImage>().color); }}},
    {"UnityEngine.CanvasRenderer.get_cull()",READ { c.give<uint8_t>(c.me<CanvasRenderer>().cull); }}},
    {"UnityEngine.CanvasRenderer.GetAlpha()",READ { c.give(c.me<CanvasRenderer>().alpha); }}},
    {"UnityEngine.CanvasRenderer.GetInheritedAlpha()",READ { c.give(c.me<CanvasRenderer>().inherited); }}},
    {"UnityEngine.UI.RawImage.get_texture()",READ { c.give<void *>(c.me<RawImage>().texture); }}},
    {"UnityEngine.UI.RawImage.get_mainTexture()",READ { c.give<void *>(c.me<RawImage>().texture); }}},
    {"UnityEngine.UI.RawImage.set_texture(UnityEngine.Texture)",WRITE { auto &i=c.me<RawImage>();i.texture=maybe<Texture>(c.ref(0));++i.sets; }}},
    // The bytes are kept as they came: the picture is the PNG, not a copy of its pixels.
    {"UnityEngine.ImageConversion.LoadImage(UnityEngine.Texture2D,System.Byte[],System.Boolean)",WRITE {
        auto &t=live<Texture>(c.ref(0));auto png=world->list<uint8_t>(c.ref(1),"System.Byte");
        const auto size=[&](size_t at) { return png[at]<<24|png[at+1]<<16|png[at+2]<<8|png[at+3]; };
        const bool ok=png.size()>57 && !std::memcmp(png.data(),"\x89PNG\r\n\x1a\n",8) && !std::memcmp(&png[png.size()-8],"IEND",4);
        if(ok) { t.width=size(16);t.height=size(20);t.pixels=fnv(png.data(),png.size());t.applied=++t.uploads; }
        if(c.get<uint8_t>(2)!=1)stop("the picture keeps a second copy in memory");
        c.give<uint8_t>(ok); }}},
    {"UnityEngine.Playables.PlayableDirector.get_time()",READ { c.give(c.me<Player>().time); }}},

    {"UnityEngine.AssetBundle.LoadFromMemoryAsync(System.Byte[])",WRITE {
        if(!is(c.ref(0),"System.Byte[]"))stop("bundle bytes");
        uint64_t size;std::memcpy(&size,static_cast<char *>(c.ref(0))+24,8);
        world->bankFile.assign(static_cast<char *>(c.ref(0))+32,size);
        auto *o=world->make<Operation>("UnityEngine.AssetBundleCreateRequest");o->result=world->make<Object>("UnityEngine.AssetBundle");c.give<void *>(o); }}},
    {"UnityEngine.AsyncOperation.get_isDone()",READ { c.give<uint8_t>(++c.me<Operation>().polls>2); }}},
    {"UnityEngine.AssetBundleCreateRequest.get_assetBundle()",READ { c.give<void *>(c.me<Operation>().result); }}},
    {"UnityEngine.AssetBundle.LoadAllAssetsAsync(System.Type)",WRITE { c.give<void *>(world->make<Operation>("UnityEngine.AssetBundleRequest")); }}},
    {"UnityEngine.AssetBundleRequest.get_allAssets()",READ { if(shadowPrefab)c.give(world->array("UnityEngine.Object",1,&shadowPrefab,true));
        else if(world->costume.favorite)c.give(world->array("UnityEngine.Object",world->costume.models));
        else c.give(world->array("UnityEngine.Object",world->bank)); }}},

    {"LLAS.Components.Members.CommonCoreMember.get_IsInitialized()",READ { c.give<uint8_t>(1); }}},
    {"LLAS.DM.ValueObject.LiveQualitySettingVO.get_PostEffect()",READ { c.give<uint8_t>(static_cast<Game *>(static_cast<Object *>(c.self))->enabled); }}},
    {"LLAS.Scene.Live.Components.CameraAspectCorrector.UpdateCorrection()",WRITE { (void)c.me<Game>();world->panelUpdates+="A"; }}},
    {"LLAS.Scene.Live.Components.LiveSplitScreenEffect.UpdateMaxRenderTextureSize()",WRITE { (void)c.me<Game>();world->panelUpdates+="L"; }}},
    {"LLAS.Scene.Live.Components.LiveSplitScreenEffect.UpdateRenderTextures()",WRITE { (void)c.me<Game>();world->panelUpdates+="R"; }}},
    {"LLAS.Scene.Live.Components.LiveCoreCameraManager.get_IsSplitScreenEnabled()",READ { c.give<uint8_t>(world->split); }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData..ctor()",WRITE { c.construct<Game>(); }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData.set_GazePosition(UnityEngine.Vector3)",WRITE { c.me<Game>().point=c.get<V3>(0); }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact.ResetAllAnimationWeight()",WRITE { auto &eye=c.me<Game>();eye.current=eye.previous=nullptr; }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact.CalcWeight(LLAS.Scene.Live.Components.LiveMemberEyeContact/TimelineClipData)",WRITE {
        auto &eye=c.me<Game>();eye.previous=eye.current;eye.current=maybe<Game>(c.ref(0));
    }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact.ApplyAll()",WRITE { if(!c.me<Game>().current)throw ManagedException{}; }}},
    {"LLAS.Scene.Live.Components.LiveMemberEyeContact.LateUpdate()",WRITE { auto &eye=c.me<Game>();eye.current=eye.previous=nullptr; }}},
    {"LLAS.Scene.Live.Components.LiveCoreMemberManager.get_Members()",READ {
        std::vector<Object *> list;for(auto &l:static_cast<Game *>(static_cast<Object *>(c.self))->links)list.push_back(l.second);
        c.give(world->array("LLAS.Scene.Live.Components.LiveCoreMember",list)); }}},
    {"UnityEngine.GameObject.get_activeSelf()",READ { c.give<uint8_t>(c.me<GameObject>().active); }}},
    {"UnityEngine.AssetBundle.Unload(System.Boolean)",WRITE {
        if(!c.get<uint8_t>(0))throw ManagedException{};
        ++world->costume.unloaded;static_cast<Object *>(c.self)->alive=false; }}},
    {"UnityEngine.Mesh.get_subMeshCount()",READ { c.give<int32_t>(c.me<Mesh>().data?1:0); }}},
    {"UnityEngine.SkinnedMeshRenderer.get_bones()",READ { c.give(world->array("UnityEngine.Transform",world->costume.bones[c.self])); }}},
    {"LLAS.LoadingManager.get_IsShowing()",READ { c.give<uint8_t>(world->costume.loading); }}},
    {"LLAS.DM.NaviDM.GetFavoriteNaviMemberVO()",READ { c.give<void *>(world->costume.favorite); }}},
    {"LLAS.DM.NaviDM/NaviMemberVO.get_MemberMasterId()",READ { c.give(world->costume.member); }}},
    {"LLAS.DM.NaviDM/NaviMemberVO.get_SuitMasterId()",READ { c.give(world->costume.suit); }}},
    {"LLAS.DM.ValueObject.MemberModelPathVO.get_Pavement()",READ { c.give(world->string(world->costume.key)); }}},
    {"LLAS.SceneManager.get_Initialized()",READ { c.give<uint8_t>(world->menu.initialized); }}},
    {"LLAS.SceneManager.get_CurrentSceneId()",READ { if(!world->menu.initialized)throw ManagedException{};c.give(world->menu.scene); }}},
    {"LLAS.SceneManager.get_IsTransition()",READ { if(!world->menu.initialized)throw ManagedException{};c.give<uint8_t>(world->menu.moving); }}},
    {"LLAS.DM.Dbapi.LiveStageMaster.Get(System.Int32)",READ {
        int n=c.get<int32_t>(0);
        if(n!=1900000000+world->choice.stage){c.give<void *>(nullptr);return;}
        auto *row=world->blob(klass("LLAS.DM.Dbapi.LiveStageMaster/Row"),48);
        auto *model=world->blob(klass("LLAS.DM.ValueObject.StageModelPathVO"),32);
        field(row,16,n);field(row,24,model);field(model,16,world->string(world->choice.key));c.give(row); }}},
    {"DotUnder.AssetMasterData.Get(System.String,System.String)",READ {
        if(c.text(0)!="stage"||c.text(1)!=world->choice.key)throw ManagedException{};
        auto *row=world->blob(klass("DotUnder.AssetMasterData/Data"),48);
        field(row,16,world->string("test"));field(row,24,world->choice.head);field(row,28,world->choice.size);c.give(row); }}},
    {"LLAS.AssetLoader.PackageManager.GetPackPath(System.String)",READ {
        if(c.text(0)!="test")throw ManagedException{};
        c.give(world->string(world->choice.path)); }}},
    {"LLAS.DM.Dbapi.Cache.get_EnableShortLifeCache()",READ {c.give<uint8_t>(world->choice.on); }}},
    {"LLAS.DM.Dbapi.Cache.UseShortLifeCache()",WRITE {(void)c;world->choice.on=!world->choice.refuse; }}},
    {"LLAS.DM.LiveMvDM.GetMvMaster()",READ {
        auto *row=world->blob(klass("LLAS.DM.Dbapi.LiveMvMaster/Row"),48);
        field(row,28,world->choice.asset);c.give(row); }}},
    {"LLAS.DM.Dbapi.Live3dAssetMaster.Get(System.Int32)",READ {      // a new row object for every call, as without the game's short-life cache
        auto at=world->assetStages.find(c.get<int32_t>(0));
        if(at==world->assetStages.end()) { c.give<void *>(nullptr);return; }
        if(at->second<0)throw ManagedException{};
        void *row=world->blob(klass("LLAS.DM.Dbapi.Live3dAssetMaster/Row"),72);
        field(row,16,at->first);field(row,32,at->second);
        auto &q=world->choice;
        if(q.on && at->first==q.asset && ++q.calls!=q.miss) {
            if(!q.cached)q.cached=row;
            row=q.cached;
        }
        c.give(row); }}},
    {"DotUnder.State.get_Inst()",READ { c.give<void *>(world->state); }}},
    };
    return all;
}
#undef READ
#undef WRITE
}
