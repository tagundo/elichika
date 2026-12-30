package com.tagundo.elichika

import org.json.JSONObject
import java.io.File
import java.nio.file.Files
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

private const val HOUR = 60L * 60 * 1000
private const val SLOT = """{"path":"Q{","suit_id":100012001,"member_id":1,"label":"Test costume"}"""

private class Phone : LiveCostumePhone {
    @Volatile var elapsed = 10L * 60 * 1000
    var wall = 1_700_000_000L
    var boot = 7
    var install = 42L
    var trust = LiveCostumeTrust.OK
    var self = true
    var stored: String? = null
    var saves = true
    var writes = 0
    @Volatile var granted = false
    var onGame: (() -> Unit)? = null

    override fun elapsedMillis() = elapsed
    override fun wallSeconds() = wall
    override fun bootCount() = boot
    override fun installedAt() = install
    override fun game(): LiveCostumeTrust { onGame?.invoke(); return trust }
    override fun elichikaTrusted() = self
    override fun loadState() = stored
    override fun saveState(state: String): Boolean { if (saves) { stored = state; writes++ }; return saves }
    override fun grantGame() { granted = true }
    override fun revokeGame() { granted = false }
}

private class World(parent: File) {
    val root: File = Files.createTempDirectory(parent.toPath(), "costume").toFile()
    val directory = File(root, "private")
    val staging = File(root, "staging").apply { mkdirs() }
    val phone = Phone()
    var rules = LiveCostumeRules(phone, directory, staging)

    /** The process ended and Android started it again. */
    fun restart() { rules = LiveCostumeRules(phone, directory, staging) }

    fun ready(): World { rules.start(); rules.switchOn(); rules.setSlot(SLOT); return this }

    fun stage(bytes: ByteArray, name: String = "prepared.unity") = File(staging, name).apply { writeBytes(bytes) }

    fun publish(bytes: ByteArray) = rules.publish(stage(bytes).path, metadata(bytes))

    fun json() = JSONObject(LiveCostumeRules.toJson(rules.status()))

    fun files() = directory.list()?.toList().orEmpty()

    fun report(code: String, sha256: String = "", generation: Long = rules.status().generation, detail: String = "") =
        rules.poll(1, LiveCostumeReport(generation, sha256, code, detail))
}

private fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

private fun metadata(bytes: ByteArray, path: String = "Q{", size: Any = bytes.size, sha256: String = sha(bytes)): String =
    JSONObject().put("path", path).put("sha256", sha256).put("size", size).put("label", "body.unity").toString()

private fun bytes(seed: Int, size: Int = 150_000) = ByteArray(size) { (it * 31 + seed).toByte() }

private fun refused(code: String, action: () -> Unit) {
    val message = try { action(); "nothing refused" } catch (error: IllegalStateException) { error.message }
    check(message == code) { "Expected $code, got $message" }
}

private fun offByDefaultAndTrust(parent: File) {
    val world = World(parent)
    val data = bytes(1)
    world.rules.start()
    val status = world.json()
    check(status.getInt("v") == 1 && !status.getBoolean("on") && status.getLong("remaining_seconds") == 0L)
    check(status.getString("game") == "ok" && status.getString("elichika") == "ok" && status.getLong("generation") >= 1)
    check(status.isNull("slot") && status.isNull("file") && status.isNull("report"))
    val reply = world.rules.poll(1, null)
    check(!reply.on && reply.generation >= 1 && reply.file == null && reply.path == null)
    check(!world.phone.granted && world.rules.open(reply.generation) == null)
    refused("off") { world.publish(data) }
    world.rules.setSlot(SLOT)
    refused("off") { world.publish(data) }

    world.phone.trust = LiveCostumeTrust.MISSING
    refused("game_missing") { world.rules.switchOn() }
    refused("game_missing") { world.publish(data) }
    check(world.json().getString("game") == "missing")
    world.phone.trust = LiveCostumeTrust.UNTRUSTED
    refused("game_untrusted") { world.rules.switchOn() }
    refused("game_untrusted") { world.publish(data) }
    world.phone.trust = LiveCostumeTrust.OK
    world.phone.self = false
    refused("self_untrusted") { world.rules.switchOn() }
    refused("self_untrusted") { world.publish(data) }
    check(world.json().getString("elichika") == "untrusted")
    check(!world.rules.status().on && !world.phone.granted && world.files().isEmpty())

    // The game was removed while the preview is on: no new grant for whatever takes its name.
    world.phone.self = true
    world.rules.switchOn()
    world.phone.granted = false
    world.phone.trust = LiveCostumeTrust.UNTRUSTED
    world.rules.status()
    check(!world.phone.granted)
}

