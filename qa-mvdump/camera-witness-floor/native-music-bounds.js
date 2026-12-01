// RectTransformUtils.GetBounds starts with a zero Bounds, assigns min and
// then max, and Contains uses the final Float32 center ± extents.
function originalMusicBounds(corners) {
  const bounds = {min:{}, max:{}};
  const f32 = Math.fround;
  for (const axis of ["x", "y", "z"]) {
    const rawMin = corners.min[axis], rawMax = corners.max[axis];
    const initialExtent = f32(f32(0 - rawMin) * 0.5);
    const initialCenter = f32(rawMin + initialExtent);
    const min = f32(initialCenter - initialExtent);
    const extent = f32(f32(rawMax - min) * 0.5);
    const center = f32(min + extent);
    bounds.min[axis] = f32(center - extent);
    bounds.max[axis] = f32(center + extent);
  }
  return bounds;
}
