package com.tagundo.elichika

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

/** What the preview needs from the phone. The host checks bring their own. */
internal interface LiveCostumePhone {
    /** Time since boot, sleep included. A changed clock does not move it. */
    fun elapsedMillis(): Long
    fun wallSeconds(): Long
    /** Negative when Android does not say. */
    fun bootCount(): Int
    /** Differs after a reinstall or on another phone (restored backup), not after an update. */
    fun installedAt(): Long
    fun game(): LiveCostumeTrust
    fun elichikaTrusted(): Boolean
    fun loadState(): String?
    fun saveState(state: String): Boolean
    fun grantGame()
    fun revokeGame()
}

internal enum class LiveCostumeTrust(val code: String) { OK("ok"), MISSING("missing"), UNTRUSTED("untrusted") }

internal data class LiveCostumeSlot(val path: String, val suitId: Long, val memberId: Long, val label: String)

internal data class LiveCostumeFile(val sha256: String, val size: Long, val label: String)

/**
 * One message from the game. [at] is wall-clock seconds and only used to show its age.
 * [otherFile]: a crash of an earlier file, told while a newer one was waiting.
 */
internal data class LiveCostumeReport(
    val generation: Long, val sha256: String, val code: String, val detail: String, val at: Long = 0,
    val otherFile: Boolean = false)

internal data class LiveCostumeReply(val on: Boolean, val generation: Long, val path: String?, val file: LiveCostumeFile?)

internal data class LiveCostumeStatus(
    val on: Boolean, val remainingSeconds: Long, val game: LiveCostumeTrust, val elichikaTrusted: Boolean,
    val slot: LiveCostumeSlot?, val generation: Long, val file: LiveCostumeFile?,
    val report: LiveCostumeReport?, val reportAgeSeconds: Long)

/**
 * All decisions of the live costume preview: the switch and its lease, the one
 * test costume, the one published file and what the game reported about it.
 *
 * Called at the same time by the game (binder threads), the Python tools and the
 * settings dialog. [publishing] admits one writer of the private folder and is
 * always taken before the state lock; the slow copy holds only [publishing], so a
 * polling game never waits for it.
 *
 * Refusals are IllegalStateExceptions whose message is a code the tools translate.
 */
