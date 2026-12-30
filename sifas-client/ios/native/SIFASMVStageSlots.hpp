#pragma once
#include <cstddef>
#include <cstdint>
#include <string>

namespace elichika::stageSlots {
// Picker IDs are distinct from the stage models and the three 3D asset IDs.
// Use the picker's own list indices, even when its rows are reordered.
constexpr int ids[]={1000702,1000801,1000601};
constexpr int suffix[]={2,1,3};
inline int slot(int id) {
    for(int i=0;i<3;++i) if(ids[i]==id)return i;
    return -1;
}
// Existing GL camera observations, keyed by the full live ID and stage.
// This is an advisory for the picker, never a filter or a camera change.
struct Obstruction { int live,stage,level,second; };
constexpr Obstruction obstructions[]={
    {93520,6,1,64}, {93720,9,1,106}, {94230,109,2,111}, {94300,109,1,66},
    {94550,109,1,69}, {94900,105,1,22}, {94900,111,1,22}, {94900,112,1,22}
};
inline Obstruction obstruction(int live,int stage) {
    for(const auto &hit:obstructions)if(hit.live==live && hit.stage==stage)return hit;
    return {};
}
struct Picker {
    int live=0,identity=0,current=0,available=0;
    int index[3]={-1,-1,-1};
    bool row(int id,int position,bool locked,bool selected) {
        int i=slot(id);
        if(i<0||position<0||position>=64||index[i]>=0||(selected&&(current||locked)))return false;
        index[i]=position;
        if(!locked)available|=1<<i;
        if(selected)current=id;
        return true;
    }
    bool valid() const {
        return live>=93001&&live<=94999&&identity!=0&&current!=0&&
               index[0]>=0&&index[1]>=0&&index[2]>=0;
    }
    int target(int expectedLive,int expectedPicker,int expectedCurrent,int requested) const {
        int i=slot(requested);
        if(!valid()||live!=expectedLive||identity!=expectedPicker||current!=expectedCurrent||
           i<0||!(available&(1<<i))||current==requested)return -1;
        return index[i];
    }
};
// stage-links.tsv supplies display names only. Never let a server-supplied
// number select a picker row, and suppress ambiguous or malformed labels.
struct Models {
    int number[3]={};
    int single=0;
    enum class Source { game, changed, synced, unavailable };
    // The installer either keeps the three assets or collapses them to
    // outdoor. Never fill a missing slot with a different revision's data.
    Source reconcile(const int (&game)[3]) {
        if(!game[0]&&!game[1]&&!game[2])return single||number[0]?Source::synced:Source::unavailable;
        if(game[0]>0&&game[1]>0&&game[2]>0) {
            bool changed=single!=0;
            for(int i=0;i<3;i++) {
                if(number[i]&&number[i]!=game[i])changed=true;
                number[i]=game[i];
            }
            single=0;
            return changed?Source::changed:Source::game;
        }
        // Only name the one known model once, never infer the other slots.
        if(single&&game[1]==single&&game[0]<0&&game[2]<0)return Source::synced;
        *this={};
        return Source::unavailable;
    }
    bool read(int live,const std::string &text) {
        *this={};
        if(live<93001||live>94999||text.empty()||text.size()>1048576||text.find('\0')!=std::string::npos)return false;
        const auto prefix=std::to_string(live)+"\t";
        Models found;
        for(size_t start=0;start<text.size();) {
            size_t end=text.find('\n',start);
            if(end==std::string::npos)end=text.size();
            std::string line=text.substr(start,end-start);
            start=end+1;
            if(line.compare(0,prefix.size(),prefix))continue;
            int i=0;
            for(;i<3;++i) {
                const auto key=prefix+std::to_string(live*100+suffix[i])+"\tsfbody_st";
                if(line.compare(0,key.size(),key))continue;
                size_t k=key.size();
                if(found.number[i]||line.size()<k+20||line[k+3]!='_'||line.substr(k+20)!="\tbg0006_01_s1")return false;
                for(size_t j=0;j<3;j++){
                    char c=line[k+j];
                    if(c<'0'||c>'9')return false;
                    found.number[i]=10*found.number[i]+c-'0';
                }
                if(!found.number[i])return false;
                for(size_t j=4;j<20;j++) {
                    char c=line[k+j];
                    if(!(c>='0'&&c<='9')&&!(c>='a'&&c<='f'))return false;
                }
                break;
            }
            if(i==3)return false;
        }
        // Identical assignments may collapse to one asset. Show the
        // synced model once without inferring assignments for missing rows.
        if(found.number[1]&&!found.number[0]&&!found.number[2]) {
            single=found.number[1];
            return true;
        }
        for(int n:found.number)if(!n)return false;
        *this=found;
        return true;
    }
};
}
