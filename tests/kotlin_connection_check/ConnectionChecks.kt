package com.tagundo.elichika

import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Host checks of the pure decision code; run by tests/test_android_connection_check.py. */
private const val NOW = 1_800_000_000_000L
private const val MINUTE = 60_000L
private const val STARTED = NOW - 10 * MINUTE
private val global = InstalledGame("gl", "com.klab.lovelive.allstars.global", true)
private val japanese = InstalledGame("jp", "com.klab.lovelive.allstars", true)
private var checks = 0

private fun expect(name: String, wanted: Any?, got: Any?) {
    checks++
    check(wanted == got) { "$name: expected $wanted, got $got" }
}

private fun failure(reason: String, at: Long = NOW - MINUTE, region: String = "gl", path: String = "/login/login", resolved: Boolean = false) =
    GameContact.Failure(at, path, "", 500, reason, region, 1, resolved)

private fun contact(vararg failures: GameContact.Failure, success: Long = 0L, last: Long = failures.maxOfOrNull { it.at } ?: success,
                    started: Long = STARTED) = GameContact(started, last, "/login/login", success, "gl", failures.toList())

private val stopped = ConnectionState(NOW, ServerPhase.STOPPED, port = PortOwner.FREE, games = listOf(global))
private val ready = ConnectionState(NOW, ServerPhase.READY, port = PortOwner.OURS, games = listOf(global),
    memory = ServerMemory(expected = true, readyAt = STARTED + 1000), contact = contact())

private fun cause(name: String, wanted: ConnectionCause, state: ConnectionState) = expect(name, wanted, ConnectionCheck.cause(state))

private fun serverIsNotRunning() {
    cause("first start", ConnectionCause.NOT_STARTED, stopped)
    cause("Stop pressed", ConnectionCause.NOT_STARTED, stopped.copy(memory = ServerMemory(stop = ServerStop.USER)))
    cause("app ended by Android", ConnectionCause.PHONE_STOPPED_IT, stopped.copy(memory = ServerMemory(expected = true)))
    cause("process killed", ConnectionCause.PHONE_STOPPED_IT, stopped.copy(memory = ServerMemory(stop = ServerStop.EXITED, exitCode = 137)))
    cause("auto stop", ConnectionCause.TIMER_STOPPED_IT, stopped.copy(memory = ServerMemory(stop = ServerStop.TIMER)))
    cause("after a download", ConnectionCause.TASK_STOPPED_IT, stopped.copy(memory = ServerMemory(stop = ServerStop.TASK)))
    cause("crash", ConnectionCause.CRASHED, stopped.copy(memory = ServerMemory(stop = ServerStop.EXITED, exitCode = 2)))
    cause("start refused", ConnectionCause.CRASHED, stopped.copy(memory = ServerMemory(stop = ServerStop.REFUSED, trouble = Trouble.OTHER)))
    cause("five minutes", ConnectionCause.TOOK_TOO_LONG, stopped.copy(memory = ServerMemory(stop = ServerStop.TOO_LONG)))
    cause("preparing", ConnectionCause.PREPARING, stopped.copy(phase = ServerPhase.PREPARING, busy = true))
    cause("loading", ConnectionCause.LOADING, stopped.copy(phase = ServerPhase.LOADING))
    cause("downloading", ConnectionCause.TASK_RUNNING, stopped.copy(busy = true))
    cause("Termux", ConnectionCause.OTHER_ELICHIKA, stopped.copy(port = PortOwner.OTHER_ELICHIKA))
    cause("other app", ConnectionCause.OTHER_APP, stopped.copy(port = PortOwner.OTHER_APP,
        memory = ServerMemory(stop = ServerStop.EXITED, exitCode = 2, trouble = Trouble.PORT_TAKEN)))
    cause("other app has left", ConnectionCause.NOT_STARTED, stopped.copy(
        memory = ServerMemory(stop = ServerStop.EXITED, exitCode = 2, trouble = Trouble.PORT_TAKEN)))
    cause("damaged settings", ConnectionCause.CONFIG_BROKEN, stopped.copy(memory = ServerMemory(prepare = Trouble.CONFIG_BROKEN)))
    cause("damaged data", ConnectionCause.DATA_BROKEN, stopped.copy(memory = ServerMemory(stop = ServerStop.EXITED, trouble = Trouble.DATA_BROKEN)))
    cause("costume recovery", ConnectionCause.COSTUME_RECOVERY, stopped.copy(memory = ServerMemory(prepare = Trouble.COSTUME)))
    cause("preparation failed", ConnectionCause.PREPARE_FAILED, stopped.copy(memory = ServerMemory(prepare = Trouble.OTHER)))
    val full = ServerMemory(prepare = Trouble.DISK_FULL, freeThen = 500L * 1024 * 1024)
    cause("no room to prepare", ConnectionCause.DISK_FULL, stopped.copy(memory = full, freeBytes = 600L * 1024 * 1024))
    cause("room was made", ConnectionCause.NOT_STARTED, stopped.copy(memory = full, freeBytes = 900L * 1024 * 1024))
    cause("no room at all", ConnectionCause.DISK_FULL, stopped.copy(freeBytes = 1024))
}

