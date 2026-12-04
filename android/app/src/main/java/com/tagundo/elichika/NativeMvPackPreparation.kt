package com.tagundo.elichika

import android.content.Context
import java.io.IOException
import java.util.function.BooleanSupplier

/** Called by the optional Unity module on its editor-process background executor. */
internal object NativeMvPackPreparation {
    private const val PREPARATION_ERROR = "The original MV packs could not be prepared"

    @JvmStatic
    @Throws(IOException::class)
    fun prepare(
        context: Context,
        liveId: Int,
        assetId: Int,
        stageId: Int,
        deckType: Int,
        cacheDirectory: String,
        cancelled: BooleanSupplier,
    ): Int {
        if (cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        val packCount = try {
            EmbeddedPython.instance(context).getModule("elichika_launch")
                .callAttr(
                    "prepare_native_mv_packs", context.filesDir.canonicalPath, liveId, assetId,
                    stageId, deckType, cacheDirectory, cancelled,
                ).toInt()
        } catch (_: Exception) {
            throw IOException(PREPARATION_ERROR)
        }
        if (packCount <= 0 || cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        return packCount
    }
}
