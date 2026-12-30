#pragma once
// D88's own Android renderer as a library, for compare_test.cpp.
#include <cstdint>
struct D88Reference {
    // symbol: what dlsym on libil2cpp.so answers. runtime: the folder with client.idx.
    bool (*bind)(void *(*symbol)(const char *),const char *runtime);
    void (*observe)(void *director,void *members,void *cameras);
    void (*time)();
    void (*live)(void *director);
    bool (*late)(void *members);                                // false: the stage could not be evaluated
    bool (*begin)(void *target,int32_t width,int32_t height,uint32_t fps,void *before,void *after);
    void (*step)(uint64_t tick);
    void *(*compose)(void *target,bool core_output);
    void (*end)(double saved);
    bool (*drawing)();
    void (*clear)();
    unsigned (*bank)();                                          // 3 when the shader bank is loaded
    void (*menu)(double seconds);                                // one frame of the song list at this time
    const unsigned *(*receipt)();                                // the eight counters of stage_preview::Receipt
};
extern "C" const D88Reference *d88_reference();
