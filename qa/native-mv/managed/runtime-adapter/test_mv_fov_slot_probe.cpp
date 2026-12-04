#include "mv_fov_slot_probe.hpp"
#include <cassert>

using namespace mv_fov_slot;

static void fakeSetter(void *, float) {}

int main() {
    int camera = 0, secondary = 0;
    const Returns sites{0x2f63ea0, 0x2f5de4c};
    assert(matches(sites, sites.authored, &camera, &camera));
    assert(!matches(sites, sites.authored, &camera, &secondary));
    assert(!matches(sites, sites.corrected, &camera, &camera));
    assert(!matches(sites, sites.authored + 4, &camera, &camera));
    assert(!matches(sites, sites.authored, nullptr, nullptr));

    Lease unavailable;
    assert(!unavailable.attach(nullptr, 60.f, reinterpret_cast<void *>(&fakeSetter)));
    assert(!unavailable.attach(&camera, 180.f, reinterpret_cast<void *>(&fakeSetter)));
    assert(!unavailable.attach(&camera, 45.f, reinterpret_cast<void *>(&fakeSetter)));
    assert(unavailable.clear());
}
