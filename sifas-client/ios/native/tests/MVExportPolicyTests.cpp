#include "../MVRenderPlan.hpp"
#include "../SIFASMVExportPolicy.hpp"
#include <cassert>
#include <cfloat>
#include <iostream>

using namespace elichika;

static void languages() {
    assert(mvLanguage("en-US") == MVLanguage::English && mvLanguage("") == MVLanguage::English);
    assert(mvLanguage("ko") == MVLanguage::Korean && mvLanguage("ja-JP") == MVLanguage::Japanese);
    assert(mvLanguage("zh") == MVLanguage::Chinese && mvLanguage("zh-Hant-TW") == MVLanguage::Chinese);
    assert(mvLanguage("kok-IN") == MVLanguage::English); // Konkani, not Korean.
    assert(!mvSimplifiedChinese("zh") && !mvSimplifiedChinese("zh-Hant-CN") && !mvSimplifiedChinese("zh-TW"));
    assert(mvSimplifiedChinese("zh-Hans") && mvSimplifiedChinese("zh-CN") && !mvSimplifiedChinese("en-CN"));
}
static void screen() {
    for (bool game : {false, true}) {
        MVScreenAwake awake;
        assert(awake.restore(game) == game); // Nothing held: the value stays.
        awake.hold(game);
        awake.hold(true); // The exporter's own value is not the game's.
        assert(awake.restore(true) == game);
        assert(awake.restore(true));
    }
    MVScreenAwake awake;
    assert(!awake.check(false));
    awake.hold(true);
    assert(!awake.check(true) && awake.check(false));
    assert(!awake.restore(true)); // The game's last own value counts.
}
static void stalls() {
    MVStallWatch watch;
    double now = 1000;
    assert(watch.update(1, now, true) == 0);
    for (int i = 0; i < 40; i++) watch.update(1, now += .25, true);
    assert(watch.idle > 9.9 && watch.idle < 10.1);
    // Ten minutes away from the app are no stall, whatever the timer reported.
    const double before = watch.idle;
    watch.update(1, now += 600, false);
    assert(watch.idle == before);
    watch.update(1, now += 600, true);
    assert(watch.idle <= before + 1);
    assert(watch.update(2, now += .25, true) == 0);
    // The clock can be set back during an export.
    assert(watch.update(2, now -= 3600, true) == 0);
    assert(mvStallLimit(true, false) == 180 && mvStallLimit(false, true) == 120 && mvStallLimit(false, false) == 45);
}
static void background() {
    assert(mvBackgroundStep(false, false, 25) == MVBackgroundStep::Finished);
    for (bool writing : {false, true}) {
        assert(mvBackgroundStep(true, writing, DBL_MAX) == MVBackgroundStep::Wait);
        assert(mvBackgroundStep(true, writing, 25) == MVBackgroundStep::Wait);
    }
    assert(mvBackgroundStep(true, true, mvBackgroundReserve) == MVBackgroundStep::Stop);
    assert(mvBackgroundStep(true, true, 0) == MVBackgroundStep::Stop);
    assert(mvBackgroundStep(true, false, 0) == MVBackgroundStep::Finished);
}
static void names() {
    MVFileName v;
    v.title = "so_0220"; v.live = 11220; v.stage = 3; v.deck = 2; v.width = 1920; v.height = 1080;
    v.fps = 60; v.codec = "hevc"; v.bitrate = 16000000; v.fovMinimum = .75f; v.fovMaximum = 1;
    assert(mvFileName(v) == "so_0220 - MV 11220 - Stage 3 Custom - 1920x1080 60fps HEVC 16000000bps - FOV 0.75-1.0.mp4");
    v.title = "MV 11220"; v.deck = 0; v.codec = "h264"; v.fovMinimum = 1.1f; v.fovMaximum = .5f;
    assert(mvFileName(v) == "MV 11220 - Stage 3 - 1920x1080 60fps H264 16000000bps - FOV 1.1-0.5.mp4");
    v.live = 0; v.title = "";
    assert(mvFileName(v) == "MV - 1920x1080 60fps H264 16000000bps.mp4");
    v.clips = 3; v.identifier = "0123ABCD-0000";
    assert(mvFileName(v) == "Combined MV - 3 clips - 1920x1080 60fps H264 16000000bps - 0123ABCD.mp4");
    assert(mvSafeTitle("..a/b:c\t\xe3\x80\x80" "d. .") == "a b c d. ");
    assert(mvSafeTitle("\xe5\x83\x95\xe3\x82\x89\xe3\x81\xae LIVE \xe5\x90\x9b") == "\xe5\x83\x95\xe3\x82\x89\xe3\x81\xae LIVE \xe5\x90\x9b");
    assert(mvSafeTitle("a\xe2\x80\x8b" "b") == "a b"); // A zero width space separates.
    assert(mvSafeTitle("\xff\xfe").empty() && mvSafeTitle("a\xe5").compare("a") == 0);
    std::string wide;
    for (int i = 0; i < 100; i++) wide += "\xe5\x83\x95";
    assert(mvSafeTitle(wide).size() == 111); // 112 bytes at most, whole characters only.
    assert(mvNumberedName("a.b.mp4", 1) == "a.b.mp4" && mvNumberedName("a.b.mp4", 3) == "a.b (3).mp4" && mvNumberedName("a", 2) == "a (2)");
}
static void lengths() {
    // Without a limit every song keeps its length, so its frame count too.
    for (int64_t song : {1, 999, 1000, 30000, 30001, 245678, 1200000}) assert(mvExportLength(song, 0) == song);
    assert(mvExportLength(245678, 30) == 30000 && mvExportLength(30001, 30) == 30000 && mvExportLength(12345, 30) == 12345);
}

