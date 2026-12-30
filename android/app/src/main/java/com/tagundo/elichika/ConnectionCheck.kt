package com.tagundo.elichika

import java.io.File
import java.io.InputStream
import java.util.zip.ZipFile

/*
 * Decides why the game cannot reach the server. Pure logic: ConnectionProbe collects
 * the facts, ConnectionHelp shows the answer. Checked by tests/test_android_connection_check.py.
 *
 * What the 3.12.0 clients do (read from both FOVMOD clients, GL and JP):
 *  - they always connect to http://localhost:8080;
 *  - "Transmission Error" / 네트워크 장애 / 通信エラー means no connection, a dropped
 *    connection, or three requests in a row without an answer within 10 seconds;
 *  - a refused request (HTTP 500 and most others) shows "Error … Returning to title",
 *    and a failed game file shows a download error instead.
 * People describe all three as a connection error, so all three are covered here.
 */

internal enum class ServerStop { NONE, USER, TIMER, TASK, EXITED, TOO_LONG, REFUSED }

internal enum class Trouble {
    NONE, DISK_FULL, PORT_TAKEN, CONFIG_BROKEN, DATA_BROKEN, COSTUME, OTHER;

    companion object {
        /** Chooses a fixed word from an error text; the text itself is never kept. */
        fun of(text: String): Trouble {
            fun has(vararg parts: String) = parts.any { text.contains(it, ignoreCase = true) }
            return when {
                has("COSTUME_RECOVERY_REQUIRED") -> COSTUME
                has("address already in use") -> PORT_TAKEN
                has("no space left", "ENOSPC", "disk is full", "INSUFFICIENT_UPGRADE_SPACE") -> DISK_FULL
                has("config file is wrong") -> CONFIG_BROKEN
                has("disk image is malformed", "file is not a database") -> DATA_BROKEN
                else -> NONE
            }
        }
    }
}

/** [expected]: the server was started and nothing in this app has stopped it since. */
internal data class ServerMemory(
    val expected: Boolean = false, val stop: ServerStop = ServerStop.NONE, val exitCode: Int = 0,
    val trouble: Trouble = Trouble.NONE, val prepare: Trouble = Trouble.NONE,
    /** Free space when a write failed, to notice that room has been made since. */
    val freeThen: Long = 0L,
    val readyAt: Long = 0L, val gameOpenedAt: Long = 0L)

internal enum class ServerPhase { STOPPED, PREPARING, LOADING, READY }

/** Who answers at the address the game uses. */
internal enum class PortOwner { OURS, FREE, OTHER_ELICHIKA, OTHER_APP, UNKNOWN }

/** [opensHere]: the installed game file names this phone's server; false also covers "could not tell". */
internal data class InstalledGame(val region: String, val packageName: String, val opensHere: Boolean)

internal data class ConnectionState(
    val now: Long,
    val phase: ServerPhase,
    val busy: Boolean = false,
    val memory: ServerMemory = ServerMemory(),
    val port: PortOwner = PortOwner.UNKNOWN,
    val storageAllowed: Boolean = true,
    val internet: Boolean = true,
    val freeBytes: Long = Long.MAX_VALUE,
    /** Game-data languages from config.json; empty means all of them. */
    val languages: Set<String> = emptySet(),
    val games: List<InstalledGame> = emptyList(),
    val contact: GameContact? = null,
)

internal enum class ConnectionFix {
    CHECK_AGAIN, START_SERVER, RESTART_SERVER, GRANT_STORAGE, FREE_SPACE, OPEN_INTERNET, GET_FILES, REPAIR_FILES,
    LOAD_ALL_LANGUAGES, RESET_ADDRESS, REPAIR_CONFIG, CLOSE_OTHER, OPEN_ACCOUNTS, OPEN_CONTENT, OPEN_GAME, GET_GAME
}

