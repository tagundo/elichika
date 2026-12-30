// The song list: which picture its difficulty widget shows. Part of render_test.cpp.
constexpr int32_t stock_live=10001301,stock_stage=6;
struct SongList {
    Game *widget,*loader;unity::RawImage *image;unity::GameObject *root,*background;
    unity::Texture *game=nullptr;                       // what the game itself put there last
};
Game *scene_manager() { return game("LLAS.SceneManager",unity::world->gameObject("SceneManager")); }
unity::Texture *artwork(const std::string &name) {
    auto *t=unity::world->make<unity::Texture>("UnityEngine.Texture2D",name);t->width=480;t->height=270;t->created=true;
    t->pixels=unity::fnv(name.data(),name.size());return t;
}
SongList song_list() {
    auto &w=*unity::world;SongList l;
    l.root=w.gameObject("LiveMusicSelectDifficultyInfo");l.widget=game("LLAS.Scene.LiveMusicSelect.LiveMusicSelectDifficultyInfo",l.root);
    l.background=w.gameObject("StageBg",l.root->transform);l.loader=game("LLAS.Components.UI.AsyncImage",l.background);
    l.image=w.component<unity::RawImage>(l.background,"UnityEngine.UI.RawImage");
    l.image->canvas=w.component<unity::Canvas>(l.root,"UnityEngine.Canvas");
    l.image->renderer=w.component<unity::CanvasRenderer>(l.background,"UnityEngine.CanvasRenderer");
    unity::field(l.widget,offset("LLAS.Scene.LiveMusicSelect.LiveMusicSelectDifficultyInfo","stageBg"),static_cast<unity::Object *>(l.loader));
    unity::field(l.loader,offset("LLAS.Components.UI.AsyncImage","images"),w.array("UnityEngine.UI.RawImage",1,&l.image,true));
    return l;
}
// AsyncImage: its callback writes the texture. The same path as before loads nothing.
void loaded(SongList &l,const std::string &name) {
    if(l.game && l.game->name==name)return;
    l.image->texture=l.game=artwork(name);
}
void choose(SongList &l,int32_t difficulty) {
    unity::field(l.widget,offset("LLAS.Scene.LiveMusicSelect.LiveMusicSelectDifficultyInfo","currentFirstLiveDifficultyId"),difficulty);
}
const mvcontact::Preview *picture_of(int32_t stage) {
    for(auto &p:mvcontact::previews)if(p.id==stage)return &p;
    return nullptr;
}
bool shows(const SongList &l,int32_t stage) {
    auto *t=l.image->texture;auto *p=picture_of(stage);
    return p && t && t->alive && t->ours && t->width==480 && t->height==270 && t->applied==1 &&
        t->pixels==unity::fnv(reinterpret_cast<const char *>(mv_contact_data)+p->offset,p->size);
}
size_t pictures() { size_t n=0;for(auto *o:unity::world->objects)n+=o->ours && o->alive && o->constructed && unity::is(o,"UnityEngine.Texture2D");return n; }
uint64_t called(const char *name) {
    uint64_t n=0;auto &calls=unity::world->calls;
    for(size_t i=0;i<calls.size();i++)if(key(table::bindings[i]).find(name)!=std::string::npos)n+=calls[i];
    return n;
}
void menu_frames(double seconds) {
    for(int n=int(seconds*60+.5);n>0;n--) { sifacRender::time();unity::world->endFrame();wall+=1./60; }
}
void open_menu() { unity::world->menu.scene=0x14;unity::world->menu.moving=false; }
void master() {
    // m_live_3d_asset after an installation: every song has one row, here on some stage.
    size_t i=0;
    for(auto &s:mvcontact::previewSongs)if(unity::world->assetStages.emplace(s.asset,mvcontact::previews[i%30].id).second)++i;
    unity::world->assetStages[1000101]=stock_stage;
}

