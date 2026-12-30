// Included inside the anonymous namespace of SIFASMVExportBindings.mm.
//
// A frame may be read back only after every camera that is active for it has
// rendered. Split-screen cuts keep up to four extra cameras; accepting the
// first callback would encode a frame with an older picture in the other views.
// The rules live in mv_capture_camera.h, shared with the Android exporter.
void fail(const char *message);
namespace frameCameras {
// Behaviour.get_isActiveAndEnabled and LiveSplitScreenEffect.mainCamera of the
// pinned image; both come from its metadata (generate_mv_static_bindings.py, region_pins.py).
constexpr uintptr_t activeAddress=kBehaviourActive;
constexpr uint8_t activeCode[]={SIFAS_BEHAVIOUR_ACTIVE_CODE};
constexpr size_t splitMainOffset=80;
constexpr double timeout=5.0;

SifasMvWindowGeometry geometry;
SifasMvFrameCameras seen;
void *splitMain;
double waited,lastPass;
bool checked,supported;
uint8_t splitMask;
bool mainActive;
bool lastCore;    // the last stage camera of this pass was a core camera, not the cut-in

bool behaviourActive(void *camera,uint8_t *out) {
    if(!static_instance(camera,m.behaviour_enabled.owner))return false;
    try { *out=native<uint8_t (*)(void *,const void *)>(activeAddress)(camera,nullptr);return true; }
    catch (...) { return false; }
}
void expect() { seen.reset();lastCore=false;waited=0;lastPass=now(); }
// Call once the targets of a new export exist.
void begin() {
    geometry={saved_width,saved_height,false};
    splitMain=nullptr;splitMask=0;mainActive=false;
    if(!checked) {
        checked=true;
        supported=std::memcmp(reinterpret_cast<const void *>(activeAddress+slide),activeCode,sizeof(activeCode))==0;
        if(!supported)NSLog(@"[SIFAS MP4] split camera check unavailable: this game build differs");
    }
    if(supported&&split_effect_snapshot) {
        splitMain=reference(m.core_camera,load<void *>(split_effect_snapshot,splitMainOffset));
        if(!sifas_mv_capture_camera_acknowledges(render_cameras,render_camera_count,splitMain)) {
            splitMain=nullptr;
            NSLog(@"[SIFAS MP4] split main camera is not one of the MV cameras; only the split cameras are checked");
        }
    }
    expect();
}
// The output targets keep their own size, so a new window size only means that
// the pending frame has to be rendered again. Returns false while there is no
// window to render to.
bool window(int32_t width,int32_t height) {
    const SifasMvWindowChange change=geometry.update(width,height);
    if(change!=SifasMvWindowChange::Stable&&!frame_ready)expect();
    return change!=SifasMvWindowChange::Unavailable;
}
void rendered(void *camera) {
    if(!sifas_mv_capture_camera_acknowledges(render_cameras,render_camera_count,camera))return;
    using Dimension=int32_t(*)(const void *);
    if(!geometry.accepts_render(reinterpret_cast<Dimension>(original.entry[WIDTH])(nullptr),
                                reinterpret_cast<Dimension>(original.entry[HEIGHT])(nullptr)))return;
    for(size_t i=0;i<SifasMvFrameCameras::split_count;i++) {
        if(!camera||camera!=split_camera_snapshot[i])continue;
        Result target=invoke(m.camera_target,camera);
        seen.acknowledge_split(i,target.ok?target.value:nullptr);
        return;
    }
    seen.acknowledge_stage(camera==splitMain);
    lastCore=sifas_mv_capture_camera_acknowledges(render_cameras,core_camera_count,camera);
}
bool activeCamerasRendered() {
    const void *targets[SifasMvFrameCameras::split_count]{};
    splitMask=0;mainActive=false;
    if(!supported||!split_effect_snapshot) {
        // Without the check any rendered stage or split camera counts.
        for(const void *target:seen.split_targets)if(target)return true;
        return seen.ready(0,false,nullptr);
    }
    for(size_t i=0;i<SifasMvFrameCameras::split_count;i++) {
        void *camera=split_camera_snapshot[i];uint8_t on=0,created=0;
        if(!behaviourActive(camera,&on)){fail("Could not check which MV split cameras are active");return false;}
        if(!on)continue;
        splitMask|=static_cast<uint8_t>(1u<<i);
        Result target=invoke(m.camera_target,camera);
        if(target.ok&&target.value&&value(m.rt_created,target.value,&created)&&created)targets[i]=target.value;
    }
    if(splitMask&&splitMain) {
        uint8_t on=0;
        if(!behaviourActive(splitMain,&on)){fail("Could not check whether the main MV camera is active");return false;}
        mainActive=on!=0;
    }
    return seen.ready(splitMask,mainActive,targets);
}
// Once per native frame while a frame is awaited. Fails the export when the
// cameras stay silent; time in which the app did not run is not counted.
bool ready() {
    if(activeCamerasRendered())return true;
    if(!active)return false;
    const double time=now();
    waited+=std::fmin(std::fmax(time-lastPass,0),1.0);lastPass=time;
    // A callback of an earlier pass cannot stand in for a missing camera.
    seen.reset();lastCore=false;
    if(waited<timeout)return false;
    char reason[160];
    snprintf(reason,sizeof(reason),"Not all active MV cameras rendered frame %llu (split mask 0x%x, main required %d)",
        static_cast<unsigned long long>(pending_frame),static_cast<unsigned>(splitMask),mainActive?1:0);
    fail(reason);
    return false;
}
// The frame is the picture of one core camera, as the SIFAC camera effects need
// it (D88 SifasMvFrameCameras::core_output): a cut-in replaces the whole image and
// split views are parts of it.
bool coreOutput() { return lastCore&&!splitMask; }
// Composes the frame. During a full split no camera clears the offscreen target,
// so its old depth would hide the split pictures; the colour has to stay.
bool renderOverlay() {
    const bool fullSplit=splitMask&&!mainActive;
    int32_t depthOnly=3,keep=4;
    void *depth[]={&depthOnly},*restore[]={&keep};
    if(fullSplit&&!invoke_void(m.camera_clear_set,overlay_camera,depth))return false;
    const bool ok=invoke_void(m.camera_render,overlay_camera);
    if(!active)return false;
    return (!fullSplit||invoke_void(m.camera_clear_set,overlay_camera,restore))&&ok;
}
}
