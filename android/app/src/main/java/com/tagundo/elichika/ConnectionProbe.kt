package com.tagundo.elichika

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.os.Environment
import android.os.StatFs
import java.io.File
import java.net.ConnectException
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.Proxy
import java.net.ServerSocket
import java.net.Socket
import java.net.URL

/** Collects the facts ConnectionCheck decides on. Changes nothing. */
internal object ConnectionProbe {
    /** The clients have this address built in, so it does not follow config.json. */
    const val GAME_PORT = 8080
    private const val TIMEOUT_MS = 500

    /** Start time of the server that last proved it answers there, so an open window asks it only once. */
    @Volatile private var provenStart = 0L

    /** Worker only. [busy] is read on the main thread, which owns that service state. */
    fun collect(context: Context, busy: Boolean): ConnectionState {
        val phase = phase()
        val memory = ConnectionMemory.read(context)
        return ConnectionState(
            now = System.currentTimeMillis(),
            phase = phase,
            busy = busy,
            memory = memory,
            port = when (phase) {
                ServerPhase.READY -> whileReady(context, memory.readyAt)
                ServerPhase.STOPPED -> if (busy) PortOwner.UNKNOWN else whileStopped()
                ServerPhase.PREPARING, ServerPhase.LOADING -> PortOwner.UNKNOWN
            },
            storageAllowed = runCatching { storageAllowed(context) }.getOrDefault(true),
            internet = internet(context),
            freeBytes = runCatching { StatFs(context.filesDir.path).availableBytes }.getOrDefault(Long.MAX_VALUE),
            languages = ConnectionCheck.languages(runCatching { ServerConfig.gameDataLocales(context) }.getOrDefault("")),
            games = GameApps.installed(context),
            contact = GameContact.read(File(context.filesDir, ServerProcess.GAME_CONTACT_FILE)),
        )
    }

    private fun phase(): ServerPhase = when {
        Bus.preparationPhase == AssetInstaller.PreparationPhase.PREPARING ||
            Bus.preparationPhase == AssetInstaller.PreparationPhase.UPDATING_GAME_DATA -> ServerPhase.PREPARING
        Bus.serverRunning && Bus.serverReady -> ServerPhase.READY
        Bus.serverRunning || Bus.serverStarting -> ServerPhase.LOADING
        else -> ServerPhase.STOPPED
    }

    private fun whileReady(context: Context, readyAt: Long): PortOwner {
        if (readyAt != 0L && provenStart == readyAt) return PortOwner.OURS
        val ready = URL("http://127.0.0.1:$GAME_PORT/_elichika/ready")
        repeat(2) {
            if (ServerService.answersAt(ready)) {
                provenStart = readyAt
                return PortOwner.OURS
            }
        }
        // A busy server can miss the short timeout. Only blame the address when the
        // setting really points somewhere else.
        val address = runCatching { ServerConfig.read(context.filesDir).optString("server_address", "0.0.0.0:8080") }.getOrNull()
        val configured = address?.let(ServerReadiness::endpoint)
        if (configured == null || configured.port == GAME_PORT && configured.host == "127.0.0.1") return PortOwner.UNKNOWN
        return other()
    }

    private fun whileStopped(): PortOwner {
        val answered = other()
        if (answered != PortOwner.FREE) return answered
        // An app can hold the port on another interface without answering here.
        return try {
            ServerSocket().use { it.reuseAddress = true; it.bind(InetSocketAddress("0.0.0.0", GAME_PORT)) }
            PortOwner.FREE
        } catch (_: java.net.BindException) {
            PortOwner.OTHER_APP
        } catch (_: Exception) {
            PortOwner.UNKNOWN
        }
    }

    private fun other(): PortOwner {
        try {
            Socket(Proxy.NO_PROXY).use { it.connect(InetSocketAddress("127.0.0.1", GAME_PORT), TIMEOUT_MS) }
        } catch (_: ConnectException) {
            return PortOwner.FREE
        } catch (_: Exception) {
            return PortOwner.UNKNOWN
        }
        // Every Elichika server, also an older one in Termux, serves this file.
        val connection = runCatching {
            URL("http://127.0.0.1:$GAME_PORT/webui/webui.css").openConnection(Proxy.NO_PROXY) as HttpURLConnection
        }.getOrNull() ?: return PortOwner.OTHER_APP
        return try {
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.instanceFollowRedirects = false
            if (connection.responseCode == 200) PortOwner.OTHER_ELICHIKA else PortOwner.OTHER_APP
        } catch (_: Exception) {
            PortOwner.OTHER_APP
        } finally {
            connection.disconnect()
        }
    }

    private fun storageAllowed(context: Context): Boolean =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) Environment.isExternalStorageManager()
        else context.checkSelfPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE) == PackageManager.PERMISSION_GRANTED

    private fun internet(context: Context): Boolean = runCatching {
        val manager = context.getSystemService(ConnectivityManager::class.java)
        manager.getNetworkCapabilities(manager.activeNetwork)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) == true
    }.getOrDefault(true)
}