static void renderPlan() {
    static_assert(mvPresetCount==4, "preset labels and dimensions");
    assert(!mvPreset(-1,true).valid() && !mvPreset(4,false).valid());
    assert(!mvPresetEdge(800) && !mvPresetEdge(0));
    int index=0;
    for (auto edge : {720u,1080u,1440u,2160u}) {
        assert(mvPresetEdge(edge));
        const auto landscape=mvPreset(index,true), portrait=mvPreset(index,false);
        assert(landscape.width==edge*16/9 && landscape.height==edge);
        assert(portrait.height==landscape.width && portrait.width==edge);
        ++index;
    }
    constexpr uint64_t gib = 1ull << 30;
    const auto normal = mvRenderPlan(1920, 1080, false, 0);
    assert(normal.width == 1920 && normal.height == 1080);
    const auto best = mvRenderPlan(1920, 1080, true, 6 * gib);
    assert(best.width == 3840 && best.height == 2160);
    assert(!mvRenderPlan(15, 20, true, 8 * gib).valid());
    assert(!mvRenderPlan(1920, 1081, true, 8 * gib).valid());
    assert(!mvRenderPlan(3840, 2160, true, 8 * gib).valid());
    assert(!mvRenderPlan(UINT32_MAX - 1, 16, true, UINT64_MAX).valid());
    assert(mvRenderPlan(3840, 2160, false, 8 * gib).valid());
    assert(mvExportPlan(1920,1080,true,6*gib).width==3840);
    assert(mvExportPlan(1920,1080,true,6*gib,2*gib).width==3840);
    assert(mvExportPlan(1920,1080,true,6*gib,gib).width==2880);
    assert(mvExportPlan(1080,1920,true,6*gib,3*gib/4).height==2880);
    assert(mvExportPlan(1920,1080,true,6*gib,2*gib/3).width==2400);
    assert(mvExportPlan(1920,1080,true,6*gib,0).width==1920);
    assert(mvExportPlan(1920,1080,false,6*gib,0).width==1920);
    assert(!mvExportPlan(8194,1080,true,6*gib,0).valid());
    assert(mvExportPlan(1920,1080,true,3*gib).width==2880);
    assert(mvExportPlan(3840,2160,true,8*gib).width==4800);
    assert(mvExportPlan(2160,3840,true,4*gib).height==3840);
    assert(mvExportPlan(1440,2560,false,16*gib).height==2560);
    assert(!mvExportPlan(1441,2560,true,16*gib).valid());
    assert(!mvExportPlan(UINT32_MAX-1,2560,true,UINT64_MAX).valid());
    for (unsigned w=16;w<=8192;w+=2) {
        auto p=mvExportPlan(w,1080,true,4*gib);
        assert(p.width>=w && p.width<=8192 && p.height<=2160 && !(p.width%2 || p.height%2));
        assert(p.width*1080==p.height*w);
    }
}