internal enum class ConnectionCause(val fix: ConnectionFix, val tone: Tone = Tone.PROBLEM) {
    // The server is on its way; nothing to fix.
    PREPARING(ConnectionFix.CHECK_AGAIN, Tone.WAIT),
    LOADING(ConnectionFix.CHECK_AGAIN, Tone.WAIT),
    TASK_RUNNING(ConnectionFix.CHECK_AGAIN, Tone.WAIT),
    // The server is not running.
    NOT_STARTED(ConnectionFix.START_SERVER),
    PHONE_STOPPED_IT(ConnectionFix.START_SERVER),
    TIMER_STOPPED_IT(ConnectionFix.START_SERVER),
    TASK_STOPPED_IT(ConnectionFix.START_SERVER),
    CRASHED(ConnectionFix.START_SERVER),
    TOOK_TOO_LONG(ConnectionFix.START_SERVER),
    PREPARE_FAILED(ConnectionFix.START_SERVER),
    COSTUME_RECOVERY(ConnectionFix.OPEN_CONTENT),
    CONFIG_BROKEN(ConnectionFix.REPAIR_CONFIG),
    DATA_BROKEN(ConnectionFix.OPEN_CONTENT),
    OTHER_ELICHIKA(ConnectionFix.CLOSE_OTHER),
    OTHER_APP(ConnectionFix.CLOSE_OTHER),
    DISK_FULL(ConnectionFix.FREE_SPACE),
    // The server runs, but the game cannot use it.
    ADDRESS_CHANGED(ConnectionFix.RESET_ADDRESS),
    GLOBAL_GAME_JAPANESE_DATA(ConnectionFix.LOAD_ALL_LANGUAGES),
    JAPANESE_GAME_GLOBAL_DATA(ConnectionFix.LOAD_ALL_LANGUAGES),
    GAME_LANGUAGE(ConnectionFix.OPEN_GAME),
    WRONG_GAME(ConnectionFix.GET_GAME),
    ACCOUNT_MISSING(ConnectionFix.OPEN_ACCOUNTS),
    ACCOUNT_REFUSED(ConnectionFix.OPEN_ACCOUNTS),
    LOGIN_AGAIN(ConnectionFix.OPEN_GAME),
    TOO_SLOW(ConnectionFix.OPEN_GAME),
    SERVER_ERROR(ConnectionFix.RESTART_SERVER),
    FEATURE_MISSING(ConnectionFix.OPEN_GAME),
    STORAGE_DENIED(ConnectionFix.GRANT_STORAGE),
    OFFLINE(ConnectionFix.OPEN_INTERNET),
    FILES_MISSING(ConnectionFix.GET_FILES),
    FILE_SOURCE_DOWN(ConnectionFix.GET_FILES),
    FILES_BROKEN(ConnectionFix.REPAIR_FILES),
    // The game never arrived.
    GAME_MISSING(ConnectionFix.GET_GAME),
    GAME_ELSEWHERE(ConnectionFix.GET_GAME),
    GAME_SILENT(ConnectionFix.OPEN_GAME),
    READY(ConnectionFix.OPEN_GAME, Tone.GOOD),
    ALL_GOOD(ConnectionFix.OPEN_GAME, Tone.GOOD);

    enum class Tone { PROBLEM, WAIT, GOOD }
}

internal enum class SetupStep { STORAGE, GAME, SERVER, INTERNET, CONNECT }

/** [current] is null once every step is done. */
internal data class SetupProgress(val done: Set<SetupStep>, val current: SetupStep?, val mayOpenGame: Boolean) {
    val number: Int get() = current?.let { it.ordinal + 1 } ?: SetupStep.entries.size
}

internal object ConnectionCheck {
    /** Below this, a database write or the next game file (tens of MB each) can fail at any time. */
    const val FULL_BYTES = 200L * 1024 * 1024
    private const val ROOM_MADE_BYTES = 200L * 1024 * 1024
    const val ALL_LANGUAGES = "ja,en,zh,ko"
    /** A cold game needs a while to reach its title screen. */
    const val GAME_START_MS = 20_000L
    /** Old one-off failures no longer explain what the player sees now. */
    private const val RECENT_MS = 30 * 60_000L
    private const val REMEMBERED_MS = 7 * 24 * 60 * 60_000L
    private val globalLanguages = setOf("en", "ko", "zh")

    fun languages(setting: String): Set<String> =
        setting.split(',').map { it.trim().lowercase() }.filter { it == "ja" || it in globalLanguages }.toSet()

    fun serves(languages: Set<String>, region: String): Boolean =
        languages.isEmpty() || (if (region == "jp") "ja" in languages else languages.any { it in globalLanguages })

    fun cause(state: ConnectionState): ConnectionCause = when {
        state.phase == ServerPhase.PREPARING -> ConnectionCause.PREPARING
        state.phase == ServerPhase.READY -> running(state)
        // An installer may hold the service while the game server keeps answering,
        // so "busy" only matters when the server is not ready.
        state.busy -> ConnectionCause.TASK_RUNNING
        state.phase == ServerPhase.LOADING -> ConnectionCause.LOADING
        else -> stopped(state)
    }

