#include "sifac_cue_player.h"
#include "d88/sifac_mobile.h"

#include <algorithm>
#include <cinttypes>
#include <cstdarg>
#include <cstdio>
#include <cstring>

namespace sifac_cues {
namespace {

constexpr int32_t liveBase=93000,liveLast=102999;     // same range as D88
constexpr char sceneName[]="bg0006_01_s1";            // SIFAC stage carrier scene
constexpr size_t linkLimit=1u<<20;

// Read the packet a session has just accepted once more for the EFX number of
// each stage slot. The catalogue row checks its size and CRC again.
bool stageRows(const sifac_mobile::Session &session,const char *folder,const char *model,
               std::vector<uint32_t> &efx) {
    sifac::Block index{session.catalog.data,session.catalog.size};
    const auto *rows=reinterpret_cast<const sifac_mobile::Entry *>(index.p+16);
    for(uint32_t i=0;i<index.at(2);++i) {
        if(rows[i].type!=2 || std::strcmp(rows[i].key,model))continue;
        char path[64];
        snprintf(path,sizeof(path),"inputs/stages/st%03u.bin",rows[i].id);
        sifac_mobile::Map packet;
        if(!packet.read(folder,path,40+32*1024,&rows[i]))return false;
        sifac::Block stage{packet.data,packet.size};
        efx.resize(stage.at(5));
        for(uint32_t slot=0;slot<stage.at(5);++slot)efx[slot]=stage.at(6+6*slot+4);
        return true;
    }
    return false;
}

std::vector<Window> collect(const sifac_mobile::Session &session,const std::vector<uint32_t> &efx,
                            size_t *unevaluated) {
    std::vector<Window> list;
    std::vector<bool> used(session.count);
    auto add=[&](Engine engine,uint32_t slot,uint32_t source,double start,double stop) {
        if(slot>=efx.size() || !(stop>start))return;
        for(uint32_t i=0;i<session.count;++i) {
            const auto &event=session.events[i];
            if(event.call.slot!=slot || event.call.source!=source)continue;
            used[i]=true;
            list.push_back({efx[slot],slot,event.call.kind,event.opcode,source,engine,start,stop});
            return;
        }
    };
    for(size_t i=0;i<session.jets.n;++i) {
        const auto &run=session.jets.runs[i];
        add(Engine::Emitter,run.slot,run.source,run.start,run.stop);
    }
    for(size_t i=0;i<session.cues.runCount;++i) {
        const auto &run=session.cues.runs[i];
        // Rotating takes address (variant << 10) | device slot.
        add(Engine::Motion,run.slot&1023,run.source,run.start,run.stop);
    }
    for(size_t i=0;i<session.beams.n;++i) {
        const auto &span=session.beams.spans[i];
        bool fitted=false;
        for(size_t j=0;j<session.beams.count;++j)fitted|=session.beams.first[j].slot==span.slot;
        // Beams change on whole 60 Hz frames.
        if(fitted)add(Engine::Beam,span.slot,span.source,50.*sifac_ray::Program::firstFrame(span.start),
                      50.*sifac_ray::Program::firstFrame(span.end));
    }
    for(size_t i=0;i<session.lights.n;++i) {
        const auto &run=session.lights.runs[i];
        // D88 reads op210 laser fans (tagged runs) on whole 60 Hz frames.
        auto edge=[&](uint32_t at) { return run.tag?(at+49)/50*50:at; };
        add(Engine::Light,run.slot,run.source,edge(run.start),edge(run.stop));
    }
    for(size_t i=0;i<session.extra.n;++i) {
        const auto &run=session.extra.runs[i];
        const bool next=i+1<session.extra.n && session.extra.runs[i+1].clip==run.clip;
        add(Engine::Lane,lanes8::clips[run.clip].slot,run.source,run.start,
            next?std::min(run.finish,double(session.extra.runs[i+1].start)):run.finish);
    }
    for(size_t i=0;i<session.displays.n;++i) {
        const auto &run=session.displays.runs[i];
        add(Engine::Panel,session.events[run.ordinal].call.slot,run.source,run.start,run.end);
    }
    for(size_t i=0;i<session.spots.size;++i) {
        const auto &spot=session.spots.items[i];
        const double end=spot.start3000+50.*(spot.expire+(spot.outFrames?spot.outFrames:1));
        add(Engine::Spot,spot.slot,spot.source,spot.start3000,std::min(end,double(spot.cut3000)));
    }
    for(uint32_t i=0;i<session.count;++i) {
        const auto &event=session.events[i];
        if(!event.screen)continue;
        double stop=event.untilUs*.003;
        for(uint32_t j=0;j<session.count;++j) {
            const auto &next=session.events[j];
            if(next.screen!=event.screen || j==i)continue;
            const bool later=next.call.onset3000!=event.call.onset3000 ?
                next.call.onset3000>event.call.onset3000 :
                next.call.source!=event.call.source ? next.call.source>event.call.source : j>i;
            if(later)stop=std::min(stop,double(next.call.onset3000));
        }
        add(Engine::Screen,event.call.slot,event.call.source,event.call.onset3000,stop);
    }
    const double end=session.duration*3000;
    *unevaluated=0;
    for(uint32_t i=0;i<session.count;++i) {
        const auto &event=session.events[i];
        bool covered=used[i] || event.call.onset3000>=end;
        // Superseded on the same tick: selected, but never visible.
        for(uint32_t j=0;j<session.count && !covered;++j)
            covered=used[j] && session.events[j].call.slot==event.call.slot &&
                session.events[j].call.onset3000==event.call.onset3000;
        if(!covered)++*unevaluated;
    }
    std::sort(list.begin(),list.end(),[](const Window &a,const Window &b) {
        if(a.start!=b.start)return a.start<b.start;
        if(a.slot!=b.slot)return a.slot<b.slot;
        if(a.source!=b.source)return a.source<b.source;
        return a.engine<b.engine;
    });
    return list;
}

}

const char *name(Engine engine) {
    switch(engine) {
        case Engine::Emitter:return "emitter";
        case Engine::Motion:return "motion";
        case Engine::Beam:return "beam";
        case Engine::Light:return "light";
        case Engine::Lane:return "lane";
        case Engine::Panel:return "panel";
        case Engine::Spot:return "spot";
        case Engine::Screen:return "screen";
    }
    return "?";
}

struct Player::State {
    sifac_mobile::EffectPool *effects=nullptr;
    sifac_mobile::Session session;
    std::string folder,loadedStage,model,reason,issue;
    Scene scene;
    std::vector<Window> windows;
    std::vector<bool> active;
    double previous=-1;
    bool known=false,offline=false;      // known: scene holds a tried identity
    uint32_t lead=0;
    Log log=nullptr;
    void *context=nullptr;