private fun publishing(parent: File) {
    val world = World(parent)
    val first = bytes(1)
    val second = bytes(2)
    world.rules.start()
    world.rules.switchOn()
    val begun = world.rules.status().generation
    check(world.phone.granted && world.rules.poll(1, null).let { it.on && it.file == null })
    refused("no_slot") { world.publish(first) }

    for (bad in listOf("", "[]", "{", "{}", SLOT.replace("Q{", ""), SLOT.replace("Q{", "x".repeat(65)),
        SLOT.replace("Q{", "가".repeat(22)), SLOT.replace("Q{", "a\\u0000"), SLOT.replace("Q{", "\\ud800"),
        SLOT.replace("100012001", "0"), SLOT.replace("100012001", "\"1\""), SLOT.replace("100012001", "true"),
        SLOT.replace(":1,", ":1.5,"), SLOT.replace("\"Test costume\"", "7"))) {
        refused("wrong_slot") { world.rules.setSlot(bad) }
    }
    check(world.json().isNull("slot") && world.rules.status().generation == begun)
    world.rules.setSlot(SLOT)
    val slot = world.json().getJSONObject("slot")
    check(slot.getString("path") == "Q{" && slot.getLong("suit_id") == 100012001L && slot.getLong("member_id") == 1L &&
        slot.getString("label") == "Test costume")

    val staged = world.stage(first)
    refused("wrong_slot") { world.rules.publish(staged.path, metadata(first, path = "q{")) }
    for (bad in listOf("", "{}", metadata(first, size = 0), metadata(first, size = 96L * 1024 * 1024 + 1), metadata(first, size = "5"),
        metadata(first, sha256 = sha(first).uppercase()), metadata(first, sha256 = sha(second)),
        metadata(first, size = first.size - 1), metadata(first, size = first.size + 1))) {
        refused("bad_file") { world.rules.publish(staged.path, bad) }
    }
    val outside = File(world.root, "outside.unity").apply { writeBytes(first) }
    val sibling = File(world.root, "staging-other").apply { mkdirs() }
    File(sibling, "prepared.unity").writeBytes(first)
    Files.createSymbolicLink(File(world.staging, "link").toPath(), outside.toPath())
    for (path in listOf(outside.path, "${world.staging}/../outside.unity", "${world.staging}/link", "${sibling}/prepared.unity",
        world.staging.path, "${world.staging}/missing", "", "${world.staging}/prepared.unity\u0000")) {
        refused("bad_file") { world.rules.publish(path, metadata(first)) }
    }
    check(world.files().isEmpty() && world.rules.status().file == null) { "A refused file leaves nothing behind" }

    val before = world.rules.status().generation
    world.publish(first)
    val reply = world.rules.poll(1, null)
    check(reply.on && reply.generation > before && reply.path == "Q{" && reply.file!!.sha256 == sha(first) && reply.file!!.size == first.size.toLong())
    check(world.rules.open(reply.generation)!!.readBytes().contentEquals(first) && staged.readBytes().contentEquals(first))
    for (other in listOf(reply.generation - 1, reply.generation + 1, 0L, -1L)) check(world.rules.open(other) == null)
    check(world.rules.poll(2, null).let { !it.on && it.file == null }) { "An unknown protocol gets nothing" }

    // An open file outlives its replacement, and only the new one stays on disk.
    val reading = world.rules.open(reply.generation)!!.inputStream()
    world.publish(second)
    val next = world.rules.poll(1, null)
    check(next.generation > reply.generation && world.rules.open(reply.generation) == null)
    check(reading.use { it.readBytes() }.contentEquals(first) && world.rules.open(next.generation)!!.readBytes().contentEquals(second))
    check(world.files().size == 1)

    // A full disk keeps the previous costume.
    world.phone.saves = false
    refused("bad_file") { world.publish(first) }
    world.phone.saves = true
    check(world.rules.poll(1, null) == next && world.files().size == 1)

    // Turned off, or given another slot, while the file was being copied.
    var calls = 0
    world.phone.onGame = { if (++calls == 2) world.rules.switchOff() }
    refused("off") { world.publish(first) }
    world.phone.onGame = null
    check(world.files().isEmpty() && !world.phone.granted)
    world.rules.switchOn()
    calls = 0
    world.phone.onGame = { if (++calls == 2) world.rules.setSlot(SLOT.replace("Q{", "other")) }
    refused("wrong_slot") { world.publish(first) }
    world.phone.onGame = null
    check(world.files().isEmpty())
}

