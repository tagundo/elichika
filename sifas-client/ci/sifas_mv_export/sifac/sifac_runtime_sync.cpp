#include "sifac_runtime_sync.h"
#include "sifac_runtime_set.h"

#include <CommonCrypto/CommonDigest.h>
#include <fcntl.h>
#include <sys/statvfs.h>
#include <unistd.h>
#include <cerrno>
#include <cstring>
#include <filesystem>
#include <vector>

// The songs of the Japanese game have stages of their own (handler/sifac_runtime).
#if defined(SIFAS_MV_JP)
#define SIFAC_RUNTIME_URL "/sifac/runtime/jp/"
#else
#define SIFAC_RUNTIME_URL "/sifac/runtime/"
#endif

namespace sifac_runtime {
const char indexSha256[]="100b467a06cacea50be37f0abe2aab2575b5caa83508bbc3011673a6bc41093c";

namespace {
namespace fs=std::filesystem;
constexpr size_t tableLimit=1u<<20;
constexpr uint64_t reserve=32u<<20;

struct Digest {
    CC_SHA256_CTX context;
    Digest() { CC_SHA256_Init(&context); }
    void add(const void *data,size_t size) { CC_SHA256_Update(&context,data,CC_LONG(size)); }
    std::string hex() {
        unsigned char raw[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256_Final(raw,&context);
        std::string text;
        for(unsigned char byte:raw) {
            text+="0123456789abcdef"[byte>>4];
            text+="0123456789abcdef"[byte&15];
        }
        return text;
    }
};
std::string sha256(const std::string &data) { Digest d;d.add(data.data(),data.size());return d.hex(); }

struct Entry { std::string key,sha; uint64_t size; };

uint64_t sizeOf(const std::string &path) {
    struct stat info;
    return !lstat(path.c_str(),&info) && S_ISREG(info.st_mode)?uint64_t(info.st_size):UINT64_MAX;
}
bool verified(const std::string &path,const Entry &entry) {
    if(sizeOf(path)!=entry.size)return false;
    FILE *file=fopen(path.c_str(),"rb");
    if(!file)return false;
    Digest digest;
    std::vector<char> block(1u<<18);
    while(size_t n=fread(block.data(),1,block.size(),file))digest.add(block.data(),n);
    const bool good=!ferror(file);
    fclose(file);
    return good && digest.hex()==entry.sha;
}
bool contents(const std::string &path,std::string *text) {
    FILE *file=fopen(path.c_str(),"rb");
    if(!file)return false;
    text->resize(tableLimit);
    text->resize(fread(&(*text)[0],1,tableLimit,file));
    const bool good=!ferror(file);
    fclose(file);
    return good;
}
bool flush(const std::string &path) {
    const int file=open(path.c_str(),O_RDONLY);
    if(file<0)return false;
    const bool good=!fsync(file);
    close(file);
    return good;
}
bool replace(const std::string &path,const std::string &data) {
    const std::string part=path+".part";
    FILE *file=fopen(part.c_str(),"wb");
    if(!file)return false;
    bool good=fwrite(data.data(),1,data.size(),file)==data.size() && !fflush(file) && !fsync(fileno(file));
    good=!fclose(file) && good;
    return good && !rename(part.c_str(),path.c_str());
}
bool parents(const std::string &path) {
    std::error_code error;
    fs::create_directories(fs::path(path).parent_path(),error);
    return !error;
}

// "name":"value" of the server's flat JSON answer; every value is hex or a set name.
std::string field(const std::string &json,const char *name) {
    size_t at=json.find('"'+std::string(name)+'"');
    if(at==std::string::npos || (at=json.find(':',at))==std::string::npos || (at=json.find('"',at))==std::string::npos)
        return {};
    const size_t end=json.find('"',at+1);
    return end==std::string::npos?std::string():json.substr(at+1,end-at-1);
}
bool entries(const std::string &index,std::vector<Entry> &list) {
    for(size_t at=0;at<index.size();) {
        const size_t end=index.find('\n',at),first=index.find(' ',at),second=index.find(' ',first+1);
        if(end==std::string::npos || first>end || second>end)return false;
        Entry entry{index.substr(at,first-at),index.substr(second+1,end-second-1),
            strtoull(index.c_str()+first,nullptr,10)};
        if(entry.key.empty() || entry.key[0]=='/' || entry.key.find("..")!=std::string::npos || entry.sha.size()!=64)
            return false;
        list.push_back(std::move(entry));
        at=end+1;
    }
    return !list.empty();
}
// Check the small tables on every sync. A user-requested retry also reads the
// large payloads; automatic checks normally only need their sizes.
bool complete(const std::string &set,const char *indexSha,const std::string &linksSha,bool full) {
    std::string index,links;
    std::vector<Entry> list;
    if(sizeOf(set+"/.repair")!=UINT64_MAX || sizeOf(set+"/index")>tableLimit || !contents(set+"/index",&index) || sha256(index)!=indexSha ||
       sizeOf(set+"/stage-links.tsv")>tableLimit || !contents(set+"/stage-links.tsv",&links) ||
       sha256(links)!=linksSha || fs::path(set).filename()!="set-"+sha256(index+links).substr(0,16) ||
       !entries(index,list))return false;
    for(const auto &entry:list) {
        const std::string path=set+'/'+entry.key;
        if(full || entry.key=="client.idx") {
            if(!verified(path,entry))return false;
        } else if(sizeOf(path)!=entry.size)return false;
    }
    return true;
}
// Files that are already mapped stay readable; the next song reads the new set.
void keepOnly(const std::string &root,const std::string &name) {
    std::error_code error;
    fs::remove_all(root+"/incoming",error);
    std::vector<fs::path> old;
    for(fs::directory_iterator item(root+"/sets",error),end;!error && item!=end;item.increment(error))
        if(item->path().filename()!=name)old.push_back(item->path());
    for(const auto &path:old)fs::remove_all(path,error);
}

bool fetch(Transport &transport,const Entry &entry,const std::string &path,std::string *note) {
    const std::string part=path+".part",source=SIFAC_RUNTIME_URL "files/"+entry.key;
    for(int attempt=0;attempt<2;++attempt) {
        uint64_t have=sizeOf(part);
        if(have>entry.size) { unlink(part.c_str());have=0; }
        if(have<entry.size || !entry.size) {
            const int status=transport.download(source.c_str(),part,have,entry.size);
            if((status!=200 && status!=206) || sizeOf(part)<entry.size) {
                *note=entry.key+": "+(status==200 || status==206?"incomplete":
                    status?"HTTP "+std::to_string(status):"no connection");
                return false;       // keep what arrived
            }
        }
        if(verified(part,entry) && flush(part) && !rename(part.c_str(),path.c_str()))return true;
        unlink(part.c_str());
    }
    *note=entry.key+": damaged";
    return false;
}
}

Outcome sync(const std::string &root,Transport &transport,std::string *note,const char *indexSha,bool full) {
    note->clear();
    auto failed=[&](const std::string &why) { if(note->empty())*note=why;return Outcome::Failed; };
    std::string answer,index,links;
    const int status=transport.get(SIFAC_RUNTIME_URL "current",&answer,4096);
    if(status==404)return Outcome::None;
    if(status!=200)return failed(status?"HTTP "+std::to_string(status):"no connection");
    const std::string name=field(answer,"set"),linksSha=field(answer,"links");
    if(!setName(name) || linksSha.size()!=64)return failed("unknown answer");
    if(field(answer,"index")!=indexSha)return failed("the server has other SIFAC files than this app needs");
    const std::string sets=root+"/sets",next=sets+'/'+name,incoming=root+"/incoming",previous=activeSet(root);
    const bool have=complete(next,indexSha,linksSha,full);
    if(have && previous==next) { keepOnly(root,name);return Outcome::Current; }
    // Remember a failed manual check even if the connection drops before
    // the first payload byte. A subsequent automatic check must retry it.
    const bool repair=!have && previous==next;
    if(repair && !replace(next+"/.repair","1"))return failed("repair marker");
    if(transport.get(SIFAC_RUNTIME_URL "index",&index,tableLimit)!=200 || sha256(index)!=indexSha)return failed("index");
    if(transport.get(SIFAC_RUNTIME_URL "stage-links.tsv",&links,tableLimit)!=200 || sha256(links)!=linksSha ||
       name!="set-"+sha256(index+links).substr(0,16))return failed("stage-links.tsv");
    std::vector<Entry> list;
    if(!entries(index,list))return failed("index rows");

    std::error_code error;
    if(!have) {
        // Repair an active set one file at a time, using verified .part files.
        // A dropped connection must not leave "current" pointing to a missing folder.
        const std::string &target=repair?next:incoming;
        if(!repair && fs::exists(next,error)) {
            fs::remove_all(incoming,error);
            if(rename(next.c_str(),incoming.c_str()))return failed(std::strerror(errno));
        }
        fs::create_directories(target,error);
        fs::create_directories(sets,error);
        std::vector<const Entry *> missing;
        uint64_t bytes=0;
        for(const auto &entry:list) {
            const std::string path=target+'/'+entry.key,old=previous+'/'+entry.key;
            if(verified(path,entry))continue;
            if(!repair)unlink(path.c_str());
            if(!parents(path))return failed(entry.key+": folder");
            if(!repair && !previous.empty() && verified(old,entry) && !link(old.c_str(),path.c_str()))continue;
            const uint64_t part=sizeOf(path+".part");
            bytes+=entry.size-(part<entry.size?part:0);
            missing.push_back(&entry);
        }
        struct statvfs disk;
        if(bytes && !statvfs(target.c_str(),&disk) && uint64_t(disk.f_bavail)*disk.f_frsize<bytes+reserve)
            return failed(std::to_string((bytes+reserve)>>20)+" MB free space needed");
        for(const Entry *entry:missing)if(!fetch(transport,*entry,target+'/'+entry->key,note))return Outcome::Failed;
        if(!replace(target+"/index",index) || !replace(target+"/stage-links.tsv",links) || !flush(target) ||
           (!repair && rename(target.c_str(),next.c_str())) || !flush(sets))return failed(std::strerror(errno));
    }
    if(!replace(root+"/current",name+"\n") || !flush(root))return failed(std::strerror(errno));
    if(repair && unlink((next+"/.repair").c_str()))return failed("repair marker");
    keepOnly(root,name);
    return Outcome::Updated;
}

}
