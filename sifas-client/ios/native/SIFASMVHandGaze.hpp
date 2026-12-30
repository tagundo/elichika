#pragma once
#include <cstdint>
// Shared GL / JP Android MV hand target schedule and weight rules.
// BTL op21 / op22. A cue names formation slots, never an actor array index.
// Times are timeline seconds * 3000, including song lead, end advance only.
namespace hand_gaze {
struct Cue {int live,begin,end;unsigned slot,dest,part,percent,speed; int previous,releaseEnd,releaseStart,priorPct,onset;};
constexpr Cue cues[]={
{93150,278915,290625,2,2,1,40,34,0,0,0,0,278915},
{93150,278915,290625,4,4,1,40,34,21,278975,278375,100,278915},
{93150,294165,309625,5,5,1,50,34,0,0,0,0,294165},
{93150,294915,306625,7,7,2,60,34,0,0,0,0,294915},
{93150,297165,306625,3,3,1,80,34,21,297725,297125,65,297165},
{93150,299915,306625,4,4,1,100,34,5,300475,299875,100,299915},
{93150,299915,306625,6,6,2,100,34,5,300475,299875,100,299915},
{93150,331415,337625,8,8,2,40,34,21,331975,331375,100,331415},
{93160,80157,93117,8,8,1,70,34,21,80217,79617,100,80157},
{93160,84657,89767,2,2,1,100,8,21,85217,84617,100,84657},
{93160,93407,96617,5,5,1,70,34,21,93967,93367,100,93407},
{93190,78499,81709,3,3,2,100,34,33,78559,77959,70,78499},
{93220,56354,59514,1,1,2,80,34,21,56614,56014,100,56354},
{93250,146312,154072,1,1,1,80,34,33,146472,145872,30,146312},
{93250,191312,195072,3,3,1,60,34,21,191472,190872,100,191312},
{93280,102386,114346,1,1,1,60,34,0,0,0,0,102386},
{93360,186288,199248,2,2,1,65,34,21,186348,185748,100,186288},
{93360,190788,197048,8,8,1,75,34,0,0,0,0,190788},
{93480,19899,35209,1,1,1,40,34,35,20459,19859,40,19899},
{93480,35209,35249,1,1,1,100,34,0,0,0,0,19899},
{93480,35249,45459,1,1,1,70,34,0,0,0,0,19899},
{93480,102499,109559,1,1,1,30,34,21,102559,101959,100,102499},
{93480,120199,127959,1,1,1,70,34,21,120759,120159,90,120199},
{93480,312999,324899,1,1,2,35,34,31,313059,312459,30,312999},
{93550,257042,259502,1,1,1,60,100,34,257602,257002,30,257042},
{93600,62915,66675,2,2,1,30,34,0,0,0,0,62915},
{93640,63359,69669,3,3,1,100,100,0,0,0,0,63359},
{93640,148209,153419,1,1,1,70,34,0,0,0,0,148209},
{93640,148209,155269,2,2,1,40,34,0,0,0,0,148209},
{93680,69878,71688,1,1,1,60,34,0,0,0,0,69878},
{93680,69878,71688,2,2,1,60,34,0,0,0,0,69878},
{93680,69878,71688,3,3,1,60,34,0,0,0,0,69878},
{93690,134478,138188,1,1,1,100,34,0,0,0,0,134478},
{93700,146541,152151,2,2,1,60,8,21,147001,146401,100,146541},
{93720,294784,302444,7,8,2,100,100,0,0,0,0,294784},
{93720,296284,302794,8,7,2,80,34,0,0,0,0,296284},
{94310,277296,282256,1,1,2,100,34,0,0,0,0,277296},
{94310,277296,282256,2,2,2,100,34,0,0,0,0,277296},
{94310,277596,282256,3,3,2,100,34,21,278006,277406,100,277596},
{94310,284696,289256,3,3,1,100,34,0,0,0,0,284696},
{94310,284696,290796,2,2,1,100,34,0,0,0,0,284696},
{94310,285046,290496,1,1,1,100,34,21,285606,285006,100,285046},
{94310,290496,295756,1,1,2,60,34,0,0,0,0,290496},
{94320,161307,165367,1,1,2,100,34,0,0,0,0,161307},
{94320,163807,165517,3,3,2,100,34,21,164367,163767,100,163807},
{94320,165407,167367,1,1,1,100,34,0,0,0,0,165407},
{94320,165557,167167,3,3,1,100,34,0,0,0,0,165557},
{94320,167207,169017,3,3,2,100,34,0,0,0,0,167207},
{94320,167407,168717,1,1,2,100,34,0,0,0,0,167407},
{94380,182000,189960,1,1,1,100,34,2,182310,181710,100,182000},
{94380,182000,189960,2,2,2,100,34,1,182310,181710,100,182000},
{94430,31892,42102,6,6,2,80,34,21,31952,31352,100,31892},
{94430,229142,234402,6,6,1,100,34,0,0,0,0,229142},
{94430,229142,234502,1,1,1,100,34,0,0,0,0,229142},
{94430,229142,234552,4,4,1,100,34,21,229202,228602,100,229142},
{94430,229142,234602,7,7,1,100,34,21,229202,228602,80,229142},
{94430,229142,235252,5,5,1,100,34,0,0,0,0,229142},
{94430,229642,234602,3,3,1,100,34,36,229702,229102,40,229642},
{94430,229642,234602,9,9,1,100,34,36,229702,229102,40,229642},
{94430,230392,234702,2,2,1,100,34,35,230952,230352,45,230392},
{94430,231142,234852,8,8,1,100,34,35,231702,231102,45,231142},
{94430,234642,238602,3,3,2,100,34,0,0,0,0,234642},
{94430,235142,238452,8,8,2,100,34,0,0,0,0,235142},
{94430,235492,239052,1,1,2,100,34,21,236052,235452,100,235492},
{94430,235542,238752,5,5,2,100,34,0,0,0,0,235542},
{94430,235542,240602,7,7,2,100,34,21,236102,235502,100,235542},
{94430,235742,238402,2,2,2,100,34,21,236302,235702,100,235742},
{94430,235742,238702,6,6,2,100,34,21,236302,235702,100,235742},
{94430,235842,238852,4,4,2,100,34,21,236402,235802,100,235842},
{94430,235942,238602,9,9,2,100,34,21,236502,235902,100,235942},
{94430,249142,253852,1,1,2,100,34,0,0,0,0,249142},
{94430,249142,253852,2,2,2,100,34,21,249702,249102,50,249142},
{94430,249142,253852,5,5,2,100,34,21,249202,248602,50,249142},
{94430,249642,253852,7,7,2,100,34,31,250202,249602,100,249642},
{94430,249742,253852,3,3,2,100,34,0,0,0,0,249742},
{94430,249892,253852,8,8,2,100,34,21,250452,249852,100,249892},
{94430,249892,253852,9,9,2,100,34,0,0,0,0,249892},
{94430,250042,254602,6,6,2,100,34,21,250602,250002,100,250042},
{94500,113977,121587,1,1,1,70,34,21,114187,113587,100,113977},
{94500,121777,125987,1,1,2,70,8,0,0,0,0,121777},
{94500,293027,296937,1,1,1,40,34,21,293487,292887,100,293027},
{94520,180050,185260,1,1,2,50,100,21,180310,179710,100,180050},
{94520,258650,265710,1,1,1,80,100,21,258660,258060,100,258650},
{94530,143180,148140,1,1,1,70,100,0,0,0,0,143180},
{94550,79510,89570,1,1,1,100,34,36,80070,79470,50,79510},
{94550,327710,330520,1,1,2,55,34,35,328270,327670,55,327710},
{94910,315668,316128,2,1,2,100,34,0,0,0,0,315668},
{94910,315818,317478,1,2,2,50,34,0,0,0,0,315818},
{94930,81784,87644,1,1,1,30,8,33,82344,81744,60,81784},
{94930,120384,121594,1,1,1,100,34,21,120944,120344,70,120384},
{94930,120384,121694,2,2,2,100,34,0,0,0,0,120384},
{94940,158552,163262,1,1,1,70,34,21,158612,158012,100,158552},
};
constexpr unsigned size=sizeof(cues)/sizeof(cues[0]);
constexpr bool valid(){
 for(unsigned i=0;i<size;++i){
  auto &c=cues[i];
  if(c.live<=93000||c.live>102999||c.begin<0||c.end<=c.begin||
     !c.slot||c.slot>9||!c.dest||c.dest>9||!c.part||c.part>2||
     !c.percent||c.percent>100)return false;
  if(c.onset>c.begin||!(c.speed==8||c.speed==34||c.speed==100))return false;
  if(c.previous && (c.slot!=c.dest||c.releaseStart>c.begin||
     c.releaseEnd<=c.begin||c.releaseEnd>c.end||c.priorPct<1||c.priorPct>100))return false;
  if(i&&(cues[i-1].live>c.live||(cues[i-1].live==c.live&&cues[i-1].begin>c.begin)))return false;
  for(unsigned j=0;j<i;j++)if(cues[j].live==c.live&&cues[j].slot==c.slot&&cues[j].end>c.begin)return false;
 }
 return true;
}
static_assert(valid());
template<class F>void each(int live,double sec,F visit){
 if(!(sec>=0&&sec<3600))return;
 const double now=sec*3000.+1e-7;
 unsigned first=0; // the table is sorted by song, see valid()
 for(unsigned n=size;n;){const unsigned half=n/2;if(cues[first+half].live<live){first+=half+1;n-=half+1;}else n=half;}
 for(unsigned i=first;i<size;++i){
  auto &c=cues[i];
  if(c.live!=live||c.begin>now)break;
  if(now<c.end)visit(c,now);
 }
}
struct Input {
 unsigned count=0;
 int type=0;
 float rate=0;
 void observe(int id,float mix){if(id){++count;type=id;rate=mix;}}
 float resolve(const Cue& c,double now)const{
  if(!(c.begin<=now && now<c.end))return 0.f;
  if(c.slot==c.dest){
   // The only overlap permitted is a verified easing tail from the
   // immediately preceding source cue. Preserve its actual live input.
   if(count && (count!=1||!c.previous||type!=c.previous||
      now<c.releaseStart||now>=c.releaseEnd||
      !(rate>=0.f&&rate<=1.f&&rate<=float(c.priorPct)/100.f+.00001f)))return 0.f;
   // Absolute time prevents repeated export samples from advancing state.
   // Only the incoming target is ramped, not a second copy of the old one.
   const int steps=1+int((now-c.onset)/50.);
   float rest=1.f;
   // At the slowest speed (8%) the residual after 256 steps is < 6e-10.
   for(int i=0;i<steps&&i<256;++i)rest*=1.f-float(c.speed)/100.f;
   const float incoming=(float(c.percent)/100.f)*(1.f-rest);
   const float room=count?1.f-rate:1.f;
   return incoming<room?incoming:room;
  }
  // A cross-member cue already has a GL clip. Keep its live transition.
  if(count!=1||type!=int(c.dest)||!(rate>0.f&&rate<=1.f))return 0.f;
  return rate;
 }
};
// Evaluate on the same settled timeline as stage cues. A target is a request,
// never proof the character moved. Only a verified mixer can supply Input.
struct Targets {
    int live=0,director=0,asset=0;
    int64_t state=0;
    bool mp4=false;
    unsigned total=0,seen=0,count=0;
    const Cue *slots[9]{};
    bool visited[size]{},sent[size]{};
    unsigned sentCount=0,restoreFailures=0;
    void submitted(const Cue &cue) {
        const auto index=&cue-cues;
        if(!sent[index]){sent[index]=true;++sentCount;}
    }
    double tick=0;
    void begin(int id,int owner,int model,int64_t token,bool offline) {
        *this={};
        live=id;director=owner;asset=model;state=token;mp4=offline;
        for(const auto &cue:cues)if(cue.live==live)++total;
    }
    void sample(int id,int owner,int model,int64_t token,bool offline,double seconds) {
        if(!id||!owner||!model||!token||!(seconds>=0&&seconds<3600)){*this={};return;}
        if(live!=id||director!=owner||asset!=model||state!=token||mp4!=offline)
            begin(id,owner,model,token,offline);
        count=0;
        for(auto &slot:slots)slot=nullptr;
        tick=seconds*3000.+1e-7;
        if(!total)return;
        each(live,seconds,[&](const Cue &c,double at){
            tick=at;
            const auto index=&c-cues;
            if(!visited[index]){visited[index]=true;++seen;}
            slots[c.slot-1]=&c;
            ++count;
        });
    }
    const Cue *forSlot(unsigned slot) const {
        return slot>=1&&slot<=9?slots[slot-1]:nullptr;
    }
    float weight(unsigned slot,const Input &input) const {
        auto *c=forSlot(slot);
        return c?input.resolve(*c,tick):0.f;
    }
};
}

namespace {
hand_gaze::Targets playbackGaze, exportGaze;
template<class Player> inline void sampleHandGaze(const Player *player,void *manager,void *source,bool offline) {
    auto &targets=offline?exportGaze:playbackGaze;
    if (!player||!player->bound()) { targets={};return; }
    if (!manager||manager!=source)return;
    const auto &scene=player->scene();
    targets.sample(scene.live,scene.director,scene.asset,scene.state,offline,player->seconds());
}
}