private fun gameIsRefused() {
    fun after(reason: String, region: String = "gl") = ready.copy(contact = contact(failure(reason, region = region)))
    cause("Global game, Japanese data", ConnectionCause.GLOBAL_GAME_JAPANESE_DATA, after("wrong_region").copy(languages = setOf("ja")))
    cause("Japanese game, Global data", ConnectionCause.JAPANESE_GAME_GLOBAL_DATA, after("wrong_region", "jp").copy(languages = setOf("ko")))
    cause("region corrected since", ConnectionCause.READY, after("wrong_region"))
    cause("region known before the first try", ConnectionCause.GLOBAL_GAME_JAPANESE_DATA, ready.copy(languages = setOf("ja")))
    cause("the other installed game fits", ConnectionCause.READY, ready.copy(languages = setOf("ja"), games = listOf(global, japanese)))
    cause("Thai", ConnectionCause.GAME_LANGUAGE, after("unknown_language"))
    cause("unsupported client", ConnectionCause.WRONG_GAME, after("wrong_game"))
    cause("no such account", ConnectionCause.ACCOUNT_MISSING, after("account_missing"))
    cause("old login", ConnectionCause.ACCOUNT_REFUSED, after("account_refused"))
    cause("another device", ConnectionCause.LOGIN_AGAIN, after("session_replaced"))
    cause("repeated request", ConnectionCause.LOGIN_AGAIN, after("out_of_order"))
    cause("slow", ConnectionCause.TOO_SLOW, after("too_slow"))
    cause("locked", ConnectionCause.TOO_SLOW, after("busy"))
    cause("server fault", ConnectionCause.SERVER_ERROR, after("server_error"))
    cause("unknown feature", ConnectionCause.FEATURE_MISSING, after("unsupported_request"))
    cause("disk full while playing", ConnectionCause.DISK_FULL, after("disk_full"))
    cause("shutting down", ConnectionCause.READY, after("stopping"))
    cause("a newer server's word", ConnectionCause.READY, after("something_new"))
    cause("account problem survives a restart", ConnectionCause.ACCOUNT_MISSING,
        ready.copy(contact = contact(failure("account_missing", at = STARTED - MINUTE))))
    cause("a week-old account problem does not", ConnectionCause.READY,
        ready.copy(contact = contact(failure("account_missing", at = NOW - 8 * 24 * 60 * MINUTE))))
    cause("a server fault before the restart is over", ConnectionCause.READY,
        ready.copy(contact = contact(failure("server_error", at = STARTED - MINUTE))))
    cause("solved", ConnectionCause.ALL_GOOD,
        ready.copy(contact = contact(failure("account_missing", resolved = true), success = NOW - 1000)))
    cause("one failure while playing", ConnectionCause.SERVER_ERROR,
        ready.copy(contact = contact(failure("server_error"), success = NOW - 1000)))
    cause("an old one while playing", ConnectionCause.ALL_GOOD, ready.copy(memory = ServerMemory(readyAt = NOW - 90 * MINUTE),
        contact = contact(failure("server_error", at = NOW - 60 * MINUTE), success = NOW - 1000, started = NOW - 90 * MINUTE)))
    cause("a wrong phone clock cannot hide the newest answer", ConnectionCause.ALL_GOOD,
        ready.copy(contact = contact(failure("account_missing", at = NOW + 60 * MINUTE), success = NOW - 1000)))
}

