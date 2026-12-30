// What the camera and performer effects write into the game, one line per frame.
// Included by render_test.cpp.
//
//   render_test effects <runtime> <stNNN.scene> <song> [folder of face_dump.py]
//   render_test trace   <runtime> <stNNN.scene> <song> [folder of face_dump.py]
//   render_test passes  <runtime> <stNNN.scene> <song> <seconds>
std::string text(const unity::V4 &v) { char s[80];snprintf(s,sizeof(s),"%.9g %.9g %.9g %.9g",v.x,v.y,v.z,v.w);return s; }
uint64_t mixed(const std::string &s) { uint64_t h=1469598103934665603ull;for(unsigned char c:s)h=(h^c)*1099511628211ull;return h; }

std::string face_folder;
std::vector<unity::Mesh *> faces;
void read_faces(const std::string &folder) {
    for(int id:{1,2,3,4,5,6,7,8,9,101,102}) {
        char name[32];snprintf(name,sizeof(name),"/ch%04d.face",id);
        std::ifstream file(folder+name);if(!file)unity::stop("no face",folder+name);
        auto *m=unity::world->make<unity::Mesh>("UnityEngine.Mesh",name+1);
        size_t points=0,indices=0,shapes=0;file>>points>>indices>>shapes;
        m->vertices.resize(points);m->triangles.resize(indices);
        for(auto &p:m->vertices)file>>p.x>>p.y>>p.z;
        for(auto &i:m->triangles)file>>i;
        for(size_t k=0;k<shapes;k++) {
            unity::Shape s;size_t moved=0;file>>s.name>>s.weight>>moved;
            for(auto &d:s.delta)d.resize(points);
            for(size_t i=0,at=0;i<moved;i++) { file>>at;auto &d=s.delta[0].at(at);file>>d.x>>d.y>>d.z; }
            m->shapes.push_back(std::move(s));
        }
        CHECK(file && points>1000 && shapes>=9);
        faces.push_back(m);
    }
}
unity::Renderer *part(const Performer &p,const char *name) {
    for(auto *c:p.model->transform->children)if(c->go->name==name)
        return static_cast<unity::Renderer *>(unity::componentOf(*c->go,unity::world->typeOf(unity::klass("UnityEngine.Renderer"))));
    unity::stop("no renderer",name);
}
// Eleven different faces and head atlases instead of render_test's single one.
void dress(const Performer &p,size_t i) {
    static const char *eyes[]={"001","005","012","013"};
    auto *face=part(p,"CombineFace");auto *skin=face->materials[0];
    skin->name=skin->values["_MainTex"].texture->name=mvglint::heads[i%(sizeof(mvglint::heads)/sizeof(*mvglint::heads))];
    if(faces.empty())return;
    face->mesh=faces[i%faces.size()];
    for(size_t k=0;k<face->mesh->shapes.size();k++)for(size_t n=0;n<4;n++)
        if(face->mesh->shapes[k].name==std::string("EyeBlendShape.eye_facial_")+eyes[n])face->weights[int(k)]=n<2?0.f:35.f;
}

