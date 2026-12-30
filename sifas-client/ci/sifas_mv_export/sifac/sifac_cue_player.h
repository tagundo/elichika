#pragma once
// One SIFAC cue evaluator for every iOS product and both playback paths.
// It owns no game object and draws nothing: a caller hands over the song time
// the game (or the offline MP4 path) has already settled, and reads back which
// stage effects are on. d88/ holds the Android D88 evaluator it runs.
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string>
#include <vector>
#include "sifac_runtime_set.h"

namespace sifac_mobile { struct EffectPool; }
namespace sifac_cues {

// Everything that makes one loaded MV distinct. No song, stage or asset number
// is known to this code: stage-links.tsv ties a live and its 3D asset to a stage.
struct Scene {
    int32_t director=0;  // Object.GetInstanceID of the live LiveDirector
    int64_t state=0;     // StateObject.LiveMv.UniqId
    int32_t live=0;      // LiveMv.liveMaster
    int32_t asset=0;     // m_live_3d_asset.id the scene was loaded with
    bool operator==(const Scene &o) const {
        return director==o.director && state==o.state && live==o.live && asset==o.asset;
    }
};

// The D88 evaluator that decides when an effect is on.
enum class Engine : uint8_t { Emitter, Motion, Beam, Light, Lane, Panel, Spot, Screen };
const char *name(Engine);

struct Window {
    uint32_t efx,slot,kind,opcode,source;
    Engine engine;
    double start,stop;   // 1/3000 s of song time, stop exclusive
};

enum class Result {
    Inactive,   // not a SIFAC MV, or no scene
    Rejected,   // a SIFAC MV that cannot be evaluated; see reason()
    Same,       // bound, and this song time was already evaluated
    Sampled     // bound and evaluated
};

class Player {
public:
    using Log=void (*)(void *context,const char *line);
    // An optional pool belongs to the playback host and must outlive the player.
    explicit Player(sifac_mobile::EffectPool *effects=nullptr);
    ~Player();
    Player(const Player &)=delete;
    Player &operator=(const Player &)=delete;

    // Live ids that can carry a SIFAC song (the D88 range).
    static bool accepts(int32_t live);
    void setLog(Log,void *context);
    // Directory with client.idx, inputs/ and stage-links.tsv. Read at bind only.
    void setFolder(const std::string &path);
    // Stage model the game itself loaded for the scene. A stage table written
    // for other masterdata is refused at bind. Not checked while empty.
    void setStage(const std::string &model);

    // seconds is absolute song time. Evaluation depends on it alone, so a
    // repeated call, a pause, a seek or a different frame rate cannot advance
    // or lose a cue.
    Result update(const Scene &scene,double seconds);
    // The caller could not read the scene this time. Like D88, keep the state.
    void miss(const char *issue);
    // Normal playback and MP4 export share a binding but not a position.
    void setOffline(bool offline);
    // Forget the song. The next update binds again.
    void clear(const char *reason);

    bool bound() const;
    bool offline() const;
    const char *reason() const;             // why there is no binding, or ""
    const Scene &scene() const;
    const std::string &stageModel() const;
    double seconds() const;                 // last evaluated song time, or -1
    static double cueTick(double seconds);  // 1/3000 s, on D88's float clock
    const std::vector<Window> &windows() const;
    bool on(size_t window) const;

private:
    struct State;
    std::unique_ptr<State> s;
};

}
