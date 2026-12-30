#pragma once
// Which files of a sifac-runtime folder are in use. The server and the
// standalone app's download put complete sets below sets/ and switch by
// replacing 'current'. client.idx right in the folder is the older layout.
#include <sys/stat.h>
#include <cstdint>
#include <cstdio>
#include <string>

#if defined(SIFAS_STANDALONE)
// SIFACRuntimeSync.mm: ask the server for these files again. Returns at once.
extern "C" void SIFACRuntimeSyncRequest(void);
#endif

namespace sifac_runtime {

inline bool setName(const std::string &name) {
    return name.size()==20 && !name.compare(0,4,"set-") &&
        name.find_first_not_of("0123456789abcdef",4)==std::string::npos;
}

// The set's folder, or "" when there is none to use.
inline std::string activeSet(const std::string &root) {
    struct stat info;
    FILE *file=fopen((root+"/current").c_str(),"rb");
    if(!file)return stat((root+"/client.idx").c_str(),&info)?std::string():root;
    char text[24];
    std::string name(text,fread(text,1,sizeof(text),file));
    fclose(file);
    if(!name.empty() && name.back()=='\n')name.pop_back();
    const std::string set=root+"/sets/"+name;
    return setName(name) && !stat((set+"/client.idx").c_str(),&info)?set:std::string();
}

// Changes when another set becomes active. One or two stat() calls.
inline uint64_t stamp(const std::string &root) {
    struct stat info;
    if(stat((root+"/current").c_str(),&info) && stat((root+"/client.idx").c_str(),&info))return 0;
#if defined(__APPLE__)
    const auto &time=info.st_mtimespec;
#else
    const auto &time=info.st_mtim;
#endif
    return (uint64_t(info.st_ino)<<32)^(uint64_t(time.tv_sec)*1000000000u+uint64_t(time.tv_nsec));
}

}