struct Seen { unsigned focus=0,near=0,glint=0,primary=0,roll=0,brow=0,wink=0,contact=0,feet=0,shadow=0; } seen;
void add_values(std::ostringstream &out,const std::map<std::string,unity::Value> &values,const char *const *names,size_t count) {
    for(size_t i=0;i<count;i++) { auto v=values.find(names[i]);out<<" "<<names[i]<<" "<<text(v==values.end()?unity::V4{}:v->second.v); }
}
// One frame after it was rendered. `image` is the texture an MP4 frame is read from.
std::string effects(Stage &s,void *image) {
    std::ostringstream out;out.precision(9);
    static const char *lens[]={"_SifacDofNear","_SifacDofFar","_SifacDofBlur"},*eyes[]={"_SifacGlint","_SifacPrimary","_SifacRoll"};
    // The camera's own picture: depth of field below, diffusion on top.
    auto &depth=active?diffusion::export_passes.dof:diffusion::session.dof;
    auto &blend=active?diffusion::export_passes.material:diffusion::session.material;
    static const char *step[]={"_SifacDownsampleStep","_SifacDiffusionStep"},*look[]={"_SifacDiffusionTone","_SifacBloom0","_SifacBloom1","_SifacBloom2","_SifacBloom3"};
    for(auto &k:blend)if(auto *m=static_cast<unity::Material *>(k.get())) {
        out<<m->shader->name;add_values(out,m->values,step,2);add_values(out,m->values,look,5);out<<" "<<m->values["_SifacDiffusionExponent"].f<<"\n"; }
    if(auto *blur=static_cast<unity::Texture *>(depth.output.get())) {
        out<<blur->last.shader;add_values(out,blur->last.values,lens,3);
        const auto camera=blur->last.values.at("_SifacDofCamera").v;
        // z is 1 for a reversed depth buffer; w tells which depth texture is read.
        if(camera.z!=(unity::world->device==16) || camera.w!=(active?2:1))unity::stop("depth reconstruction",text(camera));
        out<<" planes "<<camera.x<<" "<<camera.y<<"\n";++seen.focus;
    }
    auto &shown=image?static_cast<unity::Texture *>(image)->last:unity::world->screen;
    if(shown.shader!="Hidden/Elichika/SifacDiffusion/Composite")unity::stop("the last picture is not the composite but",shown.shader);
    out<<"near "<<s.camera->nearClip;seen.near+=s.camera->nearClip==.01f;
    auto &shadow=performer_shadow::cache;
    if(auto *floor=static_cast<unity::Material *>(shadow.receiver.get())) {
        auto &v=floor->values;out<<" floor "<<text(v["_TintColor"].v)<<" "<<(v["_MainTex"].texture==shadow.target.get());++seen.shadow; }
    for(auto &p:s.performers) {
        out<<"\n  "<<p.model->name;
        for(auto *t:p.model->transform->children) {
            auto *r=static_cast<unity::Renderer *>(unity::componentOf(*t->go,unity::world->typeOf(unity::klass("UnityEngine.Renderer"))));
            if(!r)continue;
            for(auto *m:r->materials) {
                out<<" "<<m->shader->name<<" "<<m->queue;for(auto &k:m->keywords)out<<" "<<k;
                add_values(out,m->values,eyes,3);
                auto moved=[&](const char *name) { auto v=m->values.find(name);return v!=m->values.end() && (v->second.v.x!=0 || v->second.v.y!=0 || v->second.v.z!=0 || v->second.v.w!=0); };
                seen.glint+=moved(eyes[0]);seen.primary+=moved(eyes[1]);seen.roll+=moved(eyes[2]);
            }
            for(auto &w:r->weights)if(w.second!=0) {
                const auto &name=r->mesh->shapes.at(size_t(w.first)).name;out<<" "<<name<<" "<<w.second;
                seen.brow+=name.compare(0,9,"SifacBrow")==0;seen.wink+=name.compare(0,10,"SifacPlain")==0; }
        }
        out<<" feet";for(auto *f:p.feet) { out<<" "<<f->enabled;seen.feet+=!f->enabled; }
        std::ostringstream bones;bones.precision(9);
        for(auto &b:p.bones) { auto &q=b.second->rotation;bones<<b.first<<q.x<<" "<<q.y<<" "<<q.z<<" "<<q.w<<" "; }
        out<<" bones "<<std::hex<<mixed(bones.str())<<std::dec;
    }
    return out.str();
}
struct Song {
    Stage s;std::string label,rest;int live;Arms arms;
    void step(double t) {      // the Timeline writes every bone again, every frame
        for(auto &p:s.performers)for(auto &b:p.bones)b.second->rotation={0,0,0,1};
        arms.set(s,live,t);
    }
};
std::string label_of(const std::string &path) {
    const std::string code=path.substr(path.rfind("st"),5);
    for(auto &r:installed())if(r.type==2 && !strncmp(r.key,("sfbody_"+code+"_").c_str(),13))return r.key;
    unity::stop("stage is not installed",code);
}
void bank() {
    if(unity::world->bank.empty())for(int i=0;i<66;i++) { auto *p=shader("Hidden/Elichika/SF59/"+std::to_string(i),{});p->any=true;unity::world->bank.push_back(p); }
    shader("Unlit/Texture",{"_MainTex"});
}
void start(Song &x,const std::string &path,int song) {
    x.live=93000+song;x.label=label_of(path);
    x.s=open(path,x.live,x.label,11);
    if(!face_folder.empty() && faces.empty())read_faces(face_folder);
    bank();for(size_t i=0;i<x.s.performers.size();i++)dress(x.s.performers[i],i);
    x.rest=snapshot(x.s);
    animate=[&x](double t) { x.step(t); };
}
// Times at which this song has something to show, plus a steady walk through it.
std::vector<unsigned> moments(int live,unsigned end) {
    std::set<unsigned> all;
    auto add=[&](double seconds) { for(int k=-2;k<=2;k++) { const double f=seconds*30+k;if(f>=0 && f<end)all.insert(unsigned(f)); } };
    for(unsigned f=0;f<end;f+=23)all.insert(f);
    for(auto &c:mvglint::cues)if(c.live==live)for(int k=0;k<8;k++)add(c.start+(c.end-c.start)*k/7);
    for(auto &c:mvbrow::cues)if(c.live==live) { add(c.start);add(c.start+c.length/120); }
    for(auto &c:mvbrow::plainCues)if(c.live==live) { add(c.start);add((c.start+c.end)/2);add(c.end); }
    for(auto &c:source_clip::windows)if(c.live==live) { add(c.first/60.);add(c.stop/60.); }
    for(auto &c:mvcontact::windows)if(c.live==live) { add(c.first/120.);add((c.first+c.size/2)/120.);add((c.first+c.size)/120.); }
    return {all.begin(),all.end()};
}
void same(const std::string &a,const std::string &b,const char *what,unsigned frame) {
    if(a==b)return;
    auto x=split(a,'\n'),y=split(b,'\n');
    for(size_t i=0;i<x.size() && i<y.size();i++)if(x[i]!=y[i])unity::stop(what,"frame "+std::to_string(frame)+"\n"+x[i]+"\n"+y[i]);
    unity::stop(what,"frame "+std::to_string(frame));
}
void settle(Stage &s) { for(int i=0;i<90;i++)play(s,i/60.); }

