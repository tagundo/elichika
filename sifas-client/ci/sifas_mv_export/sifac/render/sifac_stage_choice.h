// Local substitutions for manual 3D playback and saved MP4 selections. Server assignments are read-only.
namespace stageChoice {
struct Api {
    Field id,model,pavement,pack,head,size,asset;
    Method stage,file,path,enabled,enable,current;
    bool ready;
    bool bind() {
        if(ready)return true;
        auto row=klass("LLAS.DM.Dbapi","LiveStageMaster/Row");
        auto data=klass("DotUnder","AssetMasterData/Data");
        auto cache=klass("LLAS.DM.Dbapi","Cache");
        const char *number[]={"System.Int32"};
        const char *strings[]={"System.String","System.String"};
        const char *name[]={"System.String"};
        return ready=
            method(&stage,klass("LLAS.DM.Dbapi","LiveStageMaster"),"Get",true,"LLAS.DM.Dbapi.LiveStageMaster/Row",1,number) &&
            field(&id,row,"<Id>k__BackingField","System.Int32",4) &&
            field(&model,row,"<StageModelAssetPath>k__BackingField","LLAS.DM.ValueObject.StageModelPathVO",8) &&
            field(&pavement,klass("LLAS.DM.ValueObject","StageModelPathVO"),"<Pavement>k__BackingField","System.String",8) &&
            method(&file,klass("DotUnder","AssetMasterData"),"Get",true,"DotUnder.AssetMasterData/Data",2,strings) &&
            field(&pack,data,"<PackName>k__BackingField","System.String",8) &&
            field(&head,data,"<Head>k__BackingField","System.Int32",4) &&
            field(&size,data,"<Size>k__BackingField","System.Int32",4) &&
            method(&path,klass("LLAS.AssetLoader","PackageManager"),"GetPackPath",true,"System.String",1,name) &&
            method(&enabled,cache,"get_EnableShortLifeCache",true,"System.Boolean",0) &&
            method(&enable,cache,"UseShortLifeCache",true,"System.Void",0) &&
            method(&current,klass("LLAS.DM","LiveMvDM"),"GetMvMaster",true,"LLAS.DM.Dbapi.LiveMvMaster/Row",0) &&
            field(&asset,klass("LLAS.DM.Dbapi","LiveMvMaster/Row"),"<Live3dAssetMasterId>k__BackingField","System.Int32",4);
    }
} api;

// Match the two song groups supported by the installer. An unrecognised
// song or an unrelated master override never inherits another song's list.
constexpr int base=1900000000;
bool compatible(int live,int n) {
    switch(live) {
        case 93150:case 93160:case 93170:case 93190:case 93200:
        case 93220:case 93230:case 93240:case 93250:case 93280:
        case 93290:case 93330:case 93340:case 93360:case 93380:
        case 93390:case 93400:case 93410:case 93450:case 93470:
        case 93480:case 93490:case 93500:case 93510:case 93520:
        case 93530:case 93540:case 93550:case 93560:case 93570:
        case 93580:case 93590:case 93600:case 93620:case 93630:
        case 93640:case 93680:case 93690:case 93700:case 93720:
            return n>=1 && n<=19 && n!=10;
        case 94210:case 94220:case 94230:case 94240:case 94300:
        case 94310:case 94320:case 94340:case 94370:case 94380:
        case 94430:case 94460:case 94470:case 94480:case 94490:
        case 94500:case 94510:case 94520:case 94530:case 94540:
        case 94550:case 94900:case 94910:case 94930:case 94940:
            return n>=101 && n<=112;
        default:return false;
    }
}
bool pathText(void *path,char (&out)[4096]) {
    if(!path)return false;
    const auto length=e.string_length(path);
    const auto *chars=e.string_chars(path);
    if(!chars || length<2 || length>1023 || chars[0]!='/')return false;
    // A Mac home directory may include non-ASCII characters.
    size_t at=0;
    for(int i=0;i<length;i++) {
        unsigned c=chars[i];
        if(!c)return false;
        if(c>=0xd800 && c<0xe000) {
            if(c>=0xdc00 || ++i==length || chars[i]<0xdc00 || chars[i]>=0xe000)return false;
            c=0x10000+((c-0xd800)<<10)+(chars[i]-0xdc00);
        }
        if(c<128){out[at++]=char(c);continue;}
        if(c<2048)out[at++]=char(0xc0|(c>>6));
        else {
            if(c<65536)out[at++]=char(0xe0|(c>>12));
            else {out[at++]=char(0xf0|(c>>18));out[at++]=char(0x80|((c>>12)&63));}
            out[at++]=char(0x80|((c>>6)&63));
        }
        out[at++]=char(0x80|(c&63));
    }
    out[at]=0;
    return true;
}
bool present(void *path,int32_t start,int32_t bytes) {
    char out[4096];
    if(!pathText(path,out))return false;
    struct stat info{};
    return !::stat(out,&info) && S_ISREG(info.st_mode) && info.st_size>=int64_t(start)+bytes;
}
bool installed(int live,int n,bool requireFile=true) {
    if(!compatible(live,n) || !api.bind())return false;
    int32_t id=base+n;
    void *args[]={&id};
    void *row=reference(api.stage,nullptr,args);
    if(!field_object(row,api.id) || load<int32_t>(row,api.id.offset)!=id)return false;
    void *key=queue::field_ref(queue::field_ref(row,api.model),api.pavement);
    char prefix[24],model[256];
    snprintf(prefix,sizeof(prefix),"sfbody_st%03d_",n);
    if(!managed_string(key,model,sizeof(model)) || strncmp(model,prefix,strlen(prefix)))return false;
    void *find[]={e.string_new("stage"),key};
    void *record=find[0]?reference(api.file,nullptr,find):nullptr;
    void *pack[]={queue::field_ref(record,api.pack)};
    if(!pack[0])return false;
    int32_t start=load<int32_t>(record,api.head.offset),bytes=load<int32_t>(record,api.size.offset);
    if(start<0 || bytes<=0)return false;
    void *path=reference(api.path,nullptr,pack);
    if(!path)return false;
    return !requireFile || present(path,start,bytes);
}

// Device-local, per edition, song and slot. Store only a model number. A synced
// stage list, server URL, game account or queue never supplies this choice.
// Suffixes are the asset columns: outdoor 1, hall 2 and special 3.
// v1 keys have no slot information and are left untouched.
constexpr int slotSuffix(int slot) {
    return slot==1000801?1:slot==1000702?2:slot==1000601?3:0;
}
// A picker ID only identifies a slot. Use the model the director actually
// loaded, including one-shot choices, instead of reading current preferences.
bool queueSong(int live) { return compatible(live,1) || compatible(live,101); }
int queueModel(int live,int slot,const char *model) {
    if(!slotSuffix(slot) || !model || strncmp(model,"sfbody_st",9) ||
       strspn(model+9,"0123456789")!=3 || model[12]!='_' || !model[13])return 0;
    const int n=(model[9]-'0')*100+(model[10]-'0')*10+(model[11]-'0');
    return compatible(live,n)?n:0;
}
#if defined(SIFAC_RENDER_HOST_TEST)
int testPreferences[2000][3]{};
int readStage(int live,int suffix) {return testPreferences[live-93000][suffix-1];}
void writeStage(int live,int suffix,int n) {testPreferences[live-93000][suffix-1]=n;}
#else
NSString *stageKey(int live,int suffix) {
    return [NSString stringWithFormat:@"SIFASMV.stage.v2.%u.%d.%d",unsigned(game_region),live,suffix];
}
int readStage(int live,int suffix) {
    id value=[NSUserDefaults.standardUserDefaults objectForKey:stageKey(live,suffix)];
    if(![value isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)value)==CFBooleanGetTypeID())return 0;
    const NSInteger n=[value integerValue];
    return n>=1 && n<=112 && [value isEqualToNumber:@(n)] ? int(n) : 0;
}
void writeStage(int live,int suffix,int n) {
    if(n)[NSUserDefaults.standardUserDefaults setInteger:n forKey:stageKey(live,suffix)];
    else [NSUserDefaults.standardUserDefaults removeObjectForKey:stageKey(live,suffix)];
}
#endif
int remembered(int live,int suffix) {
    if(live<=93000 || live>=95000 || suffix<1 || suffix>3)return 0;
    const int n=readStage(live,suffix);
    return compatible(live,n)?n:0;
}
static int lastArtworkAsset=0;
bool remember(int live,int suffix,int n) {
    if(suffix<1 || suffix>3)return false;
    if((!compatible(live,1) && !compatible(live,101)) || (n && !installed(live,n,false)))return false;
    writeStage(live,suffix,n);lastArtworkAsset=0;
    return remembered(live,suffix)==n;
}

