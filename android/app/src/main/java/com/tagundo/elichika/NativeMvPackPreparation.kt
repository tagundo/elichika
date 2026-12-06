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
    ): Int = prepareLineup(context, liveId, assetId, stageId, deckType, cacheDirectory, null, cancelled)

    @JvmStatic
    @Throws(IOException::class)
    fun prepareLineup(
        context: Context,
        liveId: Int,
        assetId: Int,
        stageId: Int,
        deckType: Int,
        cacheDirectory: String,
        lineupJson: String?,
        cancelled: BooleanSupplier,
    ): Int {
        if (cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        val lineupArguments = if (lineupJson == null) emptyArray() else arrayOf(lineupJson)
        val packCount = try {
            EmbeddedPython.instance(context).getModule("elichika_launch")
                .callAttr(
                    "prepare_native_mv_packs", context.filesDir.canonicalPath, liveId, assetId,
                    stageId, deckType, cacheDirectory, cancelled, *lineupArguments,
                ).toInt()
        } catch (_: Exception) {
            throw IOException(PREPARATION_ERROR)
        }
        if (packCount <= 0 || cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        return packCount
    }

    @JvmStatic
    @Throws(IOException::class)
    fun prepareStock(
        context: Context,
        liveId: Int,
        assetId: Int,
        stageId: Int,
        deckType: Int,
        cacheDirectory: String,
        stockToken: String,
        catalogReady: Runnable,
        cancelled: BooleanSupplier,
    ): Int = prepareStockLineup(
        context, liveId, assetId, stageId, deckType, cacheDirectory, stockToken, catalogReady, null, cancelled,
    )

    @JvmStatic
    @Throws(IOException::class)
    fun prepareStockLineup(
        context: Context,
        liveId: Int,
        assetId: Int,
        stageId: Int,
        deckType: Int,
        cacheDirectory: String,
        stockToken: String,
        catalogReady: Runnable,
        lineupJson: String?,
        cancelled: BooleanSupplier,
    ): Int {
        if (cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        val lineupArguments = if (lineupJson == null) emptyArray() else arrayOf(lineupJson)
        val packCount = try {
            NativeMvStockCatalog.prepare(context, stockToken, cancelled) { destination ->
                EmbeddedPython.instance(context).getModule("elichika_launch")
                    .callAttr(
                        "prepare_native_mv_stock_packs", context.filesDir.canonicalPath, liveId, assetId,
                        stageId, deckType, cacheDirectory, destination.toString(), catalogReady, cancelled, *lineupArguments,
                    ).toInt()
            }
        } catch (_: Exception) {
            throw IOException(PREPARATION_ERROR)
        }
        if (packCount <= 0 || cancelled.asBoolean) throw IOException(PREPARATION_ERROR)
        return packCount
    }

    @JvmStatic
    fun releaseStockCatalog(context: Context, stockToken: String): Boolean =
        NativeMvStockCatalog.release(context, stockToken)
}