    private fun stopped(state: ConnectionState): ConnectionCause {
        val memory = state.memory
        return byTrouble(memory.prepare, state) ?: when {
            memory.prepare != Trouble.NONE && memory.prepare != Trouble.DISK_FULL -> ConnectionCause.PREPARE_FAILED
            state.freeBytes < FULL_BYTES -> ConnectionCause.DISK_FULL
            state.port == PortOwner.OTHER_ELICHIKA -> ConnectionCause.OTHER_ELICHIKA
            state.port == PortOwner.OTHER_APP -> ConnectionCause.OTHER_APP
            else -> byTrouble(memory.trouble, state) ?: when {
                // 137 and 143 are Android's kill signals, not a server fault.
                memory.expected || memory.exitCode == 137 || memory.exitCode == 143 -> ConnectionCause.PHONE_STOPPED_IT
                memory.stop == ServerStop.TIMER -> ConnectionCause.TIMER_STOPPED_IT
                memory.stop == ServerStop.TASK -> ConnectionCause.TASK_STOPPED_IT
                memory.stop == ServerStop.TOO_LONG -> ConnectionCause.TOOK_TOO_LONG
                // The address or the space is free again, so starting works now.
                memory.trouble == Trouble.PORT_TAKEN || memory.trouble == Trouble.DISK_FULL -> ConnectionCause.NOT_STARTED
                memory.stop == ServerStop.EXITED || memory.stop == ServerStop.REFUSED -> ConnectionCause.CRASHED
                else -> ConnectionCause.NOT_STARTED
            }
        }
    }

    private fun byTrouble(trouble: Trouble, state: ConnectionState): ConnectionCause? = when (trouble) {
        Trouble.DISK_FULL -> ConnectionCause.DISK_FULL.takeIf { state.freeBytes < state.memory.freeThen + ROOM_MADE_BYTES }
        Trouble.CONFIG_BROKEN -> ConnectionCause.CONFIG_BROKEN
        Trouble.DATA_BROKEN -> ConnectionCause.DATA_BROKEN
        Trouble.COSTUME -> ConnectionCause.COSTUME_RECOVERY
        Trouble.NONE, Trouble.PORT_TAKEN, Trouble.OTHER -> null
    }

    private fun running(state: ConnectionState): ConnectionCause {
        when (state.port) {
            PortOwner.FREE -> return ConnectionCause.ADDRESS_CHANGED
            PortOwner.OTHER_ELICHIKA -> return ConnectionCause.OTHER_ELICHIKA
            PortOwner.OTHER_APP -> return ConnectionCause.OTHER_APP
            PortOwner.OURS, PortOwner.UNKNOWN -> Unit
        }
        if (state.freeBytes < FULL_BYTES) return ConnectionCause.DISK_FULL
        val contact = state.contact
        val since = contact?.startedAt ?: state.memory.readyAt
        val open = contact?.failures.orEmpty().filter { !it.resolved && it.at <= state.now }
        // Account, version and region problems stay until the game gets through once.
        open.filter { it.at > state.now - REMEMBERED_MS }.sortedByDescending { it.at }
            .firstNotNullOfOrNull { lasting(it, state) }?.let { return it }
        val worked = contact != null && contact.lastSuccessAt >= since
        if (!worked) unsupportedGame(state)?.let { return it }
        open.filter { it.at >= maxOf(since, state.now - RECENT_MS) }.sortedByDescending { it.at }
            .firstNotNullOfOrNull { passing(it, state) }?.let { return it }
        if (worked) return ConnectionCause.ALL_GOOD
        val opened = state.memory.gameOpenedAt
        return when {
            contact != null && contact.lastContactAt >= since -> ConnectionCause.READY
            state.games.isEmpty() -> ConnectionCause.GAME_MISSING
            opened < since || state.now - opened < GAME_START_MS -> ConnectionCause.READY
            // Both the server and the moment the game started are known, and still
            // nothing arrived. The installed file tells the two remaining cases apart.
            state.games.all { it.opensHere } -> ConnectionCause.GAME_SILENT
            else -> ConnectionCause.GAME_ELSEWHERE
        }
    }

    /** Every installed game needs the region that was left out of the loaded data. */
    private fun unsupportedGame(state: ConnectionState): ConnectionCause? {
        if (state.games.isEmpty() || state.games.any { serves(state.languages, it.region) }) return null
        return wrongRegion(state.games.first().region)
    }

    private fun wrongRegion(region: String): ConnectionCause =
        if (region == "jp") ConnectionCause.JAPANESE_GAME_GLOBAL_DATA else ConnectionCause.GLOBAL_GAME_JAPANESE_DATA

