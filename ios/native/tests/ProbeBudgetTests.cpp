#include "../ProbeBudget.hpp"
#include <cassert>
int main() {
    elichika::ProbeBudget first(100);
    assert(first.advance("payload_prepare",150));
    assert(first.advance("payload_copy",151));
    assert(first.advance("payload_validate",155));
    assert(first.advance("payload_merge",220));
    assert(first.advance("payload_verify",225));
    assert(first.advance("payload_publish",245));
    assert(first.advance("go_start",250));
    assert(first.entered()==100 && first.sequence()==1);
    assert(!first.advance("native_health",340)); // aliases did not extend startup240
    elichika::ProbeBudget tools;
    assert(tools.advance("native_health",200));
    assert(tools.advance("tls",201));
    assert(tools.advance("tools",202));
    const auto entered=tools.entered(); const auto sequence=tools.sequence();
    assert(tools.advance("registries",220) && tools.advance("model_glb",250));
    assert(tools.entered()==entered && tools.sequence()==sequence);
    assert(!tools.advance("go_stop",262)); // tools group has one60s cap
    elichika::ProbeBudget ordered;
    assert(!ordered.advance("complete",0.5));
    assert(!ordered.advance("tls",0.5));
    assert(ordered.advance("native_health",1));
    assert(!ordered.advance("payload_prepare",2));
    assert(!ordered.advance("unknown",2));
    ordered.seal(); assert(!ordered.advance("tls",2));
    elichika::ProbeBudget absolute;
    const double times[]={239,258,287,346,375,464,553,562,599};
    const char *stages[]={"native_health","tls","tools","go_stop","config_read","go_restart","python_complete","web_admin","web_tools"};
    for (unsigned i=0;i<9;++i) assert(absolute.advance(stages[i],times[i]));
    assert(!absolute.advance("complete",600));
    assert(absolute.expired(NAN));
    elichika::ProbeBudget core(0,true);
    assert(core.advance("native_health",1) && core.advance("tls",2));
    assert(!core.advance("tools",3));
    assert(core.advance("python_complete",3) && core.advance("complete",4));
    elichika::ProbeBudget queued;
    assert(queued.advance("native_health",1) && queued.advance("tls",2) && queued.advance("tools",3));
    assert(!queued.advanceAt("go_stop",4,44)); // queue delay cannot move entry to44
    assert(queued.index()==3 && queued.entered()==3); // rejected callback is atomic
    assert(queued.advanceAt("go_stop",4,24) && queued.entered()==4);
    assert(queued.expired(34)); // actual30s cap starts at the worker's entry4
    assert(!queued.advanceAt("go_stop",3.5,25)); // captured clock cannot regress
    assert(!queued.advanceAt("config_read",25,24)); // receipt cannot predate entry
    assert(!queued.advanceAt("config_read",NAN,25));
    // Real worker callbacks distinguish payload, Go and Python tool startup.
    // Legacy/core paths retain their exact caps.
    assert(elichika::probeStageIndex("management_ui")==-1);
    assert(elichika::probeStageIndex("native_backend")==-1);
    assert(elichika::probeStageIndex("native_dependencies")==-1);
    assert(elichika::probeStageIndex("tool_dependencies")==0);
    assert(elichika::probeStageIndex("complete")==10);
    assert(elichika::probeStageIndex("payload_verify",true)==1);
    assert(elichika::probeStageIndex("native_backend",true)==2);
    assert(elichika::probeStageIndex("go_start",true)==2);
    assert(elichika::probeStageIndex("tool_dependencies",true)==3);
    assert(elichika::probeStageIndex("tool_registries",true)==3);
    assert(elichika::probeStageIndex("tool_panels_started")==0);
    assert(elichika::probeStageIndex("dependencies",true)==6);
    assert(elichika::probeStageIndex("management_ui",true)==13);
    assert(elichika::probeStageIndex("management_restart_accepted",true)==14);
    assert(elichika::probeStageIndex("complete",true)==15);
    using Restart = elichika::ManagementRestartObservation;
    assert(elichika::observeManagementRestart(7,7,true,false,false)==Restart::Waiting);
    assert(elichika::observeManagementRestart(7,8,false,true,false)==Restart::Starting);
    assert(elichika::observeManagementRestart(7,8,false,false,true)==Restart::Ready);
    assert(elichika::observeManagementRestart(7,9,false,true,false)==Restart::Invalid);
    assert(elichika::observeManagementRestart(7,7,false,true,false)==Restart::Invalid);
    assert(elichika::observeManagementRestart(7,8,true,false,false)==Restart::Invalid);
    elichika::ProbeBudget coldPayload(0,false,true);
    assert(!coldPayload.advance("payload_verify",60));
    assert(coldPayload.advance("payload_merge",90.911));
    assert(!coldPayload.advance("payload_publish",235));
    assert(!coldPayload.advance("go_start",235));
    assert(!coldPayload.advance("payload_verify",240));
    assert(coldPayload.advanceAt("payload_verify",236.071,236.35));
    assert(coldPayload.stage().seconds==80 && coldPayload.entered()==236.071);
    assert(coldPayload.advance("payload_verify",260));
    assert(coldPayload.advance("payload_publish",290));
    assert(coldPayload.entered()==236.071 && coldPayload.sequence()==2);
    assert(!coldPayload.advance("go_start",317));
    assert(coldPayload.advance("go_start",292.5));
    elichika::ProbeBudget boundary(0,false,true);
    assert(boundary.advance("payload_prepare",8.384));
    assert(!boundary.advance("native_health",224));
    assert(!boundary.advance("native_backend",224));
    assert(!boundary.advance("tool_dependencies",224));
    assert(boundary.advanceAt("go_start",224.618,225));
    assert(boundary.stage().seconds==150 && boundary.entered()==224.618);
    const auto backendSequence=boundary.sequence();
    assert(!boundary.advance("native_dependencies",250));
    assert(!boundary.advance("tool_panels",250));
    assert(!boundary.advance("native_health",250));
    assert(boundary.advance("go_start",250));
    assert(boundary.entered()==224.618 && boundary.sequence()==backendSequence);
    assert(!boundary.advance("tool_dependencies",375));
    assert(!boundary.advanceAt("tool_dependencies",289,409));
    assert(boundary.advanceAt("tool_dependencies",289,300));
    assert(boundary.stage().seconds==120 && boundary.entered()==289 && boundary.sequence()==backendSequence+1);
    assert(boundary.advance("tool_codecs",345));
    assert(boundary.advance("tool_registries",370));
    assert(boundary.advance("tool_panels",390));
    assert(boundary.advance("tool_panels_started",405));
    assert(boundary.entered()==289 && boundary.sequence()==backendSequence+1);
    assert(!boundary.advance("native_health",409));
    elichika::ProbeBudget coldPhone(0,false,true);
    assert(coldPhone.advance("go_start",224.618));
    assert(coldPhone.advance("go_verified_clientdb",344.618));
    assert(coldPhone.entered()==224.618 && coldPhone.sequence()==2);
    assert(!coldPhone.advance("tool_dependencies",375));
    assert(coldPhone.advance("tool_dependencies",349.618));
    elichika::ProbeBudget lateBoundary(0,false,true);
    assert(!lateBoundary.advance("go_start",240));
    assert(lateBoundary.index()==0 && lateBoundary.entered()==0);
    elichika::ProbeBudget queuedBackend(0,false,true);
    assert(!queuedBackend.advanceAt("go_start",224,374));
    assert(queuedBackend.index()==0 && queuedBackend.entered()==0);
    const char *parityStages[]={"go_start","tool_dependencies","native_health","tls","tools","go_stop","config_read","go_restart","python_complete","web_admin","web_tools"};
    elichika::ProbeBudget parity(0,false,true);
    for (unsigned i=0;i<11;++i) assert(parity.advance(parityStages[i],i+1));
    assert(!parity.advance("complete",12)); // Cannot skip the actual UI probe.
    assert(parity.advanceAt("management_ui",12,13));
    assert(parity.stage().seconds==120 && parity.entered()==12);
    const auto paritySequence=parity.sequence();
    assert(parity.advance("management_ui",40));
    assert(parity.entered()==12 && parity.sequence()==paritySequence);
    assert(!parity.advance("complete",132)); // Repeating UI heartbeat cannot renew120.
    assert(!parity.advance("complete",100)); // Ready proof requires an accepted new Go generation.
    assert(!parity.advance("management_go_restart",106));
    assert(!parity.advance("management_restart_accepted",127));
    assert(parity.advance("management_restart_accepted",106));
    assert(parity.stage().seconds==45 && parity.entered()==106);
    assert(!parity.advance("management_restart_accepted",130));
    assert(!parity.advance("complete",151));
    assert(parity.advance("complete",137));
    const double parityTimes[]={239,328,347,366,395,454,483,553,554,563,599};
    elichika::ProbeBudget parityAbsolute(0,false,true);
    for (unsigned i=0;i<11;++i) assert(parityAbsolute.advance(parityStages[i],parityTimes[i]));
    assert(parityAbsolute.advance("management_ui",599.5));
    assert(parityAbsolute.advance("management_restart_accepted",599.75));
    assert(!parityAbsolute.advance("complete",600));
    assert(parityAbsolute.expired(600));
    elichika::ProbeBudget queuedParity(0,false,true);
    for (unsigned i=0;i<11;++i) assert(queuedParity.advance(parityStages[i],i+1));
    assert(!queuedParity.advanceAt("management_ui",12,132));
    assert(queuedParity.index()==12 && queuedParity.entered()==11);
    elichika::ProbeBudget legacy;
    for (unsigned i=0;i<9;++i) assert(legacy.advance(stages[i],i+1));
    assert(!legacy.advance("management_ui",10));
    assert(legacy.advance("complete",10));
}