    void line(const char *format,...) __attribute__((format(printf,2,3))) {
        if(!log)return;
        char text[512];
        va_list args;
        va_start(args,format);
        vsnprintf(text,sizeof(text),format,args);
        va_end(args);
        log(context,text);
    }
    void change(size_t i,bool on,double seconds,const char *cause) {
        const auto &w=windows[i];
        active[i]=on;
        const double tick=cueTick(seconds);
        line("%s EFX %u slot=%u op=%u src=%u kind=%u by=%s cause=%s game=%.6f cue=%.2f frame=%.2f window=[%.0f,%.0f)%s",
             on?"start":"end",w.efx,w.slot,w.opcode,w.source,w.kind,name(w.engine),cause,seconds,tick,
             (tick-3.*lead)/50.,w.start,w.stop,offline?" mp4":"");
    }
    void stopAll(const char *cause) {
        const double at=previous<0?0:previous;
        for(size_t i=0;i<active.size();++i)if(active[i])change(i,false,at,cause);
        previous=-1;
    }
    void reset() {
        session.clear();
        windows.clear();
        active.clear();
        model.clear();
        reason.clear();
        issue.clear();
        scene={};
        previous=-1;
        known=false;
        lead=0;
    }
    bool reject(const char *why) {
        const Scene kept=scene;
        reset();
        scene=kept;
        known=true;      // do not retry invalid input on every update
        reason=why;
        line("rejected live=%d asset=%d director=%d reason=%s",scene.live,scene.asset,scene.director,why);
        return false;
    }

