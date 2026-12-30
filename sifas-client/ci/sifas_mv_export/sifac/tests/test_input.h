#pragma once
// Hand-written evaluator input. Nothing here is a game or PS4 file: a test
// writes the few rows it needs, in the format the D88 loader accepts.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <sys/stat.h>
#include <vector>
#include <zlib.h>

#define CHECK(value) do { if(!(value)) { \
    fprintf(stderr,"%s:%d: %s\n",__FILE__,__LINE__,#value);std::exit(1); } } while(0)

namespace test_input {
constexpr char st003[]="sfbody_st003_0123456789abcdef";
constexpr char st011[]="sfbody_st011_fedcba9876543210";
using Words=std::vector<uint32_t>;
struct Cue { uint32_t frame,duration,opcode,type,selector; };
struct Slot { uint32_t domain,type,efx,kind; };

inline void write(const std::string &path,const void *data,size_t size) {
    FILE *f=fopen(path.c_str(),"wb");
    CHECK(f && fwrite(data,1,size,f)==size && !fclose(f));
}
inline void text(const std::string &path,const std::string &value) { write(path,value.data(),value.size()); }
inline Words song(uint32_t id,uint32_t lead,uint32_t durationUs,const std::vector<Cue> &cues) {
    Words w{0x31474e53,1,id,0,lead,uint32_t(cues.size())};
    for(uint32_t i=0;i<cues.size();++i)
        for(uint32_t v:{i,cues[i].frame,cues[i].duration,cues[i].opcode,cues[i].type,cues[i].selector})w.push_back(v);
    for(uint32_t v:{0x32474e53u,uint32_t(cues.size()),durationUs,5u})w.push_back(v);
    for(size_t i=0;i<cues.size();++i) { w.push_back(32801);w.push_back(0); }
    return w;
}
inline Words stage(uint32_t id,const std::vector<Slot> &slots) {
    Words w{0x31475453,1,id,0,0,uint32_t(slots.size())};
    for(const auto &s:slots)for(uint32_t v:{s.domain,s.type,0u,0u,s.efx,s.kind})w.push_back(v);
    for(uint32_t v:{0x32475453u,uint32_t(slots.size()),0u,0u})w.push_back(v);
    w.resize(w.size()+2*slots.size());
    return w;
}
struct Writer {
    std::string folder;
    std::vector<uint8_t> rows;
    uint32_t count=0;
    explicit Writer(std::string path):folder(std::move(path)) {
        for(const char *part:{"","/inputs","/inputs/songs","/inputs/stages"})mkdir((folder+part).c_str(),0700);
    }
    void add(uint32_t type,uint32_t id,const std::string &key,const std::string &name,const Words &data) {
        const size_t size=data.size()*4;
        write(folder+"/"+name,data.data(),size);
        uint32_t head[4]={type,id,uint32_t(size),
            uint32_t(crc32(0,reinterpret_cast<const Bytef *>(data.data()),uInt(size)))};
        char label[256]{};
        snprintf(label,sizeof(label),"%s",key.c_str());
        const auto *p=reinterpret_cast<const uint8_t *>(head);
        rows.insert(rows.end(),p,p+sizeof(head));
        rows.insert(rows.end(),label,label+sizeof(label));
        ++count;
    }
    void finish(const std::string &links) {
        uint32_t head[4]={0x31434653,272,count,uint32_t(crc32(0,rows.data(),uInt(rows.size())))};
        std::vector<uint8_t> file(sizeof(head)+rows.size());
        std::memcpy(file.data(),head,sizeof(head));
        std::memcpy(file.data()+sizeof(head),rows.data(),rows.size());
        write(folder+"/client.idx",file.data(),file.size());
        text(folder+"/stage-links.tsv",links);
    }
};
// The request's reference case: op299 at frame 1716 lights EFX 10 on st003.
inline void reference(const std::string &folder) {
    Writer w(folder);
    w.add(1,220,"song","inputs/songs/0220.bin",song(220,4768,122384127,{
        {0,7247,299,2,0},{1,1714,299,1,0},{1716,1138,299,0,0},{2854,4381,299,1,0},{4768,2491,299,1,0},{4768,2491,299,2,0}}));
    w.add(1,221,"song","inputs/songs/0221.bin",song(221,1000,60000000,{{60,600,299,0,0}}));
    w.add(2,3,st003,"inputs/stages/st003.bin",stage(3,{
        {1,0,10,4},{1,2,15,4},{0,0,0,4},{0,0,0,4},{1,1,32,4},{0,0,0,4},{0,0,0,4},{0,0,0,4},
        {0,0,0,4},{0,0,0,4},{0,0,0,2},{0,0,0,2},{0,0,0,2},{0,0,0,2},{1,1,54,2},{1,1,55,2}}));
    w.add(2,11,st011,"inputs/stages/st011.bin",stage(11,{{0,0,0,4}}));
    w.finish("# live_id\tlive_3d_asset_id\tstage_model\tscene_name\n"
             "93220\t9322002\t"+std::string(st003)+"\tbg0006_01_s1\n"
             "93220\t9322001\t"+std::string(st011)+"\tbg0006_01_s1\n"
             "93220\t9322009\t"+std::string(st003)+"\tbg0001_01\n"
             "93221\t9322101\t"+std::string(st003)+"\tbg0006_01_s1\n"
             "93222\t9322201\t"+std::string(st003)+"\tbg0006_01_s1\n");
}
}