private fun slotRestoreAndGenerations(parent: File) {
    val world = World(parent).ready()
    world.publish(bytes(1))
    var last = world.rules.status().generation
    fun grew(what: String) { val now = world.rules.status().generation; check(now > last) { what }; last = now }

    world.rules.setSlot(SLOT.replace("Test costume", "New name"))
    check(world.rules.status().let { it.generation == last && it.file != null && it.slot!!.label == "New name" })
    world.rules.setSlot(SLOT.replace("100012001", "100012002"))
    grew("another costume")
    check(world.rules.status().file == null && world.files().isEmpty())
    world.phone.wall = 5 // the user set the clock back
    world.publish(bytes(1)); grew("publish")
    world.rules.restore(); grew("restore")
    check(world.rules.poll(1, null).let { it.on && it.file == null && it.path == null } && world.files().isEmpty())
    world.rules.restore(); grew("restore again")
    world.rules.switchOn()
    check(world.rules.status().generation == last) { "Already on" }
    world.publish(bytes(1)); grew("publish")
    world.rules.switchOff()
    check(!world.phone.granted && world.files().isEmpty() && world.rules.poll(1, null).let { !it.on && it.file == null })
    world.rules.switchOn(); grew("switch on")
    check(world.rules.poll(1, null).file == null) { "The preview starts with the original costume" }

    // The game must notice a new costume even after the user cleared Elichika's data.
    world.phone.wall = last + 60
    world.phone.stored = null
    world.directory.deleteRecursively()
    world.restart()
    world.ready()
    grew("cleared data")

    // Somebody removed the private file.
    world.publish(bytes(3)); grew("publish")
    world.directory.listFiles()!!.forEach { it.delete() }
    check(world.rules.open(last) == null && world.rules.poll(1, null).let { it.on && it.file == null })
    grew("lost file")
}

