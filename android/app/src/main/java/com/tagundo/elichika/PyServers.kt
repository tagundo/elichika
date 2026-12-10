package com.tagundo.elichika

import android.content.Context
import android.os.Environment
import java.io.File

/**
 * Boots the embedded Python (Chaquopy) once and starts the two stdlib web UIs
 * (adminui dev tools on :8772, webtools modding tools on :8770) via
 * elichika_launch.py. They keep running in-process; the WebView tabs point at
 * them. All tool logic lives in Python so adding a tool needs no app change.
 */
object PyServers {

    @Volatile private var started = false
    @Volatile private var preparing = false
    @Volatile private var preparationError: Throwable? = null
    private val preparationLock = Any()

    /** Open the local editors without launching the game server or a foreground service. */
    fun prepareAsync(ctx: Context) = prepareAsync(ctx, null)

    /** The game listener is already ready and this root has passed mandatory preparation. */
    internal fun prepareAfterServerReady(ctx: Context, root: File) = prepareAsync(ctx, root)

    private fun gameServerIsLoading(): Boolean = Bus.serverStarting || (Bus.serverRunning && !Bus.serverReady)

    private fun prepareAsync(ctx: Context, preparedRoot: File?) {
        val appContext = ctx.applicationContext
        synchronized(preparationLock) {
            if (started) {
                ManagementServer.prepare(appContext, preparedRoot ?: appContext.filesDir)
                return
            }
            if (preparing || (preparedRoot == null && gameServerIsLoading())) return
            preparing = true
            preparationError = null
        }
        Bus.toolsStateChanged()
        Thread({
            try {
                val directory = preparedRoot ?: AssetInstaller.install(appContext, Bus::setPreparationPhase) { Bus.log(it) }
                // A game Start may have arrived during an offline tool's payload check.
                // Its owned HTTP-ready callback will launch the optional Python WebUIs.
                if (preparedRoot != null || !gameServerIsLoading()) ensureStarted(appContext, directory)
            } catch (error: PayloadUpgrade.CostumeRecoveryRequired) {
                // Recovery tools must remain reachable without resuming payload
                // writes or launching Go while a costume transaction is pending.
                Bus.log(error.message.orEmpty())
                ensureStarted(appContext, appContext.filesDir)
            } catch (error: Throwable) {
                preparationError = error
                Bus.log(appContext.getString(R.string.log_pyservers_failed, error.message ?: ""))
            } finally {
                preparing = false
                Bus.toolsStateChanged()
            }
        }, "elichika-tools-prepare").apply { isDaemon = true }.start()
    }

    fun ensureStarted(ctx: Context, serverCwd: File): Boolean {
        if (started) {
            ManagementServer.prepare(ctx.applicationContext, serverCwd)
            return true
        }
        synchronized(this) {
            if (started) {
                ManagementServer.prepare(ctx.applicationContext, serverCwd)
                return true
            }
            try {
                val py = EmbeddedPython.instance(ctx)
                // shared Download/sukusta (same as Termux), so the modding tools'
                // extracted/ + modded/ folders are user-visible. Needs storage access.
                val sukusta = File(
                    Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                    "sukusta"
                )
                // bundled ASTC encoder (shipped as a native lib so it's executable
                // from nativeLibraryDir) — lets the texture tool import compressed
                // ASTC textures on-device. Pass null if it isn't present.
                val astcenc = File(ctx.applicationInfo.nativeLibraryDir, "libastcenc.so")
                    .takeIf { it.exists() }?.absolutePath
                py.getModule("elichika_launch")
                    .callAttr("start", serverCwd.absolutePath, sukusta.absolutePath,
                        Lang.effective(ctx), astcenc, AndroidServerController(ctx.applicationContext))
                started = true
                preparationError = null
                Bus.log(ctx.getString(R.string.log_pyservers_started))
                ManagementServer.prepare(ctx.applicationContext, serverCwd)
                Bus.toolsStateChanged()
                return true
            } catch (e: Throwable) {
                preparationError = e
                Bus.log(ctx.getString(R.string.log_pyservers_failed, e.message ?: ""))
                Bus.toolsStateChanged()
                return false
            }
        }
    }

    fun isStarted(): Boolean = started
    fun isPreparing(): Boolean = preparing
    fun hasPreparationError(): Boolean = preparationError != null
}
