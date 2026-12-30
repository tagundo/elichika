// Evaluate every row of an installed stage-links.tsv with its real packets.
#include "../sifac_cue_player.h"
#include "test_input.h"
#include "../d88/sifac_mobile.h"

int main(int count,char **args) {
    CHECK(count==2);
    const std::string folder=args[1];
#ifdef SIFAC_CHECK_FIXTURE
    test_input::reference(folder); // Contains valid links and a linked song with no packet.
#endif
    FILE *file=fopen((folder+"/stage-links.tsv").c_str(),"r");
    CHECK(file);
    char line[512];
    int bound=0,rejected=0;
    while(fgets(line,sizeof(line),file)) {
        int live=0,asset=0;
        if(line[0]=='#' || line[0]=='\n')continue;
        if(sscanf(line,"%d\t%d",&live,&asset)!=2){++rejected;continue;}
        sifac_mobile::EffectPool pool;
        sifac_cues::Player player(&pool);
        player.setFolder(folder);
        const sifac_cues::Scene scene{1,1,live,asset};
        if(player.update(scene,0)==sifac_cues::Result::Rejected) {
            printf("live %d asset %d rejected: %s\n",live,asset,player.reason());++rejected;continue;
        }
        ++bound;
        // The renderer must reuse the verified cue mappings. Both bindings
        // own a reference, the pool owns none.
        auto renderer=std::make_unique<sifac_mobile::Session>();
        CHECK(renderer->load(args[1],live-93000,player.stageModel().c_str(),&pool));
        for(auto &effect:renderer->effects)if(effect)CHECK(effect.use_count()==2);
        renderer->clear();
        for(auto &slot:pool.slots)CHECK(slot.use_count()<=1);
        sifac_cues::Player other;               // the game loaded another stage than the table names
        other.setFolder(folder);
        other.setStage("sfbody_st000_0000000000000000");
        CHECK(other.update(scene,0)==sifac_cues::Result::Rejected && !std::strcmp(other.reason(),"stage-link-stale"));
        const auto windows=player.windows();
        for(size_t i=0;i<windows.size();++i) {
            player.update(scene,windows[i].start/3000);CHECK(player.on(i));
            if(windows[i].start>0) { player.update(scene,(windows[i].start-1)/3000);CHECK(!player.on(i)); }
        }
        player.clear("test");
        for(auto &slot:pool.slots)CHECK(slot.expired());
    }
    fclose(file);
    printf("%d pair(s) evaluated, %d rejected\n",bound,rejected);
    return bound && !rejected ? 0 : 1;
}
