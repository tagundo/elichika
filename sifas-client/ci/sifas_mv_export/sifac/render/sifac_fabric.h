// Per-texture sampling for the current MV. Keep the original texture, pixels,
// wrap modes and mip levels. Only use verified Unity methods.
namespace fabric {
using member_lighting::ScopedRef;
using diffusion::Retained;
constexpr int32_t bilinear=1, trilinear=2;
constexpr size_t capacity=128;
std::atomic<bool> playback{false};

struct {
    Method texture, filter, set_filter, wrap;
    void *texture2d;
    int32_t slots[3];
    bool ready;
} api;

bool bind() {
    if(api.ready)return true;
    if(!member_lighting::bind())return false;
    void *texture=klass("UnityEngine","Texture"), *material=klass("UnityEngine","Material");
    api.texture2d=klass("UnityEngine","Texture2D");
    const char *integer[]={"System.Int32"}, *mode[]={"UnityEngine.FilterMode"};
    if(!api.texture2d ||
       !method(&api.texture,material,"GetTexture",false,"UnityEngine.Texture",1,integer) ||
       !method(&api.filter,texture,"get_filterMode",false,"UnityEngine.FilterMode",0) ||
       !method(&api.set_filter,texture,"set_filterMode",false,"System.Void",1,mode) ||
       !method(&api.wrap,texture,"get_wrapMode",false,"UnityEngine.TextureWrapMode",0))return false;
    const char *names[]={"_MainTex","_MatcapMaskTex","_EmissiveTex"};
    for(size_t i=0;i<3;++i) {
        void *args[]={e.string_new(names[i])};
        if(!args[0] || !value(member_lighting::api.property_to_id,nullptr,&api.slots[i],args))return false;
    }
    api.ready=true;
    return true;
}

// The managed API omits anisoLevel in both images. build_bindings.py
// checks Texture's serializer, the getters, and the entire native setter.
// Never store directly into the texture or call a method on a saved pointer.
constexpr int32_t best=8;
void *backing(void *object) {
#if defined(SIFAC_RENDER_HOST_TEST)
    return test_texture_backing(object);
#else
    void *p=nullptr;
    memcpy(&p,static_cast<uint8_t *>(object)+table::texture_cached_ptr,sizeof(p));
    return p;
#endif
}

struct Sampling {
    int32_t mode,level;
    float bias;
    int32_t wrap;
};
static_assert(table::texture_aniso_offset==table::texture_filter_offset+4 &&
              table::texture_bias_offset==table::texture_filter_offset+8 &&
              table::texture_wrap_offset==table::texture_filter_offset+12 && sizeof(Sampling)==16);
bool sample(void *base,int32_t mode,int32_t wrap,int32_t &level) {
    if(!base || (reinterpret_cast<uintptr_t>(base)&7) ||
       memcmp(native<const void *>(table::set_aniso),table::aniso_head,sizeof(table::aniso_head)))return false;
    Sampling s{};
    memcpy(&s,static_cast<uint8_t *>(base)+table::texture_filter_offset,sizeof(s));
    if(s.mode!=mode || mode<0 || mode>trilinear || s.wrap!=wrap || wrap<0 || wrap>3 ||
       s.level<0 || s.level>16 || !isfinite(s.bias))return false;
    level=s.level;
    return true;
}
bool change(void *object,void *base,int32_t mode,int32_t wrap,int32_t from,int32_t to) {
    int32_t level=-1;
    if(backing(object)!=base || !sample(base,mode,wrap,level) || level!=from)return false;
    native<void (*)(void *,int32_t)>(table::set_aniso)(base,to);
    return backing(object)==base && sample(base,mode,wrap,level) && level==to;
}

struct Entry {
    Retained texture;
    int32_t id,original_mode,original_level;
    void *base; // identity only
    bool raised;
    bool seen, pending;
};
struct {
    Retained owner;
    Entry entries[capacity];
    size_t count;
    double next_scan;
    unsigned ticks;
} state;

bool set(void *object,int32_t mode) {
    void *args[]={&mode};
    int32_t actual=-1;
    return invoke_void(api.set_filter,object,args) && value(api.filter,object,&actual) && actual==mode;
}

// Restore only our own change. A destroyed texture, a replacement, and a
// filter chosen by the game since the scan must all be left alone.
bool restore(Entry &item) {
    void *object=item.texture.get();
    if(!object)return true;
    uint8_t valid=0;
    void *args[]={object};
    if(!value(m.alive,nullptr,&valid,args))return false;
    if(!valid)return true;
    int32_t id=0,mode=-1;
    if(!value(member_lighting::api.id,object,&id))return false;
    if(id!=item.id)return true;
    if(!value(api.filter,object,&mode))return false;
    if(item.base && backing(object)!=item.base)return true;
    if(item.raised) {
        int32_t wrap=-1,level=-1;
        if(!value(api.wrap,object,&wrap))return false;
        void *base=backing(object);
        if(base!=item.base)return true;
        if(!sample(base,mode,wrap,level))return false;
        if(level==best && !change(object,base,mode,wrap,level,item.original_level))return false;
        item.raised=false;
    }
    return mode!=trilinear || item.original_mode==trilinear || set(object,item.original_mode);
}
void prune(bool all) {
    for(size_t i=state.count;i>0;) {
        Entry &item=state.entries[--i];
        if(!all && item.seen)continue;
        if(!restore(item)) {
            if(!item.pending)__android_log_print(ANDROID_LOG_WARN,"SIFAS-MV","Costume filter restoration pending");
            item.pending=true;
            continue;
        }
        item.texture.reset();
        item=state.entries[--state.count];
        state.entries[state.count]={};
    }
}
void clear() {
    prune(true);
    state.owner.reset();
    state.next_scan=0;
    state.ticks=0;
}

// A failed read is retryable if another renderer uses the same material.
bool consider(void *object) {
    if(!object)return true;
    if(!alive(object))return false;
    if(e.object_get_class(object)!=api.texture2d)return true;
    int32_t id=0;
    if(!value(member_lighting::api.id,object,&id) || !id)return false;
    for(size_t i=0;i<state.count;++i) {
        Entry &item=state.entries[i];
        if(item.id!=id)continue;
        void *held=item.texture.get();
        if(held==object || alive(held)) {
            if(!item.pending)item.seen=true;
            return true;
        }
    }
    int32_t mode=-1,wrap=-1;
    if(state.count==capacity)return true;
    if(!value(api.filter,object,&mode))return false;
    if(mode!=bilinear && mode!=trilinear)return true;
    if(!value(api.wrap,object,&wrap))return false;
    if(wrap<0 || wrap>3)return true;
    void *base=backing(object);
    int32_t level=-1;
    const bool raise=sample(base,mode,wrap,level) && level<best;
    if(mode==trilinear && !raise)return true;
    Entry &item=state.entries[state.count];
    if(!item.texture.retain(object))return false;
    item.id=id;
    item.original_mode=mode;
    item.original_level=level;
    item.base=base;
    item.raised=false;
    ++state.count;
    // Even a setter that throws may have changed the value. Prune will
    // check it before discarding the handle if readback did not succeed.
    item.seen=mode==trilinear || set(object,trilinear);
    if(item.seen && raise) {
        // A failed readback may still mean Unity changed the level.
        item.raised=true;
        item.seen=change(object,base,trilinear,wrap,level,best);
    }
    item.pending=!item.seen;
    return true;
}

bool visit(void *material) {
    auto &lighting=member_lighting::api;
    void *shader=alive(material)?reference(lighting.shader,material):nullptr;
    char name[128];
    if(!alive(shader) || !member_lighting::name_of(shader,name,sizeof(name)))return false;
    if(strcmp(name,"AS/Member") && strcmp(name,"AS/MemberProp") &&
       strncmp(name,"Elichika/Member/",16) && strncmp(name,"Elichika/MemberProp/",20))return true;
    bool complete=true;
    for(int32_t id:api.slots) {
        void *args[]={&id};
        uint8_t exists=0;
        if(!value(lighting.has_property,material,&exists,args)) { complete=false;continue; }
        if(!exists)continue;
        const auto texture=invoke(api.texture,material,args);
        if(!texture.ok || !consider(texture.value))complete=false;
    }
    return complete;
}

// Reuse the roots of the sharedMaterials arrays, one per contributing
// renderer at most. Neither the pointers nor the roots survive this scan.
struct Materials {
    ScopedRef arrays[capacity];
    void *seen[capacity];
    size_t used=0, count=0;

