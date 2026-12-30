package com.tagundo.elichika

import android.content.Context
import android.content.SharedPreferences

/**
 * Why the game server is not running. Bus forgets everything when Android ends the
 * app, which is one of the most common causes, so these few facts are saved. Only
 * fixed words and times are kept, never log text.
 */
internal object ConnectionMemory {
    fun read(context: Context): ServerMemory = preferences(context).run {
        ServerMemory(getBoolean("expected", false), word(this, "stop", ServerStop.NONE), getInt("exit_code", 0),
            word(this, "trouble", Trouble.NONE), word(this, "prepare", Trouble.NONE),
            getLong("free_then", 0L), getLong("ready_at", 0L), getLong("game_opened_at", 0L))
    }

    fun started(context: Context) = edit(context) {
        putBoolean("expected", true).putString("stop", ServerStop.NONE.name).putInt("exit_code", 0)
            .putString("trouble", Trouble.NONE.name).putLong("ready_at", 0L)
    }

    fun ready(context: Context) = edit(context) { putLong("ready_at", System.currentTimeMillis()) }

    fun stopped(context: Context, stop: ServerStop, trouble: Trouble = Trouble.NONE, exitCode: Int = 0) = edit(context) {
        putBoolean("expected", false).putString("stop", stop.name).putInt("exit_code", exitCode)
            .putString("trouble", trouble.name).freeSpace(context, trouble)
    }

    /** The process ended by itself. Its own last lines say why, when they say anything. */
    fun exited(context: Context, code: Int) {
        val lines = Bus.snapshot().substringAfterLast(context.getString(R.string.log_server_starting))
        stopped(context, ServerStop.EXITED, Trouble.of(lines), code)
    }

    fun refused(context: Context, message: String?) =
        stopped(context, ServerStop.REFUSED, Trouble.of(message.orEmpty()).takeIf { it != Trouble.NONE } ?: Trouble.OTHER)

    /** Null after a preparation that completed. */
    fun prepared(context: Context, error: Throwable?) = edit(context) {
        val trouble = when {
            error == null -> Trouble.NONE
            // Only the settings step reads JSON on this side of the updater.
            error is org.json.JSONException -> Trouble.CONFIG_BROKEN
            else -> Trouble.of(error.message.orEmpty()).takeIf { it != Trouble.NONE } ?: Trouble.OTHER
        }
        putString("prepare", trouble.name).freeSpace(context, trouble)
    }

    fun repaired(context: Context) = edit(context) {
        putString("prepare", Trouble.NONE.name).putString("trouble", Trouble.NONE.name)
    }

    fun gameOpened(context: Context) = edit(context) { putLong("game_opened_at", System.currentTimeMillis()) }

    private fun SharedPreferences.Editor.freeSpace(context: Context, trouble: Trouble): SharedPreferences.Editor =
        if (trouble == Trouble.DISK_FULL) putLong("free_then", context.filesDir.usableSpace) else this

    private fun preferences(context: Context): SharedPreferences =
        context.getSharedPreferences("elichika_connection", Context.MODE_PRIVATE)

    private fun edit(context: Context, change: SharedPreferences.Editor.() -> SharedPreferences.Editor) {
        preferences(context).edit().change().apply()
    }

    private inline fun <reified T : Enum<T>> word(saved: SharedPreferences, key: String, fallback: T): T =
        enumValues<T>().firstOrNull { it.name == saved.getString(key, null) } ?: fallback
}
