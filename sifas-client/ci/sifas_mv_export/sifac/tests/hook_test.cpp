// One product's real LiveMemberManager.LateUpdate hook and the shared adapter,
// run against stand-ins for the pinned game calls. test_sifac_cues.py writes
// late_hook.inc from that product's own SIFASMVExportBindings.mm.
#include "../sifac_cue_player.h"
#include "../d88/sifac_mobile.h"
#define SIFAC_RENDER 1
#include "../../../../ios/native/SIFASMVHandGaze.hpp"
#include "test_input.h"
#include "../../../../ios/native/SIFASMVRegion.h"
#include <algorithm>
#include <cstddef>
#include <cstdlib>

namespace {
template<class T> T load(void *p,size_t offset) { T v;std::memcpy(&v,static_cast<char *>(p)+offset,sizeof(v));return v; }
template<class T> void put(void *p,size_t offset,T v) { std::memcpy(static_cast<char *>(p)+offset,&v,sizeof(v)); }
enum Slot { TIME,LIVE,MUSIC,MEMBER,OVERLAY,WIDTH,HEIGHT,LATE,POST,SLOTS };
struct Method { int id; };
struct { Method timeline{1},member_manager{2},time_get{3}; } m;
struct StaticClass { const char *name;uintptr_t raw_type;bool value_type; };
constexpr StaticClass queueLiveVOClass{"LiveMvVO",0,false};
// Every stand-in object starts with its class name; the other offsets are the game's.
struct Director {
    const char *type="LLAS.Scene.Live.LiveDirector";
    int32_t id=0;bool alive=true;double time=0;char manager=0,clock=0,unused[0x78-26];
    void *asset=nullptr;
};
static_assert(offsetof(Director,asset)==0x78);
struct { void *entry[SLOTS]{}; } original;
bool active,advancing,runtime_ready=true,quarantined,mainThread=true,throwing;
constexpr int game_region=kSIFASMVRegion;
int region=game_region,reentry,originalCalls,springCalls,failures,clockReads;
int64_t tick;
void *director,*members;
uint32_t observed_director_root=1;
alignas(8) char stateObject[256],liveMv[64],liveVO[64],assetVO[64],stageVO[64],pathVO[64];
std::string label;
bool hasState=true;
struct { void *gchandle_get_target(uint32_t) { return director; } } e;
bool own_thread() { return mainThread; }
bool queueOnUnityThread() { return mainThread; }
void *queueCurrentState() { if(throwing)throw 1;return hasState?stateObject:nullptr; }
bool alive(void *p) { return p && (p!=director || static_cast<Director *>(p)->alive); }
int32_t queueDirectorIdentity() { return director && alive(director)?static_cast<Director *>(director)->id:0; }
int64_t queueLiveStateId() { void *p=load<void *>(stateObject,0xb0);return p?load<int64_t>(p,0x10):0; }
bool static_instance(void *p,const StaticClass *type) {
    const char *name=p?load<const char *>(p,0):nullptr;
    return name && !std::strcmp(name,type->name);
}
bool managed_string(void *p,char *out,size_t size) {
    const auto *text=static_cast<std::string *>(p);
    if(!text || text->empty() || text->size()>=size)return false;
    std::memcpy(out,text->c_str(),text->size()+1);
    return true;
}
void *reference(const Method &method,void *self) {
    auto *d=static_cast<Director *>(self);
    return method.id==m.timeline.id?&d->clock:&d->manager;
}
bool value(const Method &,void *,double *out) { ++clockReads;*out=static_cast<Director *>(director)->time;return true; }
bool original_call(Slot,void *) { ++springCalls;return true; }
void fail(const char *) { ++failures; }
void originalLate(void *,const void *) { ++originalCalls; }

std::vector<std::string> lines;
std::string runtime;
int folderReads,stampReads,requests;
bool installedSet;
namespace sifacCues {
void report(void *,const char *line) { lines.push_back(line); }
std::string folder() { ++folderReads;return installedSet?runtime:sifac_runtime::activeSet(runtime); }
uint64_t stamp() { ++stampReads;return sifac_runtime::stamp(runtime); }
void missing() { ++requests; }
}
#include "../sifac_ios_cues.inc"
// The renderer has its own test. Here: one call per played frame or advanced MP4 tick,
// with the song time the evaluator has just used.
int renderCalls,sharedTimes;
namespace sifacRender { void late(void *manager) {
    renderCalls+=manager==members;
    const auto &read=sifacCues::frame;
    sharedTimes+=read.manager==manager && read.seconds==static_cast<Director *>(director)->time &&
        (!sifacCues::evaluator || sifacCues::evaluator->seconds()==read.seconds);
} }
}
namespace { namespace sifacRender::eyes {
int calls;
void tick(void *manager,hand_gaze::Targets &t) {
    if(manager!=members || !t.live)return;
    CHECK(t.mp4==active);
    CHECK(&t==(active?&exportGaze:&playbackGaze));
    ++calls;
}
} }
namespace { namespace editorPlayback::lens {
int calls;
void tick() { ++calls; }
} }
#include "late_hook.inc"