static void splitSamples() {
    for(unsigned mask=0;mask<16;++mask)for(unsigned n:{2,4,8}) {
        constexpr MVRenderPlan plan{1920,1080};
        const uint64_t required=uint64_t(1920)*1080*(128+8*n+64);
        const unsigned expected=((mask&n) && (mask&2))?2:0;
        assert(mvPanelSamples(plan,n,mask,required*4,required*4/3)==expected);
        assert(mvPanelSamples({1080,1920},n,mask,UINT64_MAX,UINT64_MAX)==expected);
        assert(!mvPanelSamples(plan,n,mask,required*4-1,UINT64_MAX));
        assert(!mvPanelSamples(plan,n,mask,UINT64_MAX,required*4/3-2));
        assert(!mvPanelSamples(plan,n,mask,UINT64_MAX,0));
    }
    for(unsigned count:{0,1,3,16})
        assert(!mvPanelSamples({1280,720},count,14,UINT64_MAX,UINT64_MAX));
    for(unsigned width:{0u,14u,17u,8194u,UINT32_MAX})
        assert(!mvPanelSamples({width,1080},4,14,UINT64_MAX,UINT64_MAX));
    assert(!mvPanelSamples({1280,720},8,10,1280ull*720*4*192,UINT64_MAX));
    assert(mvSamples({1280,720},10,1280ull*720*4*192,UINT64_MAX)==8);
}