// The song list polls frequently. Avoid querying Unity or the filesystem on
// every poll. A real play always revalidates the files independently.
int artwork(int asset,int original) {
    const int live=asset/100;
    const int suffix=asset%100;
    if(suffix<1 || suffix>3 || original<=base || original>base+112 || !compatible(live,original-base))return original;
    static int lastNumber=0;
    static double until=0;
    double time=now();
    if(asset!=lastArtworkAsset || time>=until || time<until-1.) {
        lastArtworkAsset=asset;until=time+1.;
        int n=remembered(live,suffix);
        lastNumber=n && installed(live,n)?n:0;
    }
    return lastNumber?base+lastNumber:original;
}

struct Request {
    int live,slot,deck,screen,suffix,original,chosen;
    double expiry;
    bool matches(int song,int row,int tab,double time) const {
        return live && live==song && slot==row && deck==tab && time<expiry && time>=expiry-120;
    }
} pending{};
// One explicit choice wins for one manual playback only. An expired pick
// never disables a saved preference. Re-read the current server slot even
// when replaying the same song: it may have changed between launches.
Request manual(Request once,int live,int slot,int deck,int suffix,double time) {
    if(!suffix || suffix!=slotSuffix(slot) || (deck!=1 && deck!=2))return {};
    if(once.matches(live,slot,deck,time) && once.suffix==suffix)return once;
    const int n=remembered(live,suffix);
    if(!n || !stage_preview::api.bind())return {};
    const int original=stage_preview::deckModel(live,suffix);
    if(!compatible(live,original) || original==n)return {};
    return {live,slot,deck,0,suffix,original,n,time+120};
}
struct Override {
    diffusion::Retained row;
    int32_t id,before,after;
    bool matches(void *object,int32_t expected) const {
        auto &a=stage_preview::api;
        return field_object(object,a.assetId) && load<int32_t>(object,a.assetId.offset)==id &&
               field_object(object,a.stage) && load<int32_t>(object,a.stage.offset)==expected;
    }
    void write(void *object,int32_t number) {
        memcpy(static_cast<char *>(object)+stage_preview::api.stage.offset,&number,sizeof(number));
    }
    void restore() {
        if(!row.handle)return;
        void *object=row.get();
        if(matches(object,after))write(object,before);
        row.reset();
    }
    bool apply(Request pick,int song,int slot,int deck,double time) {
        restore();
        if(!pick.matches(song,slot,deck,time) || pick.suffix<1 || pick.suffix>3 ||
           !compatible(song,pick.original) || pick.chosen==pick.original ||
           !installed(song,pick.chosen))return false;
        uint8_t on=0;
        if(!value(api.enabled,nullptr,&on) || (!on && (!invoke_void(api.enable,nullptr) ||
           !value(api.enabled,nullptr,&on) || !on)))return false;
        void *mv=reference(api.current,nullptr);
        id=song*100+pick.suffix;
        if(!field_object(mv,api.asset) || load<int32_t>(mv,api.asset.offset)!=id)return false;
        before=base+pick.original;
        after=base+pick.chosen;
        void *args[]={&id};
        auto &get=stage_preview::api.fetch;
        void *object=reference(get,nullptr,args);
        if(!matches(object,before) || !row.retain(object))return false;
        // Prove cache identity before touching the row and again after the
        // write. Restore only our own value, even if the game drops the cache.
        if(reference(get,nullptr,args)==object && matches(object,before)) {
            write(object,after);
            if(reference(get,nullptr,args)==object && matches(object,after))return true;
        }
        restore();
        return false;
    }
} temporary{};

