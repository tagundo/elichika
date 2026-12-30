#pragma once
// The game this library is built for. There is one source for both games; the build passes SIFAS_MV_JP when
// the LC_UUID of the pinned game executable is that of the Japanese game in SIFASProfile.h. At start the
// bootstrap compares the running game with kSIFASMVUUID, so a library never uses the pins of the other game.
#if defined(SIFAS_MV_JP)
#include "SIFASMVRegionPinsJP.h"
#include "SIFASMVExportPatchProfileJP.h"
#else
#include "SIFASMVRegionPins.h"
#include "SIFASMVExportPatchProfile.h"
#endif
