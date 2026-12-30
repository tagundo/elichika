// Included inside the anonymous namespace of SIFASMVExportBindings.mm.
//
// When the app becomes inactive (another app, Control Center, a call) the game
// pauses a playing MV and opens its menu, and the export could not go on after
// the return. LiveMvManager ignores the app, touch and back events while its
// menu is open, so an export holds that state and puts the real one back. An
// MV that is exported while paused by its menu already runs in this state.
namespace appPause {
// Offsets and types of the pinned image, from its metadata; the same offsets in both games:
// LiveMvScene.mvCoreScene, LiveMvCoreScene.liveMvManager, LiveMvManager.state.
constexpr StaticClass coreClass={"LLAS.Scene.Live.Mv.LiveMvCoreScene",kTypeLiveMvCoreScene,false};
constexpr StaticClass managerClass={"LLAS.Scene.Live.Mv.LiveMvManager",kTypeLiveMvManager,false};
constexpr size_t coreOffset=80,managerOffset=32,stateOffset=32;
constexpr int32_t playing=1,paused=2,menuOpen=3;

void *manager;
uint32_t managerRoot;
int32_t saved;

void hold() {
    void *core=load<void *>(mv_scene,coreOffset);
    if(!alive(core)||!static_instance(core,&coreClass))return;
    void *found=load<void *>(core,managerOffset);
    if(!alive(found)||!static_instance(found,&managerClass))return;
    saved=load<int32_t>(found,stateOffset);
    if(saved!=playing&&saved!=paused)return;
    managerRoot=root(found);
    if(!managerRoot)return;
    manager=found;
    put<int32_t>(manager,stateOffset,menuOpen);
}
void restore() {
    if(manager&&managerRoot&&e.gchandle_get_target(managerRoot)==manager&&alive(manager)&&
        load<int32_t>(manager,stateOffset)==menuOpen)put<int32_t>(manager,stateOffset,saved);
    release(&managerRoot);manager=nullptr;
}
}