internal class LiveCostumeRules(
    private val phone: LiveCostumePhone,
    private val directory: File,
    private val staging: File,
) {
    /** The switch stays on only for this boot and this installation. */
    private data class Lease(val until: Long, val boot: Int, val install: Long)

    private data class State(
        val generation: Long = 1,
        val lease: Lease? = null,
        val slot: LiveCostumeSlot? = null,
        val file: LiveCostumeFile? = null,
        val report: LiveCostumeReport? = null,
        val crashed: List<String> = emptyList())

    private data class Metadata(val path: String, val file: LiveCostumeFile)

    private val publishing = Any()
    private var loaded: State? = null

    /** Once per process: finish what a killed process or a reinstalled game left open. */
    fun start() {
        synchronized(publishing) {
            synchronized(this) {
                val state = current()
                val keep = if (state.file == null) null else published(state.generation).name
                directory.listFiles()?.forEach { if (it.name != keep) it.delete() }
                if (state.lease == null) phone.revokeGame() else grant()
            }
        }
    }

    @Synchronized
    fun switchOn() {
        if (!phone.elichikaTrusted()) refuse("self_untrusted")
        requireGame()
        val state = current()
        if (state.lease == null) {
            store(state.copy(generation = next(state), lease = lease(), file = null, report = null))
        }
        grant()
    }

    @Synchronized
    fun switchOff() = switchOff(current())

    @Synchronized
    fun setSlot(json: String) {
        val slot = slot(json) ?: refuse("wrong_slot")
        val state = current()
        val old = state.slot
        if (old != null && old.copy(label = slot.label) == slot) {
            if (old != slot) store(state.copy(slot = slot))
        } else {
            replaceFile(state, state.copy(generation = next(state), slot = slot, file = null, report = null))
        }
    }

    fun publish(file: String, metadataJson: String) {
        synchronized(publishing) {
            val metadata = synchronized(this) { metadata(metadataJson).also { requirePublishable(it) } }
            val incoming = File(directory, INCOMING)
            try {
                copy(staged(file), incoming, metadata.file)
                synchronized(this) {
                    // The switch, the slot or a crash report may have changed during the copy.
                    val state = requirePublishable(metadata)
                    val generation = next(state)
                    val target = published(generation)
                    Files.move(incoming.toPath(), target.toPath(),
                        StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
                    val changed = state.copy(generation = generation, lease = lease(), file = metadata.file, report = null)
                    if (!phone.saveState(encode(changed))) {
                        target.delete()
                        phone.saveState(encode(state))
                        throw IOException("The preview state could not be saved")
                    }
                    loaded = changed
                    if (state.file != null) published(state.generation).delete()
                    grant()
                }
            } catch (error: IOException) {
                throw IllegalStateException("bad_file", error)
            } finally {
                incoming.delete()
            }
        }
    }

    @Synchronized
    fun restore() {
        val state = current()
        replaceFile(state, state.copy(generation = next(state), file = null, report = null))
    }

    @Synchronized
    fun status(): LiveCostumeStatus {
        val state = current()
        val game = phone.game()
        // Stopping the game by force also drops its grant, so renew it whenever somebody looks.
        if (state.lease != null && game == LiveCostumeTrust.OK) phone.grantGame()
        return LiveCostumeStatus(state.lease != null,
            state.lease?.let { (it.until - phone.elapsedMillis() + 999) / 1000 }?.coerceAtLeast(0) ?: 0,
            game, phone.elichikaTrusted(), state.slot, state.generation, state.file, state.report,
            state.report?.let { (phone.wallSeconds() - it.at).coerceAtLeast(0) } ?: 0)
    }

    /** The game asks what to show and may tell how the last file went. */
    @Synchronized
    fun poll(protocol: Int, report: LiveCostumeReport?): LiveCostumeReply {
        if (protocol != PROTOCOL) return LiveCostumeReply(false, current().generation, null, null)
        report?.let(::accept)
        val state = current()
        val on = state.lease != null
        val file = state.file.takeIf { on && state.slot != null }
        return LiveCostumeReply(on, state.generation, if (file == null) null else state.slot?.path, file)
    }

    /** The published file, only for the generation that is current right now. */
    @Synchronized
    fun open(generation: Long): File? {
        val state = current()
        return if (state.lease == null || state.file == null || generation != state.generation) null
        else published(generation)
    }

    private fun accept(incoming: LiveCostumeReport) {
        if (incoming.code !in REPORTS) return
        val report = incoming.copy(sha256 = incoming.sha256.takeIf(SHA256::matches).orEmpty(),
            detail = plain(incoming.detail, MAX_DETAIL), at = phone.wallSeconds())
        val state = current()
        when {
            report.code == "crashed" -> {
                // The game repeats a report when our answer got lost. A file already
                // known to crash cannot be published again, so this is such a repeat.
                if (report.sha256 in state.crashed) return
                val crashed = if (report.sha256.isEmpty()) state.crashed else (state.crashed + report.sha256).takeLast(MAX_CRASHED)
                // The switch goes off and drops the waiting file as well, so keep that it is not to blame.
                val other = report.sha256.isNotEmpty() && state.file != null && state.file.sha256 != report.sha256
                switchOff(state.copy(report = report.copy(otherFile = other), crashed = crashed))
            }
            report.code == "unsupported" -> switchOff(state.copy(report = report))
            // Late news about a replaced file would read as news about the new one.
            state.lease == null || report.generation != state.generation -> return
            state.report?.copy(at = report.at) != report -> store(state.copy(report = report))
        }
    }

    /** The state after ending an expired lease and forgetting a file that is gone. */
    private fun current(): State {
        val state = loaded ?: decode(phone.loadState()).also { loaded = it }
        if (state.lease != null && !holds(state.lease)) {
            switchOff(state)
        } else if (state.file != null && published(state.generation).let { !it.isFile || it.length() != state.file.size }) {
            replaceFile(state, state.copy(generation = next(state), file = null, report = null))
        }
        return loaded!!
    }

    private fun lease() = Lease(phone.elapsedMillis() + LEASE_MILLIS, phone.bootCount(), phone.installedAt())

    private fun holds(lease: Lease): Boolean =
        lease.until - phone.elapsedMillis() in 1..LEASE_MILLIS &&
            lease.boot == phone.bootCount() && lease.install == phone.installedAt()

    private fun switchOff(state: State) {
        replaceFile(state, state.copy(lease = null, file = null))
        phone.revokeGame()
    }

    private fun replaceFile(before: State, after: State) {
        store(after)
        if (before.file != null) published(before.generation).delete()
    }

    private fun store(state: State) {
        loaded = state
        phone.saveState(encode(state))
    }

    /** The clock keeps this growing even after the user cleared the app's data. */
    private fun next(state: State): Long = maxOf(state.generation + 1, phone.wallSeconds())

    private fun grant() {
        if (phone.game() == LiveCostumeTrust.OK) phone.grantGame()
    }

    private fun requireGame() {
        when (phone.game()) {
            LiveCostumeTrust.OK -> Unit
            LiveCostumeTrust.MISSING -> refuse("game_missing")
            LiveCostumeTrust.UNTRUSTED -> refuse("game_untrusted")
        }
    }

    private fun requirePublishable(metadata: Metadata): State {
        if (!phone.elichikaTrusted()) refuse("self_untrusted")
        requireGame()
        val state = current()
        if (state.lease == null) refuse("off")
        val slot = state.slot ?: refuse("no_slot")
        if (metadata.path != slot.path) refuse("wrong_slot")
        if (metadata.file.sha256 in state.crashed) refuse("crashed_file")
        return state
    }

    /** Only a real file inside the staging folder; links are followed before the check. */
    private fun staged(path: String): File {
        val root = staging.canonicalFile
        val file = File(path).canonicalFile
        if (file == root || !file.toPath().startsWith(root.toPath()) || !file.isFile) throw IOException("Not a staged file")
        return file
    }

    /** Check the very bytes that are kept, not the staged file, which others may still write to. */
    private fun copy(source: File, target: File, expected: LiveCostumeFile) {
        Files.createDirectories(directory.toPath())
        val digest = MessageDigest.getInstance("SHA-256")
        var copied = 0L
        source.inputStream().use { input ->
            FileOutputStream(target).use { output ->
                val buffer = ByteArray(1 shl 16)
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    copied += count
                    if (copied > expected.size) throw IOException("The staged file is too long")
                    digest.update(buffer, 0, count)
                    output.write(buffer, 0, count)
                }
                output.fd.sync()
            }
        }
        val sha256 = digest.digest().joinToString("") { "%02x".format(it) }
        if (copied != expected.size || sha256 != expected.sha256) throw IOException("The staged file differs from its description")
    }

    private fun published(generation: Long) = File(directory, "costume-$generation")

    private fun encode(state: State): String = JSONObject().apply {
        put("v", STATE_VERSION)
        put("generation", state.generation)
        state.lease?.let { put("lease", JSONObject().put("until", it.until).put("boot", it.boot).put("install", it.install)) }
        state.slot?.let { put("slot", json(it)) }
        state.file?.let { put("file", json(it)) }
        state.report?.let { put("report", json(it).put("at", it.at)) }
        put("crashed", JSONArray(state.crashed))
    }.toString()

    private fun decode(text: String?): State {
        if (text == null) return State()
        return try {
            val json = JSONObject(text)
            if (json.getInt("v") != STATE_VERSION) return State()
            val crashed = json.getJSONArray("crashed")
            State(
                generation = json.getLong("generation").coerceAtLeast(1),
                lease = json.optJSONObject("lease")?.let {
                    val boot = it.getInt("boot")
                    // Without a boot count nothing tells this boot from the next one, so it has ended.
                    Lease(if (boot < 0) 0 else it.getLong("until"), boot, it.getLong("install"))
                },
                slot = json.optJSONObject("slot")?.let { slot(it.toString()) },
                file = json.optJSONObject("file")?.let { LiveCostumeFile(it.getString("sha256"), it.getLong("size"), it.getString("label")) },
                report = json.optJSONObject("report")?.let {
                    LiveCostumeReport(it.getLong("generation"), it.getString("sha256"), it.getString("code"), it.getString("detail"), it.getLong("at"),
                        it.optBoolean("other_file"))
                },
                crashed = (0 until crashed.length()).map { crashed.getString(it) })
        } catch (_: JSONException) {
            State()
        }
    }

    private fun slot(text: String): LiveCostumeSlot? {
        val json = parse(text) ?: return null
        val path = json.opt("path") as? String ?: return null
        val suit = whole(json, "suit_id") ?: return null
        val member = whole(json, "member_id") ?: return null
        val label = json.opt("label") as? String ?: return null
        if (!validPath(path) || suit <= 0 || member <= 0) return null
        return LiveCostumeSlot(path, suit, member, plain(label, MAX_LABEL))
    }

    private fun metadata(text: String): Metadata {
        val json = parse(text)
        val path = json?.opt("path") as? String
        val sha256 = json?.opt("sha256") as? String
        val size = json?.let { whole(it, "size") }
        if (path == null || sha256 == null || !SHA256.matches(sha256) || size == null || size !in 1..MAX_BYTES) refuse("bad_file")
        return Metadata(path, LiveCostumeFile(sha256, size, plain(json.opt("label") as? String ?: "", MAX_LABEL)))
    }

    companion object {
        const val PROTOCOL = 1
        const val MAX_BYTES = 96L * 1024 * 1024
        const val LEASE_MILLIS = 2L * 60 * 60 * 1000
        val REPORTS = listOf("ready", "shown", "restored", "rejected_transfer", "rejected_bundle",
            "rejected_model", "reload_failed", "crashed", "unsupported")

        private const val STATE_VERSION = 1
        private const val INCOMING = "incoming"
        private const val MAX_PATH_BYTES = 64
        private const val MAX_LABEL = 120
        private const val MAX_DETAIL = 200
        private const val MAX_CRASHED = 100
        private val SHA256 = Regex("[0-9a-f]{64}")
        private val REQUEST = Regex("/costume/([1-9][0-9]{0,18})")

        /** The generation named by a requested path, or null for any other path. */
        fun requestedGeneration(path: String?): Long? =
            path?.let(REQUEST::matchEntire)?.groupValues?.get(1)?.toLongOrNull()

        fun toJson(status: LiveCostumeStatus): String = JSONObject().apply {
            put("v", 1)
            put("on", status.on)
            put("remaining_seconds", status.remainingSeconds)
            put("game", status.game.code)
            put("elichika", if (status.elichikaTrusted) "ok" else "untrusted")
            put("slot", status.slot?.let(::json) ?: JSONObject.NULL)
            put("generation", status.generation)
            put("file", status.file?.let(::json) ?: JSONObject.NULL)
            put("report", status.report?.let { json(it).put("age_seconds", status.reportAgeSeconds) } ?: JSONObject.NULL)
        }.toString()

        private fun json(slot: LiveCostumeSlot) = JSONObject().put("path", slot.path)
            .put("suit_id", slot.suitId).put("member_id", slot.memberId).put("label", slot.label)

        private fun json(file: LiveCostumeFile) = JSONObject().put("sha256", file.sha256)
            .put("size", file.size).put("label", file.label)

        private fun json(report: LiveCostumeReport) = JSONObject().put("generation", report.generation)
            .put("sha256", report.sha256).put("code", report.code).put("detail", report.detail)
            .put("other_file", report.otherFile)

        private fun parse(text: String): JSONObject? = try { JSONObject(text) } catch (_: JSONException) { null }

        private fun whole(json: JSONObject, name: String): Long? = when (val value = json.opt(name)) {
            is Int -> value.toLong()
            is Long -> value
            else -> null
        }

        private fun validPath(path: String): Boolean {
            val bytes = path.toByteArray(Charsets.UTF_8)
            return bytes.size in 1..MAX_PATH_BYTES && path.none(Char::isISOControl) && String(bytes, Charsets.UTF_8) == path
        }

        /** One short line of text that is only ever shown. */
        private fun plain(text: String, limit: Int): String =
            text.map { if (it.isISOControl()) ' ' else it }.joinToString("").trim().take(limit).trimEnd(Char::isHighSurrogate)

        private fun refuse(code: String): Nothing = throw IllegalStateException(code)
    }
}
