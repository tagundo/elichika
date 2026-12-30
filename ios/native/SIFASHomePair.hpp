#pragma once
#include <array>
#include <string_view>

namespace elichika::home {
struct Pair {
    int port{};
    std::array<unsigned char,32> key{};
};
inline bool parse(std::string_view input, Pair &result) {
#ifdef SIFAS_MV_JP
    constexpr auto region="JP-";
#else
    constexpr auto region="GL-";
#endif
    if(input.size()<72 || input.size()>73 || input.substr(0,3)!=region)return false;
    size_t dash=input.size()-65;
    if(input[dash]!='-' || input[3]=='0')return false;
    Pair value;
    for(size_t i=3;i<dash;++i) {
        if(input[i]<'0' || input[i]>'9')return false;
        value.port=value.port*10+input[i]-'0';
    }
    if(value.port<1024 || value.port>65535)return false;
    for(size_t i=0;i<64;++i) {
        char c=input[dash+1+i];
        if(c>='0' && c<='9')c-='0';
        else if(c>='a' && c<='f')c=c-'a'+10;
        else return false;
        value.key[i/2]=static_cast<unsigned char>(value.key[i/2]*16+c);
    }
    result=value;
    return true;
}
}