namespace {
std::string state() {
    std::string s;
    if(auto *p=sifacCues::evaluator)for(size_t i=0;i<p->windows().size();++i)s+=p->on(i)?'1':'0';
    return s;
}
bool efx(uint32_t number) {
    auto *p=sifacCues::evaluator;
    for(size_t i=0;p && i<p->windows().size();++i)if(p->windows()[i].efx==number && p->on(i))return true;
    return false;
}
size_t count(const char *text) {
    return size_t(std::count_if(lines.begin(),lines.end(),[&](const std::string &l) { return l.find(text)!=std::string::npos; }));
}
void frame(Director &d,double time) { d.time=time;SIFASMVMemberLateUpdate(&d.manager,nullptr); }
// LiveMvScene asks for its value object, then the new LiveDirector appears.
void open(Director *next,int64_t stateId,int32_t live,int32_t asset,const char *stage=test_input::st003) {
    put<int64_t>(liveMv,0x10,stateId);put<int32_t>(liveMv,0x18,live);put<int32_t>(liveMv,0x24,7);
    put<void *>(stateObject,0xb0,liveMv);put<int32_t>(liveVO,0x20,asset);
    label=stage;
    put<void *>(assetVO,0x28,stageVO);put<void *>(stageVO,0x18,pathVO);put<void *>(pathVO,0x10,&label);
    next->asset=assetVO;
    sifacCues::observeLoad(liveVO);
    if(director!=next)sifacCues::forget("director-replaced");
    director=next;members=&next->manager;
}
// What the server or the download does: a complete set, then 'current' by rename.
void publish(const char *name,const std::string &links) {
    const std::string sets=runtime+"/sets",set=sets+"/"+name,current=runtime+"/current";
    mkdir(sets.c_str(),0700);
    test_input::reference(set);
    test_input::text(set+"/stage-links.tsv",links);
    test_input::text(current+".part",std::string(name)+"\n");
    CHECK(!rename((current+".part").c_str(),current.c_str()));
}
}
int main(int argc,char **argv) {
    CHECK(argc==2);
    runtime=std::string(argv[1])+"/runtime";
    test_input::reference(runtime);
    put<const char *>(liveVO,0,"LiveMvVO");
    put<const char *>(assetVO,0,"LLAS.DM.ValueObject.Live3DAssetVO");
    put<const char *>(stageVO,0,"LLAS.DM.ValueObject.LiveStage3DAssetVO");
    put<const char *>(pathVO,0,"LLAS.DM.ValueObject.StageModelPathVO");
    original.entry[LATE]=reinterpret_cast<void *>(originalLate);
    Director first,second,third;
    first.id=100;second.id=200;third.id=300;

    // Default songs never create the evaluator.
    open(&first,1,10001,5);
    for(int i=0;i<10;++i)frame(first,i/60.);
    CHECK(!playbackGaze.live&&!exportGaze.live);
    CHECK(!sifacCues::evaluator && lines.empty() && originalCalls==10);
    auto seen=sifacCues::describe();
    CHECK(seen.live==10001 && !seen.song && !seen.bound && !seen.all);

    // Normal playback: original call kept, song time only read.
    open(&second,2,93220,9322002);
    std::vector<std::string> normal;
    clockReads=sharedTimes=0;
    std::vector<unsigned> scheduled;
    for(int i=0;i<=60*60;++i) {
        frame(second,i/60.);normal.push_back(state());
        scheduled.push_back(playbackGaze.count);
    }
    CHECK(sifacRender::eyes::calls==60*60+1);
    CHECK(editorPlayback::lens::calls==originalCalls);
    CHECK(playbackGaze.live==93220&&playbackGaze.seen==1&&!exportGaze.live);
    CHECK(scheduled[1127]==0&&scheduled[1128]==1&&scheduled[1190]==1&&scheduled[1191]==0);
    CHECK(originalCalls==10+60*60+1 && !springCalls && second.time==60 && renderCalls==originalCalls);
    CHECK(clockReads==60*60+1 && sharedTimes==clockReads);    // read once per frame, used by both
    CHECK(sifacCues::evaluator->bound() && sifacCues::evaluator->scene().asset==9322002);
    CHECK(count("start EFX 10 ")==1 && count("end EFX 10 ")==1 && folderReads==1);
    CHECK(stampReads>=60 && stampReads<=62 && !requests); // about once a second
    frame(second,40);
    CHECK(efx(10));
    seen=sifacCues::describe();
    CHECK(seen.live==93220 && seen.song && seen.bound && seen.problem.empty() && seen.stage==test_input::st003);
    CHECK(seen.shown && seen.shown<seen.all && seen.all==state().size());
    const auto held=state();
    const size_t quiet=lines.size();
    for(int i=0;i<60;++i)frame(second,40);           // paused or called twice
    char other=0;
    SIFASMVMemberLateUpdate(&other,nullptr);         // another manager instance
    reentry=1<<LATE;frame(second,1);reentry=0;       // our own nested original call
    mainThread=false;frame(second,1);mainThread=true;
    second.time=40;
    CHECK(state()==held && lines.size()==quiet);
    CHECK(renderCalls==10+60*60+1+1+60);             // not from a nested call or another thread

    // MP4: same times, same effects. Frozen frames between ticks do not count.
    const size_t starts=count("start EFX 10 ");
    const int lensBeforeExport=editorPlayback::lens::calls;
    sifacRender::eyes::calls=0;
    renderCalls=sharedTimes=0;
    active=true;sifacCues::exportStarted();
    CHECK(state().find('1')==std::string::npos);
    for(tick=0;tick<=60*60;++tick) {
        advancing=true;frame(second,double(tick)/60);advancing=false;
        CHECK(state()==normal[size_t(tick)]);
        CHECK(exportGaze.live==93220&&exportGaze.count==scheduled[size_t(tick)]);
        const size_t before=lines.size();
        for(int wait=0;wait<int(tick%3);++wait)frame(second,double(tick)/60);
        CHECK(lines.size()==before);
    }
    CHECK(sifacRender::eyes::calls==60*60+1);
    CHECK(editorPlayback::lens::calls==lensBeforeExport);
    CHECK(exportGaze.mp4&&exportGaze.seen==1);
    CHECK(springCalls==60*60 && !failures && count("start EFX 10 ")==starts+1);
    CHECK(renderCalls==60*60+1 && sharedTimes==renderCalls);
    const int calls=originalCalls;
    active=false;sifacCues::exportEnded(true);
    frame(second,40);                                // the saved position is back
    CHECK(originalCalls==calls+1 && state()==held);

    // A failure inside the evaluator's reads reaches neither path.
    throwing=true;frame(second,41);
    active=advancing=true;frame(second,41);active=advancing=false;throwing=false;
    CHECK(!failures && count("unread native call")==1 && state()==held);
    hasState=false;frame(second,41);hasState=true;CHECK(state()==held);

    // Another director without its own MV load must not inherit the stage.
    sifacCues::forget("director-replaced");director=&third;members=&third.manager;
    const int reads=folderReads;
    for(int i=0;i<60;++i)frame(third,40+i/60.);
    CHECK(state().empty() && !sifacCues::evaluator->bound());
    CHECK(folderReads==reads && count("unread live-3d-asset")==1); // no file work on each frame
    // Same song, other stage, then a missing link, then leaving the MV.
    open(&first,3,93220,9322001,test_input::st011);frame(first,40);
    CHECK(sifacCues::evaluator->stageModel()==test_input::st011 && !efx(10));
    open(&second,4,93220,777);frame(second,40);
    CHECK(!sifacCues::evaluator->bound() && !std::strcmp(sifacCues::evaluator->reason(),"stage-link-missing"));
    seen=sifacCues::describe();
    CHECK(seen.song && !seen.bound && seen.problem=="stage-link-missing" && !seen.all);
    open(&third,5,93220,9322002);frame(third,40);CHECK(efx(10));
    third.alive=false;sifacCues::sweep();CHECK(state().empty());
    third.alive=true;frame(third,40);CHECK(efx(10)); // entered again
    active=true;sifacCues::exportStarted();active=false;sifacCues::exportEnded(false);
    CHECK(!sifacCues::evaluator->bound() && !sifacCues::evaluator->offline());
    region=3;frame(third,40);CHECK(!sifacCues::evaluator->bound());region=game_region;

    // The game fills in the stage a little later: no file is looked up before that.
    sifacCues::forget("director-replaced");
    open(&first,6,93220,9322002);first.asset=nullptr;
    const int early=folderReads;
    for(int i=0;i<120;++i)frame(first,i/60.);
    CHECK(!sifacCues::evaluator->bound() && folderReads==early && count("unread LiveDirector.asset")==1);
    first.asset=assetVO;frame(first,40);CHECK(efx(10));

    // A new set of files during the song: used within 60 frames, with the same effects.
    const std::string own="93220\t9322002\t"+std::string(test_input::st003)+"\tbg0006_01_s1\n";
    const std::string moved="93220\t9322002\t"+std::string(test_input::st011)+"\tbg0006_01_s1\n";
    const auto shown=state();
    publish("set-0000000000000001",own);
    for(int i=0;i<60;++i)frame(first,40);
    CHECK(state()==shown && folderReads==early+2 && count("cause=runtime-changed")>0 && !requests);
    // Files made for other masterdata: this stage is not guessed, and new files are asked for.
    publish("set-0000000000000002",moved);
    for(int i=0;i<240;++i)frame(first,40);
    CHECK(!sifacCues::evaluator->bound() && !std::strcmp(sifacCues::evaluator->reason(),"stage-link-stale"));
    CHECK(count("reason=stage-link-stale")==1 && requests>=3 && requests<=4 && folderReads==early+3);
    publish("set-0000000000000003",own);
    for(int i=0;i<60;++i)frame(first,40);
    CHECK(state()==shown);
    // The song's own 3D asset id moved to the other stage, but the files are older.
    open(&second,7,93220,9322002,test_input::st011);frame(second,40);
    CHECK(!std::strcmp(sifacCues::evaluator->reason(),"stage-link-stale"));
    publish("set-0000000000000004",moved);
    for(int i=0;i<60;++i)frame(second,40);
    CHECK(sifacCues::evaluator->stageModel()==test_input::st011);
    // An export finishes with the files it started with.
    const int asked=requests;
    active=true;sifacCues::exportStarted();
    publish("set-0000000000000005",own);
    for(tick=0;tick<=240;++tick) { advancing=true;frame(second,double(tick)/60);advancing=false; }
    CHECK(sifacCues::evaluator->stageModel()==test_input::st011);
    active=false;sifacCues::exportEnded(true);
    for(int i=0;i<60;++i)frame(second,40);
    CHECK(!std::strcmp(sifacCues::evaluator->reason(),"stage-link-stale") && requests<=asked+1);
    // The game reuses the director, manager, asset ID and even the label object.
    // Only the string changes. Reject the old model once, then bind on recovery.
    const int initialReads=folderReads;
    label=test_input::st003;
    frame(second,40);
    CHECK(efx(10) && sifacCues::evaluator->stageModel()==test_input::st003);
    CHECK(folderReads==initialReads+1);
    label.clear();frame(second,40);
    CHECK(efx(10) && folderReads==initialReads+1);
    label=test_input::st011;
    for(int i=0;i<121;i++)frame(second,40);
    CHECK(!sifacCues::evaluator->bound() && !std::strcmp(sifacCues::evaluator->reason(),"stage-link-stale"));
    CHECK(folderReads==initialReads+2);
    label=test_input::st003;frame(second,40);
    CHECK(efx(10) && folderReads==initialReads+3);
    // Until the export ends, compare against its original files even on a model change.
    active=true;sifacCues::exportStarted();
    publish("set-0000000000000006",moved);
    label=test_input::st011;advancing=true;frame(second,40);advancing=false;
    CHECK(!sifacCues::evaluator->bound() && folderReads==initialReads+3);
    label=test_input::st003;advancing=true;frame(second,40);advancing=false;
    CHECK(efx(10) && folderReads==initialReads+3);
    active=false;sifacCues::exportEnded(true);
    for(int i=0;i<60;i++)frame(second,40);
    CHECK(!sifacCues::evaluator->bound() && folderReads==initialReads+4);
    label=test_input::st011;frame(second,40);
    CHECK(sifacCues::evaluator->bound() && sifacCues::evaluator->stageModel()==test_input::st011);
    // The optional runtime path is read-only. Use its actual model IDs and
    // packets, changing only the managed label while all identities stay put.
    if(const char *installed=std::getenv("SIFAC_RUNTIME")) {
        runtime=installed;installedSet=true;
        FILE *in=fopen((runtime+"/stage-links.tsv").c_str(),"r");
        CHECK(in);
        char line[512],model[64];int live,asset,n=0;
        while(fgets(line,sizeof(line),in)) {
            if(line[0]=='#' || line[0]=='\n')continue;
            CHECK(sscanf(line,"%d\t%d\t%63s",&live,&asset,model)==3);
            auto &owner=(n%2)?second:first;
            open(&owner,100+n,live,asset,model);
            frame(owner,1);
            CHECK(sifacCues::evaluator->bound() && sifacCues::evaluator->stageModel()==model);
            // Another model with the same stage number but a different suffix.
            label.back()=label.back()=='0'?'1':'0';
            frame(owner,1);
            CHECK(!sifacCues::evaluator->bound() && !std::strcmp(sifacCues::evaluator->reason(),"stage-link-stale"));
            label=model;frame(owner,1);
            CHECK(sifacCues::evaluator->bound() && sifacCues::evaluator->stageModel()==model);
            ++n;
        }
        CHECK(!ferror(in) && n>0);fclose(in);
        printf("same-ID stage change and recovery: %d installed pairs\n",n);
    }
    CHECK(!failures);
    puts("hook: default song, normal, pause and repeat, MP4, failures, director, stage and file changes");
}
