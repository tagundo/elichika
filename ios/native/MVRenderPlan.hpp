#pragma once
#include <cstdint>
namespace elichika {
struct MVRenderPlan {
    uint32_t width, height;
    bool valid() const { return width && height; }
};
// Shared by the integrated player and the standalone export form.
constexpr uint32_t mvShortEdges[] = {720, 1080, 1440, 2160};
constexpr uint32_t mvPresetCount = sizeof(mvShortEdges)/sizeof(mvShortEdges[0]);
constexpr MVRenderPlan mvPreset(int64_t index, bool landscape) {
    if (index < 0 || index >= mvPresetCount) return {};
    const uint32_t edge = mvShortEdges[index], other = edge * 16 / 9;
    return landscape ? MVRenderPlan{other,edge} : MVRenderPlan{edge,other};
}
constexpr bool mvPresetEdge(uint64_t edge) {
    for (auto value : mvShortEdges) if (edge == value) return true;
    return false;
}
// Render the full scene, including the last overlay, at twice the file's
// dimensions. Keep both encoder and CPU readback at the requested file size.
// Bound all scaled dimensions before multiplication. No silent quality change.
constexpr MVRenderPlan mvRenderPlan(uint32_t width, uint32_t height, bool best, uint64_t physicalBytes) {
    if (width < 16 || height < 16 || (width|height)&1 || width>INT32_MAX || height>INT32_MAX) return {};
    if (!best) return {width,height};
    // Budget for camera, depth, post-processing and split-screen targets.
    if (width > 4096 || height > 4096 || uint64_t(width)*height*4*128 > physicalBytes/4) return {};
    return {width*2, height*2};
}

constexpr uint32_t mvRenderQuarters[] = {8,6,5};

// Budget for multisampled color and depth in addition to the existing
// per-pixel estimate. Never trade away the selected scene scale for MSAA.
// A zero result leaves the game's own sampling decision untouched.
constexpr bool mvSampleCount(uint32_t n) { return n==2 || n==4 || n==8; }
constexpr uint32_t mvSamples(MVRenderPlan scene,uint32_t supported,uint64_t physical,uint64_t available) {
    if (scene.width<16 || scene.height<16 || scene.width>8192 || scene.height>8192 ||
        ((scene.width|scene.height)&1)) return 0;
    const uint64_t pixels=uint64_t(scene.width)*scene.height;
    const uint64_t allowance=available-available/4;
    for (uint32_t n=8;n>=2;n/=2) {
        const uint64_t needed=pixels*(128+8*n);
        if ((supported&n) && needed<=physical/4 && needed<=allowance) return n;
    }
    return 0;
}

// Reserve four full-size color/depth pairs at 2x, even when only one
// panel is currently visible. Never reduce the main scene to fit them.
constexpr uint32_t mvPanelSamples(MVRenderPlan scene,uint32_t mainSamples,uint32_t supported,
                                  uint64_t physical,uint64_t available) {
    if (!(supported&2) || !mvSampleCount(mainSamples) || !(supported&mainSamples) ||
        !mvSamples(scene,mainSamples,physical,available))return 0;
    const uint64_t needed=uint64_t(scene.width)*scene.height*(128+8*mainSamples+4*2*8);
    return needed<=physical/4 && needed<=available-available/4 ? 2 : 0;
}

// Both targets must be new, distinct, and exclusively owned by the export.
// Releasing a reused target would destroy the user's original camera image.
inline bool mvFreshPair(void *const (&before)[4],void *const (&after)[4]) {
    if (!after[0] || !after[2] || after[0]==after[2]) return false;
    for (auto target:before) if (target==after[0] || target==after[2]) return false;
    return after[1]!=after[0] && after[1]!=after[2] && after[3]!=after[0] && after[3]!=after[2];
}

// Stop on the first failure. The caller must rebuild the original scene
// before it can issue a retry. Never attach a mixed color/depth pair.
template<class Detach,class Recreate,class Attach>
bool mvApplySamples(uint32_t n,uint32_t cameras,bool cutin,Detach detach,Recreate recreate,Attach attach) {
    if (!mvSampleCount(n) || !cameras || cameras>128) return false;
    const auto total=cameras+uint32_t(cutin);
    for (uint32_t i=0;i<total;++i) if (!detach(i)) return false;
    if (!recreate(0,n) || !recreate(2,n)) return false;
    for (uint32_t i=0;i<total;++i) if (!attach(i,i==cameras)) return false;
    return true;
}

// The marker contains dimensions and the requested sample count. Never accept an
// arbitrary pixel limit from disk or mistake a direct render for supersampling.
struct MVRenderAttempt {
    MVRenderPlan file{}, scene{};
    uint32_t samples=0;
    constexpr bool monitored() const {
        return scaled() || (mvSampleCount(samples) && scene.width==file.width && scene.height==file.height &&
            file.width>=16 && file.height>=16 && file.width<=8192 && file.height<=8192 && !((file.width|file.height)&1));
    }
    constexpr bool avoidSamples(uint32_t w,uint32_t h) const {
        return monitored() && uint64_t(w)*h>=uint64_t(file.width)*file.height;
    }
    constexpr bool scaled() const {
        if (file.width<16 || file.height<16 || scene.width>8192 || scene.height>8192 ||
            (file.width|file.height|scene.width|scene.height)&1) return false;
        for (uint32_t q : mvRenderQuarters)
            if (uint64_t(file.width)*q==scene.width*4 && uint64_t(file.height)*q==scene.height*4)
                return true;
        return false;
    }
    constexpr uint64_t ceiling(uint32_t w,uint32_t h) const {
        if (!scaled() || uint64_t(w)*h<uint64_t(file.width)*file.height) return UINT64_MAX;
        return uint64_t(scene.width)*scene.height-1;
    }
};

// Only a successful call to RenderTexture.Create that returned false can
// trigger another setup attempt. The failed scene must already be restored.
constexpr bool mvCanRetryTarget(bool best, bool refused, bool restored, MVRenderAttempt clip) {
    return best && refused && restored && clip.monitored();
}

// Local to this clip. An allocation refusal does not imply that the app
// crashed or that the next clip should use the same ceiling.
struct MVRenderRetries {
    uint64_t limit=UINT64_MAX;
    unsigned count=0;
    bool sampleRejected=false;
    bool retrying() const { return sampleRejected || count; }
    bool dropSamples(MVRenderAttempt refused) {
        if (sampleRejected || !mvSampleCount(refused.samples) || !refused.monitored()) return false;
        const uint64_t pixels=uint64_t(refused.scene.width)*refused.scene.height;
        if (pixels>limit) return false;
        sampleRejected=true;
        limit=pixels;
        return true;
    }
    constexpr uint64_t ceiling(uint64_t interruption) const {
        return limit<interruption ? limit : interruption;
    }
    bool lower(MVRenderAttempt refused) {
        if (!refused.scaled() || uint64_t(refused.scene.width)*refused.scene.height>limit ||
            count>=sizeof(mvRenderQuarters)/sizeof(mvRenderQuarters[0])) return false;
        limit=refused.ceiling(refused.file.width,refused.file.height);
        ++count;
        return true;
    }
};

// The most recent interruption covers subsequent clips in this process.
// A normal cancellation must not be treated as an interruption.
struct MVRenderRecovery {
    MVRenderAttempt previous{}, active{};
    void begin(MVRenderAttempt clip) { active=clip.monitored()?clip:MVRenderAttempt{}; }
    void finish() { active={}; }
    void interrupt() {
        if (!active.monitored()) return;
        previous=active;
        finish();
    }
};

// Keep the file dimensions and aspect exactly. Use the highest full-scene
// scale that fits all camera targets, including the split-screen views.
// The preview is an estimate. Recheck the process allowance once per clip,
// after checking the file settings and storage. Reserve a quarter of that allowance for other
// allocations. UINT64_MAX leaves the physical-memory cap in charge.
constexpr MVRenderPlan mvExportPlan(uint32_t w, uint32_t h, bool best, uint64_t physicalBytes,
                                    uint64_t availableBytes=UINT64_MAX, uint64_t maxRenderPixels=UINT64_MAX) {
    const auto direct = mvRenderPlan(w,h,false,0);
    if (!best || !direct.width) return direct;
    if (w>8192 || h>8192) return {};
    const uint64_t remaining=availableBytes-availableBytes/4;
    const uint64_t budget=remaining<physicalBytes/4 ? remaining : physicalBytes/4;
    for (uint32_t quarters : mvRenderQuarters) {
        if ((w*quarters)%8 || (h*quarters)%8) continue;
        const uint32_t x=w*quarters/4, y=h*quarters/4;
        if (x<=8192 && y<=8192 && uint64_t(x)*y<=maxRenderPixels && uint64_t(x)*y*128<=budget) return {x,y};
    }
    return direct;
}
}