static void sampling() {
    constexpr uint64_t pixels=1920*1080;
    for(unsigned mask=0;mask<16;++mask) {
        for(unsigned n:{1,2,4,8}) {
            const auto bytes=pixels*(128+8*n);
            unsigned expected=0;
            for (unsigned k:{2,4,8}) if (k<=n && (mask&k)) expected=k;
            assert(mvSamples({1920,1080},mask,bytes*4,UINT64_MAX)==expected);
            assert(mvSamples({1080,1920},mask,UINT64_MAX,bytes*4/3)==expected);
            assert(!mvSamples({1920,1080},mask,UINT64_MAX,0));
            if (expected==n) {
                assert(mvSamples({1920,1080},mask,bytes*4-1,UINT64_MAX)<n);
                assert(mvSamples({1920,1080},mask,UINT64_MAX,bytes*4/3-2)<n);
            }
        }
    }
    for (unsigned x:{0u,15u,17u,8194u,UINT32_MAX})
        assert(!mvSamples({x,1080},14,UINT64_MAX,UINT64_MAX));
    int slot[8]{};
    void *old[]={slot,slot+1,slot+2,slot+3},*now[]={slot+4,slot+5,slot+6,slot+7};
    assert(mvFreshPair(old,now));
    for (unsigned index:{0,2}) {
        auto original=now[index];
        for (auto ptr:old) { now[index]=ptr; assert(!mvFreshPair(old,now)); }
        for (unsigned j=0;j<4;++j) if (j!=index) { now[index]=now[j];assert(!mvFreshPair(old,now)); }
        now[index]=nullptr;
        assert(!mvFreshPair(old,now));
        now[index]=original;
    }
    now[1]=nullptr;
    assert(mvFreshPair(old,now));
    for (unsigned count:{0,1,2,128,129}) for (bool cut:{false,true}) for (unsigned n:{0,2,3,4,8,16}) {
        unsigned total=count+unsigned(cut),steps=2*total+2;
        for (unsigned fault=0;fault<=steps;++fault) {
            unsigned step=0;
            bool ok=mvApplySamples(n,count,cut,[&](unsigned i){
                assert(step==i && i<total);return step++!=fault;
            },[&](unsigned index,unsigned samples){
                assert(step>=total && step<total+2 && index==2*(step-total) && samples==n);
                return step++!=fault;
            },[&](unsigned i,bool isCut){
                assert(step==total+2+i && i<total && isCut==(cut && i==count));
                return step++!=fault;
            });
            if (!count || count>128 || !mvSampleCount(n)) assert(!step && !ok);
            else {assert(ok==(fault==steps));assert(step==(ok?steps:fault+1));}
        }
    }
    MVRenderAttempt direct{{1920,1080},{1920,1080},4},scaled{{1920,1080},{3840,2160},8};
    MVRenderAttempt plain{direct.file,direct.scene},bad{direct.file,direct.scene,3};
    assert(!plain.monitored() && !bad.monitored() && !direct.scaled() && direct.monitored());
    MVRenderRecovery state;
    state.begin(direct);state.finish();state.interrupt();
    assert(!state.previous.monitored());
    state.begin(direct);state.interrupt();
    assert(state.previous.avoidSamples(1080,1920) && state.previous.avoidSamples(3840,2160));
    assert(!state.previous.avoidSamples(1280,720) && state.previous.ceiling(1920,1080)==UINT64_MAX);
    for (auto attempt:{direct,scaled}) {
        assert(mvCanRetryTarget(true,true,true,attempt));
        assert(!mvCanRetryTarget(false,true,true,attempt));
        assert(!mvCanRetryTarget(true,false,true,attempt));
        assert(!mvCanRetryTarget(true,true,false,attempt));
        MVRenderRetries r;
        assert(!r.dropSamples(plain) && !r.dropSamples(bad) && !r.retrying());
        assert(r.dropSamples(attempt) && r.retrying() && !r.count);
        assert(r.limit==uint64_t(attempt.scene.width)*attempt.scene.height && !r.dropSamples(attempt));
        attempt.samples=0;
        assert(r.lower(attempt)==attempt.scaled());
    }
}

static void targetRefusal() {
    constexpr uint64_t memory=32ull<<30;
    for (unsigned w=16;w<=8192;w+=2) {
        MVRenderRetries retries;
        for (;;) {
            const auto p=mvExportPlan(w,1080,true,memory,UINT64_MAX,retries.ceiling(UINT64_MAX));
            const MVRenderAttempt clip{{w,1080},p};
            assert(p.width>=w && p.width*1080==p.height*w);
            assert(!mvCanRetryTarget(true,true,false,clip));
            assert(!mvCanRetryTarget(true,false,true,clip));
            assert(!mvCanRetryTarget(false,true,true,clip));
            if (!mvCanRetryTarget(true,true,true,clip)) {
                assert(p.width==w && !retries.lower(clip));
                break;
            }
            assert(retries.lower(clip) && retries.count<=3);
            assert(!retries.lower(clip)); // cannot repeat an already refused scale
            assert(retries.limit<uint64_t(p.width)*p.height);
        }
    }
    for (bool portrait : {false,true}) {
        const auto f=mvPreset(1,!portrait);
        MVRenderRetries retries;
        for (auto width : {3840u,2880u,2400u,1920u}) {
            auto p=mvExportPlan(f.width,f.height,true,memory,UINT64_MAX,retries.ceiling(UINT64_MAX));
            assert((portrait?p.height:p.width)==width);
            assert(retries.lower({f,p})==(width!=1920));
        }
        assert(retries.count==3);
        assert(mvExportPlan(f.width,f.height,true,memory).width==2*f.width);
    }
    MVRenderRetries retries;
    assert(retries.lower({{1920,1080},{3840,2160}}));
    auto p=mvExportPlan(1920,1080,true,memory,UINT64_MAX,retries.ceiling(2880*1620-1));
    assert(p.width==2400);
    assert(mvExportPlan(1920,1080,true,memory,0,retries.limit).width==1920);
    assert(!retries.lower({{1920,1080},{2880,1622}}));
}