    // stage-links.tsv: live id, 3D asset id, stage model label, scene name.
    // Written from the masterdata that is installed with the MV.
    const char *link(std::string &stage) const {
        sifac_mobile::Map file;
        if(!file.read(folder.c_str(),"stage-links.tsv",linkLimit))return "stage-links-missing";
        const std::string text(reinterpret_cast<const char *>(file.data),file.size);
        size_t at=0;
        bool found=false;
        std::string scenePart;
        while(at<text.size()) {
            size_t end=text.find('\n',at);
            if(end==std::string::npos)end=text.size();
            const std::string row=text.substr(at,end-at);
            at=end+1;
            if(row.empty() || row[0]=='#')continue;
            long long liveId=0,assetId=0;
            char label[64],scene_[64],extra;
            if(sscanf(row.c_str(),"%lld\t%lld\t%63[^\t\r\n]\t%63[^\t\r\n]%c",&liveId,&assetId,label,scene_,&extra)<4)
                return "stage-links-malformed";
            if(liveId!=scene.live || assetId!=scene.asset)continue;
            if(found)return "stage-links-ambiguous";
            found=true;
            stage=label;
            scenePart=scene_;
        }
        if(!found)return "stage-link-missing";
        if(stage.compare(0,7,"sfbody_"))return "not-sifac-stage";
        if(scenePart!=sceneName)return "scene-name";
        return nullptr;
    }
    bool bind(const Scene &next) {
        reset();
        scene=next;
        known=true;
        if(folder.empty())return reject("runtime-folder");
        std::string stage;
        if(const char *failure=link(stage))return reject(failure);
        if(!loadedStage.empty() && stage!=loadedStage)return reject("stage-link-stale");
        const auto song=static_cast<uint32_t>(scene.live-liveBase);
        if(!session.load(folder.c_str(),song,stage.c_str(),effects))return reject("runtime-data");
        std::vector<uint32_t> efx;
        if(!stageRows(session,folder.c_str(),stage.c_str(),efx))return reject("stage-packet");
        char path[64];
        snprintf(path,sizeof(path),"inputs/songs/%04u.bin",song);
        sifac_mobile::Map packet;
        if(!packet.read(folder.c_str(),path,40+32*4096))return reject("song-packet");
        lead=sifac::Block{packet.data,packet.size}.at(4);
        size_t unevaluated=0;
        windows=collect(session,efx,&unevaluated);
        active.assign(windows.size(),false);
        model=stage;
        line("selected live=%d song=%04u asset=%d stage=%s director=%d state=%" PRId64 " events=%u windows=%zu unevaluated=%zu lead=%ums length=%.6f",
             scene.live,song,scene.asset,model.c_str(),scene.director,scene.state,session.count,windows.size(),
             unevaluated,lead,session.duration);
        return true;
    }
    bool isOn(const Window &w,double seconds) const {
        if(w.engine==Engine::Screen) // D88 compares screens as floats
            return float(seconds)>=float(w.start/3000.) && float(seconds)<float(w.stop/3000.);
        double tick=cueTick(w.engine==Engine::Motion?session.cues.dispatch(seconds):seconds);
        if(w.engine==Engine::Beam)
            tick=50.*std::floor(sifac_beam::nominal(float(seconds))*60+sifac_beam::epsilon);
        return tick>=w.start && tick<w.stop;
    }
};

Player::Player(sifac_mobile::EffectPool *effects):s(new State) { s->effects=effects; }
Player::~Player()=default;
void Player::setLog(Log log,void *context) { s->log=log;s->context=context; }
void Player::setFolder(const std::string &path) { s->folder=path; }
void Player::setStage(const std::string &model) { s->loadedStage=model; }

double Player::cueTick(double seconds) {
    const double tick=seconds*3000.,nearest=std::round(tick);
    return float(nearest/3000.)==float(seconds)?nearest:tick;
}

bool Player::accepts(int32_t live) { return live>liveBase && live<=liveLast; }

Result Player::update(const Scene &scene,double seconds) {
    if(!accepts(scene.live)) {
        if(s->known)clear("not-sifac");
        return Result::Inactive;
    }
    if(!scene.director || !scene.state || scene.asset<=0 || !std::isfinite(seconds)) {
        miss(!scene.director?"director":!scene.state?"live-state":scene.asset<=0?"live-3d-asset":"song-time");
        return s->session.bound?Result::Same:Result::Inactive;
    }
    if(!s->known || !(s->scene==scene)) {
        if(s->known)clear("scene-changed");
        s->bind(scene);
    }
    if(!s->session.bound)return Result::Rejected;
    s->issue.clear();
    const double time=std::min(std::max(seconds,0.),s->session.duration);
    if(time==s->previous)return Result::Same;
    const double before=s->previous;
    const char *jump=before<0?"join":time<before?"seek-back":time-before>1?"seek-forward":nullptr;
    // Report ends first: a slot that restarts reads as end, then start.
    std::vector<bool> next(s->windows.size());
    for(size_t i=0;i<next.size();++i)next[i]=s->isOn(s->windows[i],time);
    for(size_t i=0;i<next.size();++i) {
        if(!s->active[i] || next[i])continue;
        const auto &w=s->windows[i];
        const char *cause=jump?jump:"window-end";
        for(size_t j=0;!jump && j<next.size();++j)
            if(j!=i && next[j] && s->windows[j].slot==w.slot && s->windows[j].engine==w.engine &&
               s->windows[j].start==w.stop)cause="next-cue";
        if(!jump && w.stop>=std::round(s->session.duration*3000))cause="song-end";
        s->change(i,false,time,cause);
    }
    for(size_t i=0;i<next.size();++i)
        if(next[i] && !s->active[i])s->change(i,true,time,jump?jump:"cue");
    s->previous=time;
    return Result::Sampled;
}

void Player::miss(const char *issue) {
    if(s->issue==issue)return;
    s->issue=issue;
    s->line("unread %s%s",issue,s->session.bound?" (state kept)":"");
}
void Player::setOffline(bool offline) {
    if(s->offline==offline)return;
    const char *cause=offline?"export-begin":"export-end";
    if(s->session.bound) {
        s->stopAll(cause);
        s->line("%s live=%d stage=%s",cause,s->scene.live,s->model.c_str());
    } else if(offline)s->reset(); // one more try for an explicit new export
    s->offline=offline;
}
void Player::clear(const char *reason) {
    if(s->session.bound) {
        s->stopAll(reason);
        s->line("cleared live=%d stage=%s reason=%s",s->scene.live,s->model.c_str(),reason);
    }
    s->reset();
}
bool Player::bound() const { return s->session.bound; }
bool Player::offline() const { return s->offline; }
const char *Player::reason() const { return s->reason.c_str(); }
const Scene &Player::scene() const { return s->scene; }
const std::string &Player::stageModel() const { return s->model; }
double Player::seconds() const { return s->previous; }
const std::vector<Window> &Player::windows() const { return s->windows; }
bool Player::on(size_t window) const { return window<s->active.size() && s->active[window]; }

}
