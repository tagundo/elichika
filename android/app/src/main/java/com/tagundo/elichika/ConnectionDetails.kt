package com.tagundo.elichika

import android.content.Context
import android.os.Build
import android.text.format.DateFormat
import android.text.format.Formatter
import java.util.Date

/** The technical text behind "Show details". Contains no account number, password or request content. */
internal object ConnectionDetails {
    private const val LOG_LINES = 12
    private const val FAILURES = 8
    private val accountInUrl = Regex("([?&]u=)[0-9]+")

    fun text(context: Context, state: ConnectionState, cause: ConnectionCause): String = buildString {
        fun line(id: Int, vararg values: Any) = appendLine(context.getString(id, *values))
        val none = context.getString(R.string.conn_d_none)
        val memory = state.memory
        val version = runCatching { context.packageManager.getPackageInfo(context.packageName, 0).versionName }.getOrNull() ?: "?"
        line(R.string.conn_d_app, version, Build.VERSION.RELEASE)
        line(R.string.conn_d_result, cause.name)
        line(R.string.conn_d_server, state.phase.name + if (state.busy) " (BUSY)" else "", listOf(
            memory.stop.name, "exit=${memory.exitCode}", memory.trouble.name, "prepare=${memory.prepare.name}",
            if (memory.expected) "expected" else "").filter { it.isNotEmpty() }.joinToString(" "))
        val config = runCatching { ServerConfig.read(context.filesDir) }.getOrNull()
        line(R.string.conn_d_address, config?.optString("server_address", "0.0.0.0:8080") ?: "?", state.port.name)
        val contact = state.contact
        line(R.string.conn_d_contact, contact?.lastContactAt?.takeIf { it > 0 }
            ?.let { time(context, it) + " " + contact.lastContactPath + " " + contact.region } ?: none)
        line(R.string.conn_d_success, contact?.lastSuccessAt?.takeIf { it > 0 }?.let { time(context, it) } ?: none)
        line(R.string.conn_d_games, state.games.joinToString { it.packageName + if (it.opensHere) " (localhost:8080)" else " (?)" }.ifEmpty { none })
        line(R.string.conn_d_languages, state.languages.joinToString(",").ifEmpty { ConnectionCheck.ALL_LANGUAGES },
            config?.opt("cdn_cache") ?: "?")
        line(R.string.conn_d_phone, state.storageAllowed, state.internet, Formatter.formatShortFileSize(context, state.freeBytes))
        val failures = contact?.failures.orEmpty().takeLast(FAILURES).asReversed()
        appendLine().appendLine(context.getString(R.string.conn_d_failures))
        if (failures.isEmpty()) appendLine(none)
        for (failure in failures) {
            append(time(context, failure.at)).append(' ').append(failure.path)
            if (failure.file.isNotEmpty()) append(' ').append(failure.file)
            append(" HTTP ").append(failure.status).append(' ').append(failure.reason)
            if (failure.count > 1) append(" ×").append(failure.count)
            if (failure.resolved) append(" ✓")
            appendLine()
        }
        appendLine().appendLine(context.getString(R.string.conn_d_log))
        append(log(context).ifEmpty { none })
    }

    /**
     * Only lines this app wrote itself. The server's own output is long, and account data
     * must never depend on a filter here, although the log itself hides it too (LogPrivacy).
     */
    private fun log(context: Context): String {
        val own = intArrayOf(R.string.log_server_starting, R.string.log_setup_ready, R.string.log_action_done,
            R.string.log_error_exec_failed, R.string.log_reset_restore, R.string.archive_download_done, R.string.log_auto_stop,
            R.string.log_setup_failed).map { context.getString(it).substringBefore(']') + "]" }.toSet()
        return Bus.snapshot().lineSequence().filter { line -> own.any { line.startsWith(it) } }
            .toList().takeLast(LOG_LINES).joinToString("\n") { accountInUrl.replace(it, "$1…") }
    }

    private fun time(context: Context, at: Long): String =
        DateFormat.format(DateFormat.getBestDateTimePattern(context.resources.configuration.locales[0], "MMddHHmmss"), Date(at)).toString()
}
