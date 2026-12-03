#pragma once
#include <cmath>
#include <cstdint>
#include <cstring>
namespace elichika {
struct ProbeStage { const char *name; double seconds; };
inline constexpr ProbeStage probeStages[]={{"native_start",240},{"native_health",20},{"tls",30},{"tools",60},
    {"go_stop",30},{"config_read",90},{"go_restart",90},{"python_complete",10},{"web_admin",45},{"web_tools",45},{"complete",5}};
inline constexpr ProbeStage parityProbeStages[]={{"native_start",240},{"native_payload_verify",80},
    {"native_backend",150},{"native_dependencies",120},
    {"native_health",20},{"tls",30},{"tools",60},
    {"go_stop",30},{"config_read",90},{"go_restart",90},{"python_complete",10},{"web_admin",45},{"web_tools",45},
    {"management_ui",120},{"management_go_restart",45},{"complete",5}};
inline int probeStageIndex(const char *name,bool parity=false) {
    if (!name) return -1;
    if (!std::strcmp(name,"payload_prepare") || !std::strcmp(name,"payload_copy") ||
        !std::strcmp(name,"payload_validate") || !std::strcmp(name,"payload_merge")) return 0;
    if (!std::strcmp(name,"payload_verify") || !std::strcmp(name,"payload_publish")) return parity ? 1 : 0;
    if (!std::strcmp(name,"go_start") || !std::strcmp(name,"go_verified_clientdb")) return parity ? 2 : 0;
    if (!std::strcmp(name,"tool_dependencies") || !std::strcmp(name,"tool_codecs") ||
        !std::strcmp(name,"tool_registries") || !std::strcmp(name,"tool_panels") ||
        !std::strcmp(name,"tool_panels_started")) return parity ? 3 : 0;
    if (!std::strcmp(name,"management_restart_accepted")) return parity ? 14 : -1;
    if (!std::strcmp(name,"dependencies") || !std::strcmp(name,"registries") ||
        !std::strcmp(name,"texture_codecs") || !std::strcmp(name,"model_glb")) name="tools";
    const auto *stages=parity ? parityProbeStages : probeStages;
    const auto count=parity ? sizeof(parityProbeStages)/sizeof(*parityProbeStages) : sizeof(probeStages)/sizeof(*probeStages);
    for (unsigned i=0;i<count;++i) if (!std::strcmp(name,stages[i].name)) return i;
    return -1;
}
enum class ManagementRestartObservation { Waiting, Starting, Ready, Invalid };
inline ManagementRestartObservation observeManagementRestart(std::uint64_t before,std::uint64_t current,
                                                            bool stopped,bool starting,bool ready) {
    if (!before || (current!=before && current!=before+1)) return ManagementRestartObservation::Invalid;
    if (current==before) return stopped ? ManagementRestartObservation::Waiting : ManagementRestartObservation::Invalid;
    if (ready) return ManagementRestartObservation::Ready;
    return starting ? ManagementRestartObservation::Starting : ManagementRestartObservation::Invalid;
}
/* Test-only monotonic deadline policy. Alias/detail transitions and repeated
 * heartbeats cannot renew a parent stage's budget. Forward stages cannot escape
 * an already-expired stage or the fixed 600-second absolute ceiling. */
class ProbeBudget {
public:
    explicit ProbeBudget(double start=0,bool coreOnly=false,bool parity=false)
        :start_(start),entered_(start),event_(start),coreOnly_(coreOnly),parity_(parity && !coreOnly) {}
    bool expired(double now) const {
        return !std::isfinite(now) || now<entered_ || now-start_>=600 || now-entered_>=stage().seconds;
    }
    bool advance(const char *name,double now) {
        const int next=probeStageIndex(name,parity_);
        if (sealed_ || next<index_ || next<0 || now<event_ || expired(now)) return false;
        if (parity_ && next==14 && (index_!=13 || now-entered_>=115 || std::strcmp(name,"management_restart_accepted"))) return false;
        // Only actual ordered worker callbacks can unlock a startup budget.
        if (parity_ && next!=index_) {
            if ((next==1 && (!payloadMerged_ || std::strcmp(name,"payload_verify"))) ||
                (next==2 && std::strcmp(name,"go_start")) ||
                (next==3 && std::strcmp(name,"tool_dependencies"))) return false;
        }
        const bool preparedPayload = parity_ && !payloadMerged_ && index_==0 && next==2;
        if (next!=index_) {
            const bool allowed=coreOnly_ ? ((index_==0 && next==1) || (index_==1 && next==2) ||
                (index_==2 && next==7) || (index_==7 && next==10)) : next==index_+1 || preparedPayload;
            if (!allowed) return false;
        }
        if (parity_ && !std::strcmp(name,"payload_merge")) payloadMerged_=true;
        if (next!=index_) { index_=next; entered_=now; ++sequence_; }
        event_=now;
        return true;
    }
    // A worker captures operation entry before enqueueing its main-thread
    // callback. Queue delay must not renew the new operation's budget.
    bool advanceAt(const char *name,double entered,double received) {
        if (!std::isfinite(received) || received<entered) return false;
        ProbeBudget next=*this;
        if (!next.advance(name,entered) || next.expired(received)) return false;
        *this=next; return true;
    }
    void seal() { sealed_=true; }
    const ProbeStage &stage() const { return parity_ ? parityProbeStages[index_] : probeStages[index_]; }
    int index() const { return index_; }
    double start() const { return start_; }
    double entered() const { return entered_; }
    std::uint64_t sequence() const { return sequence_; }
private:
    double start_,entered_,event_;
    int index_=0;
    std::uint64_t sequence_=1;
    bool sealed_=false,payloadMerged_=false;
    bool coreOnly_=false;
    bool parity_=false;
};
}
