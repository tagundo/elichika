// Per-effect setting for Best MP4. ApplyCameraMSAALevel would also change
// the window. Ask the existing split effect to build its own targets.
namespace splitMSAA {
struct Api {
    Field level,corrector;
    Method updateAspect,limit,visible,rebuild;
    bool ready;
    bool bind() {
        if(ready)return true;
        auto effect=klass("LLAS.Scene.Live.Components","LiveSplitScreenEffect");
        auto aspect=klass("LLAS.Scene.Live.Components","CameraAspectCorrector");
        auto manager=klass("LLAS.Scene.Live.Components","LiveCoreCameraManager");
        return ready=
            field(&level,effect,"aaLevel","LLAS.Utils.MSAAUtility/MSAALevel",4) &&
            field(&corrector,effect,"overlayCameraAspectCorrector","LLAS.Scene.Live.Components.CameraAspectCorrector",8) &&
            method(&updateAspect,aspect,"UpdateCorrection",false,"System.Void",0) &&
            method(&limit,effect,"UpdateMaxRenderTextureSize",false,"System.Void",0) &&
            method(&visible,manager,"get_IsSplitScreenEnabled",false,"System.Boolean",0) &&
            method(&rebuild,effect,"UpdateRenderTextures",false,"System.Void",0);
    }
} api;

bool owns(void *manager,void *effect) {
    if(!alive(manager) || !field_object(manager,f.camera_split) ||
       load<void *>(manager,f.camera_split.offset)!=effect || !alive(effect) ||
       !field_object(effect,api.level))return false;
    auto cameras=load<void *>(effect,f.split_cameras.offset);
    if(length(cameras,4)!=4)return false;
    for(unsigned i=0;i<4;++i) {
        auto camera=element(cameras,i);
        if(!alive(camera))return false;
        for(unsigned j=0;j<i;++j)if(camera==element(cameras,j))return false;
    }
    return true;
}
bool refresh(void *manager,void *effect) {
    if(!owns(manager,effect))return false;
    auto aspect=load<void *>(effect,api.corrector.offset);
    if(aspect && (!alive(aspect) || !invoke_void(api.updateAspect,aspect)))return false;
    // The game may turn on the four panels later in the song. Calculate
    // their size now, but never create visible panels when they are off.
    uint8_t visible=0;
    return invoke_void(api.limit,effect) && value(api.visible,manager,&visible) &&
           (!visible || invoke_void(api.rebuild,effect));
}
bool Session::start(void *manager,void *effect,uint32_t requested) {
    if(owner)return false;
    if(requested!=2 || !effect || !usable() || !api.bind() || !owns(manager,effect))return true;
    const auto current=load<int32_t>(effect,api.level.offset);
    if(current!=1)return true; // Preserve stronger game settings and unknown values.
    auto aspect=load<void *>(effect,api.corrector.offset);
    if(aspect && !alive(aspect))return true;
    owner=effect;
    saved=current;
    const int32_t level=2;
    memcpy(static_cast<char *>(effect)+api.level.offset,&level,sizeof(level));
    return refresh(manager,effect) && valid();
}
bool Session::valid() const {
    return !owner || (alive(owner) && load<int32_t>(owner,api.level.offset)==2);
}
bool Session::restore(void *retained) {
    if(!owner)return true;
    void *effect=owner;
    owner=nullptr;
    // Restore only our own scalar and only on the exact retained instance.
    // Never put an old value into a replacement scene or clobber a game write.
    if(retained!=effect || !alive(effect))return false;
    const auto current=load<int32_t>(effect,api.level.offset);
    if(current==saved)return true;
    if(current!=2)return false;
    memcpy(static_cast<char *>(effect)+api.level.offset,&saved,sizeof(saved));
    return true;
}
} // namespace splitMSAA
