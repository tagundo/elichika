package com.tagundo.elichika

import org.json.JSONObject
import java.io.File

/**
 * What the Go server remembers about the game: when it last spoke to the server and
 * which requests failed. Written by gamecontact/gamecontact.go, which keeps no
 * account data; this side reads only the fields below and ignores anything else.
 */
internal data class GameContact(
    val startedAt: Long,
    val lastContactAt: Long,
    val lastContactPath: String,
    val lastSuccessAt: Long,
    val region: String,
    val failures: List<Failure>,
) {
    data class Failure(val at: Long, val path: String, val file: String, val status: Int,
                       val reason: String, val region: String, val count: Int, val resolved: Boolean)

    companion object {
        private const val MAX_BYTES = 64 * 1024L
        private val plain = Regex("[A-Za-z0-9._/?-]{0,80}")

        fun read(file: File): GameContact? = runCatching {
            if (file.length() !in 1..MAX_BYTES) null else parse(file.readText())
        }.getOrNull()

        fun parse(text: String): GameContact? = runCatching {
            val data = JSONObject(text)
            if (data.optInt("version") != 1) return null
            val rows = data.optJSONArray("failures")
            GameContact(
                data.optLong("started_at"), data.optLong("last_contact_at"), word(data, "last_contact_path"),
                data.optLong("last_success_at"), word(data, "region"),
                (0 until (rows?.length() ?: 0)).map { rows!!.getJSONObject(it) }.map {
                    Failure(it.optLong("at"), word(it, "path"), word(it, "file"), it.optInt("status"),
                        word(it, "reason"), word(it, "region"), it.optInt("count", 1), it.optBoolean("resolved"))
                })
        }.getOrNull()

        /** Only route, pack and reason names are expected here; anything else is dropped. */
        private fun word(data: JSONObject, key: String): String =
            data.optString(key).takeIf { plain.matches(it) }.orEmpty()
    }
}