private fun filesAndPhone() {
    fun file(reason: String) = ready.copy(contact = contact(failure(reason, path = "/static", region = ""), success = NOW - 2 * MINUTE))
    cause("missing", ConnectionCause.FILES_MISSING, file("file_missing"))
    cause("source down", ConnectionCause.FILE_SOURCE_DOWN, file("file_source"))
    cause("cut", ConnectionCause.FILE_SOURCE_DOWN, file("file_cut"))
    cause("partly downloaded", ConnectionCause.FILES_BROKEN, file("file_broken").copy(internet = false))
    cause("offline", ConnectionCause.OFFLINE, file("file_missing").copy(internet = false))
    cause("no permission", ConnectionCause.STORAGE_DENIED, file("file_missing").copy(storageAllowed = false, internet = false))
    cause("permission refused by the system", ConnectionCause.STORAGE_DENIED, file("storage_denied"))
    cause("full while running", ConnectionCause.DISK_FULL, ready.copy(freeBytes = 0))
}

private fun gameNeverArrives() {
    cause("nothing tried yet", ConnectionCause.READY, ready)
    cause("server address changed", ConnectionCause.ADDRESS_CHANGED, ready.copy(port = PortOwner.FREE))
    cause("address moved away from Termux", ConnectionCause.OTHER_ELICHIKA, ready.copy(port = PortOwner.OTHER_ELICHIKA))
    cause("a slow probe blames nobody", ConnectionCause.READY, ready.copy(port = PortOwner.UNKNOWN))
    cause("no game", ConnectionCause.GAME_MISSING, ready.copy(games = emptyList()))
    fun opened(ago: Long, game: InstalledGame) = ready.copy(games = listOf(game), memory = ready.memory.copy(gameOpenedAt = NOW - ago))
    cause("the game is still starting", ConnectionCause.READY, opened(5_000, global))
    cause("made for this phone", ConnectionCause.GAME_SILENT, opened(MINUTE, global))
    cause("made for another server", ConnectionCause.GAME_ELSEWHERE, opened(MINUTE, global.copy(opensHere = false)))
    cause("opened before the server was ready", ConnectionCause.READY, opened(11 * MINUTE, global.copy(opensHere = false)))
    cause("another client works, though none was found", ConnectionCause.ALL_GOOD,
        ready.copy(games = emptyList(), contact = contact(success = NOW - 1000)))
    cause("yesterday's success is not today's", ConnectionCause.READY, ready.copy(contact = contact(success = STARTED - MINUTE)))
    cause("installing while the server answers", ConnectionCause.READY, ready.copy(busy = true))
    cause("a server without the record", ConnectionCause.READY, ready.copy(contact = null))
}

private fun firstInstallation() {
    fun step(name: String, wanted: SetupStep?, mayOpen: Boolean, state: ConnectionState) {
        val plan = ConnectionCheck.setup(state)
        expect("$name (step)", wanted, plan.current)
        expect("$name (may the game be opened)", mayOpen, plan.mayOpenGame)
    }
    val empty = stopped.copy(storageAllowed = false, games = emptyList())
    step("fresh", SetupStep.STORAGE, false, empty)
    step("permission given", SetupStep.GAME, false, empty.copy(storageAllowed = true))
    step("game installed", SetupStep.SERVER, false, stopped)
    step("server loading", SetupStep.SERVER, false, stopped.copy(phase = ServerPhase.LOADING))
    step("server up, wrong region", SetupStep.SERVER, false, ready.copy(languages = setOf("ja")))
    step("server up, offline", SetupStep.INTERNET, false, ready.copy(internet = false))
    step("ready", SetupStep.CONNECT, true, ready)
    step("connected", null, true, ready.copy(contact = contact(success = NOW - 1000)))
    step("connected before, server off", SetupStep.SERVER, false, stopped.copy(contact = contact(success = STARTED - MINUTE)))
    step("connected before, now offline", null, true, ready.copy(internet = false, contact = contact(success = NOW - 1000)))
    expect("number", 3, ConnectionCheck.setup(stopped).number)
}

