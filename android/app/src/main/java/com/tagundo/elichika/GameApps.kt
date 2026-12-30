package com.tagundo.elichika

import android.content.Context
import android.content.Intent
import java.io.File
import java.util.concurrent.ConcurrentHashMap

/** The installed game clients, and whether each one looks for a server on this phone. */
internal object GameApps {
    const val TERMUX = "com.termux"
    private val known = listOf("gl" to "com.klab.lovelive.allstars.global", "jp" to "com.klab.lovelive.allstars")

    // The file is about 20 MB, so each installed version is read once per app run.
    private val checked = ConcurrentHashMap<String, Pair<Long, Boolean>>()

    /** Worker only. Needs the <queries> entries of the manifest on Android 11 and later. */
    fun installed(context: Context): List<InstalledGame> = known.mapNotNull { (region, name) ->
        val info = runCatching { context.packageManager.getPackageInfo(name, 0) }.getOrNull() ?: return@mapNotNull null
        val opensHere = checked[name]?.takeIf { it.first == info.lastUpdateTime }?.second ?: run {
            val source = info.applicationInfo
            val files = listOfNotNull(source?.sourceDir) + source?.splitSourceDirs.orEmpty()
            files.any { GameFile.namesThisPhone(File(it)) }.also { checked[name] = info.lastUpdateTime to it }
        }
        InstalledGame(region, name, opensHere)
    }

    fun launchIntent(context: Context, game: InstalledGame): Intent? =
        context.packageManager.getLaunchIntentForPackage(game.packageName)

    fun has(context: Context, name: String): Boolean =
        runCatching { context.packageManager.getPackageInfo(name, 0) }.isSuccess
}