    private fun lasting(failure: GameContact.Failure, state: ConnectionState): ConnectionCause? = when (failure.reason) {
        // Already corrected in the settings; the game has just not tried again yet.
        "wrong_region" -> wrongRegion(failure.region).takeUnless { serves(state.languages, failure.region) }
        "unknown_language" -> ConnectionCause.GAME_LANGUAGE
        "wrong_game" -> ConnectionCause.WRONG_GAME
        "account_missing" -> ConnectionCause.ACCOUNT_MISSING
        "account_refused" -> ConnectionCause.ACCOUNT_REFUSED
        else -> null
    }

    private fun passing(failure: GameContact.Failure, state: ConnectionState): ConnectionCause? = when (failure.reason) {
        "session_replaced", "out_of_order" -> ConnectionCause.LOGIN_AGAIN
        "too_slow", "busy" -> ConnectionCause.TOO_SLOW
        "disk_full" -> ConnectionCause.DISK_FULL
        "data_broken" -> ConnectionCause.DATA_BROKEN
        "storage_denied" -> ConnectionCause.STORAGE_DENIED
        "server_error" -> ConnectionCause.SERVER_ERROR
        "unsupported_request" -> ConnectionCause.FEATURE_MISSING
        "file_missing", "file_source", "file_cut", "file_broken" -> when {
            !state.storageAllowed -> ConnectionCause.STORAGE_DENIED
            failure.reason == "file_broken" -> ConnectionCause.FILES_BROKEN
            !state.internet -> ConnectionCause.OFFLINE
            failure.reason == "file_missing" -> ConnectionCause.FILES_MISSING
            else -> ConnectionCause.FILE_SOURCE_DOWN
        }
        else -> null
    }

    fun setup(state: ConnectionState, cause: ConnectionCause = cause(state)): SetupProgress {
        // A game that already got through once proves every earlier step.
        val connected = (state.contact?.lastSuccessAt ?: 0L) > 0L
        val serverReady = state.phase == ServerPhase.READY && cause !in serverProblems
        val done = SetupStep.entries.filterTo(LinkedHashSet()) { step ->
            when (step) {
                SetupStep.STORAGE -> state.storageAllowed
                SetupStep.GAME -> connected || state.games.isNotEmpty()
                SetupStep.SERVER -> serverReady
                SetupStep.INTERNET -> connected || state.internet
                SetupStep.CONNECT -> connected
            }
        }
        val current = SetupStep.entries.firstOrNull { it !in done }
        return SetupProgress(done, current, current == null || current == SetupStep.CONNECT)
    }

    /** Problems of the running server itself, to solve before the game is opened. */
    private val serverProblems = setOf(ConnectionCause.ADDRESS_CHANGED, ConnectionCause.OTHER_ELICHIKA,
        ConnectionCause.OTHER_APP, ConnectionCause.DISK_FULL,
        ConnectionCause.DATA_BROKEN, ConnectionCause.GLOBAL_GAME_JAPANESE_DATA, ConnectionCause.JAPANESE_GAME_GLOBAL_DATA)
}

/** Looks for this phone's server address among the texts built into a game client. */
internal object GameFile {
    private const val METADATA = "assets/bin/Data/Managed/Metadata/global-metadata.dat"
    private val addresses = listOf("http://localhost:8080", "http://127.0.0.1:8080").map { it.toByteArray(Charsets.US_ASCII) }

    internal fun namesThisPhone(apk: File): Boolean = runCatching {
        ZipFile(apk).use { zip ->
            val entry = zip.getEntry(METADATA) ?: return false
            zip.getInputStream(entry).use(::containsAddress)
        }
    }.getOrDefault(false)

    internal fun containsAddress(input: InputStream): Boolean {
        val overlap = addresses.maxOf { it.size } - 1
        val buffer = ByteArray(64 * 1024 + overlap)
        var kept = 0
        while (true) {
            val count = input.read(buffer, kept, buffer.size - kept)
            if (count < 0) return false
            val end = kept + count
            for (start in 0 until end) {
                if (buffer[start] == 'h'.code.toByte() && addresses.any { matches(buffer, start, end, it) }) return true
            }
            kept = minOf(overlap, end)
            System.arraycopy(buffer, end - kept, buffer, 0, kept)
        }
    }

    private fun matches(buffer: ByteArray, start: Int, end: Int, address: ByteArray): Boolean =
        start + address.size <= end && address.indices.all { buffer[start + it] == address[it] }
}
