// Linux host only. Keep tickets in an anonymous pipe, never command arguments.
#include "SIFASCostumeReceiver.hpp"
#include <cstdio>
#include <cstdlib>
using namespace elichika::costume;
struct Probe final : Adapter {
    int count=0;
    bool authorized() noexcept override { return true; }
    Result apply(uint32_t suit,uint32_t member,const std::string &path,
                 const std::vector<unsigned char> &data) noexcept override {
        if(suit!=1 || member!=101 || path!=
#ifdef SIFAS_MV_JP
           "jpBody"
#else
           "body"
#endif
        )return Result::modelRejected;
        if(data.size()<7 || std::memcmp(data.data(),"UnityFS",7))return Result::bundleRejected;
        ++count;
        std::puts("apply");std::fflush(stdout);
        if(std::getenv("HOLD_COSTUME"))std::getchar();
        return Result::shown;
    }
    bool restore() noexcept override {
        std::puts("restore");std::fflush(stdout);
        return true;
    }
};
int main(int argc,char **argv) {
    Key key{};
    if(argc!=3 || std::fread(key.data(),1,key.size(),stdin)!=key.size())return 1;
    Probe probe;
    receive(std::atoi(argv[1]),std::atoi(argv[2]),key,probe);
    std::printf("end %d\n",probe.count);
}
