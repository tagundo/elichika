#include "test_input.h"
#include "../d88/sifac_mobile.h"

int main(int argc,char **argv) {
    using namespace sifac_mobile;
    CHECK(argc==2);
    const std::string root=argv[1],folder=root+"/effects";
    CHECK(mkdir(folder.c_str(),0700)==0);
    const std::string key(64,'a'),file=folder+"/"+key+".rgb";
    const std::string data="verified pixels";
    test_input::text(file,data);
    Entry entry{4,ids[0],uint32_t(data.size()),uint32_t(crc32(0,
        reinterpret_cast<const Bytef*>(data.data()),data.size())),{}};
    std::strcpy(entry.key,key.c_str());
    EffectPool pool;
    auto read=[&](unsigned song=220,const char *stage="A"){
        return pool.acquire(0,root.c_str(),song,stage,entry);
    };
    auto first=read(),second=read();
    CHECK(first && first==second);
    first.reset();
    CHECK(!std::memcmp(second->bytes.data,data.data(),data.size()));
    entry.crc^=1;
    CHECK(!read());
    entry.crc^=1;
    auto changed=read(221),otherStage=read(221,"B");
    CHECK(changed && otherStage && changed!=second && otherStage!=changed);
    // Atomic repair: the old consumer must keep the old mapping, even when
    // a replacement of the same size is corrupt.
    auto before=read();
    CHECK(before && before==read());
    test_input::text(file+".tmp",std::string(data.size(),'x'));
    CHECK(rename((file+".tmp").c_str(),file.c_str())==0);
    CHECK(!read() && !std::memcmp(before->bytes.data,data.data(),data.size()));
    test_input::text(file+".tmp",data);
    CHECK(rename((file+".tmp").c_str(),file.c_str())==0);
    auto repaired=read();
    CHECK(repaired && repaired!=before && repaired==read());
    CHECK(rename(file.c_str(),(file+".real").c_str())==0 && !read());
    CHECK(symlink((file+".real").c_str(),file.c_str())==0 && !read());
    repaired.reset();
    CHECK(pool.slots[0].expired());
    return 0;
}
