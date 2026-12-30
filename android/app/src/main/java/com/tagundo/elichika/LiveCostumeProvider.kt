package com.tagundo.elichika

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.net.Uri
import android.os.Binder
import android.os.Bundle
import android.os.ParcelFileDescriptor
import java.io.FileNotFoundException

/**
 * The game's way in. It is not exported: only a package holding the URI grant of a
 * switched-on preview reaches it, and every call still has to come from the
 * selected client signed with the release key.
 *
 * Protocol 1: `call("poll")` answers what to show and takes one report back;
 * `/costume/<generation>` is the file, read-only.
 */
class LiveCostumeProvider : ContentProvider() {
    override fun onCreate(): Boolean {
        context?.let(LiveCostume::attach)
        return true
    }

    override fun call(method: String, arg: String?, extras: Bundle?): Bundle? {
        val rules = LiveCostume.rulesForGame(Binder.getCallingUid())
        if (method != "poll") return null
        val report = extras?.getString("report_code")?.let { code ->
            LiveCostumeReport(extras.getLong("report_generation"), extras.getString("report_sha256").orEmpty(),
                code, extras.getString("report_detail").orEmpty())
        }
        val reply = rules.poll(extras?.getInt("protocol") ?: 0, report)
        return Bundle().apply {
            putInt("protocol", LiveCostumeRules.PROTOCOL)
            putBoolean("on", reply.on)
            putLong("generation", reply.generation)
            putBoolean("has_file", reply.file != null)
            reply.file?.let {
                putString("path", reply.path)
                putString("sha256", it.sha256)
                putLong("size", it.size)
            }
        }
    }

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val rules = LiveCostume.rulesForGame(Binder.getCallingUid())
        val generation = uri.takeIf { mode == "r" && it.encodedQuery == null && it.encodedFragment == null }
            ?.let { LiveCostumeRules.requestedGeneration(it.encodedPath) }
        val file = generation?.let(rules::open) ?: throw FileNotFoundException("No such costume")
        return ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)
    }

    override fun query(uri: Uri, projection: Array<String>?, selection: String?, args: Array<String>?, order: String?): Cursor? = null
    override fun getType(uri: Uri): String? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, args: Array<String>?): Int = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, args: Array<String>?): Int = 0
}
