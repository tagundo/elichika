// The evaluator alone. A state is read back after every song time.
#include "../sifac_cue_player.h"
#include "test_input.h"
#include <algorithm>
#include <cmath>
#include <limits>

using namespace sifac_cues;
using test_input::Words;
namespace {
struct Lines {
    std::vector<std::string> all;
    static void add(void *self,const char *line) { static_cast<Lines *>(self)->all.push_back(line); }
    size_t count(const std::string &text) const {
        return size_t(std::count_if(all.begin(),all.end(),[&](const std::string &l) { return l.find(text)!=std::string::npos; }));
    }
};
struct Rig {
    Lines lines;
    Player player;
    explicit Rig(const std::string &folder) { player.setLog(Lines::add,&lines);player.setFolder(folder); }
    std::string state() const {
        std::string s;
        for(size_t i=0;i<player.windows().size();++i)s+=player.on(i)?'1':'0';
        return s;
    }
    bool efx(uint32_t number) const {
        for(size_t i=0;i<player.windows().size();++i)
            if(player.windows()[i].efx==number && player.on(i))return true;
        return false;
    }
    size_t lit() const { const auto s=state();return size_t(std::count(s.begin(),s.end(),'1')); }
};
const Scene hall{11,501,93220,9322002};
constexpr double length=122.384127;

void boundaries(const std::string &folder) {
    Rig rig(folder);
    CHECK(rig.player.update(hall,0)==Result::Sampled && rig.player.bound());
    CHECK(rig.player.stageModel()==test_input::st003 && rig.lines.count("unevaluated=0")==1);
    const auto windows=rig.player.windows();
    size_t ten=windows.size();
    for(size_t i=0;i<windows.size();++i)if(windows[i].efx==10)ten=i;
    CHECK(ten<windows.size() && windows[ten].opcode==299 && windows[ten].source==2 && windows[ten].engine==Engine::Emitter);
    // 3*(lead 4768 + fire 28600), then 3*(authored window + 34).
    CHECK(windows[ten].start==100104 && windows[ten].stop==157104);
    for(double t:{33.367,100103/3000.,33.3679}) { rig.player.update(hall,t);CHECK(!rig.efx(10)); }
    for(double t:{33.368,100105/3000.,157103/3000.}) { rig.player.update(hall,t);CHECK(rig.efx(10)); }
    for(double t:{52.368,157105/3000.}) { rig.player.update(hall,t);CHECK(!rig.efx(10)); }
    // A time that went through a float still lands on its cue, as on D88.
    for(int tick=0;tick<367152;tick+=7)CHECK(Player::cueTick(double(float(tick/3000.)))==tick);
    for(size_t i=0;i<windows.size();++i) {
        const auto &w=windows[i];
        if(w.start>0) { rig.player.update(hall,(w.start-1)/3000);CHECK(!rig.player.on(i)); }
        rig.player.update(hall,w.start/3000);CHECK(rig.player.on(i));
        rig.player.update(hall,(w.stop-1)/3000);CHECK(rig.player.on(i));
        rig.player.update(hall,w.stop/3000);
        CHECK(!rig.player.on(i) || w.stop>=length*3000); // the clock stops at the song end
    }
}
// D88 samples op210 laser fans on whole 60 Hz frames, so a cue between two
// frames starts and ends on the next one.
void fans(const std::string &folder) {
    using namespace test_input;
    Writer w(folder);
    Words cues=song(1210,1001,60000000,{{60,120,210,19,32808},{60,120,210,20,32808}});
    std::vector<Slot> slots(18,{0,0,0,4});
    slots[16]={2,20,52,2};slots[17]={2,19,54,2};
    Words hall107=stage(107,slots);
    cues[3]=hall107[3]=1;                       // unit cues
    const std::string model="sfbody_st107_0123456789abcdef";
    w.add(1,1210,"song","inputs/songs/1210.bin",cues);
    w.add(2,107,model,"inputs/stages/st107.bin",hall107);
    w.finish("94210\t9421001\t"+model+"\tbg0006_01_s1\n");
    Rig rig(folder);
    const Scene scene{1,2,94210,9421001};
    CHECK(rig.player.update(scene,0)==Result::Sampled && rig.lines.count("unevaluated=0")==1);
    const auto windows=rig.player.windows();
    CHECK(windows.size()==2);
    for(size_t i=0;i<windows.size();++i) {
        const auto &fan=windows[i];
        // Fired at 3*(1001+1000)=6003; the next frame is 6050.
        CHECK(fan.engine==Engine::Light && fan.opcode==210 && fan.start==6050 && std::fmod(fan.stop,50)==0);
        for(double tick:{6003.,6049.}) { rig.player.update(scene,tick/3000);CHECK(!rig.player.on(i)); }
        rig.player.update(scene,6050/3000.);CHECK(rig.player.on(i));
    }
}
void rates(const std::string &folder) {
    Rig a(folder),b(folder),c(folder);
    size_t changes=0;
    std::string last;
    for(int frame=0;frame<=int(length*30);++frame) {
        const double t=frame/30.;
        a.player.update(hall,t);
        for(int i=0;i<2;++i)b.player.update(hall,(frame*2-1+i)/60.);
        for(int i=0;i<4;++i)c.player.update(hall,(frame*4-3+i)/120.);
        CHECK(a.state()==b.state() && a.state()==c.state());
        if(frame%97==0) { Rig fresh(folder);fresh.player.update(hall,t);CHECK(fresh.state()==a.state()); }
        changes+=a.state()!=last;last=a.state();
    }
    CHECK(changes>4);
    // One start per window at every rate.
    for(Rig *rig:{&a,&b,&c})CHECK(rig->lines.count("start EFX")==rig->player.windows().size());
}
void repeats(const std::string &folder) {
    Rig rig(folder);
    for(double t:{30.,33.4,33.4,33.4,33.4})rig.player.update(hall,t);
    CHECK(rig.player.update(hall,33.4)==Result::Same);
    CHECK(rig.lines.count("start EFX 10 ")==1 && rig.lines.count("start EFX 10 slot=0 op=299 src=2 kind=4 by=emitter cause=seek-forward")==1);
    const auto held=rig.state();
    const size_t before=rig.lines.all.size();
    for(int i=0;i<600;++i)CHECK(rig.player.update(hall,33.4)==Result::Same); // paused
    CHECK(rig.state()==held && rig.lines.all.size()==before);
    rig.player.update(hall,10);
    CHECK(!rig.efx(10) && rig.lines.count("end EFX 10 slot=0 op=299 src=2 kind=4 by=emitter cause=seek-back")==1);
    rig.player.update(hall,40);CHECK(rig.efx(10) && rig.state()==held);
    rig.player.update(hall,0);CHECK(!rig.efx(10) && rig.efx(15) && rig.lit()==1); // restart
    rig.player.update(hall,-5);CHECK(rig.player.seconds()==0);
    rig.player.update(hall,9999);CHECK(rig.player.seconds()==length);
    rig.player.update(hall,40);
    const auto kept=rig.state();
    for(double bad:{std::numeric_limits<double>::quiet_NaN(),std::numeric_limits<double>::infinity()})
        CHECK(rig.player.update(hall,bad)==Result::Same && rig.state()==kept);
    CHECK(rig.lines.count("unread song-time (state kept)")==1);
}
void changes(const std::string &folder) {
    Rig rig(folder);
    auto at=[&](Scene scene,double t) { return rig.player.update(scene,t); };
    CHECK(at(hall,40)==Result::Sampled && rig.efx(10));
    Scene next=hall;next.director=12;           // same MV, new director
    CHECK(at(next,1)==Result::Sampled && !rig.efx(10) && rig.lines.count("cause=scene-changed")>0);
    next.state=502;CHECK(at(next,40)==Result::Sampled && rig.efx(10));
    next.asset=9322001;                         // the other stage in the same carrier scene
    CHECK(at(next,40)==Result::Sampled && rig.player.stageModel()==test_input::st011 && rig.lit()==0);
    next.live=93221;next.asset=9322101;
    CHECK(at(next,40)==Result::Sampled && !rig.efx(15) && rig.player.windows().size()==1);
    next.live=10001;                            // a song that is not SIFAC's
    CHECK(at(next,40)==Result::Inactive && !rig.player.bound() && rig.player.windows().empty());
    const size_t before=rig.lines.all.size();
    CHECK(at(next,41)==Result::Inactive && rig.lines.all.size()==before);
    CHECK(at(hall,40)==Result::Sampled && rig.efx(10)); // entered again
    rig.player.clear("director-gone");
    CHECK(!rig.player.bound() && rig.lines.count("cleared live=93220")>0 && rig.player.seconds()==-1);
    for(int32_t live:{0,1,93000,103000,-1})CHECK(!Player::accepts(live));
    CHECK(Player::accepts(93001) && Player::accepts(102999));
}
void rejections(const std::string &folder,const std::string &broken) {
    auto reason=[&](const std::string &where,Scene scene) {
        Rig rig(where);
        CHECK(rig.player.update(scene,40)==Result::Rejected && !rig.player.bound() && rig.player.windows().empty());
        for(int i=0;i<100;++i)CHECK(rig.player.update(scene,40+i/60.)==Result::Rejected);
        CHECK(rig.lines.all.size()==1); // tried and reported once
        return std::string(rig.player.reason());
    };
    Scene scene=hall;
    CHECK(reason("",scene)=="runtime-folder");
    CHECK(reason(folder+"/absent",scene)=="stage-links-missing");
    scene.asset=9322009;CHECK(reason(folder,scene)=="scene-name");
    scene.asset=1;CHECK(reason(folder,scene)=="stage-link-missing");
    CHECK(reason(folder,{11,501,93222,9322201})=="runtime-data"); // linked, no song packet
    Rig unread(folder);
    for(Scene s:{Scene{0,501,93220,9322002},Scene{11,0,93220,9322002},Scene{11,501,93220,0}})
        CHECK(unread.player.update(s,40)==Result::Inactive && !unread.player.bound());

    test_input::reference(broken);
    const std::string links="93220\t9322002\t"+std::string(test_input::st003)+"\tbg0006_01_s1\n";
    test_input::text(broken+"/stage-links.tsv",links+links);CHECK(reason(broken,hall)=="stage-links-ambiguous");
    test_input::text(broken+"/stage-links.tsv","93220 st003\n");CHECK(reason(broken,hall)=="stage-links-malformed");
    test_input::text(broken+"/stage-links.tsv","93220\t9322002\tbg0006\tbg0006_01_s1\n");CHECK(reason(broken,hall)=="not-sifac-stage");
    test_input::text(broken+"/stage-links.tsv",links);
    test_input::text(broken+"/inputs/songs/0220.bin","damaged");CHECK(reason(broken,hall)=="runtime-data");
    // An explicit new export tries once more after the files were repaired.
    Rig rig(broken);
    CHECK(rig.player.update(hall,1)==Result::Rejected);
    test_input::reference(broken);
    CHECK(rig.player.update(hall,2)==Result::Rejected);
    rig.player.setOffline(true);
    CHECK(rig.player.update(hall,0)==Result::Sampled && rig.player.bound());
}
void stages(const std::string &folder) {
    Rig rig(folder);
    rig.player.setStage(test_input::st011);     // the game loaded another stage than the table says
    CHECK(rig.player.update(hall,40)==Result::Rejected && !std::strcmp(rig.player.reason(),"stage-link-stale"));
    rig.player.clear("runtime-changed");
    rig.player.setStage(test_input::st003);
    CHECK(rig.player.update(hall,40)==Result::Sampled && rig.efx(10));
}
void folders(const std::string &root) {
    using namespace sifac_runtime;
    const std::string set=root+"/sets/set-0123456789abcdef",current=root+"/current";
    mkdir(root.c_str(),0700);
    CHECK(activeSet(root).empty() && !stamp(root));
    test_input::text(root+"/client.idx","x");   // the older layout
    const auto flat=stamp(root);
    CHECK(activeSet(root)==root && flat);
    mkdir((root+"/sets").c_str(),0700);mkdir(set.c_str(),0700);
    test_input::text(current,"set-0123456789abcdef\n");
    CHECK(activeSet(root).empty() && stamp(root)!=flat); // named, but not there
    test_input::text(set+"/client.idx","x");
    CHECK(activeSet(root)==set);
    for(const char *bad:{"","\n","set-0123456789abcde\n","set-0123456789ABCDEF\n","../sets/set-0123456789abcdef\n",
                         "set-0123456789abcdef\nmore\n","set-0123456789abcdef0\n"}) {
        test_input::text(current,bad);
        CHECK(activeSet(root).empty());
    }
}
void exporting(const std::string &folder) {
    Rig normal(folder),mp4(folder);
    normal.player.update(hall,40);mp4.player.update(hall,40);
    const auto before=mp4.state();
    const size_t started=mp4.lines.count("start EFX");
    mp4.player.setOffline(true);
    CHECK(mp4.lit()==0 && mp4.player.bound() && mp4.lines.count("cause=export-begin")==started);
    mp4.player.setOffline(true);
    for(int frame=0;frame<=int(60*length);++frame) {
        const double t=frame/60.;
        normal.player.update(hall,t);
        CHECK(mp4.player.update(hall,t)==Result::Sampled && mp4.state()==normal.state());
        const size_t lines=mp4.lines.all.size();
        for(int wait=0;wait<frame%4;++wait)CHECK(mp4.player.update(hall,t)==Result::Same); // encoder busy
        CHECK(mp4.lines.all.size()==lines);
    }
    CHECK(mp4.lines.count("start EFX")==started+mp4.player.windows().size());
    mp4.player.setOffline(false);
    CHECK(mp4.lit()==0);
    CHECK(mp4.player.update(hall,40)==Result::Sampled && mp4.state()==before);
}
}
int main(int count,char **args) {
    CHECK(count==2);
    const std::string folder=std::string(args[1])+"/runtime",broken=std::string(args[1])+"/broken";
    test_input::reference(folder);
    boundaries(folder);fans(std::string(args[1])+"/fans");rates(folder);repeats(folder);changes(folder);rejections(folder,broken);stages(folder);exporting(folder);
    folders(std::string(args[1])+"/sets");
    puts("cue player: boundaries, 30/60/120 Hz, repeats and seeks, changes, rejections, stages, export, folders");
}
