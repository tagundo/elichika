#pragma once
#include <algorithm>
#include <cmath>
namespace elichika {
struct PreviewRect { double x, y, width, height; };
struct PreviewSize { double width, height; };
inline bool validPreviewRect(PreviewRect value) {
    return std::isfinite(value.x) && std::isfinite(value.y) && std::isfinite(value.width) &&
        std::isfinite(value.height) && value.width > 0 && value.height > 0;
}
inline PreviewRect intersectPreview(PreviewRect left, PreviewRect right) {
    double x=std::max(left.x,right.x), y=std::max(left.y,right.y);
    return {x,y,std::min(left.x+left.width,right.x+right.width)-x,
        std::min(left.y+left.height,right.y+right.height)-y};
}
inline PreviewRect mapPreviewSlot(PreviewRect css, PreviewSize visual, PreviewRect web) {
    if (!validPreviewRect(css) || !validPreviewRect(web) || !std::isfinite(visual.width) ||
        !std::isfinite(visual.height) || visual.width <= 0 || visual.height <= 0) return {};
    css=intersectPreview(css,{0,0,visual.width,visual.height});
    if (!validPreviewRect(css)) return {};
    return {web.x+css.x*(web.width/visual.width),web.y+css.y*(web.height/visual.height),
        css.width*(web.width/visual.width),css.height*(web.height/visual.height)};
}
inline PreviewRect fitPreview(PreviewRect slot, PreviewSize unity) {
    if (!validPreviewRect(slot) || !std::isfinite(unity.width) || !std::isfinite(unity.height) ||
        unity.width <= 0 || unity.height <= 0) return {};
    const double scale=std::min(slot.width/unity.width,slot.height/unity.height);
    return {slot.x+(slot.width-unity.width*scale)*.5,slot.y+(slot.height-unity.height*scale)*.5,
        unity.width*scale,unity.height*scale};
}
}
