// Shared by both iOS products. Included inside the anonymous namespace of
// SIFASMVExportBindings.mm, after SIFASMVQueueBindings.inc, whose pinned
// StateObject.LiveMv (+0xb0), LiveMv.UniqId (+0x10) and LiveMv.liveMaster
// (+0x18) it reuses. LiveMvVO.AssetMasterId (+0x20) is the field the unified
// editor already reads (ios/native/SIFASMVEditorPlayback.hpp).
//
// Selection only. Nothing here writes to a game object, a clock, a camera or a
// render target, and no failure reaches normal playback or an MP4 export.
namespace sifacCues {
struct Load { int64_t state; int32_t previousDirector,director,asset; } loaded{};
sifac_cues::Player *evaluator;
#if SIFAC_RENDER
sifac_mobile::EffectPool effects;
#endif
uint32_t samples;
uint64_t folderStamp;
// Unity can keep the director, master ID and stage body while swapping its
// pavement. Share that change with the renderer, including rejected bindings.
std::string observedModel;
uint64_t modelRevision;

// From the pinned image's metadata (SIFASMVRegionPins.h, included before this file); tests/test_stage_model.py reads them again.
constexpr StaticClass liveDirectorClass{"LLAS.Scene.Live.LiveDirector",kTypeLiveDirector,false};
constexpr StaticClass assetVOClass{"LLAS.DM.ValueObject.Live3DAssetVO",kTypeLive3DAssetVO,false};
constexpr StaticClass stageVOClass{"LLAS.DM.ValueObject.LiveStage3DAssetVO",kTypeLiveStage3DAssetVO,false};
constexpr StaticClass stagePathClass{"LLAS.DM.ValueObject.StageModelPathVO",kTypeStageModelPathVO,false};
// The song time of this LateUpdate. The renderer uses the same reading.
struct { void *manager;double seconds; } frame{};

#if !defined(SIFAC_CUES_HOST_TEST)
void report(void *,const char *line) { NSLog(@"[SIFAC CUE] %s",line); }
const std::vector<std::string> &roots() {
    static const std::vector<std::string> list=[] {
        std::vector<std::string> paths;
        auto add=[&](NSSearchPathDirectory place,NSString *name) {
            NSString *path=[NSSearchPathForDirectoriesInDomains(place,NSUserDomainMask,YES).firstObject
                stringByAppendingPathComponent:name];
            if(path)paths.push_back(path.fileSystemRepresentation);
        };
#if defined(ELICHIKA_UNIFIED_MV_EXPORT) && defined(SIFAS_MV_JP)
        add(NSApplicationSupportDirectory,@"Elichika/data/sifac-runtime/jp");
#elif defined(ELICHIKA_UNIFIED_MV_EXPORT)
        add(NSApplicationSupportDirectory,@"Elichika/data/sifac-runtime"); // published by the server in this app
#endif
        add(NSApplicationSupportDirectory,@"sifac-runtime");               // downloaded by SIFACRuntimeSync.mm
        add(NSDocumentDirectory,@"sifac-runtime");                         // placed by hand
        return paths;
    }();
    return list;
}
// The set in use: a folder with client.idx, stage-links.tsv and inputs/, or "".
std::string folder() {
    for(const auto &root:roots()) {
        const std::string set=sifac_runtime::activeSet(root);
        if(!set.empty())return set;
    }
    return {};
}
uint64_t stamp() {
    uint64_t value=0;
    for(const auto &root:roots())value=value*31+sifac_runtime::stamp(root);
    return value;
}
void missing() {
#if defined(SIFAS_STANDALONE)
    SIFACRuntimeSyncRequest();
#endif
}
// For the device check: the folder in use and how its files got here.
const char *origin(std::string *set) {
    const auto &places=roots();
    for(size_t i=0;i<places.size();++i) {
        *set=sifac_runtime::activeSet(places[i]);
        if(set->empty())continue;
        return i+1==places.size()?"placed by hand":i+2==places.size()?"downloaded":"made in this app";
    }
    return "";
}
#endif

// The verified GetLiveMvVO call of LiveMvScene, before any queue override.
// LiveMv.stage is the picker's own id, so the 3D asset identifies the stage.
void observeLoad(void *liveVO) {
    loaded={queueLiveStateId(),queueDirectorIdentity(),0,
        static_instance(liveVO,&queueLiveVOClass)?load<int32_t>(liveVO,0x20):0};
}
// The load belongs to the first director that appears after it. A later
// director without its own MV load must not inherit the asset.
int32_t assetOf(int64_t state,int32_t id) {
    if(!id || loaded.state!=state || loaded.previousDirector==id)return 0;
    if(!loaded.director)loaded.director=id;
    return loaded.director==id?loaded.asset:0;
}
// LiveDirector.asset.MainStage.ModelAsset.Pavement, as Android D88 identifies a stage.
bool readStageModel(char (&text)[64]) {
    void *asset=static_instance(director,&liveDirectorClass)?load<void *>(director,0x78):nullptr;
    void *stage=static_instance(asset,&assetVOClass)?load<void *>(asset,0x28):nullptr;
    void *path=static_instance(stage,&stageVOClass)?load<void *>(stage,0x18):nullptr;
    void *label=static_instance(path,&stagePathClass)?load<void *>(path,0x10):nullptr;
    return managed_string(label,text,sizeof(text));
}
std::string stageModel() {
    char text[64];
    return readStageModel(text)?text:"";
}

// Runs after the original LiveMemberManager.LateUpdate, where Android D88
// samples too: the timeline has already been evaluated for this frame.
void sample(void *manager) {
    frame={};
    if(region!=game_region || !runtime_ready || quarantined || !queueOnUnityThread())return;
    try {
        void *state=queueCurrentState(),*liveMv=state?load<void *>(state,0xb0):nullptr;
        if(!liveMv) { if(evaluator && evaluator->bound())evaluator->miss("StateObject.LiveMv");return; }
        sifac_cues::Scene scene;
        scene.live=load<int32_t>(liveMv,0x18);
        if(!evaluator) {
            if(!sifac_cues::Player::accepts(scene.live))return;
#if SIFAC_RENDER
            evaluator=new sifac_cues::Player(&effects);
#else
            evaluator=new sifac_cues::Player;
#endif
            evaluator->setLog(report,nullptr);
        }
        if(!sifac_cues::Player::accepts(scene.live)) { evaluator->update(scene,0);return; }
        if(!director || !observed_director_root || e.gchandle_get_target(observed_director_root)!=director || !alive(director)) {
            evaluator->miss("LiveDirector");return;
        }
        if(reference(m.member_manager,director)!=manager)return;
        scene.state=load<int64_t>(liveMv,0x10);
        scene.director=queueDirectorIdentity();
        scene.asset=assetOf(scene.state,scene.director);
        void *clock=reference(m.timeline,director);
        double seconds=0;
        if(!alive(clock) || !value(m.time_get,clock,&seconds)) { evaluator->miss("PlayableDirector.time");return; }
        frame={manager,seconds};
        evaluator->setOffline(active);
        // Now and then, never during an export: other runtime files count at once.
        const bool look=!active && ++samples%60==0;
        // An unidentified scene is reported once by update(); no file is looked up for it.
        if(scene.director && scene.state && scene.asset>0) {
            char stage[64];
            if(!readStageModel(stage)) { evaluator->miss("LiveDirector.asset");return; }
            const bool same=evaluator->scene()==scene;
            const bool changed=observedModel!=stage;
            if(changed) {
                observedModel=stage;
                ++modelRevision;
            }
            const bool refresh=look && same && stamp()!=folderStamp;
            if(!same || changed || refresh) {
                if(same)evaluator->clear(changed?"stage-model-changed":"runtime-changed");
                // An in-place change during capture must still be checked
                // against the export's original runtime, never a newer set.
                if(!active || !same) {
                    folderStamp=stamp();
                    evaluator->setFolder(folder());
                }
                evaluator->setStage(observedModel);
            }
        }
        if(evaluator->update(scene,seconds)==sifac_cues::Result::Rejected && look)missing();
    } catch(...) {
        if(evaluator)evaluator->miss("native call");
    }
}
// For the device check: what the loaded song is to the evaluator now. Reads only.
struct Report { int32_t live=0;bool song=false,bound=false;std::string stage,problem;size_t shown=0,all=0; };
Report describe() {
    Report r;
    void *state=queueCurrentState(),*liveMv=state?load<void *>(state,0xb0):nullptr;
    r.live=liveMv?load<int32_t>(liveMv,0x18):0;
    r.song=sifac_cues::Player::accepts(r.live);
    r.stage=stageModel();
    if(!evaluator)return r;
    r.bound=evaluator->bound();
    r.problem=evaluator->reason();
    r.all=evaluator->windows().size();
    for(size_t i=0;i<r.all;++i)r.shown+=evaluator->on(i);
    return r;
}
void sweep() {
    if(evaluator && evaluator->bound() && (!director || !alive(director)))evaluator->clear("director-gone");
}
void forget(const char *reason) { if(evaluator)evaluator->clear(reason); }
void exportStarted() { if(evaluator)evaluator->setOffline(true); }
void exportEnded(bool sceneKept) {
    if(!evaluator)return;
    if(!sceneKept)evaluator->clear("export-scene-lost");
    evaluator->setOffline(false);
}
}
