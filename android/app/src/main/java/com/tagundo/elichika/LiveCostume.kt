package com.tagundo.elichika

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Looper
import android.provider.Settings
import android.util.Log
import java.io.File
import org.json.JSONObject

/**
 * Shows one edited test costume in the selected Android game, without touching
 * game files. The game fetches it from [LiveCostumeProvider]; the Python tools use
 * the @JvmStatic methods here through `jclass("com.tagundo.elichika.LiveCostume")`.
 * The tools and the page they serve cannot turn the preview on: only
 * [LiveCostumeSetting] does. The rules themselves are in [LiveCostumeRules].
 */
object LiveCostume {
    internal const val GAME = "com.klab.lovelive.allstars.global"
    internal const val JP_GAME = "com.klab.lovelive.allstars"
    /** Signs the released Elichika and both released clients. Never the committed debug key. */
    private const val RELEASE_CERTIFICATE = "fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930"
    private const val URI = "content://com.tagundo.elichika.livecostume/costume"
    private const val TAG = "LiveCostume"

    private class Attached(context: Context, val region: String) {
        val phone = AndroidPhone(context, region)
        private val folder = if (region == "jp") "live-costume-jp" else "live-costume"
        val staging = File(context.cacheDir, folder)
        val rules = LiveCostumeRules(phone, File(context.filesDir, folder), staging)
        fun status() = JSONObject(LiveCostumeRules.toJson(rules.status())).put("region", region).toString()
    }

    private lateinit var games: Map<String, Attached>
    @Volatile private var selected: Attached? = null

    @Synchronized
    internal fun attach(context: Context) {
        if (selected != null) return
        val app = context.applicationContext ?: context
        games = listOf("gl", "jp").associateWith { Attached(app, it) }
        val region = app.getSharedPreferences("live_costume", Context.MODE_PRIVATE).getString("region", "gl")
        val initial = games.getValue(if (region == "jp") "jp" else "gl")
        selected = initial
        Thread(initial.rules::start, "elichika-live-costume").apply { isDaemon = true }.start()
    }

    private fun attached() = selected ?: throw IllegalStateException("off")
    private fun target(region: String) = attached().also { check(it.region == region) { "wrong_slot" } }
    internal fun region() = attached().region

    // The user must end the previous lease before choosing a different client.
    // Keep independent folders and preferences even if both clients use the same model path.
    @Synchronized
    internal fun selectRegion(region: String) {
        check(Looper.myLooper() == Looper.getMainLooper()) { "off" }
        val next = games[region] ?: throw IllegalArgumentException("region")
        val previous = attached()
        if (next === previous) return
        check(!previous.rules.status().on) { "off" }
        previous.phone.revokeGame()
        next.rules.switchOff()
        check(next.phone.saveRegion()) { "off" }
        selected = next
        Thread(next.rules::start, "elichika-live-costume").apply { isDaemon = true }.start()
    }

    @JvmStatic fun status(): String = attached().status()

    // Calls from older tools have no region and must never write to JP.
    @JvmStatic fun stagingDirectory() = stagingDirectoryFor("gl")
    @JvmStatic fun setSlot(json: String) = setSlotFor("gl", json)
    @JvmStatic fun publish(file: String, metadataJson: String) = publishFor("gl", file, metadataJson)
    @JvmStatic fun restore() = restoreFor("gl")

    @JvmStatic
    fun stagingDirectoryFor(region: String): String {
        val directory = target(region).staging
        directory.mkdirs()
        val yesterday = System.currentTimeMillis() - 24L * 60 * 60 * 1000
        directory.listFiles()?.forEach { if (it.isFile && it.lastModified() < yesterday) it.delete() }
        return directory.absolutePath
    }

    @JvmStatic
    fun setSlotFor(region: String, json: String) = target(region).run {
        rules.setSlot(json)
        status()
    }

    @JvmStatic
    fun publishFor(region: String, file: String, metadataJson: String) = target(region).run {
        rules.publish(file, metadataJson)
        status()
    }

    @JvmStatic
    fun restoreFor(region: String) = target(region).run {
        rules.restore()
        status()
    }

    @Synchronized
    internal fun switchOn() {
        check(Looper.myLooper() == Looper.getMainLooper()) { "off" }
        attached().rules.switchOn()
    }

    internal fun switchOff() = attached().rules.switchOff()
    internal fun current(): LiveCostumeStatus = attached().rules.status()

    // Check the caller and use the rules of that exact snapshot. Never resolve the
    // selection a second time after the Binder UID check.
    internal fun rulesForGame(uid: Int): LiveCostumeRules {
        val game = attached()
        if (game.phone.gameUid() != uid || !game.phone.signedForRelease(uid))
            throw SecurityException("Only the selected signed client may use this")
        return game.rules
    }

    private class AndroidPhone(private val context: Context, private val region: String) : LiveCostumePhone {
        private val gamePackage = if (region == "jp") JP_GAME else GAME
        private val stateKey = if (region == "jp") "state_jp" else "state"
        fun saveRegion() = preferences.edit().putString("region", region).commit()

        private val packages = context.packageManager
        private val preferences get() = context.getSharedPreferences("live_costume", Context.MODE_PRIVATE)
        private val uri = Uri.parse(URI)
        private val certificate = RELEASE_CERTIFICATE.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
        private val installed by lazy {
            runCatching { packages.getPackageInfo(context.packageName, 0).firstInstallTime }.getOrDefault(-1L)
        }
        private val trusted by lazy { signedForRelease(context.applicationInfo.uid) }

        fun gameUid(): Int? = try {
            packages.getPackageUid(gamePackage, 0)
        } catch (_: PackageManager.NameNotFoundException) {
            null
        }

        fun signedForRelease(uid: Int): Boolean =
            packages.hasSigningCertificate(uid, certificate, PackageManager.CERT_INPUT_SHA256)

        override fun elapsedMillis() = android.os.SystemClock.elapsedRealtime()
        override fun wallSeconds() = System.currentTimeMillis() / 1000
        override fun bootCount() = Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1)
        override fun installedAt() = installed
        override fun elichikaTrusted() = trusted

        override fun game(): LiveCostumeTrust {
            val uid = gameUid() ?: return LiveCostumeTrust.MISSING
            return if (signedForRelease(uid)) LiveCostumeTrust.OK else LiveCostumeTrust.UNTRUSTED
        }

        override fun loadState(): String? = preferences.getString(stateKey, null)

        // Started only for the game's call, this process may be gone right after it.
        override fun saveState(state: String) = preferences.edit().putString(stateKey, state).commit()

        override fun grantGame() = permission {
            context.grantUriPermission(gamePackage, uri,
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_PREFIX_URI_PERMISSION)
        }

        override fun revokeGame() = permission {
            context.revokeUriPermission(gamePackage, uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }

        /** Without the grant the game sees nothing, so a refusal only leaves the preview off. */
        private fun permission(change: () -> Unit) {
            try {
                change()
            } catch (error: RuntimeException) {
                Log.w(TAG, "The permission for the game was not changed", error)
            }
        }
    }
}
