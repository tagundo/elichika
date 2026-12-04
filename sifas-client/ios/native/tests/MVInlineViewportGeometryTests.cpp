#include "../SIFASMVInlineViewportGeometry.hpp"

#include <cassert>
#include <limits>

int main() {
    using namespace elichika;
    const PreviewRect mapped = mapPreviewSlot({80, 60, 750, 380}, {1000, 700}, {0, 36, 1250, 875});
    assert(mapped.x == 100 && mapped.y == 111 && mapped.width == 937.5 && mapped.height == 475);

    const PreviewRect frame = fitPreview(mapped, {1920, 1080});
    assert(std::abs(frame.width / frame.height - 16.0 / 9.0) < 1e-12);
    assert(frame.y == mapped.y && frame.x > mapped.x);
    assert(std::abs((frame.x + frame.width * 0.5) - (mapped.x + mapped.width * 0.5)) < 1e-10);

    const PreviewRect clipped = mapPreviewSlot({-100, -20, 350, 280}, {360, 620}, {0, 0, 432, 744});
    assert(clipped.x == 0 && clipped.y == 0 && clipped.width == 300 && clipped.height == 312);
    assert(!validPreviewRect(mapPreviewSlot({200, 0, 30, 100}, {100, 100}, {0, 0, 100, 100})));
    assert(!validPreviewRect(fitPreview({0, 0, 30, 100}, {0, 100})));
    assert(!validPreviewRect(mapPreviewSlot({0, 0, 30, 100},
                                            {std::numeric_limits<double>::infinity(), 100},
                                            {0, 0, 100, 100})));
}
