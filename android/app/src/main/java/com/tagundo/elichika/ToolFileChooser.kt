package com.tagundo.elichika

import android.net.Uri
import android.webkit.MimeTypeMap
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView

/** Native document grants for file inputs in local tools and the authenticated account transfer form. */
internal class ToolFileChooser(private val accountPage: (WebView) -> Boolean) {
    private var account = false
    private var callback: ValueCallback<Array<Uri>>? = null
    private var owner: WebView? = null
    private var inFlight = false
    private var multiple = false

    private fun trusted(url: String?): Boolean = runCatching {
        val value = Uri.parse(url ?: return@runCatching false)
        value.scheme == "http" && value.host in setOf("127.0.0.1", "localhost") &&
            value.port in setOf(8772, 8770) && value.userInfo == null
    }.getOrDefault(false)

    fun client(launch: (Array<String>, Boolean) -> Unit): WebChromeClient = object : WebChromeClient() {
        override fun onShowFileChooser(view: WebView, result: ValueCallback<Array<Uri>>,
                                       params: FileChooserParams): Boolean {
            val importing = accountPage(view)
            if (importing) {
                if (params.mode != FileChooserParams.MODE_OPEN) return false
            } else if (!trusted(view.url) || params.mode !in setOf(FileChooserParams.MODE_OPEN, FileChooserParams.MODE_OPEN_MULTIPLE)) return false
            if (inFlight) {
                // Never bind a late result from an older OS picker to a newer
                // WebView callback. Finish that picker before another request.
                cancel()
                runCatching { result.onReceiveValue(null) }
                return true
            }
            account = importing
            callback = result; owner = view; inFlight = true
            multiple = params.mode == FileChooserParams.MODE_OPEN_MULTIPLE
            val accepted = params.acceptTypes.orEmpty().flatMap { it.split(",") }.map { it.trim().lowercase() }
            val types = if (importing || ".sifasmv" in accepted) {
                // Document providers can assign different MIME types to a custom extension.
                // The installer validates the selected filename and archive.
                arrayOf("*/*")
            } else {
                accepted.mapNotNull { value ->
                    when {
                        Regex("[a-z0-9.+_-]+/[a-z0-9.+_*-]+").matches(value) -> value
                        value.startsWith(".") -> MimeTypeMap.getSingleton().getMimeTypeFromExtension(value.drop(1))
                        else -> null
                    }
                }.distinct().toTypedArray().takeIf { it.isNotEmpty() } ?: arrayOf("*/*")
            }
            try { launch(types, multiple) } catch (_: RuntimeException) { inFlight = false; cancel() }
            return true
        }
    }

    fun deliver(chosen: List<Uri>) {
        val result = callback; val view = owner
        callback = null; owner = null; inFlight = false
        if (result == null) return
        val unique = chosen.distinct()
        // URI grants come only from the OS document picker. JavaScript receives
        // File objects, whose bytes are uploaded; fake/local path strings never
        // become installer arguments. The shared form enforces its 128-file cap.
        val allowed = if (account) view != null && accountPage(view) else trusted(view?.url)
        val accepted = allowed && unique.size <= 1024 &&
            (multiple || unique.size <= 1) && unique.all { it.scheme == "content" }
        runCatching { result.onReceiveValue(if (accepted && unique.isNotEmpty()) unique.toTypedArray() else null) }
    }

    fun cancel() {
        val result = callback
        callback = null; owner = null
        runCatching { result?.onReceiveValue(null) }
    }

    fun cancelFor(view: WebView) {
        if (owner === view) cancel()
    }

    fun awaitingAccount(): Boolean = inFlight && account && owner != null

    fun awaitingResult(): Boolean = inFlight

    fun restoreAwaitingResult(pending: Boolean) {
        // ActivityResultRegistry retains an outstanding OS picker across
        // recreation. Drain that old result before binding a new WebView input.
        if (pending) { cancel(); inFlight = true }
    }
}
