package com.tagundo.elichika

import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Binder
import android.os.Bundle
import android.os.Looper
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.security.MessageDigest
import kotlin.concurrent.thread

private const val GAME_UID = 10_123
private const val OWN_UID = 10_077

private fun denied(action: () -> Any?) {
    val refused = try { action(); false } catch (_: SecurityException) { true }
    check(refused) { "A caller other than the signed game got in" }
}

private fun missing(action: () -> Any?) {
    val refused = try { action(); false } catch (_: FileNotFoundException) { true }
    check(refused) { "An unknown file was opened" }
}

/** The bridge and the provider, against small doubles of the Android classes they use. */
fun providerChecks(root: File) {
    val packages = PackageManager()
    val context = Context(root, packages, OWN_UID)
    packages.uids[LiveCostume.GAME] = GAME_UID
    packages.releaseSigned += listOf(GAME_UID, OWN_UID)

    val early = try { LiveCostume.status(); null } catch (error: IllegalStateException) { error.message }
    check(early == "off") { "Before Android created the provider nothing can be on" }

    // The game's first call starts the process: no activity, only the provider.
    val provider = LiveCostumeProvider().apply { this.context = context }
    check(provider.onCreate())
    val uri = Uri.parse("content://com.tagundo.elichika.livecostume/costume")
    fun poll(extras: Bundle? = Bundle().apply { putInt("protocol", 1) }) = provider.call("poll", null, extras)
    fun file(path: String, mode: String = "r") = provider.openFile(Uri.parse("$uri$path"), mode)
    fun entries(): List<() -> Any?> = listOf({ poll() }, { provider.call("anything", null, null) }, { file("/1") }, { file("/1", "rw") })

    for (caller in listOf(OWN_UID, 0, 1000, 2000, GAME_UID + 1, GAME_UID + 100_000)) {
        Binder.caller = caller
        entries().forEach(::denied)
    }
    Binder.caller = GAME_UID
    packages.releaseSigned -= GAME_UID
    entries().forEach(::denied)
    packages.uids.clear()
    entries().forEach(::denied)
    packages.uids[LiveCostume.GAME] = GAME_UID
    packages.releaseSigned += GAME_UID
    check(!poll()!!.getBoolean("on") && context.grants.isEmpty())

    // Tool requests never run on the main thread, so they cannot switch it on.
    Looper.onMain = false
    check(runCatching { LiveCostume.switchOn() }.exceptionOrNull() is IllegalStateException)
    check(!JSONObject(LiveCostume.status()).getBoolean("on"))
    Looper.onMain = true
    LiveCostume.switchOn()
    Looper.onMain = false
    check(context.grants == mapOf(LiveCostume.GAME to "$uri read+prefix"))

    val staging = File(LiveCostume.stagingDirectory())
    check(staging == File(context.cacheDir, "live-costume") && staging.isDirectory)
    val forgotten = File(staging, "old").apply { writeText("x"); setLastModified(System.currentTimeMillis() - 25L * 3600 * 1000) }
    val fresh = File(staging, "new").apply { writeText("x") }
    LiveCostume.stagingDirectory()
    check(!forgotten.exists() && fresh.exists())

    val data = ByteArray(70_000) { (it % 251).toByte() }
    val sha256 = MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }
    val prepared = File(staging, "body.unity").apply { writeBytes(data) }
    LiveCostume.setSlot("""{"path":"Q{","suit_id":1,"member_id":1,"label":"Test"}""")
    val status = JSONObject(LiveCostume.publish(prepared.path, """{"path":"Q{","sha256":"$sha256","size":${data.size},"label":"body"}"""))
    check(status.getBoolean("on") && status.getJSONObject("file").getString("sha256") == sha256)
    val generation = status.getLong("generation")

    val reply = poll()!!
    check(reply.getInt("protocol") == 1 && reply.getBoolean("on") && reply.getBoolean("has_file") && reply.getLong("generation") == generation)
    check(reply.getString("path") == "Q{" && reply.getString("sha256") == sha256 && reply.getLong("size") == data.size.toLong())
    file("/$generation").let { check(it.readOnly && it.file.readBytes().contentEquals(data)) }
    for (path in listOf("", "/", "/${generation - 1}", "/${generation + 1}", "/$generation/", "/$generation?x=1", "/$generation#x", "/../costume/$generation")) {
        missing { file(path) }
    }
    for (mode in listOf("w", "rw", "rwt", "wa", "", "R")) missing { file("/$generation", mode) }
    check(provider.call("other", null, null) == null)
    for (extras in listOf(null, Bundle(), Bundle().apply { putInt("protocol", 2) })) {
        check(poll(extras)!!.let { it.getInt("protocol") == 1 && !it.getBoolean("on") && !it.getBoolean("has_file") })
    }

    check(!poll(Bundle().apply {
        putInt("protocol", 1); putLong("report_generation", generation); putString("report_sha256", sha256); putString("report_code", "crashed")
    })!!.getBoolean("on"))
    missing { file("/$generation") }
    check(context.grants.isEmpty())
    val after = JSONObject(LiveCostume.status())
    check(!after.getBoolean("on") && after.getJSONObject("report").getString("code") == "crashed")

    // Polls and tools at the same time must neither deadlock nor fail.
    Looper.onMain = true
    LiveCostume.switchOn()
    val other = data.copyOf(60_000)
    val otherSha = MessageDigest.getInstance("SHA-256").digest(other).joinToString("") { "%02x".format(it) }
    val problems = java.util.Collections.synchronizedList(mutableListOf<Throwable>())
    val workers = (0 until 4).map { number ->
        thread {
            try {
                repeat(150) {
                    if (number > 0) poll()
                    else {
                        prepared.writeBytes(other)
                        LiveCostume.publish(prepared.path, """{"path":"Q{","sha256":"$otherSha","size":${other.size},"label":"body"}""")
                    }
                }
            } catch (error: Throwable) { problems.add(error) }
        }
    }
    workers.forEach { it.join(20_000); check(!it.isAlive) { "Stuck" } }
    check(problems.isEmpty()) { problems.first() }
    LiveCostume.switchOff()
    check(context.grants.isEmpty() && !poll()!!.getBoolean("on"))

    // Two signed clients must never see one another's files, even with identical model paths.
    val jpUid = GAME_UID + 2
    packages.uids[LiveCostume.JP_GAME] = jpUid
    packages.releaseSigned += jpUid
    check(LiveCostume.region() == "gl")
    Looper.onMain = false
    check(runCatching { LiveCostume.selectRegion("jp") }.isFailure)
    Looper.onMain = true
    LiveCostume.switchOn()
    check(runCatching { LiveCostume.selectRegion("jp") }.isFailure)
    Binder.caller = jpUid
    entries().forEach(::denied)
    LiveCostume.switchOff()
    LiveCostume.selectRegion("jp")
    check(!LiveCostume.current().on && LiveCostume.current().slot == null)
    check(JSONObject(LiveCostume.status()).getString("region") == "jp")
    packages.releaseSigned -= jpUid
    check(runCatching { LiveCostume.switchOn() }.isFailure)
    entries().forEach(::denied)
    packages.releaseSigned += jpUid
    LiveCostume.switchOn()
    check(context.grants == mapOf(LiveCostume.JP_GAME to "$uri read+prefix"))
    val slot = """{"path":"Q{","suit_id":2,"member_id":1,"label":"JP"}"""
    check(runCatching { LiveCostume.setSlot(slot) }.isFailure)
    check(runCatching { LiveCostume.restoreFor("gl") }.isFailure)
    LiveCostume.setSlotFor("jp", slot)
    val jpFile = File(LiveCostume.stagingDirectoryFor("jp"), "model")
    check(jpFile.parentFile != staging)
    val metadata = """{"path":"Q{","sha256":"$sha256","size":${data.size},"label":"JP"}"""
    prepared.writeBytes(data)
    check(runCatching { LiveCostume.publishFor("jp", prepared.path, metadata) }.isFailure)
    jpFile.writeBytes(data)
    LiveCostume.publishFor("jp", jpFile.path, metadata)
    val number = poll()!!.getLong("generation")
    check(file("/$number").file.readBytes().contentEquals(data))
    Binder.caller = GAME_UID
    denied { poll() }
    denied { file("/$number") }
    LiveCostume.switchOff()
    LiveCostume.selectRegion("gl")
    check(!LiveCostume.current().on && LiveCostume.current().slot?.suitId == 1L)
    check(context.grants.isEmpty())
    check(runCatching { LiveCostume.stagingDirectoryFor("jp") }.isFailure)
    Binder.caller = jpUid
    entries().forEach(::denied)
}