    void read(void *draw) {
        ScopedRef fallback;
        auto &items=count<capacity?arrays[used]:fallback;
        if(!items.retain(reference(member_lighting::api.shared,draw)))return;
        const auto n=length(items.get(),64);
        if(n>64)return;
        const size_t start=count;
        for(uint32_t j=0;j<n;++j) {
            void *material=element(items.get(),j);
            if(!material)continue;
            size_t k=0;
            while(k<count && seen[k]!=material)++k;
            if(k!=count || !visit(material))continue;
            if(count<capacity)seen[count++]=material;
        }
        if(count!=start)++used;
    }
};

void scan(void *live) {
    void *models[member_lighting::max_members]{};
    if(!bind() || !member_lighting::models_for(live,models))return;
    Materials materials;
    for(void *model:models) {
        if(!model)continue;
        ScopedRef draws;
        if(!draws.retain(member_lighting::components(model,member_lighting::api.renderer_type)))continue;
        const auto count=length(draws.get(),256);
        if(count>256)continue;
        for(uint32_t i=0;i<count;++i) {
            void *draw=element(draws.get(),i);
            if(alive(draw))materials.read(draw);
        }
    }
}

void sweep() {
    if((state.count && !state.owner.handle) || (state.owner.handle &&
       (!alive(state.owner.get()) || (!active && !playback.load(std::memory_order_relaxed)))))clear();
}
void update(void *live,bool exporting) {
    const bool enabled=exporting?config.bestQuality:playback.load(std::memory_order_relaxed);
    if(!enabled || !alive(live)) {
        if(state.owner.handle || state.count)clear();
        return;
    }
    if(state.owner.get()!=live) {
        clear();
        if(state.count || !state.owner.retain(live))return;
    }
    // Rescan for a costume swapped on the same model. Export cadence is
    // driven by simulation steps, independent of the speed of the device.
    if(exporting) {
        if(state.ticks) { --state.ticks;return; }
        state.ticks=simulation_hz>=2?simulation_hz/2-1:0;
    } else {
        const double time=now();
        if(time<state.next_scan)return;
        state.next_scan=time+.5;
    }
    for(size_t i=0;i<state.count;++i)state.entries[i].seen=false;
    scan(live);
    prune(false);
}
} // namespace fabric
