#pragma once

/* The standalone game dylib and integrated Elichika host use the same
 * exporter. Only the standalone dylib owns its original settings injection. */
#if defined(SIFAS_STANDALONE) || defined(ELICHIKA_UNIFIED_MV_EXPORT)
#define SIFAS_MV_PLAYCOVER 1
#endif