// What the renderer wrote for the stage itself: globals, nodes, meshes, materials.
std::string stage_values(Stage &s) {
    auto &w=*unity::world;std::ostringstream out;out.precision(9);
    for(auto &v:w.vectors)out<<w.names[size_t(v.first)]<<" "<<text(v.second)<<"\n";
    for(auto &v:w.floats)out<<v.first<<" "<<v.second<<"\n";
    for(auto &v:w.arrays) { out<<v.first;for(auto &x:v.second)out<<" "<<text(x);out<<"\n"; }
    std::vector<unity::Object *> all;unity::gather(*s.body,"UnityEngine.Component",true,all);
    for(auto *o:all) {
        out<<static_cast<unity::Component *>(o)->go->name;
        if(unity::is(o,"UnityEngine.Transform")) { auto &t=*static_cast<unity::Transform *>(o);
            out<<" "<<text({t.position.x,t.position.y,t.position.z,0})<<" "<<text(t.rotation)<<" "<<text({t.scale.x,t.scale.y,t.scale.z,0}); }
        if(unity::is(o,"UnityEngine.MeshFilter"))if(auto *m=static_cast<unity::MeshFilter *>(o)->mesh) {
            out<<" "<<m->name;for(auto &v:m->vertices)out<<" "<<v.x<<" "<<v.y<<" "<<v.z;for(auto &c:m->colors)out<<" "<<int(c.a); }
        if(unity::is(o,"UnityEngine.Renderer")) { auto &r=*static_cast<unity::Renderer *>(o);out<<" "<<r.enabled;
            for(auto *m:r.materials) { out<<" "<<m->name<<" "<<m->shader->name<<" "<<m->queue;
                for(auto &v:m->values)out<<" "<<v.first<<" "<<text(v.second.v)<<" "<<v.second.f<<" "<<v.second.offset.x<<" "<<v.second.offset.y<<" "
                                         <<(v.second.texture?v.second.texture->name+" "+std::to_string(v.second.texture->pixels):""); } }
        out<<"\n"; }
    return out.str();
}
// Every written value at each moment, for a comparison with a build of D88's own
// headers.
void test_trace(const std::string &path,int song) {
    Song x;start(x,path,song);settle(x.s);
    if(!independent::scene.stream.bound)unity::stop("the stage did not bind");
    const auto frames=moments(x.live,unsigned(independent::scene.stream.duration*30));
    auto show=[&](const char *how,unsigned f,void *image) {
        printf("%s %u %s\n",how,f,effects(x.s,image).c_str());
        if(f%23==0)printf("stage %016llx\n",static_cast<unsigned long long>(mixed(stage_values(x.s)))); };
    for(unsigned f:frames) { play(x.s,f/30.);show("play",f,nullptr); }
    auto e=begin(x.s,30);CHECK(e.prepared);
    for(unsigned f:frames)show("mp4",f,frame(x.s,e,2*f));
    finish(x.s);
}
// The full-screen passes of one moment, on the screen and in an MP4, exactly as they
// are recorded: programs, sizes, formats and values. effect_picture.py draws them.
void test_passes(const std::string &path,int song,double seconds) {
    Song x;start(x,path,song);settle(x.s);
    auto show=[&](const char *what,const unity::Texture *t) { printf("%s %d %d %d %d\n",what,t->id,t->width,t->height,t->format); };
    const unity::Texture screen=*x.s.after;
    auto watch=[&](const unity::Command &c,const unity::Texture *to) {
        if(!to)to=&screen;
        printf("pass %s %d %d %d %d %d\n",c.material->shader->name.c_str(),c.source->id,to==&screen?0:to->id,to->width,to->height,to->format);
        for(auto &v:c.material->values)printf("value %s %s %.9g %d\n",v.first.c_str(),text(v.second.v).c_str(),v.second.f,v.second.texture?v.second.texture->id:0);
        puts("draw"); };
    auto inputs=[&](const char *what,const unity::Texture *colour) {
        printf("picture %s\n",what);show("colour",colour);show("light",x.s.before);show("depth",x.s.depth); };
    play(x.s,seconds);
    inputs("screen",x.s.after);unity::world->watch=watch;play(x.s,seconds);unity::world->watch=nullptr;
    auto e=begin(x.s,60);CHECK(e.prepared);const auto at=uint64_t(std::llround(seconds*60));
    frame(x.s,e,at);
    inputs("mp4",e.target);unity::world->watch=watch;auto *image=static_cast<unity::Texture *>(frame(x.s,e,at));unity::world->watch=nullptr;
    printf("result %d\n",image->id);
    finish(x.s);
}
// Everything of the game is back to what it was before the song.
void untouched(Song &x) {
    x.s.camera->nearClip==.3f?void():unity::stop("near clip stays changed");
    if(x.s.camera->buffers[20].size()!=1 || x.s.camera->buffers[20][0]!=x.s.stock)unity::stop("the stock camera commands changed");
    for(auto &p:x.s.performers)for(auto &b:p.bones)b.second->rotation={0,0,0,1};
    same(x.rest,snapshot(x.s),"not restored:",0);
}
void test_effects(const std::string &path,int song) {
    Song x;start(x,path,song);
    auto &s=x.s;settle(s);
    if(!independent::scene.stream.bound)unity::stop("the stage did not bind:",lines.empty()?"":lines.back().second);
    const auto frames=moments(x.live,unsigned(independent::scene.stream.duration*30));
    std::map<unsigned,std::string> want;
    seen={};
    for(unsigned f:frames) { play(s,f/30.);want[f]=effects(s,nullptr);x.arms.check(); }
    const Seen found=seen;
    // Paused: Unity keeps calling, the song time stands still.
    for(unsigned f:frames)if(f%5==0)for(int k=0;k<3;k++) { play(s,f/30.);same(want[f],effects(s,nullptr),"changes while paused:",f); }
    // Seeks: the picture depends on the time alone, not on what was shown before.
    std::vector<unsigned> order=frames;uint32_t dice=1;
    for(size_t i=order.size();i>1;i--) { dice=dice*1664525u+1013904223u;std::swap(order[i-1],order[(dice>>8)%i]); }
    for(unsigned f:order) { play(s,f/30.);same(want[f],effects(s,nullptr),"differs after a seek:",f); }
    // MP4 at each frame rate, one of them cancelled half way, playback in between.
    for(uint32_t fps:{30u,60u,120u,60u}) {
        static unsigned round;const bool cancelled=++round==4;
        auto e=begin(s,fps);CHECK(e.prepared && s.camera->buffers[20].size()==1);
        const uint32_t ticks=fps<60?60:fps;
        for(unsigned f:frames) {
            if(cancelled && f>frames[frames.size()/2])break;
            void *image=frame(s,e,uint64_t(f)*ticks/30);CHECK(image!=e.target);
            same(want[f],effects(s,image),"MP4 differs from playback:",f);
        }
        finish(s);
        for(int k=0;k<2;k++)play(s,frames[7]/30.);
        same(want[frames[7]],effects(s,nullptr),"differs after an MP4:",frames[7]);
    }
    // A split-screen cut shows several cameras: no full-screen effect, as D88 does it.
    auto *effect=unity::is(s.cameras,"System.Object")?static_cast<Game *>(load<unity::Object *>(s.cameras,f.camera_split.offset)):nullptr;
    auto *views=static_cast<char *>(load<void *>(effect,f.split_cameras.offset));auto *second=load<unity::Camera *>(views,40);
    second->enabled=true;for(int k=0;k<2;k++)play(s,frames[9]/30.);
    CHECK(s.camera->buffers[20].size()==1 && !diffusion::session.attached);
    auto e=begin(s,60);CHECK(frame(s,e,2*frames[9])==e.target);
    second->enabled=false;CHECK(frame(s,e,2*frames[9])!=e.target);
    same(want[frames[9]],effects(s,diffusion::export_passes.output.get()),"differs after a split:",frames[9]);
    finish(s);play(s,0);play(s,frames[9]/30.);
    same(want[frames[9]],effects(s,nullptr),"differs after a split:",frames[9]);
    // Without a depth texture the lens blur is off and the rest stays.
    s.camera->depthMode=0;wall+=2;play(s,2);play(s,2);
    CHECK(!diffusion::session.dof.output.get() && diffusion::session.attached);
    s.camera->depthMode=1;wall+=3;play(s,2);play(s,frames[9]/30.);
    same(want[frames[9]],effects(s,nullptr),"differs after the depth texture returned:",frames[9]);
    // New render targets, as after a quality or window change.
    const int width=s.width,height=s.height;
    auto resize=[&](int w,int h) {
        s.before=target(w,h,22);s.after=target(w,h,0);s.depth=target(w,h,1);s.camera->width=s.width=w;s.camera->height=s.height=h;
        unity::field(s.cameras,f.camera_buffers[0].offset,static_cast<unity::Object *>(s.before));unity::field(s.cameras,f.camera_buffers[1].offset,static_cast<unity::Object *>(s.after));
        internal_targets[0]=s.before;internal_targets[1]=s.after;unity::world->globals[unity::world->property("_CameraDepthTexture")]=s.depth;
        play(s,3);play(s,frames[9]/30.);
    };
    resize(2556,1180);CHECK(diffusion::session.width==2556 && diffusion::session.attached && diffusion::session.dof.output.get());
    resize(width,height);same(want[frames[9]],effects(s,nullptr),"differs after a size change:",frames[9]);
    // A performer's model is replaced under the running song.
    auto old=s.performers[2];
    auto fresh=performer(3);s.performers[2]=fresh;s.manager->links["03"]=fresh.member;dress(fresh,2);
    const std::string plain=part(fresh,"Body")->materials[0]->shader->name;
    wall+=1;play(s,frames[9]/30.);play(s,frames[9]/30.);
    same(want[frames[9]],effects(s,nullptr),"differs after a costume change:",frames[9]);
    for(auto *t:old.model->transform->children)if(auto *r=static_cast<unity::Renderer *>(unity::componentOf(*t->go,unity::world->typeOf(unity::klass("UnityEngine.Renderer")))))
        for(auto *m:r->materials)if(m->shader->name!=plain)unity::stop("the old costume keeps the stage shader:",m->name);
    for(auto *q:old.feet)CHECK(q->enabled);
    s.performers[2]=old;s.manager->links["03"]=old.member;wall+=1;play(s,0);
    // The blur at the end of a live and a skill cut-in are the game's own pictures.
    for(auto &busy:{f.camera_live_blur,f.camera_skill_pause}) {
        unity::field(s.cameras,busy.offset,uint8_t(1));play(s,2);
        CHECK(s.camera->buffers[20].size()==1 && !diffusion::session.attached);
        unity::field(s.cameras,busy.offset,uint8_t(0));wall+=2;play(s,2);play(s,frames[9]/30.);
        same(want[frames[9]],effects(s,nullptr),"differs after the game's own blur:",frames[9]);
    }
    // A stock song follows while everything is on: the game has its own values back.
    play(s,order[0]/30.);animate=nullptr;
    auto stock=open("",10001,"abc");stock.camera->nearClip=.25f;const std::string before=snapshot(stock);
    play(stock,0);play(stock,0);untouched(x);
    unity::world->writes=0;for(int i=0;i<120;i++)play(stock,i/60.);
    CHECK(!unity::world->writes && snapshot(stock)==before && stock.camera->nearClip==.25f && stock.camera->buffers[20].size()==1);
    close(s);close(stock);unity::destroy(fresh.model);unity::world->endFrame();check_clean();
    const size_t roots=unity::world->rooted();
    // The same song again: no trace of the first run.
    Song y;start(y,path,song);settle(y.s);
    for(unsigned f:frames)if(f%3==0) { play(y.s,f/30.);same(want[f],effects(y.s,nullptr),"differs in the second run:",f); }
    animate=nullptr;close(y.s);check_clean();
    if(unity::world->rooted()>roots)unity::stop("objects stay held after the second run:",std::to_string(unity::world->rooted())+" "+std::to_string(roots));
    for(auto &l:lines)if(l.first!=ANDROID_LOG_INFO)printf("  log %d %s\n",l.first,l.second.c_str());
    CHECK(unity::world->exceptions==0 && !logged(ANDROID_LOG_ERROR));
    printf("%s song %04d: %zu moments, played, paused, sought and written at 30, 60 and 120 fps alike; "
           "blur %u, near %u, glint %u/%u/%u, brow %u, wink %u, contact %u, feet off %u, floor shadow %u\n",
           path.substr(path.rfind("st"),5).c_str(),song,frames.size(),found.focus,found.near,found.glint,found.primary,found.roll,found.brow,found.wink,x.arms.moved,found.feet,found.shadow);
}