private fun leases(parent: File) {
    val world = World(parent).ready()
    val phone = world.phone
    val start = phone.elapsed
    check(world.json().getLong("remaining_seconds") == 7200L)
    phone.elapsed = start + 2 * HOUR - 1
    check(world.rules.status().let { it.on && it.remainingSeconds == 1L })
    world.publish(bytes(1))
    phone.elapsed += HOUR
    phone.wall += 400L * 24 * 3600
    check(world.rules.status().let { it.on && it.remainingSeconds == 3600L }) { "Sending extends the lease, the clock does not matter" }
    val shown = world.rules.poll(1, null)
    phone.elapsed += HOUR
    val ended = world.rules.poll(1, null)
    check(shown.file != null && !ended.on && ended.file == null) { "The lease ends while the game is polling" }
    check(!phone.granted && world.files().isEmpty() && world.rules.open(shown.generation) == null)
    refused("off") { world.publish(bytes(1)) }

    // The process ends and comes back during the lease: same costume, granted again.
    world.rules.switchOn()
    world.publish(bytes(2))
    val kept = world.rules.poll(1, null)
    File(world.directory, "incoming").writeText("half a copy")
    File(world.directory, "costume-1").writeText("older")
    phone.granted = false
    world.restart()
    world.rules.start()
    check(phone.granted && world.rules.poll(1, null) == kept && world.files() == listOf("costume-${kept.generation}"))
    phone.granted = false
    world.rules.status()
    check(phone.granted) { "Looking at the status renews a grant lost with a stopped game" }

    fun endsAfter(what: String, change: () -> Unit) {
        world.rules.switchOn()
        world.rules.setSlot(SLOT)
        world.publish(bytes(2))
        change()
        world.restart()
        world.rules.start()
        check(!world.rules.status().on && !phone.granted && world.files().isEmpty()) { what }
    }
    endsAfter("reboot") { phone.boot++; phone.elapsed = 60_000 }
    endsAfter("second reboot within minutes") { phone.boot++; phone.elapsed += 60_000 }
    endsAfter("backup restored elsewhere") { phone.install++ }
    phone.elapsed = 9 * HOUR
    endsAfter("impossible deadline") { phone.elapsed -= HOUR }
    endsAfter("damaged state") { phone.stored = phone.stored!!.dropLast(9) }
    phone.boot = -1
    world.rules.switchOn()
    check(world.rules.status().on) { "Without a boot count the lease still holds for this process" }
    endsAfter("no boot count") {}
}

private fun reports(parent: File) {
    val world = World(parent).ready()
    val data = bytes(1)
    world.publish(data)
    val generation = world.rules.status().generation
    world.report("ready", sha(data), detail = "a\nb\u0007" + "x".repeat(300))
    var report = world.json().getJSONObject("report")
    check(report.getString("code") == "ready" && report.getLong("generation") == generation && report.getString("sha256") == sha(data))
    check(report.getString("detail").let { it.length == 200 && it.startsWith("a b ") })
    world.phone.wall += 30
    val writes = world.phone.writes
    world.report("ready", sha(data), detail = "a\nb\u0007" + "x".repeat(300))
    check(world.json().getJSONObject("report").getLong("age_seconds") == 30L && world.phone.writes == writes) { "A repeat is no news" }
    world.report("something_else", sha(data))
    world.report("shown", sha(data), generation - 1)
    check(world.json().getJSONObject("report").getString("code") == "ready")
    world.report("shown", sha(data))
    check(world.json().getJSONObject("report").getString("code") == "shown")
    world.publish(bytes(2))
    check(world.json().isNull("report")) { "News about the old file is not news about the new one" }
    world.report("shown", sha(data), generation)
    check(world.json().isNull("report"))

    // The game died with the second file. The third one is already waiting.
    world.publish(bytes(3))
    val answer = world.report("crashed", sha(bytes(2)), 0)
    check(!answer.on && !world.phone.granted && world.files().isEmpty())
    report = world.json().getJSONObject("report")
    check(!world.json().getBoolean("on") && report.getString("code") == "crashed" && report.getString("sha256") == sha(bytes(2)))
    check(report.getBoolean("other_file")) { "The third file is not the one that crashed" }
    world.restart()
    check(world.json().getJSONObject("report").getBoolean("other_file")) { "Still known after a restart" }
    world.rules.switchOn()
    check(world.json().isNull("report"))
    refused("crashed_file") { world.publish(bytes(2)) }
    world.publish(bytes(3))
    check(world.report("crashed", sha(bytes(2)), 0).on) { "A repeated crash report does not end the next preview" }
    world.restart()
    refused("crashed_file") { world.publish(bytes(2)) }
    check(!world.report("crashed", sha(bytes(3))).on && !world.json().getJSONObject("report").getBoolean("other_file")) { "Now it is the third file" }
    world.rules.switchOn()
    world.publish(bytes(4))
    world.rules.restore()
    world.report("crashed", sha(bytes(4)))
    check(!world.json().getJSONObject("report").getBoolean("other_file")) { "No newer file was waiting" }
    world.rules.switchOn()

    check(!world.report("unsupported", "", detail = "method not found").on)
    check(world.json().getJSONObject("report").let { it.getString("code") == "unsupported" && it.getString("detail") == "method not found" })
    world.rules.switchOn()
    world.publish(bytes(2 + 5))
    check(!world.report("crashed", "not a hash").on) { "A crash without a usable hash still ends the preview" }
    check(!world.json().getJSONObject("report").getBoolean("other_file")) { "Without a hash nothing says that it was another file" }
    world.report("shown", sha(data))
    check(world.json().getJSONObject("report").getString("code") == "crashed") { "Other news is ignored while off" }
}