void test_menu_start() {
    auto &w=*unity::world;
    // Before managed code has run on this thread there is no call at all, and none after other code was found.
    runtime_ready=false;w.calls.assign(calls_size,0);
    menu_frames(1);
    for(auto n:w.calls)CHECK(!n);
    CHECK(!runtime_ready);
    sifacRender::attached();
    pinned_code=false;menu_frames(1);
    for(auto n:w.calls)CHECK(!n);
    CHECK(runtime_rejected && lines.empty());
    pinned_code=true;runtime_rejected=false;
    // The title screen: no scene manager, then one that is not built yet, then other scenes.
    menu_frames(1);
    CHECK(runtime_ready && called("FindObjectsOfType")>=1 && called("FindObjectsOfType")<=4);
    w.menu.initialized=false;scene_manager();
    menu_frames(1);
    CHECK(!w.exceptions && !called("get_CurrentSceneId"));
    w.menu.initialized=true;w.menu.scene=0x1e;
    menu_frames(1);
    // Outside the song list a frame costs one read of the loaded song, and ten times a second three of the scene.
    w.calls.assign(calls_size,0);menu_frames(2);
    CHECK(called("get_Inst")<=120 && called("LLAS.SceneManager.")<=60 && called("")<=200);
    CHECK(w.rooted()==1 && !w.writes && !w.exceptions && lines.empty());
}
void test_menu_songs() {
    auto &w=*unity::world;
    constexpr int32_t live=93220301,asset=9322001,st003=1900000003,st005=1900000005,st112=1900000112;
    w.assetStages[asset]=st003;
    // The menu fades in: the picture may be put there early, but nothing else is touched.
    auto list=song_list();choose(list,stock_live);loaded(list,"stock");
    open_menu();w.menu.moving=true;menu_frames(.5);
    CHECK(!w.writes);
    w.menu.moving=false;menu_frames(1);
    CHECK(!w.writes && list.image->texture==list.game);
    const size_t idle=w.rooted();
    CHECK(idle==2);         // the scene manager and this widget

    // A SIFAC song: the widget loads the borrowed GL picture, then shows the stage of the installed master.
    choose(list,live);loaded(list,"borrowed");
    menu_frames(.2);
    CHECK(shows(list,st003) && list.image->sets==1 && pictures()==1);
    menu_frames(5);
    CHECK(shows(list,st003) && list.image->sets==1 && called("LoadImage")==1);
    const size_t showing=w.rooted();
    CHECK(showing==idle+3); // the image, its own picture and ours
    // Another difficulty of the same song keeps the picture.
    choose(list,93220101);menu_frames(1);
    CHECK(shows(list,st003) && called("LoadImage")==1);
    // The same difficulty is moved to another stage, on this generation and the newer one.
    for(int32_t stage:{st005,st112}) {
        w.assetStages[asset]=stage;menu_frames(.2);
        CHECK(shows(list,stage) && pictures()==1 && w.rooted()==showing);
    }
    // AsyncImage finishes late and writes the game's picture over ours.
    loaded(list,"borrowed again");
    CHECK(!shows(list,st112));
    menu_frames(.2);
    CHECK(shows(list,st112) && called("LoadImage")==3 && w.rooted()==showing);

    // An ordinary song that loads its own picture, and one that reuses the borrowed one, which AsyncImage does not load again.
    choose(list,stock_live);loaded(list,"stock");menu_frames(.2);
    CHECK(list.image->texture==list.game && list.game->alive && !pictures() && w.rooted()==idle);
    choose(list,live);loaded(list,"borrowed");menu_frames(.2);
    CHECK(shows(list,st112));
    unsigned sets=list.image->sets;
    choose(list,stock_live);loaded(list,"borrowed");menu_frames(1);
    CHECK(list.image->texture==list.game && list.game->name=="borrowed" && list.image->sets==sets+1 && !pictures() && w.rooted()==idle);
    CHECK(stage_preview::receipt.restored==1);

    // A stage without a picture, a stock stage, no row and an unreadable row leave the game's own picture.
    for(int32_t stage:{1900000010,stock_stage,0,-1}) {
        w.assetStages[asset]=st003;choose(list,live);menu_frames(.2);
        CHECK(shows(list,st003));
        w.assetStages[asset]=stage;if(!stage)w.assetStages.erase(asset);
        w.faults=stage<0;
        menu_frames(.2);sets=list.image->sets;menu_frames(2);
        CHECK(list.image->texture==list.game && list.image->sets==sets && !pictures() && w.rooted()==idle);
        w.faults=false;
    }
    CHECK(w.exceptions && logged(ANDROID_LOG_ERROR)==1 && logged(ANDROID_LOG_ERROR,"Live3dAssetMaster.Get: managed exception")==1);
    w.exceptions=0;lines.clear();
    // An unknown SIFAC-like song id is an ordinary song.
    w.assetStages[asset]=st003;choose(list,93999301);menu_frames(1);
    CHECK(list.image->texture==list.game && list.image->sets==sets);

    // A hidden image gets its picture and is not reported as seen until it is drawn.
    list.image->renderer->cull=true;choose(list,live);
    const unsigned held=stage_preview::receipt.held;
    menu_frames(2);
    CHECK(shows(list,st003) && stage_preview::receipt.held==held);
    list.image->renderer->cull=false;menu_frames(1);
    CHECK(stage_preview::receipt.held==held+1);

    // Leaving the menu gives the picture back before the scene goes. Coming back shows it again.
    w.menu.moving=true;menu_frames(.2);
    CHECK(list.image->texture==list.game && !pictures() && w.rooted()==1);
    w.menu.moving=false;w.menu.scene=0x22;menu_frames(2);
    CHECK(list.image->texture==list.game && w.rooted()==1);
    open_menu();menu_frames(1);
    CHECK(shows(list,st003));
    // The widget is destroyed while ours is on it, then another list opens.
    unity::destroy(list.root);w.endFrame();menu_frames(1);
    CHECK(!pictures() && w.rooted()==1);
    list=song_list();choose(list,live);loaded(list,"borrowed");menu_frames(1);
    CHECK(shows(list,st003));
    // The background alone is replaced under the same widget.
    unity::destroy(list.background);w.endFrame();menu_frames(1);
    CHECK(!pictures());
    unity::destroy(list.root);w.endFrame();
    list=song_list();choose(list,live);loaded(list,"borrowed");menu_frames(1);
    CHECK(shows(list,st003));
    // Two visible lists: no guess.
    auto second=song_list();choose(second,live);loaded(second,"borrowed");
    list.root->active=false;menu_frames(1);
    CHECK(shows(second,st003) && list.image->texture==list.game && pictures()==1);
    unity::destroy(second.root);w.endFrame();
    list.root->active=true;
    second=song_list();loaded(second,"borrowed");menu_frames(1);
    CHECK(list.image->texture==list.game && second.image->texture==second.game && !pictures());
    unity::destroy(second.root);w.endFrame();menu_frames(1);
    CHECK(shows(list,st003));

    // Nothing during an MP4 export and nothing in another region than this build's.
    const auto writes=w.writes;const auto searches=called("FindObjectsOfType"),reads=called("get_CurrentSceneId");
    w.assetStages[asset]=st005;
    active=true;menu_frames(1);active=false;
    region=3;menu_frames(1);region=game_region;
    CHECK(w.writes==writes && called("FindObjectsOfType")==searches && called("get_CurrentSceneId")==reads && shows(list,st003));
    menu_frames(.2);
    CHECK(shows(list,st005));
    // Follow the device choice without modifying the server's selected row.
    // A lost or truncated pack must not keep advertising the wrong artwork.
    char local[]="/tmp/preview-art-XXXXXX";
    int file=mkstemp(local);CHECK(file>=0 && ftruncate(file,10)==0);
    w.choice.path=local;
    CHECK(stageChoice::remember(93220,1,3));menu_frames(.3);
    CHECK(shows(list,st003) && w.assetStages[asset]==st005 && !w.choice.on);
    CHECK(ftruncate(file,9)==0);menu_frames(1.3);
    CHECK(shows(list,st005) && stageChoice::remembered(93220,1)==3);
    CHECK(ftruncate(file,10)==0);menu_frames(1.3);
    CHECK(shows(list,st003) && pictures()==1);
    CHECK(stageChoice::remember(93220,1,0));menu_frames(.3);
    CHECK(shows(list,st005) && !w.choice.on && !w.exceptions);
    CHECK(::close(file)==0 && unlink(local)==0);
    printf("PASS saved stage artwork, truncated pack, repair and reset\n");
    choose(list,stock_live);loaded(list,"stock");menu_frames(1);
    CHECK(!w.exceptions && !logged(ANDROID_LOG_WARN));

    // Scrolling: every song on every stage, with stock songs, late loads and moved stages in between.
    size_t shown=0;
    const auto decoded=called("LoadImage"),destroyed=called("UnityEngine.Object.Destroy(");
    std::set<int32_t> stages;
    for(int round=0;round<30;round++)for(auto &song:mvcontact::previewSongs) {
        const size_t at=shown+size_t(round);
        const int32_t stage=mvcontact::previews[at%30].id;
        w.assetStages[song.asset]=stage;
        choose(list,song.difficulty);
        if(at%3)loaded(list,"borrowed "+std::to_string(at%17));
        menu_frames(at%7?.1:.2);
        if(at%5==0) { loaded(list,"late "+std::to_string(at));menu_frames(.1); }
        menu_frames(.1);
        if(!shows(list,stage))unity::stop("wrong picture for",std::to_string(song.difficulty)+" on "+std::to_string(stage));
        CHECK(pictures()==1 && w.rooted()==showing);
        ++shown;stages.insert(stage);
        if(at%4==0) {
            choose(list,stock_live+int32_t(at%9)*1000);
            if(at%8)loaded(list,"stock "+std::to_string(at));
            menu_frames(.3);        // one poll to put it back, one to see it drawn
            if(list.image->texture!=list.game || !list.game->alive)unity::stop("an ordinary song lost its picture after",std::to_string(song.difficulty));
            CHECK(!pictures() && w.rooted()==idle);
        }
    }
    CHECK(stages.size()==30 && w.handles.size()<=12);
    menu_frames(.2);
    CHECK(called("LoadImage")-decoded==called("UnityEngine.Object.Destroy(")-destroyed+pictures());
    w.menu.scene=0x1e;menu_frames(1);
    CHECK(!pictures() && w.rooted()==1 && list.image->texture==list.game);
    CHECK(!w.exceptions && !logged(ANDROID_LOG_WARN) && !logged(ANDROID_LOG_ERROR));
    printf("song list: %zu songs shown on %zu stages, %llu pictures made and destroyed, %zu handles left\n",
           shown,stages.size(),static_cast<unsigned long long>(called("LoadImage")),w.rooted());
}
// One call fails for good, from the first frame or while a picture is shown.
void test_menu_faults() {
    size_t used=0;
    for(size_t i=0;i<calls_size;i++)for(bool later:{false,true}) {
        const pid_t child=fork();CHECK(child>=0);
        const std::string name=key(table::bindings[i]);
        if(!child) {
            auto &w=*unity::world;w.assetStages[9322001]=1900000003;
            auto list=song_list();choose(list,93220301);loaded(list,"borrowed");open_menu();
            if(!later)broken=i;
            menu_frames(1);
            if(later)CHECK(shows(list,1900000003));
            broken=i;w.calls.assign(calls_size,0);
            menu_frames(1);loaded(list,"late");menu_frames(1);
            choose(list,stock_live);menu_frames(1);
            choose(list,93220301);menu_frames(1);
            w.menu.scene=0x1e;menu_frames(1);
            // Without RawImage.get_texture or set_texture nobody can give the game's picture back.
            const bool shut=name.find("RawImage.get_texture(")!=std::string::npos || name.find("RawImage.set_texture(")!=std::string::npos;
            if(!list.image->texture || (!shut && !list.image->texture->alive))unity::stop("no picture after a fault in",name);
            // Without op_Implicit every object counts as gone, so the last picture and its handles stay.
            const bool blind=name.find("Object.op_Implicit(")!=std::string::npos;
            if(!blind && name.find("Object.Destroy(")==std::string::npos)CHECK(!pictures());
            CHECK(w.rooted()<=(blind?5:1) && lines.size()<40);
            _exit(w.calls[i]?10:0);
        }
        int status=0;CHECK(waitpid(child,&status,0)==child && WIFEXITED(status));
        if(WEXITSTATUS(status)!=0 && WEXITSTATUS(status)!=10)unity::stop("fault in",name);
        used+=WEXITSTATUS(status)==10;
    }
    printf("song list: %zu faults, always a picture and nothing left behind\n",used);
    CHECK(used>=40);
}
void test_deck_models() {
    auto &w=*unity::world;
    auto saved=w.assetStages;
    const auto writes=w.writes;
    CHECK(stage_preview::deckModel(93220,4)==-1 && stage_preview::deckModel(10001,1)==-1);
    CHECK(stage_preview::deckModel(93220,2)==-1);
    int checked=0;
    for(const auto &pair:saved) {
        if(pair.first==1000101)continue;
        const int live=pair.first/100;
        for(int suffix=1;suffix<=3;++suffix) {
            int asset=live*100+suffix;
            for(const auto &preview:mvcontact::previews) {
                w.assetStages[asset]=preview.id;
                CHECK(stage_preview::deckModel(live,suffix)==preview.id-1900000000);
                ++checked;
            }
            w.assetStages[asset]=stock_stage;
            CHECK(stage_preview::deckModel(live,suffix)==-1);
        }
    }
    w.assetStages=saved;
    w.endFrame();
    CHECK(checked==5850 && writes==w.writes && !w.exceptions && w.rooted()==1);
    printf("formation: %d live asset reads, no writes\n",checked);
}
void test_menu() {
    unity::world=new unity::World;master();
    CHECK(stage_preview::deckModel(93220,1)==0);
    test_menu_start();
    test_deck_models();
    test_menu_faults();
    test_menu_songs();
}