private fun textsAndFiles(root: File) {
    expect("port", Trouble.PORT_TAKEN, Trouble.of("listen tcp 0.0.0.0:8080: bind: address already in use"))
    expect("Go disk", Trouble.DISK_FULL, Trouble.of("write x: no space left on device"))
    expect("Android disk", Trouble.DISK_FULL, Trouble.of("write failed: ENOSPC (No space left on device)"))
    expect("SQLite disk", Trouble.DISK_FULL, Trouble.of("database or disk is full (13)"))
    expect("updater disk", Trouble.DISK_FULL, Trouble.of("Game-data update refused (INSUFFICIENT_UPGRADE_SPACE)"))
    expect("settings", Trouble.CONFIG_BROKEN, Trouble.of("config file is wrong, change/delete it and try again"))
    expect("costume", Trouble.COSTUME, Trouble.of("Game-data update refused (COSTUME_RECOVERY_REQUIRED)"))
    expect("unknown", Trouble.NONE, Trouble.of("panic: something else"))
    expect("languages", setOf("ja", "ko"), ConnectionCheck.languages(" ja, KO ,xx"))
    expect("blank languages load everything", true, ConnectionCheck.serves(ConnectionCheck.languages(""), "gl"))

    val record = GameContact.parse(File(root, "game_contact.json").readText())!!
    expect("written by Go: region", "gl", record.region)
    expect("written by Go: failure", listOf("account_missing", "/login/login", 500, 2),
        record.failures.first().run { listOf(reason, path, status, count) })
    expect("written by Go: file", "abc", record.failures.last().file)
    expect("damaged", null, GameContact.parse("{"))
    expect("other version", null, GameContact.parse("""{"version":2}"""))
    expect("no free text", "", GameContact.parse("""{"version":1,"last_contact_path":"/x?u=1&k=<b>"}""")!!.lastContactPath)
    expect("no file", null, GameContact.read(File(root, "absent")))

    fun apk(name: String, entry: String, content: ByteArray) = File(root, name).also { file ->
        ZipOutputStream(file.outputStream()).use { it.putNextEntry(ZipEntry(entry)); it.write(content) }
    }
    val metadata = "assets/bin/Data/Managed/Metadata/global-metadata.dat"
    val address = "http://localhost:8080".toByteArray()
    // Every position around the 64 KB read boundary, where a careless search misses it.
    for (offset in 65_500..65_560) {
        val content = ByteArray(80_000) { 'h'.code.toByte() }.also { address.copyInto(it, offset) }
        expect("address at $offset", true, GameFile.containsAddress(content.inputStream()))
    }
    expect("this phone", true, GameFile.namesThisPhone(apk("a.apk", metadata, "x".toByteArray() + "http://127.0.0.1:8080y".toByteArray())))
    expect("another server", false, GameFile.namesThisPhone(apk("b.apk", metadata, "https://example.com http://localhost/ http://localhost:80".toByteArray())))
    expect("another app", false, GameFile.namesThisPhone(apk("c.apk", "assets/x", address)))
    expect("not an app", false, GameFile.namesThisPhone(File(root, "game_contact.json")))
}

fun main(arguments: Array<String>) {
    serverIsNotRunning()
    gameIsRefused()
    filesAndPhone()
    gameNeverArrives()
    firstInstallation()
    textsAndFiles(File(arguments.single()))
    println("ANDROID_CONNECTION_CHECKS_PASS $checks")
}
