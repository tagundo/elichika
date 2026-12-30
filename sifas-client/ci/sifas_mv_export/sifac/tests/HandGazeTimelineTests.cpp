// Build with -I<product>/ios/native and the shared sifac_cue_player objects.
// Optional argument: an installed runtime folder containing stage-links.tsv.
#include "SIFASMVHandGaze.hpp"
#include "sifac_cue_player.h"
#include <cassert>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <limits>
#include <set>

int main(int argc,char **argv) {
    using namespace hand_gaze;
    std::set<int> songs;
    for(const auto &cue:cues) {
        songs.insert(cue.live);
        Targets frame;
        auto at=[&](int tick) { frame.sample(cue.live,1,2,3,false,tick/3000.0); };
        at(cue.begin-1);
        assert(frame.forSlot(cue.slot)!=&cue);
        at(cue.begin);
        assert(frame.forSlot(cue.slot)==&cue);
        const auto first=frame.seen;
        Input input;
        if(cue.slot!=cue.dest) {
            assert(!frame.weight(cue.slot,input));
            input.observe(cue.dest,.75f);
            assert(frame.weight(cue.slot,input)==.75f);
        }
        const float start=frame.weight(cue.slot,input);
        assert(start>0&&start<=1);
        at(cue.begin);
        assert(frame.seen==first&&frame.weight(cue.slot,input)==start);
        at(cue.end-1);assert(frame.forSlot(cue.slot)==&cue);
        at(cue.end);assert(frame.forSlot(cue.slot)!=&cue);
        at(cue.begin);assert(frame.weight(cue.slot,input)==start);
        input.observe(100,.8f);
        assert(frame.weight(cue.slot,input)==0);
        if(cue.previous) {
            Input outgoing;
            outgoing.observe(cue.previous,cue.priorPct/200.f);
            assert(frame.weight(cue.slot,outgoing)>0);
            at(cue.releaseEnd);assert(!frame.weight(cue.slot,outgoing));
        }
        frame.sample(cue.live,2,2,3,false,0);
        assert(!frame.seen&&!frame.forSlot(0)&&!frame.forSlot(10));
        frame.sample(cue.live,2,2,3,true,std::numeric_limits<double>::quiet_NaN());
        assert(!frame.seen&&!frame.live);
    }
    std::printf("PASS %zu motion cues in %zu songs, boundaries, seeks, repeated frames, invalid inputs and scene resets\n",
                sizeof(cues)/sizeof(cues[0]),songs.size());
    if(argc==1)return 0;
    std::ifstream links(std::string(argv[1])+"/stage-links.tsv");
    std::string line;
    std::set<int> known;
    unsigned rows=0,tested=0;
    while(std::getline(links,line)) {
        if(line.empty()||line[0]=='#')continue;
        int live,asset;
        assert(std::sscanf(line.c_str(),"%d\t%d",&live,&asset)==2);
        ++rows;
        sifac_cues::Player player;
        player.setFolder(argv[1]);
        const sifac_cues::Scene scene{42,77,live,asset};
        assert(player.update(scene,0)!=sifac_cues::Result::Rejected);
        int owner=0;
        for(const auto &cue:cues) if(cue.live==live) {
            known.insert(live);
            for(int tick:{cue.begin-1,cue.begin,cue.end-1,cue.end}) {
                double time=tick/3000.0;
                for(bool offline:{false,true}) {
                    player.setOffline(offline);
                    player.update(scene,time);
                    sampleHandGaze(&player,&owner,&owner,offline);
                    const auto &frame=offline?exportGaze:playbackGaze;
                    assert(frame.live==live&&frame.asset==asset&&frame.mp4==offline);
                    assert((frame.forSlot(cue.slot)==&cue)==(tick>=cue.begin&&tick<cue.end));
                    ++tested;
                }
            }
        }
    }
    assert(known==songs&&rows==195);
    std::printf("PASS %u installed pairs, %u timeline boundary observations (playback and MP4)\n",rows,tested);
}
