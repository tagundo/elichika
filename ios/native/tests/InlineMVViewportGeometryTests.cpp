#include "../SIFASMVInlineViewportGeometry.hpp"
#include <cassert>
#include <limits>
using namespace elichika;
int main() {
    const PreviewRect mapped=mapPreviewSlot({700,80,260,440},{960,480},{200,100,720,360});
    assert(mapped.x==725 && mapped.y==160 && mapped.width==195 && mapped.height==300);
    const auto frame=fitPreview(mapped,{1920,1080});
    assert(std::abs(frame.width/frame.height-16./9.) < 1e-12);
    assert(frame.x==mapped.x && frame.y>mapped.y);
    assert(std::abs((frame.y+frame.height*.5)-(mapped.y+mapped.height*.5)) < 1e-10);
    const auto scaled=mapPreviewSlot({-100,-20,350,280},{360,620},{0,0,432,744});
    assert(scaled.x==0 && scaled.y==0 && scaled.width==300 && scaled.height==312);
    assert(!validPreviewRect(mapPreviewSlot({200,0,30,100},{100,100},{0,0,100,100})));
    assert(!validPreviewRect(fitPreview({0,0,30,100},{0,100})));
    assert(!validPreviewRect(mapPreviewSlot({0,0,30,100},{std::numeric_limits<double>::infinity(),100},{0,0,100,100})));
}