// Never write a preference from an export. Re-resolve the slot for each
// scene, since even two adjacent entries can use the same slot differently.
int currentSlotModel(int live,int slot) {
    const int suffix=slotSuffix(slot);
    if(!suffix || !queueSong(live) || !stage_preview::api.bind())return 0;
    const int n=stage_preview::deckModel(live,suffix);
    return compatible(live,n)?n:0;
}
bool applyQueued(int live,int slot,int deck,int chosen,double time) {
    if(!compatible(live,chosen) || (deck!=1 && deck!=2))return false;
    const int original=currentSlotModel(live,slot);
    if(!original)return false;
    if(chosen==original)return installed(live,chosen);
    return temporary.apply({live,slot,deck,0,slotSuffix(slot),original,chosen,time+120},
                           live,slot,deck,time);
}
}

#if !defined(SIFAC_RENDER_HOST_TEST)

// Only on the Unity thread. The stock footer checks movie downloads, and
// ClickedPlayButton fetches the cast, not the selected 3D stage or timeline.
namespace mv_download {
enum Missing { Ready=0, Music=1, Motion=2, Stage=4, Unknown=8 };
struct Access {
    void *picker=nullptr;
    Method packs{},enumerate{},advance{},dispose{},menu{},asset{},stage{},file{},path{},shown{},show{},footer{};
    Field selection{},chosen{},play{},song{},movie{},flat{},slot{},locked{},current{},name{},size{},
          assetId{},stageId{},model{},pavement{},pack{},head{},bytes{};
    bool bind(){
        picker=klass("LLAS.Scene.LiveMvDeckSelect","LiveMvDeckSelectRoot");
        auto data=klass("LLAS.DM","LiveMvDeckSelectDM/LiveMvDeckSelectVO");
        auto option=klass("LLAS.DM","LiveMvDeckSelectDM/SelectableStageVO");
        auto files=klass("DotUnder","AssetMasterData");
        auto iter=klass("DotUnder","AssetMasterData/<GetPackNameFileSizesWithMetapack>d__11");
        auto entry=klass("DotUnder","AssetMasterData/PackNameFileSizeWithMetapack");
        auto row=klass("DotUnder","AssetMasterData/Data");
        auto gameObject=klass("UnityEngine","GameObject");
        const char *ints[]={"System.Int32","System.Int32"};
        const char *strings[]={"System.String","System.String"};
        const char *flag[]={"System.Boolean"};
        return field(&selection,picker,"liveMvDeckSelectVO","LLAS.DM.LiveMvDeckSelectDM/LiveMvDeckSelectVO",8) &&
            field(&chosen,picker,"selectedStage","LLAS.DM.LiveMvDeckSelectDM/SelectableStageVO",8) &&
            field(&play,picker,"playButton","LLAS.Components.UI.ProductButton",8) &&
            field(&song,data,"<LiveMasterId>k__BackingField","System.Int32",4) &&
            field(&movie,data,"<IsMovieLive>k__BackingField","System.Boolean",1) &&
            field(&flat,data,"<Is2dOnly>k__BackingField","System.Boolean",1) &&
            field(&slot,option,"<StageId>k__BackingField","System.Int32",4) &&
            field(&locked,option,"<IsLocked>k__BackingField","System.Boolean",1) &&
            method(&menu,klass("LLAS.DM.Dbapi","LiveMvMaster"),"Get",true,"LLAS.DM.Dbapi.LiveMvMaster/Row",2,ints) &&
            field(&assetId,klass("LLAS.DM.Dbapi","LiveMvMaster/Row"),"<Live3dAssetMasterId>k__BackingField","System.Int32",4) &&
            method(&asset,klass("LLAS.DM.Dbapi","Live3dAssetMaster"),"Get",true,"LLAS.DM.Dbapi.Live3dAssetMaster/Row",1,ints) &&
            field(&stageId,klass("LLAS.DM.Dbapi","Live3dAssetMaster/Row"),"<LiveStageMasterId>k__BackingField","System.Int32",4) &&
            method(&stage,klass("LLAS.DM.Dbapi","LiveStageMaster"),"Get",true,"LLAS.DM.Dbapi.LiveStageMaster/Row",1,ints) &&
            field(&model,klass("LLAS.DM.Dbapi","LiveStageMaster/Row"),"<StageModelAssetPath>k__BackingField","LLAS.DM.ValueObject.StageModelPathVO",8) &&
            field(&pavement,klass("LLAS.DM.ValueObject","StageModelPathVO"),"<Pavement>k__BackingField","System.String",8) &&
            method(&file,files,"Get",true,"DotUnder.AssetMasterData/Data",2,strings) &&
            field(&pack,row,"<PackName>k__BackingField","System.String",8) &&
            field(&head,row,"<Head>k__BackingField","System.Int32",4) &&
            field(&bytes,row,"<Size>k__BackingField","System.Int32",4) &&
            method(&path,klass("LLAS.AssetLoader","PackageManager"),"GetPackPath",true,"System.String",1,strings) &&
            method(&packs,files,"GetPackNameFileSizesWithMetapack",true,"System.Collections.Generic.IEnumerable`1<DotUnder.AssetMasterData/PackNameFileSizeWithMetapack>",1,strings) &&
            method(&enumerate,iter,"System.Collections.IEnumerable.GetEnumerator",false,"System.Collections.IEnumerator",0) &&
            method(&advance,iter,"MoveNext",false,"System.Boolean",0) &&
            method(&dispose,iter,"System.IDisposable.Dispose",false,"System.Void",0) &&
            field(&current,iter,"<>2__current","DotUnder.AssetMasterData/PackNameFileSizeWithMetapack",8) &&
            field(&name,entry,"<PackName>k__BackingField","System.String",8) &&
            field(&size,entry,"<FileSize>k__BackingField","System.Int32",4) &&
            method(&shown,gameObject,"get_activeSelf",false,"System.Boolean",0) &&
            method(&show,gameObject,"SetActive",false,"System.Void",1,flag) &&
            method(&footer,picker,"OnApplyFooterButton",false,"System.Void",0);
    }
} access;
// Match ASLocalStorage.LiveSettingQualityMode. An explicit Low3d (40),
// 2D or any other saved choice always outranks this first-run default.
static void initialQuality(){
    static bool done=false;
    static double next=0;
    if(done || now()<next)return;
    next=now()+3.;
    Method has{},putInt{},save{};
    auto store=klass("DotUnder","LocalStorage");
    const char *types[]={"System.String","System.Int32"};
    if(!e.string_new || !method(&has,store,"HasKey",true,"System.Boolean",1,types) ||
       !method(&putInt,store,"SetInt",true,"System.Void",2,types) ||
       !method(&save,store,"Save",true,"System.Void",0))return;
    int32_t max3d=10;
    void *args[]={e.string_new("LiveSettingQualityMode"),&max3d};
    uint8_t present=0;
    if(!args[0] || !value(has,nullptr,&present,args))return;
    if(!present){
        if(!invoke_void(putInt,nullptr,args))return;
        invoke_void(save,nullptr);
    }
    done=true;
}

static bool bound(){
    static bool ready=false;
    static double retry=0;
    if(!ready && now()>=retry){
        retry=now()+5.;
        ready=access.bind();
        if(!ready)__android_log_print(ANDROID_LOG_WARN,"SIFAS-MV","MV download check: game bindings unavailable");
    }
    return ready;
}

// Resolve through the game's active region and storage policy. A catalog
// entry, a server cache hit or a partial download is not a playable pack.
static bool local(void *name,int32_t start,int32_t size){
    if(!name || start<0 || size<=0)return false;
    void *args[]={name};
    void *place=reference(access.path,nullptr,args);
    if(!place)return false;
    return stageChoice::present(place,start,size);
}
static const char *packServer(){
    #if defined(SIFAS_STANDALONE) && !defined(ELICHIKA_UNIFIED_MV_EXPORT)
    NSString *base=[[NSUserDefaults.standardUserDefaults stringForKey:@"ServerEndpoint"]
        stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if(base.length)return base.UTF8String;
    #endif
    return "http://127.0.0.1:8080";
}
static mv_packs::Service downloadService;
// Only collect requests while inspecting a visible, unlocked formation.
static void collect(mv_packs::Batch *batch,void *name,int32_t bytes,bool audio){
    if(!batch||!name)return;
    char file[257],path[4096];
    void *args[]={name};
    void *place=reference(access.path,nullptr,args);
    if(managed_string(name,file,sizeof file)&&stageChoice::pathText(place,path))
        batch->add(file,path,bytes,audio);
}
static int package(const char *group,int32_t id,int reason,mv_packs::Batch *batch){
    char key[48];snprintf(key,sizeof(key),"%s:%d",group,id);
    void *args[]={e.string_new(key)};
    void *seq=args[0]?reference(access.packs,nullptr,args):nullptr;
    void *it=seq?reference(access.enumerate,seq):nullptr;
    if(!it || !field_object(it,access.current))return Unknown;
    struct Cursor {
        void *it;
        ~Cursor(){invoke_void(access.dispose,it);}
    } cursor{it};
    int missing=Ready;
    for(int count=0;count<=512;++count){
        uint8_t more=0;
        if(!value(access.advance,it,&more))return Unknown;
        if(!more)return count?missing:reason;
        void *row=queue::field_ref(it,access.current);
        if(!field_object(row,access.size))return Unknown;
        void *name=queue::field_ref(row,access.name);
        int bytes=load<int32_t>(row,access.size.offset);
        if(!local(name,0,bytes)){
            if(!batch)return reason;
            collect(batch,name,bytes,reason==Music);
            missing=reason;
        }
    }
    return Unknown;
}
static int check(int32_t live,int32_t slot,int32_t overrideId,mv_packs::Batch *batch=nullptr){
    void *keys[]={&live,&slot};
    void *menu=reference(access.menu,nullptr,keys);
    if(!field_object(menu,access.assetId))return Motion;
    int32_t id=load<int32_t>(menu,access.assetId.offset);
    void *args[]={&id};
    void *asset=id>0?reference(access.asset,nullptr,args):nullptr;
    if(!field_object(asset,access.stageId))return Motion;
    int32_t model=load<int32_t>(asset,access.stageId.offset);
    if(overrideId && model>1900000000 && model<=1900000112)model=overrideId;
    int result=package("music",live,Music,batch);
    result|=package("live",id,Motion,batch);
    // SIFAC assigns each stage its own live:1900... package. It need not
    // occur in live:<3D asset id>, even when all three song slots are present.
    void *which[]={&model};
    void *row=reference(access.stage,nullptr,which);
    void *key=queue::field_ref(queue::field_ref(row,access.model),access.pavement);
    void *look[]={e.string_new("stage"),key};
    void *record=key && look[0]?reference(access.file,nullptr,look):nullptr;
    if(!field_object(record,access.bytes) || !local(queue::field_ref(record,access.pack),
       load<int32_t>(record,access.head.offset),load<int32_t>(record,access.bytes.offset))){
        result|=Stage;
        // Original stages share live:<asset> packs, sometimes with other
        // files. Never use a stage slice length as a whole-pack size.
        if(batch&&model>1900000000&&model<=1900000112)
            package("live",model,Stage,batch);
    }
    return result;
}

// The Unity deck stays active behind costume, member and other popups.
// Query on the Unity thread, including when handling a queued UIKit tap.
static bool popupCovered(){
    static Method instance{},open{};
    static bool ready=false;
    if(!ready){
        auto popups=klass("LLAS","PopupManager");
        ready=method(&instance,popups,"get_Instance",true,"LLAS.PopupManager",0) &&
              method(&open,popups,"IsOpen",false,"System.Boolean",0);
        if(!ready)return true;
    }
    auto manager=reference(instance,nullptr);
    uint8_t shown=1;
    return !manager || !value(open,manager,&shown) || shown;
}

// Visibility changes must bypass the periodic UIKit layout refresh. Hide
// only the overlay, preserving the backdrop and the download guard.
struct FormationOverlay {
    int stage=0,missing=0;
    double refresh=0;
    bool update(int background,int warning,double time){
        if((background || warning) && popupCovered())background=warning=0;
        if(stage==background && missing==warning && ((!stage && !missing) || time<refresh))return false;
        stage=background;missing=warning;refresh=time+.25;
        return true;
    }
};

struct Screen {
    diffusion::Retained owner;
    int live=0,slot=0,choice=0,missing=0,background=0;
    bool hidden=false;
    double next=0;
    void clear(){
        if(hidden && alive(owner.get()))invoke_void(access.footer,owner.get());
        downloadService.reset();
        hidden=false;next=0;live=slot=choice=missing=background=0;owner.reset();
    }
    void update(void *view,int song,int selected,int model){
        if(view!=owner.get()){
            clear();
            if(!owner.retain(view))return;
        }
        if(live!=song || slot!=selected || choice!=model || now()>=next){
            if(live!=song||slot!=selected||choice!=model)downloadService.reset();
            live=song;slot=selected;choice=model;
            auto &pending=downloadService.pending;
            pending.reset();
            missing=check(song,selected,model,&pending);
            if(missing&&!(missing&Unknown))
                missing|=downloadService.update(now(),packServer());
            else if(!missing&&downloadService.attempts)downloadService.reset();
            int n=model?model-stageChoice::base:stage_preview::deckModel(song,stageChoice::slotSuffix(selected));
            background=stageChoice::compatible(song,n)?stageChoice::base+n:0;
            next=now()+1.;
        }
        // Restore only a footer we changed. Ask the game for the correct
        // button; do not force-enable Play over its own download/lock state.
        if(!missing){
            if(hidden && invoke_void(access.footer,view))hidden=false;
            return;
        }
        void *button=queue::field_ref(view,access.play);
        void *go=alive(button)?reference(m.component_gameobject,button):nullptr;
        uint8_t on=0,off=0;
        void *args[]={&off};
        if(alive(go) && value(access.shown,go,&on) && on && invoke_void(access.show,go,args))hidden=true;
    }
} state;
static void poll(){
    initialQuality();
    static double nextScene=0;
    if(!state.owner.get() && now()<nextScene)return;
    nextScene=now()+.10;
    auto &preview=stage_preview::api;
    void *manager=stage_preview::manager.get();
    int32_t scene=0;uint8_t moving=1;
    uint8_t initialized=0;
    if(!alive(manager) || !value(preview.initialized,manager,&initialized) || !initialized || !value(preview.scene,manager,&scene) || scene!=0x22 ||
       !value(preview.transition,manager,&moving) || moving || !bound()){
        if(state.owner.get())state.clear();
        return;
    }
    void *view=state.owner.get();
    if(!stage_preview::in_menu(view))view=queue::unique_object(access.picker);
    if(!view){state.clear();return;}
    void *vo=queue::field_ref(view,access.selection),*selected=queue::field_ref(view,access.chosen);
    if(!stage_preview::in_menu(view) || !field_object(vo,access.song) || !field_object(selected,access.slot) ||
       load<uint8_t>(vo,access.movie.offset) || load<uint8_t>(vo,access.flat.offset) ||
       load<uint8_t>(selected,access.locked.offset)){state.clear();return;}
    const int live=load<int32_t>(vo,access.song.offset),slot=load<int32_t>(selected,access.slot.offset);
    if(live<=0 || slot<=0){state.clear();return;}
    const int suffix=stageChoice::slotSuffix(slot);
    int model=0;
    if(suffix && live>93000 && live<95000){
        void *tabs=load<void *>(view,0x20);
        void *tab=tabs?native<void *(*)(void *,const void *)>(kQueueGetTab)(tabs,nullptr):nullptr;
        int deck=tab?queueNullableValue(load<uint64_t>(tab,0x14)):0;
        const auto &once=stageChoice::pending;
        int n=once.matches(live,slot,deck,now()) && once.suffix==suffix?once.chosen:stageChoice::remembered(live,suffix);
        if(stageChoice::compatible(live,n))model=stageChoice::base+n;
    }
    state.update(view,live,slot,model);
}
} // namespace mv_download
#endif

#if !defined(SIFAC_RENDER_HOST_TEST)
namespace mv_download {
// The background scene outlives the picker. Never change its source texture
// or another RawImage, and leave a newer Unity assignment alone on exit.
struct Background {
    diffusion::Retained scene,image,original,preview;
    void *type=nullptr;
    Field container{},stock{};
    Method children{};
    int showing=0;
    double next=0;
    bool bind(){
        if(children.info)return true;
        type=klass("LLAS.Scene.EntryPoint","BackgroundScene");
        const char *args[]={"System.Type","System.Boolean"};
        return field(&container,type,"backgroundObject","UnityEngine.GameObject",8) &&
            field(&stock,type,"backgroundTexture","UnityEngine.Texture2D",8) &&
            method(&children,klass("UnityEngine","GameObject"),"GetComponentsInChildren",false,"UnityEngine.Component[]",2,args);
    }
    void clear(){
        auto &api=stage_preview::api;
        if(alive(image.get()) && preview.get() && reference(api.get,image.get())==preview.get()){
            void *args[]={alive(original.get())?original.get():nullptr};
            invoke_void(api.set,image.get(),args);
        }
        original.reset();image.reset();scene.reset();diffusion::destroy(preview);showing=0;
    }
    bool decode(const mvcontact::Preview &entry){
        diffusion::Retained bytes;
        const auto *png=reinterpret_cast<const unsigned char*>(mv_contact_data)+entry.offset;
        if(!handfan_gl::array(bytes,"System","Byte",entry.size,1,png))return false;
        int n=2,fmt=4;uint8_t no=0,yes=1,ok=0;
        void *ctor[]={&n,&n,&fmt,&no};
        bool loaded=handfan_gl::make(preview,m.texture_constructor,ctor);
        void *args[]={preview.get(),bytes.get(),&yes};
        loaded=loaded&&value(stage_preview::api.decode,nullptr,&ok,args)&&ok;
        bytes.reset();
        if(!loaded)diffusion::destroy(preview);
        return loaded;
    }
    void update(int id){
        if(!id){if(showing || scene.get())clear();return;}
        if(showing && showing!=id){clear();next=0;}
        if(now()<next)return;
        next=now()+.2;
        if(!bind())return;
        auto &api=stage_preview::api;
        if(!stage_preview::in_menu(scene.get())){
            clear();
            if(!scene.retain(queue::unique_object(type)))return;
        }
        void *parent=queue::field_ref(scene.get(),container),*tex=queue::field_ref(scene.get(),stock);
        if(!alive(parent)||!alive(tex)){clear();return;}
        if(showing && original.get()==tex && stage_preview::in_menu(image.get()) &&
           reference(api.get,image.get())==preview.get())return;
        if(showing){clear();return;}
        uint8_t inactive=0;
        void *args[]={type_object(known(api.raw)),&inactive};
        void *views=args[0]?reference(children,parent,args):nullptr,*match=nullptr;
        uint32_t count=length(views,64);
        if(count==UINT32_MAX)return;
        for(uint32_t i=0;i<count;i++){
            void *v=element(views,i);
            if(!stage_preview::in_menu(v) || reference(api.get,v)!=tex)continue;
            if(match)return;
            match=v;
        }
        if(!match)return;
        for(const auto &entry:mvcontact::previews)if(entry.id==id){
            if(!image.retain(match)||!original.retain(tex)||!decode(entry)){clear();return;}
            void *set[]={preview.get()};
            if(!invoke_void(api.set,match,set)||reference(api.get,match)!=preview.get()){clear();return;}
            showing=id;break;
        }
    }
} backdrop;
}
#endif