private fun together(parent: File) {
    val world = World(parent).ready()
    val variants = (0 until 4).map { bytes(it, 40_000 + it) }
    val seen = AtomicInteger()
    val failure = java.util.concurrent.atomic.AtomicReference<Throwable>()
    val end = System.nanoTime() + 3_000_000_000
    fun worker(action: (Int) -> Unit) = thread {
        try { var i = 0; while (System.nanoTime() < end && failure.get() == null) action(i++) } catch (error: Throwable) { failure.compareAndSet(null, error) }
    }
    val workers = (0 until 3).map { number ->
        var last = 0L
        worker {
            val reply = world.rules.poll(1, null)
            check(reply.generation >= last) { "The generation went back" }
            last = reply.generation
            val file = reply.file
            val bytes = if (file == null) null else try { world.rules.open(reply.generation)?.readBytes() } catch (_: java.io.IOException) { null }
            if (bytes != null) {
                check(sha(bytes) == file!!.sha256 && bytes.size.toLong() == file.size) { "Reader $number got another file" }
                seen.incrementAndGet()
            }
        }
    } + (0 until 2).map { number ->
        worker { i ->
            val data = variants[(i + number) % variants.size]
            val file = world.stage(data, "worker-$number")
            try { world.rules.publish(file.path, metadata(data)) } catch (error: IllegalStateException) { check(error.message == "off") { error } }
        }
    } + worker { i ->
        Thread.sleep(7)
        when (i % 4) { 0 -> world.rules.restore(); 1 -> world.rules.switchOff(); 2 -> world.rules.switchOn(); else -> world.rules.status() }
    }
    workers.forEach { it.join() }
    failure.get()?.let { throw it }
    check(seen.get() > 50) { "Only ${seen.get()} files were read" }
    world.rules.switchOff()
    check(world.files().isEmpty() && !world.phone.granted)
}

fun main(args: Array<String>) {
    val parent = File(args[0])
    offByDefaultAndTrust(parent)
    publishing(parent)
    slotRestoreAndGenerations(parent)
    leases(parent)
    reports(parent)
    together(parent)
    for ((path, generation) in listOf("/costume/1" to 1L, "/costume/1700000000" to 1_700_000_000L, "/costume" to null, "/costume/" to null,
        "/costume/0" to null, "/costume/01" to null, "/costume/-1" to null, "/costume/1/" to null, "/costume/1/../2" to null,
        "/costume/99999999999999999999" to null, "/costume/9999999999999999999" to null, "/other/1" to null, "/costume/%31" to null, null to null)) {
        check(LiveCostumeRules.requestedGeneration(path) == generation) { "$path" }
    }
    println("LIVE_COSTUME_RULES_PASS")
    providerChecks(File(parent, "app"))
    println("LIVE_COSTUME_PROVIDER_PASS")
}
