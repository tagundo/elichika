// Compile once per standalone edition with C++17 (-DSIFAS_MV_JP=1 for JP).
#include "../native/SIFASHomePair.hpp"
#include <cassert>
#include <string>

int main() {
#ifdef SIFAS_MV_JP
    std::string prefix="JP-", other="GL-";
#else
    std::string prefix="GL-", other="JP-";
#endif
    std::string hex;
    for(int i=0;i<4;++i)hex+="0123456789abcdef";
    using elichika::home::parse;
    elichika::home::Pair value;
    for(auto port:{1024,9999,10000,65535}) {
        assert(parse(prefix+std::to_string(port)+"-"+hex,value));
        assert(value.port==port);
        assert(value.key.front()==1 && value.key[7]==239 && value.key.back()==239);
    }
    auto tail="12345-"+hex;
    for(auto bad:{other+tail,prefix+"1023-"+hex,prefix+"65536-"+hex,
                  prefix+"01234-"+hex,prefix+"1e+04-"+hex,prefix+"12345:"+hex,
                  prefix+tail+" ",prefix+tail.substr(2),prefix+tail.substr(0,69),
                  prefix+"12345-"+std::string(64,'A'),prefix+"12345-"+std::string(64,'\0')}) {
        assert(!parse(bad,value));
        assert(value.port==65535 && value.key.back()==239);
    }
}
