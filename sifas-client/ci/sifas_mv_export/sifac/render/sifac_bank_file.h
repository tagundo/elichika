#pragma once
// D88 embeds the GLES bank of its 66 stage surface shaders (SF59). The Metal
// one is a file of the installed runtime set. A row of the set's index pins it:
//   sf59-ios.unity <size> <sha256>
#include <CommonCrypto/CommonDigest.h>
#include <string.h>
#include <string>
#include "../d88/sifac_mobile.h"

namespace sifac_bank {
constexpr char name[]="sf59-ios.unity";

inline bool pinned(const std::string &index,size_t *size,std::string *sha) {
    for(size_t at=0;at<index.size();) {
        size_t end=index.find('\n',at);
        if(end==std::string::npos)end=index.size();
        char key[256],digest[80],extra;
        unsigned long long bytes=0;
        if(sscanf(index.substr(at,end-at).c_str(),"%255s %llu %79s %c",key,&bytes,digest,&extra)==3 && !strcmp(key,name)) {
            *size=size_t(bytes);*sha=digest;
            return true;
        }
        at=end+1;
    }
    return false;
}
// Maps the verified file. Returns nullptr, or why this set has no usable bank.
inline const char *open(const char *folder,sifac_mobile::Map &bank) {
    bank.clear();
    if(!*folder)return "no runtime folder";
    sifac_mobile::Map index;
    if(!index.read(folder,"index",1u<<20))return "no index";
    size_t size=0;
    std::string sha,actual;
    if(!pinned(std::string(reinterpret_cast<const char *>(index.data),index.size),&size,&sha))return "not in the index";
    if(!bank.read(folder,name,4u<<20))return "file missing";
    unsigned char raw[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_CTX digest;
    CC_SHA256_Init(&digest);
    CC_SHA256_Update(&digest,bank.data,CC_LONG(bank.size));
    CC_SHA256_Final(raw,&digest);
    for(unsigned char byte:raw) { actual+="0123456789abcdef"[byte>>4];actual+="0123456789abcdef"[byte&15]; }
    if(bank.size==size && actual==sha)return nullptr;
    bank.clear();
    return "file differs from the index";
}
}
