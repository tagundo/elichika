#include "SIFASMVStageSlots.hpp"
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <sstream>

using namespace elichika::stageSlots;
int main(int argc,char **argv) {
    unsigned warnings=0;
    for(int live=93000;live<95000;++live)for(int n=0;n<=113;++n) {
        auto hit=obstruction(live,n);
        if(!hit.level)continue;
        assert(hit.live==live && hit.stage==n && hit.second>0);
        assert(hit.level==((live==94230&&n==109)?2:1));
        ++warnings;
    }
    assert(warnings==8 && obstruction(94230,109).second==111 && !obstruction(94230,108).level);
    assert(obstruction(94900,105).second==22 && obstruction(93520,6).second==64);
    unsigned cases=0;
    int order[]={0,1,2};
    do {
        for (int current=0;current<3;current++)for(int enabled=1;enabled<8;enabled++) {
            if (!(enabled&(1<<current)))continue;
            Picker p;
            p.live=93220;p.identity=89;
            for(int index=0;index<3;index++) {
                int i=order[index];
                assert(p.row(ids[i],index,!(enabled&(1<<i)),current==i));
            }
            assert(p.valid()&&p.available==enabled&&p.current==ids[current]);
            for(int index=0;index<3;index++) {
                int i=order[index];
                int want=(i==current||!(enabled&(1<<i)))?-1:index;
                assert(p.target(93220,89,ids[current],ids[i])==want);
                assert(p.target(93221,89,ids[current],ids[i])==-1);
                assert(p.target(93220,88,ids[current],ids[i])==-1);
                assert(p.target(93220,89,ids[(current+1)%3],ids[i])==-1);
                ++cases;
            }
            assert(p.target(93220,89,ids[current],12345)==-1);
            assert(!p.row(ids[0],3,false,false));
            p.live=120;
            assert(!p.valid());
        }
    } while(std::next_permutation(order,order+3));
    Picker bad;
    assert(!bad.valid()&&!bad.row(123,0,false,true)&&!bad.row(ids[0],0,true,true));
    assert(bad.row(ids[0],0,false,true)&&!bad.row(ids[1],1,false,true));
    assert(!bad.row(ids[1],64,false,false));
    std::string valid="93220\t9322001\tsfbody_st003_0123456789abcdef\tbg0006_01_s1\n"
                      "93220\t9322003\tsfbody_st004_0123456789abcdef\tbg0006_01_s1\n"
                      "93220\t9322002\tsfbody_st002_0123456789abcdef\tbg0006_01_s1";
    Models m;
    assert(m.read(93220,valid)&&m.number[0]==2&&m.number[1]==3&&m.number[2]==4);
    using Source=Models::Source;
    const int same[]={2,3,4}, changed[]={4,2,3}, missing[]={-1,3,-1}, unavailable[]={0,0,0};
    assert(m.reconcile(same)==Source::game);
    assert(m.reconcile(changed)==Source::changed&&m.number[0]==4&&m.number[1]==2&&m.number[2]==3);
    assert(m.reconcile(missing)==Source::unavailable&&!m.number[0]&&!m.number[1]&&!m.number[2]);
    assert(m.reconcile(same)==Source::game&&m.number[2]==4);
    assert(m.read(93220,valid)&&m.reconcile(unavailable)==Source::synced);
    auto one=valid.substr(0,valid.find('\n'));
    assert(m.read(93220,one)&&m.single==3&&!m.number[0]&&!m.number[1]&&!m.number[2]);
    assert(m.reconcile(missing)==Source::synced&&m.single==3);
    assert(m.reconcile(changed)==Source::changed&&!m.single);
    assert(m.read(93220,one)&&m.reconcile({-1,2,-1})==Source::unavailable&&!m.single);
    assert(m.read(93220,valid)&&!m.single);
    for(auto malformed:{valid.substr(valid.rfind('\n')+1),one+"\n"+one,valid+"\n"+valid,valid.substr(0,valid.find_last_of('\n')),
            valid+"x",valid+"\n93220\t0",valid+std::string(1,'\0'),std::string(1048577,'a')}) {
        assert(!m.read(93220,malformed)&&m.number[0]==0&&m.number[1]==0&&m.number[2]==0&&!m.single);
    }
    assert(!m.read(93221,valid));
    std::printf("PASS %u picker choices including locked, reordered, stale, current and changed slots; malformed labels rejected\n",cases);
    if(argc==3) {
        std::ifstream data(argv[1]),expected(argv[2]);
        std::string links((std::istreambuf_iterator<char>(data)),std::istreambuf_iterator<char>());
        int live,slotID,number,matched=0;
        while(expected>>live>>slotID>>number) {
            assert(slot(slotID)>=0);
            assert(m.read(live,links)&&m.number[slot(slotID)]==number);
            ++matched;
        }
        assert(expected.eof()&&matched==195);
        std::printf("PASS %d real database picker slots matched runtime stage numbers\n",matched);
    }
}