static void renderRecovery() {
    constexpr uint64_t plenty=32ull<<30;
    MVRenderRecovery state;
    auto plan=[&](unsigned w,unsigned h,bool best=true,uint64_t available=UINT64_MAX) {
        return mvExportPlan(w,h,best,plenty,available,state.previous.ceiling(w,h));
    };
    const MVRenderPlan file{1920,1080};
    state.begin({file,plan(1920,1080)});
    state.finish(); // normal completion, user cancellation and handled errors
    state.interrupt();
    assert(plan(1920,1080).width==3840);
    for (unsigned width : {3840u,2880u,2400u,1920u}) {
        auto frame=plan(1920,1080);
        assert(frame.width==width && frame.height*16==width*9);
        assert(plan(1080,1920).height==width);
        assert(plan(1280,720).width==2560);
        assert(plan(1920,1080,false).width==1920 && plan(1920,1080,true,0).width==1920);
        state.begin({file,frame});
        if (width==1920) { assert(!state.active.scaled()); break; }
        auto restart=state.active;
        state.interrupt();
        assert(!state.active.scaled() && state.previous.scaled());
        assert(plan(1920,1080).width<width);
        assert(plan(2560,1440).width<width || plan(2560,1440).width==2560);
        MVRenderRecovery reopened{restart,{}};
        assert(reopened.previous.ceiling(1080,1920)==state.previous.ceiling(1920,1080));
    }
    for (auto invalid : {MVRenderAttempt{},MVRenderAttempt{file,file},MVRenderAttempt{file,{3840,2162}},
                         MVRenderAttempt{{14,16},{28,32}},MVRenderAttempt{{17,18},{34,36}},
                         MVRenderAttempt{{8192,8192},{16384,16384}},MVRenderAttempt{{UINT32_MAX-1,1080},{2,2160}}}) {
        assert(!invalid.scaled() && invalid.ceiling(8192,8192)==UINT64_MAX);
    }
    for (unsigned w=16;w<=8192;w+=2) {
        auto first=mvExportPlan(w,1080,true,plenty);
        MVRenderAttempt attempt{{w,1080},first};
        assert(attempt.scaled()==(first.width>w));
        auto retry=mvExportPlan(w,1080,true,plenty,UINT64_MAX,attempt.ceiling(w,1080));
        assert(retry.width>=w && retry.width*1080==retry.height*w);
        assert(first.width==w ? retry.width==w : retry.width<first.width);
    }
}

static void repeatQueue() {
    std::vector<MVRepeatJob> jobs={{"a","one",false},{"b","two",false},{"c","one",false},
                                   {"d","three",false},{"e","two",true},{"f","one-best",false}};
    assert((mvRepeatIndices(jobs)==std::vector<size_t>{0,3,5}));
    const std::set<std::string> subset={"f","a"};
    assert((mvRepeatIndices(jobs,&subset)==std::vector<size_t>{0,5}));
    for (const std::string invalid:{"b","c","e","missing"}) {
        const std::set<std::string> changed={"a",invalid};
        assert(mvRepeatIndices(jobs,&changed).empty());
    }
    const std::set<std::string> none;
    assert(mvRepeatIndices(jobs,&none).empty());
    jobs.push_back({"new","one",true});
    assert(mvRepeatIndices(jobs,&subset).empty());
    assert((mvRepeatIndices(jobs)==std::vector<size_t>{3,5}));
}

int main() {
    splitSamples();
    sampling();
    targetRefusal();
    renderRecovery();
    repeatQueue();
    renderPlan();
    languages(); screen(); stalls(); background(); names(); lengths();
    std::cout << "MV export policy tests passed\n";
}
