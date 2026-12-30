// The standalone app's download, as it runs for an http:// server.
//   runtime_sync_tool ROOT URL INDEX_SHA256 [STOP] [full]
// STOP ends the process at that rename, link, fsync, unlink or request.
#include <cstdio>
#include <cstdlib>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <filesystem>
#include <vector>
#include <cerrno>
#include <cstring>
#include <sys/statvfs.h>
#include <CommonCrypto/CommonDigest.h>

int stopAt,steps;
template<class T> T step(T value) { if(++steps==stopAt)_exit(9);return value; }
#define rename(...) (step(0),::rename(__VA_ARGS__))
#define link(...) (step(0),::link(__VA_ARGS__))
#define fsync(...) (step(0),::fsync(__VA_ARGS__))
#define unlink(...) (step(0),::unlink(__VA_ARGS__))
#include "../sifac_runtime_sync.cpp"
#undef rename
#undef link
#undef fsync
#undef unlink

#include "../sifac_http.h"

namespace {
struct Stepped : sifac_runtime::Http {
    using Http::Http;
    int get(const char *path,std::string *body,size_t limit) override { step(0);return Http::get(path,body,limit); }
    int download(const char *path,const std::string &file,uint64_t offset,uint64_t size) override {
        step(0);return Http::download(path,file,offset,size);
    }
};
}
int main(int argc,char **argv) {
    if(argc<4)return 2;
    stopAt=argc>4?atoi(argv[4]):0;
    Stepped server(argv[2]);
    std::string note;
    const auto outcome=sifac_runtime::sync(argv[1],server,&note,*argv[3]?argv[3]:sifac_runtime::indexSha256,
                                           argc>5 && !strcmp(argv[5],"full"));
    const char *names[]={"none","current","updated","failed"};
    printf("%s %d %s\n",names[int(outcome)],steps,note.c_str());
    printf("%s\n",sifac_runtime::activeSet(argv[1]).c_str());
}
