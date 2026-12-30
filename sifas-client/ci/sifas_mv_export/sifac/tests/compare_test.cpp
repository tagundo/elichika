// The iOS renderer beside D88's own code on two copies of one scene: after every
// frame both scenes must hold the same numbers.
//
//   compare_test song  <d88_reference.so> <runtime> <sf59.shaders> <stNNN.scene> <song> <fps>
//   compare_test life  <d88_reference.so> <runtime> <sf59.shaders> <st003.scene> <st011.scene> <empty folder>
//   compare_test spoiled <runtime> <sf59.shaders> <st003.scene>
//   compare_test bank  <empty folder>
//   compare_test menu  <d88_reference.so>
//
// d88_reference.cpp builds the first one from D88's Android sources.
#define main render_test_main
#include "render_test.cpp"
#undef main
#include <dlfcn.h>
#include <filesystem>
#include <random>
#include "d88_reference.h"
#include "fake_il2cpp.h"

namespace {
const D88Reference *d88;

// ---- everything the renderers may write, in scene order --------------------
struct Record {
    bool text;std::string bytes;std::vector<std::string> lines;
    // The depth convention of the two graphics APIs is the only wanted difference.
    std::vector<float> depth;
    void add(const std::string &label,const void *data,size_t size) {
        if(!text) { bytes.append(static_cast<const char *>(data),size);return; }
        std::string line=label;char value[32];
        for(size_t i=0;i+4<=size;i+=4) { float v;std::memcpy(&v,static_cast<const char *>(data)+i,4);snprintf(value,sizeof(value)," %.9g",double(v));line+=value; }
        lines.push_back(line);
    }
    void number(const std::string &label,int64_t v) { if(text)lines.push_back(label+" "+std::to_string(v));else bytes.append(reinterpret_cast<const char *>(&v),8); }
    void name(const std::string &label,const std::string &v) { if(text)lines.push_back(label+" "+v);else { bytes+=v;bytes+='\0'; } }
};
bool rebound;       // our side joined this song later than D88
struct Walk {
    Record &out;
    std::string at;
    std::string label(const char *what) const { return out.text?at+"."+what:std::string(); }
    void texture(const std::string &label,const unity::Texture *t) {
        if(!t) { out.number(label,0);return; }
        out.name(label,t->name);
        const int32_t shape[]={t->width,t->height,t->format,t->created,int32_t(t->pixels)};
        for(int32_t v:shape)out.number(label,v);
    }
    void values(const std::string &label,const std::map<std::string,unity::Value> &all) {
        for(auto &v:all) {
            const std::string name=out.text?label+"."+v.first:std::string();
            auto vector=v.second.v;
            if(v.first=="_SifacDofCamera") { out.depth.push_back(vector.z);vector.z=0; }
            if(!out.text)out.name(name,v.first);
            out.add(name,&vector,16);out.add(name,&v.second.f,4);
            out.add(name,&v.second.scale,8);out.add(name,&v.second.offset,8);
            texture(name,v.second.texture);
        }
    }
    void material(const std::string &label,const unity::Material *m) {
        if(!m) { out.number(label,0);return; }
        out.name(label,m->name);out.name(label,m->shader?m->shader->name:"");out.number(label,m->queue);
        for(auto &k:m->keywords)out.name(label,k);
        values(label,m->values);
    }
    void mesh(const std::string &label,const unity::Mesh *m) {
        if(!m) { out.number(label,0);return; }
        out.name(label,m->name);
        if(!m->uploads && !m->ours)return;
        out.add(label+".points",m->vertices.data(),12*m->vertices.size());out.add(label+".uv",m->uv.data(),8*m->uv.size());
        out.add(label+".normals",m->normals.data(),12*m->normals.size());
        for(auto &c:m->colors)out.number(label+".rgba",c.r<<24|c.g<<16|c.b<<8|c.a);
        for(int32_t i:m->triangles)out.number(label+".index",i);
    }
    void node(unity::GameObject &go,bool root=false) {
        const std::string outer=at;
        if(out.text)at+="/"+go.name;
        out.name(label("name"),root?"":go.name);out.number(label("active"),go.active);out.number(label("layer"),go.layer);
        auto &t=*go.transform;
        out.add(label("position"),&t.position,12);out.add(label("rotation"),&t.rotation,16);
        // A jet that is off keeps its last size, which depends on when the stage was bound.
        auto *jet=rebound && go.name.rfind("ElichikaFx6_",0)==0?static_cast<unity::Renderer *>(unity::componentOf(go,unity::world->typeOf(unity::klass("UnityEngine.Renderer")))):nullptr;
        if(!jet || jet->enabled)out.add(label("scale"),&t.scale,12);
        for(auto *c:go.components) {
            if(!c->alive)continue;
            if(unity::is(c,"UnityEngine.MeshFilter"))mesh(label("filter"),static_cast<unity::MeshFilter *>(c)->mesh);
            if(!unity::is(c,"UnityEngine.Renderer"))continue;
            auto &r=*static_cast<unity::Renderer *>(c);
            out.number(label("enabled"),r.enabled);
            for(auto *m:r.materials)material(label("material"),m);
            mesh(label("mesh"),r.mesh);
            for(auto &w:r.weights)if(w.second!=0) { out.number(label("shape"),w.first);out.add(label("weight"),&w.second,4); }
        }
        for(auto *child:t.children)if(child->alive)node(*child->go);
        at=outer;
    }
    void drawn(const std::string &label,const unity::Texture *t) {
        texture(label,t);
        if(!t)return;
        out.name(label,t->last.shader);texture(label+".source",t->last.source);values(label,t->last.values);
    }
    void scene(Stage &s) {
        auto &w=*unity::world;
        node(*s.body,true);
        for(auto &p:s.performers)node(*p.model);
        at="camera";
        out.add(label("near"),&s.camera->nearClip,4);
        for(auto &event:s.camera->buffers) {
            out.number(label("event"),int64_t(event.second.size()));
            for(auto *b:event.second) {
                out.name(label("buffer"),b->name);
                for(auto &c:b->list) {
                    out.number(label("command"),c.kind);texture(label("source"),c.source);texture(label("target"),c.target.texture);
                    // The screen: (int)-1 as the iOS image names it, builtin type -1 in D88.
                    out.number(label("builtin"),c.target.builtin==-4 && c.target.name==-1?-1:c.target.builtin);material(label("material"),c.material);
                    if(c.kind!=unity::Command::Vector)continue;
                    auto v=c.v;
                    if(event.first==16 || event.first==17) { out.depth.push_back(v.z);v.z=0; }
                    out.name(label("vector"),w.names.at(size_t(c.id)));out.add(label("value"),&v,16);
                }
            }
        }
        at="global";
        for(auto &v:w.floats) { out.name(label("float"),v.first);out.add(label(v.first.c_str()),&v.second,4); }
        const size_t lamps=size_t(w.floats["_Sf59Count"]);
        for(auto &v:w.arrays) { out.name(label("array"),v.first);out.add(label(v.first.c_str()),v.second.data(),16*std::min(v.second.size(),v.first=="_Sf59Lamp"?3*lamps:v.second.size())); }
        std::map<std::string,unity::V4> vectors;
        for(auto &v:w.vectors)vectors[w.names.at(size_t(v.first))]=v.second;
        for(auto &v:vectors) { out.name(label("vector"),v.first);if(v.first!="_SifacFogCamera")out.add(label(v.first.c_str()),&v.second,16); }
    }
};

struct Side { unity::World *world;Stage s;Export x{}; };
struct Pair {
    Side ios,ref;
    std::vector<unity::Shader *> none;
    uint64_t compared=0,images=0;
    double seconds=0;std::string moment="start";
    void enter(Side &side) { unity::world=side.world; }
    void compare(unity::Texture *ours=nullptr,unity::Texture *theirs=nullptr) {
        auto record=[&](Side &side,unity::Texture *image,bool text) {
            enter(side);Record r{text,{},{},{}};
            Walk walk{r,{}};walk.scene(side.s);
            if(image)walk.drawn("image",image);
            return r;
        };
        auto a=record(ios,ours,false),b=record(ref,theirs,false);
        ++compared;images+=ours!=nullptr;
        CHECK(a.depth.size()==b.depth.size());
        if(a.bytes!=b.bytes) {
            a=record(ios,ours,true);b=record(ref,theirs,true);
            size_t shown=0;
            for(size_t i=0;i<std::max(a.lines.size(),b.lines.size()) && shown<12;i++) {
                const std::string x=i<a.lines.size()?a.lines[i]:"-",y=i<b.lines.size()?b.lines[i]:"-";
                if(x!=y) { fprintf(stderr,"  iOS %s\n  D88 %s\n",x.substr(0,400).c_str(),y.substr(0,400).c_str());++shown; }
            }
            unity::stop("the two renderers differ:",moment+" at "+std::to_string(seconds));
        }
        enter(ios);
    }
    void play(double t) {
        seconds=t;
        enter(ios);sifacCues::frame={ios.s.manager,t};::play(ios.s,t);
        enter(ref);d88->time();d88->live(ref.s.live);ref.s.clock->time=t;
        if(animate)animate(t);
        CHECK(d88->late(ref.s.manager));
        render(ref.s);ref.world->endFrame();
        enter(ios);
    }
};
Pair pair;

// ---- opening and closing both scenes ---------------------------------------
std::vector<std::pair<std::string,std::vector<std::string>>> surface;    // name and properties of the 66 shaders
void read_surface(const std::string &path) {
    std::ifstream file(path);std::string line;
    while(std::getline(file,line)) { auto f=split(line,'\t');CHECK(f.size()==6 && f[0]=="S");surface.push_back({f[2],split(f[5],';')}); }
    CHECK(surface.size()==66);
}
void create(Side &side,int32_t device,bool (*auxiliary)()) {
    side.world=unity::world=new unity::World;
    side.world->device=device;side.world->auxiliary=auxiliary;
    for(auto &entry:surface) {
        auto *s=shader(entry.first,{});s->properties.insert(entry.second.begin(),entry.second.end());
        side.world->bank.push_back(s);
    }
    shader("Unlit/Texture",{"_MainTex"});
}
std::string stage_label(const std::string &path) {
    const std::string code=path.substr(path.rfind("st"),5);
    for(auto &r:installed())if(r.type==2 && !strncmp(r.key,("sfbody_"+code+"_").c_str(),13))return r.key;
    unity::stop("no installed stage",code);
}
sifac_cues::Player cues;
sifac_cues::Scene chosen;
bool linked;            // stage-links.tsv has this song on this stage
void choose(int32_t live,const std::string &label) {
    chosen={pair.ios.s.live->id,chosen.state+1,live,0};linked=false;
    std::ifstream file(runtime+"/stage-links.tsv");std::string line;
    while(std::getline(file,line)) { auto f=split(line,'\t');
        if(f.size()>=3 && f[0]==std::to_string(live) && f[2]==label) { chosen.asset=std::stoi(f[1]);linked=true; } }
    cues.setFolder(runtime);cues.setStage(label);
}
void open_pair(const std::string &path,int32_t live,const std::string &label,int formation) {
    pair.enter(pair.ref);pair.ref.s=build(path,live,label,formation,1280,720);
    d88->observe(pair.ref.s.live,pair.ref.s.manager,pair.ref.s.cameras);
    pair.enter(pair.ios);pair.ios.s=open(path,live,label,formation);
    choose(live,label);
}
void close_pair() {
    pair.enter(pair.ref);
    auto &s=pair.ref.s;
    std::vector<unity::GameObject *> gone={s.live->go,s.body,s.core->go};
    for(auto &p:s.performers)gone.push_back(p.model);
    for(auto *go:gone)unity::destroy(go);
    pair.ref.world->endFrame();d88->time();pair.ref.world->endFrame();
    pair.enter(pair.ios);close(pair.ios.s);
}
void open_library(const char *library) {
    void *so=dlopen(library,RTLD_NOW|RTLD_LOCAL);
    if(!so)unity::stop("dlopen",dlerror());
    d88=reinterpret_cast<const D88Reference *(*)()>(dlsym(so,"d88_reference"))();
}
void start(const char *library,const char *folder,const char *shaders) {
    runtime=folder;read_surface(shaders);
    open_library(library);
    create(pair.ref,11,d88->drawing);
    CHECK(d88->bind(il2cpp::symbol,folder));
    // On Android the bank is long loaded when the first song opens.
    for(int i=0;i<20 && d88->bank()!=3;i++) { d88->time();unity::world->endFrame(); }
    CHECK(d88->bank()==3);
    create(pair.ios,16,[] {return drawing(nullptr);});
}

// ---- the cue evaluator and the picture -------------------------------------
struct CueTotals { size_t fans=0,lights=0,beams=0,jets=0,lamps=0; } totals;
bool on(sifac_cues::Engine engine,uint32_t slot,double tail=0) {
    const double tick=sifac_cues::Player::cueTick(cues.seconds());
    auto &all=cues.windows();
    for(size_t i=0;i<all.size();i++)if(all[i].engine==engine && all[i].slot==slot &&
        (cues.on(i) || (tail && tick>=all[i].start && tick<all[i].stop+tail)))return true;
    return false;
}
// Nothing is drawn outside its window. Inside, a beam may blink and a lamp fade.
void check_cues(double t) {
    if(!linked)return;
    using sifac_cues::Engine;
    const auto result=cues.update(chosen,t);
    CHECK(result==sifac_cues::Result::Sampled || result==sifac_cues::Result::Same);
    auto &scene=independent::scene;
    CHECK(scene.stream.previous==cues.seconds());        // one song time for both
    for(size_t i=0;i<scene.lighting.count;i++) {
        auto &node=scene.lighting.nodes[i];const auto &d=scene.stream.lights.first[i];
        if(node.active && !on(Engine::Light,d.slot) && !on(Engine::Spot,d.slot))unity::stop("light drawn outside its cue:",std::string(d.path)+" "+std::to_string(t));
        totals.lights+=node.active;totals.fans+=node.active && d.kind==2;
    }
    for(size_t i=0;i<scene.beams.count;i++) {
        const auto &d=scene.stream.beams.first[i];const bool drawn=scene.beams.entries[i].tick>=0;
        if(drawn && !on(Engine::Beam,d.slot))unity::stop("beam drawn outside its cue:",std::string(d.path)+" "+std::to_string(t));
        totals.beams+=drawn;
    }
    totals.lamps=std::max(totals.lamps,size_t(unity::world->floats["_Sf59Count"]));
    for(size_t i=0;i<scene.particles.count;i++)totals.jets+=scene.particles.nodes[i].active;
}
void both(double t) { pair.play(t);pair.compare();check_cues(t); }

// ---- whole songs -----------------------------------------------------------
void begin_pair(uint32_t fps) {
    pair.moment="mp4 start";pair.seconds=0;
    pair.enter(pair.ref);
    auto &ref=pair.ref;
    ref.s.clock->time=0;ref.x={target(ref.s.width,ref.s.height,0)};
    CHECK(d88->begin(ref.x.target,ref.s.width,ref.s.height,fps,ref.s.before,ref.s.after));
    ref.world->endFrame();
    pair.enter(pair.ios);sifacCues::frame={};
    pair.ios.x=begin(pair.ios.s,fps);
    CHECK(pair.ios.x.prepared);
}
void tick_pair(uint64_t at,bool capture) {
    pair.moment="mp4";
    const double t=double(at)/simulation_hz;pair.seconds=t;
    pair.enter(pair.ref);
    auto &ref=pair.ref;
    d88->step(at);d88->time();ref.s.clock->time=t;
    if(animate)animate(t);
    CHECK(d88->late(ref.s.manager));
    void *theirs=nullptr;
    if(capture) { render(ref.s);theirs=d88->compose(ref.x.target,true);CHECK(theirs); }
    ref.world->endFrame();
    pair.enter(pair.ios);sifacCues::frame={pair.ios.s.manager,t};
    auto *ours=static_cast<unity::Texture *>(frame(pair.ios.s,pair.ios.x,at,capture));
    pair.compare(capture?ours:nullptr,static_cast<unity::Texture *>(theirs));
    check_cues(t);
}
void finish_pair(double saved) {
    pair.enter(pair.ref);d88->end(saved);pair.ref.world->endFrame();
    pair.enter(pair.ios);sifacCues::frame={};finish(pair.ios.s);
}
void check_routes(int stage) {
    using namespace independent;
    // Which program every replaced material got, read back from the scene.
    std::map<std::string,std::string> got;
    for(unsigned i=0;i<scene.surface.size;i++) {
        auto *r=static_cast<unity::Renderer *>(scene.surface.bindings[i].renderer.get());
        for(auto *m:r->materials)if(m->shader->name.rfind("Hidden/Elichika/SF59/",0)==0)got[m->name]=m->shader->name.substr(21);
    }
    size_t wanted=0;
    for(auto &route:sf59::routes)if(int(route.stage)==stage) {
        ++wanted;
        auto at=got.find(route.name);
        if(at!=got.end() && at->second!=std::to_string(route.shaderId))unity::stop("wrong program for",route.name);
    }
    std::string list;
    for(auto &g:got) { CHECK(wanted);list+=" "+g.first+"="+g.second; }
    printf("  st%03d programs:%s\n",stage,list.c_str());
    if(stage==3) { CHECK(got.at("sand_stage_mt")=="3" && got.at("sunahama")=="5"); }
}
void test_song(const std::string &path,int song,uint32_t fps) {
    const std::string label=stage_label(path);const int stage=std::stoi(path.substr(path.rfind("st")+2,3)),live=93000+song;
    open_pair(path,live,label,12);
    const std::string rest=snapshot(pair.ios.s);
    Arms arms;
    animate=[&](double t) { arms.set(unity::world==pair.ios.world?pair.ios.s:pair.ref.s,live,t); };
    auto &scene=independent::scene;
    // The bank arrives, then the stage; from there on every frame is compared.
    pair.moment="loading";
    for(int i=0;i<30;i++)pair.play(i/double(fps));
    if(scene.rejected || !scene.stream.bound)unity::stop("the stage did not bind:",lines.empty()?"":lines.back().second);
    CHECK(independent::sf59::bank.phase==3 && d88->bank()==3 && scene.surface.installed);
    std::string file;{ std::ifstream in(runtime+"/sf59-ios.unity",std::ios::binary);file.assign(std::istreambuf_iterator<char>(in),{}); }
    CHECK(pair.ios.world->bankFile==file && !file.empty());
    check_routes(stage);
    const unsigned replaced=scene.surface.used;
    pair.moment="playback";
    for(unsigned i=30;i<10*fps;i++)both(i/double(fps));
    pair.moment="pause";
    for(int i=0;i<30;i++)both(10);
    pair.moment="seek";
    const double end=scene.stream.duration;
    for(double at:{.5,.1,.93,.31,.02,.7})for(int i=0;i<20;i++)both(at*end+i/double(fps));
    pair.moment="restart";
    for(int i=0;i<20;i++)both(i/double(fps));
    pair.moment="another app";     // no frames, and the song goes on without us
    wall+=45;for(int i=0;i<20;i++)both(45+i/double(fps));
    pair.moment="split screen";
    for(bool split:{true,false}) {
        for(auto *side:{&pair.ios,&pair.ref}) {
            side->world->split=split;

            for(auto *o:side->world->objects)if(unity::is(o,"UnityEngine.Camera") && o->name=="split" && o->alive)static_cast<unity::Camera *>(o)->enabled=split;
            side->s.camera->enabled=!split; }
        for(int i=0;i<30;i++)both(50+i/double(fps));
    }
    // One 1/3000 s before, at and after every edge of a cue, and the output
    // frames on both sides of it. op210 are the laser fans.
    pair.moment="cue edge";
    std::set<double> edges;size_t fans=0;
    if(linked)for(auto &w:cues.windows()) { fans+=w.opcode==210;edges.insert(w.start);edges.insert(w.stop); }
    for(double edge:edges) {
        const double at=edge/3000,first=std::floor(at*fps);
        for(double t:{at-1/3000.,at,at+1/3000.,(first-1)/fps,first/fps,(first+1)/fps,(first+2)/fps})if(t>=0 && t<end)both(t);
    }
    // The whole song as MP4.
    begin_pair(fps);
    const uint64_t count=uint64_t(end*simulation_hz),each=simulation_hz/fps;
    for(uint64_t i=0;i<count;i++)tick_pair(i,i%each==0);
    finish_pair(5);
    pair.moment="after the mp4";
    for(int i=0;i<20;i++)both(5+i/double(fps));
    animate=nullptr;
    // Our side gives everything back.
    forget("director-replaced");diffusion::clear_stage();member_lighting::clear();
    unity::world->endFrame();
    for(auto &p:pair.ios.s.performers)for(auto &b:p.bones)b.second->rotation={0,0,0,1};
    const auto left=split(snapshot(pair.ios.s),'\n'),before=split(rest,'\n');
    pair.enter(pair.ref);d88->clear();pair.ref.world->endFrame();
    for(auto &p:pair.ref.s.performers)for(auto &b:p.bones)b.second->rotation={0,0,0,1};
    const auto theirs=split(snapshot(pair.ref.s),'\n');
    CHECK(left.size()==before.size() && left.size()==theirs.size());
    for(size_t i=0;i<left.size();i++)if(left[i]!=before[i])unity::stop("not restored:",before[i]+"\n   "+left[i]+"\n   D88 "+theirs[i]);
    close_pair();check_clean();
    for(auto &l:lines)if(l.first==ANDROID_LOG_ERROR)unity::stop("logged:",l.second);
    for(auto &l:il2cpp::log)if(l.first==ANDROID_LOG_ERROR)unity::stop("D88 logged:",l.second);
    printf("st%03d song %04d at %u fps: %llu frames and %llu images equal D88; %zu cue edges, %zu op210 windows; "
           "drawn lights %zu (fans %zu), beams %zu, jets %zu; %u SF59 materials, up to %zu lamps%s\n",stage,song,fps,
           static_cast<unsigned long long>(pair.compared),static_cast<unsigned long long>(pair.images),edges.size(),fans,
           totals.lights,totals.fans,totals.beams,totals.jets,replaced,totals.lamps,linked?"":"; no stage link, cues not compared");
}

// ---- one stage after another -----------------------------------------------
// A copy of the runtime set whose files can be changed; its folders are links.
std::string copy_runtime(const std::string &to) {
    namespace fs=std::filesystem;
    fs::create_directories(to);
    for(auto &item:fs::directory_iterator(runtime)) {
        const fs::path target=fs::path(to)/item.path().filename();
        if(item.is_directory())fs::create_directory_symlink(fs::absolute(item.path()),target);
        else fs::copy_file(item.path(),target);
    }
    return to;
}
std::string read_file(const std::string &path) { std::ifstream in(path,std::ios::binary);return {std::istreambuf_iterator<char>(in),{}}; }
void write_file(const std::string &path,const std::string &data) { test_input::write(path,data.data(),data.size()); }

void run_stage(const std::string &path,double from,const char *moment) {
    pair.moment=moment;
    for(int i=0;i<30;i++)pair.play(from+i/60.);
    if(!independent::scene.stream.bound)unity::stop("not bound:",moment);
    check_routes(std::stoi(path.substr(path.rfind("st")+2,3)));
    for(int i=30;i<150;i++)both(from+i/60.);
    CHECK(independent::scene.stream.previous==from+149/60. && pair.ios.world->floats.at("_Sf59Count")==pair.ref.world->floats.at("_Sf59Count"));
}
void stock_song(size_t *handles) {
    pair.moment="stock song";
    open_pair("",10001,"abc",9);
    const std::string before=snapshot(pair.ios.s);
    for(int i=0;i<5;i++)pair.play(i/60.);
    CHECK(unity::world->floats["_Sf59Count"]==0);
    unity::world->writes=0;
    for(int i=5;i<60;i++)both(i/60.);
    CHECK(unity::world->writes==0 && snapshot(pair.ios.s)==before);
    CHECK(!independent::scene.stream.bound && !independent::scene.surface.size && !performer_shadow::cache.visible);
    // The bank is the only thing that stays: 66 shaders, the lamp array and its names.
    if(*handles)CHECK(unity::world->rooted()==*handles);
    *handles=unity::world->rooted();
}
void test_life(const std::string &sand,const std::string &other,const std::string &temporary) {
    const int live=93220;
    const std::string sand_label=stage_label(sand),other_label=stage_label(other),whole=runtime;
    // First with a set whose bank was damaged: one line, the shaders of the pack,
    // everything else runs. Then a good set arrives while the song plays.
    runtime=copy_runtime(temporary+"/damaged");
    std::string bank=read_file(runtime+"/"+sifac_bank::name);bank[bank.size()/2]^=1;
    write_file(runtime+"/"+sifac_bank::name,bank);
    open_pair(sand,live,sand_label,9);
    pair.moment="damaged bank";
    for(int i=0;i<150;i++)pair.play(i/60.);
    auto &scene=independent::scene;
    CHECK(scene.stream.bound && !scene.surface.used && logged(ANDROID_LOG_WARN,sifac_bank::name)==1 && logged(ANDROID_LOG_WARN)==1);
    for(auto *o:unity::world->objects)if(unity::is(o,"UnityEngine.Material") && o->alive)
        CHECK(static_cast<unity::Material *>(o)->shader->name.find("SF59")==std::string::npos);
    runtime=whole;
    for(int i=150;i<240;i++)pair.play(i/60.);
    CHECK(scene.surface.used && independent::sf59::bank.phase==3);
    pair.moment="bank arrived";rebound=true;
    for(int i=240;i<300;i++)both(i/60.);
    // The stage model is replaced while the same director stays.
    pair.moment="another model, same director";
    const std::string moved=copy_runtime(temporary+"/moved");
    for(auto *side:{&pair.ref,&pair.ios}) {
        pair.enter(*side);
        unity::destroy(side->s.body);
        side->s.body=read_body(other);
        side->s.model=game("LLAS.Scene.Live.Components.LiveCoreStageModel",side->s.body);
        side->s.stage->links["get_StageModel"]=side->s.model;
        unity::Object *asset=load<unity::Object *>(side->s.live,offset("LLAS.Scene.Live.LiveDirector","asset"));
        asset=load<unity::Object *>(asset,offset("LLAS.DM.ValueObject.Live3DAssetVO","<MainStage>k__BackingField"));
        asset=load<unity::Object *>(asset,offset("LLAS.DM.ValueObject.LiveStage3DAssetVO","<ModelAsset>k__BackingField"));
        unity::field(asset,offset("LLAS.DM.ValueObject.StageModelPathVO","<Pavement>k__BackingField"),side->world->string(other_label,true));
    }
    choose(live,other_label);
    run_stage(other,8,"another model, same director");
    // A new set of the same files: the stage is bound again, not lost.
    runtime=moved;
    pair.moment="another runtime folder";
    for(int i=0;i<90;i++)both(12+i/60.);
    CHECK(sifac_root==moved && scene.stream.bound);
    runtime=whole;rebound=false;
    close_pair();
    size_t handles=0;
    stock_song(&handles);close_pair();
    // The same song on another stage and back, another song, and an MP4 that is stopped.
    for(int round=0;round<2;round++) {
        open_pair(other,live,other_label,9);run_stage(other,20,"reassigned stage");close_pair();
        open_pair(sand,live,sand_label,9);
        run_stage(sand,3,"assigned back");
        begin_pair(60);
        for(uint64_t i=0;i<90;i++)tick_pair(i,true);
        finish_pair(3);
        pair.moment="stopped mp4";
        for(int i=0;i<30;i++)both(3+i/60.);
        close_pair();
        open_pair(other,93150,other_label,9);run_stage(other,30,"next song");
        // The MV is left without a new director: the game destroys the scene.
        close_pair();
        stock_song(&handles);close_pair();
    }
    check_clean();
    CHECK(logged(ANDROID_LOG_ERROR)==0 && unity::world->exceptions==0);
    printf("damaged bank, late bank, new model, new folder, two rounds of stages, stopped MP4 and stock songs: %llu frames equal D88, %zu handles stay\n",
           static_cast<unsigned long long>(pair.compared),handles);
}

// ---- which bank file is taken ----------------------------------------------
// ---- the song list ---------------------------------------------------------
// Anything a player or the game can do there, at random, in both copies at once.
struct Lists { SongList list,second;bool two=false; };
std::string seen_in(Lists &l,const unsigned *receipt) {
    std::ostringstream out;
    for(auto *i:{l.list.image,l.two?l.second.image:nullptr}) {
        if(!i) { out<<" -";continue; }
        out<<" "<<i->sets;
        if(auto *t=i->texture)out<<" "<<t->name<<" "<<t->alive<<" "<<t->width<<"x"<<t->height<<" "<<t->pixels;
    }
    out<<" pictures "<<pictures()<<" handles "<<unity::world->rooted()<<" receipt";
    for(int i=0;i<8;i++)out<<" "<<receipt[i];
    return out.str();
}
void test_menu_pair(const char *library) {
    open_library(library);
    create(pair.ref,11,d88->drawing);master();scene_manager();
    CHECK(d88->bind(il2cpp::symbol,""));
    create(pair.ios,16,[] {return drawing(nullptr);});master();scene_manager();
    sifacRender::attached();
    Lists lists[2];Side *sides[]={&pair.ref,&pair.ios};
    auto both=[&](const std::function<void(Lists &)> &act) { for(int i=0;i<2;i++) { pair.enter(*sides[i]);act(lists[i]); } };
    both([](Lists &l) { l.list=song_list(); });
    std::mt19937 dice(0x51FAC);
    auto roll=[&](unsigned n) { return unsigned(dice()%n); };
    constexpr size_t songs=sizeof(mvcontact::previewSongs)/sizeof(*mvcontact::previewSongs);
    auto step=[&] {
        pair.enter(pair.ref);d88->menu(wall);pair.ref.world->endFrame();
        pair.enter(pair.ios);sifacRender::time();pair.ios.world->endFrame();
        wall+=1./64;                             // exact in seconds and in nanoseconds
    };
    size_t frames=0,shown=0;int32_t asset=0;
    for(int turn=0;turn<10000;turn++) {
        const unsigned what=roll(24),a=roll(songs),b=roll(30),c=roll(40);
        const std::string name="game "+std::to_string(c);
        const int32_t stage=c==0?-1:c==1?stock_stage:c==2?0:mvcontact::previews[b].id;
        if(what<12)asset=mvcontact::previewSongs[a].asset;
        both([&](Lists &l) {
            auto &w=*unity::world;w.faults=true;
            if(what<12) {                        // a SIFAC song; its picture is loaded at once, later or not again
                choose(l.list,mvcontact::previewSongs[a].difficulty);
                if(what<8)loaded(l.list,name);
            } else if(what<16) { choose(l.list,stock_live+int32_t(c)*1000);if(what<15)loaded(l.list,name); }
            else if(what==16)loaded(l.list,name);
            else if(what<19) { w.assetStages[asset]=stage;if(!stage)w.assetStages.erase(asset); }
            else if(what==19)l.list.image->renderer->cull=b%3==0;
            else if(what==20)l.list.image->color.w=b%3?1.f:0.f;
            else if(what==21) { w.menu.scene=b%4?0x14:0x22;w.menu.moving=b%5==0; }
            else if(what==22) {                  // the list is closed and opened, or only its background
                unity::destroy(b%4?l.list.root:l.list.background);w.endFrame();
                if(b%4==0)unity::destroy(l.list.root);
                l.list=song_list();choose(l.list,mvcontact::previewSongs[a].difficulty);loaded(l.list,name);
            } else if(!l.two && b%2) { l.second=song_list();l.two=true;choose(l.second,mvcontact::previewSongs[a].difficulty);loaded(l.second,name); }
            else if(l.two) { unity::destroy(l.second.root);w.endFrame();l.two=false; }
        });
        for(unsigned f=1+roll(20);f;f--) {
            step();++frames;
            const std::string ours=seen_in(lists[1],&stage_preview::receipt.menu);
            pair.enter(pair.ref);const std::string theirs=seen_in(lists[0],d88->receipt());
            if(ours!=theirs)unity::stop("the song lists differ in frame",std::to_string(frames)+"\n  iOS"+ours+"\n  D88"+theirs);
            shown+=pictures();
        }
    }
    const auto &r=stage_preview::receipt;
    printf("song list: %zu equal frames, %zu with a picture; %u shown, %u switched, %u moved, %u put back, %u written over\n",
           frames,shown,r.applied,r.switched,r.remapped,r.restored,r.overwritten);
    CHECK(shown>frames/4 && r.switched>500 && r.remapped>20 && r.restored>25 && r.overwritten>20);
    // Closed, nothing of either side is left but its scene manager.
    both([](Lists &) { unity::world->menu.scene=0x1e; });
    for(int i=0;i<60;i++)step();
    both([](Lists &) { CHECK(!pictures() && unity::world->rooted()==1); });
}

void test_bank(const std::string &folder) {
    const std::string data(5000,'b'),sha="cc91c7acadff6b2e8fdcf0b0bfa05b6b7d5c0a9e2a0a1a4e0d3bb1a5b1f5d9aa",file=folder+"/"+sifac_bank::name;
    sifac_mobile::Map bank;
    auto expect=[&](const char *why) {
        const char *got=sifac_bank::open(folder.c_str(),bank);
        if(std::string(got?got:"")!=why)unity::stop("bank:",std::string(got?got:"taken")+" instead of "+why);
        CHECK(!*why?bank.size==data.size() && !memcmp(bank.data,data.data(),data.size()):!bank.data);
    };
    CHECK(!strcmp(sifac_bank::open("",bank),"no runtime folder"));
    expect("no index");
    unsigned char raw[CC_SHA256_DIGEST_LENGTH];CC_SHA256_CTX digest;CC_SHA256_Init(&digest);
    CC_SHA256_Update(&digest,data.data(),CC_LONG(data.size()));CC_SHA256_Final(raw,&digest);
    std::string right;char two[3];for(unsigned char b:raw) { snprintf(two,sizeof(two),"%02x",b);right+=two; }
    auto index=[&](const std::string &row) { write_file(folder+"/index","client.idx 59312 "+sha+"\n"+row); };
    const std::string row=std::string(sifac_bank::name)+" 5000 ";
    index("sf59-ios.unity.old 5000 "+right+"\n");write_file(file,data);expect("not in the index");
    index(row+right);unlink(file.c_str());expect("file missing");
    write_file(folder+"/elsewhere",data);CHECK(!symlink("elsewhere",file.c_str()));expect("file missing");unlink(file.c_str());
    write_file(file,data);expect("");
    index(row+right+"\n");expect("");
    index(row+sha+"\n");expect("file differs from the index");
    index(std::string(sifac_bank::name)+" 4999 "+right+"\n");expect("file differs from the index");
    index(row+right+" more\n");expect("not in the index");
    index(row+right+"\n");write_file(file,data.substr(0,4999));expect("file differs from the index");
    printf("only the file the index pins is taken\n");
}
// A bank Unity loads but that lacks a shader: said once, and the song goes on.
void test_spoiled(const std::string &path,const std::string &shaders) {
    read_surface(shaders);surface.pop_back();
    create(pair.ios,16,[] {return drawing(nullptr);});
    auto s=open(path,93220,stage_label(path),9);
    for(int i=0;i<200;i++)play(s,i/60.);
    auto x=begin(s,60);CHECK(x.prepared);
    for(uint64_t i=0;i<60;i++)CHECK(frame(s,x,i));
    finish(s);
    CHECK(independent::scene.stream.bound && !independent::scene.surface.used && independent::sf59::bank.phase>3);
    CHECK(logged(ANDROID_LOG_ERROR,"failed at step")==1 && logged(ANDROID_LOG_ERROR)==1);
    forget("director-replaced");close(s);check_clean();
    printf("a bank without one shader is refused as a whole\n");
}
}

int main(int count,char **args) {
    setvbuf(stdout,nullptr,_IOLBF,0);
    echo=getenv("SIFAC_RENDER_LOG");
    CHECK(count>=2);
    const std::string what=args[1];
    if(what=="song" && count==8) { start(args[2],args[3],args[4]);test_song(args[5],atoi(args[6]),uint32_t(atoi(args[7])));return 0; }
    if(what=="life" && count==8) { start(args[2],args[3],args[4]);test_life(args[5],args[6],args[7]);return 0; }
    if(what=="menu" && count==3) { test_menu_pair(args[2]);return 0; }
    if(what=="bank" && count==3) { test_bank(args[2]);return 0; }
    if(what=="spoiled" && count==5) { runtime=args[2];test_spoiled(args[4],args[3]);return 0; }
    return 1;
}
