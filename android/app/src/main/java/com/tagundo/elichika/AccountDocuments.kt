package com.tagundo.elichika

import android.content.ContentResolver
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.webkit.WebView
import androidx.webkit.JavaScriptReplyProxy
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.io.OutputStream
import java.net.URI
import java.util.Base64
import java.util.concurrent.Executors

/** The caller also checks the current tab and the server's live bootstrap token. */
internal object AccountPage {
    fun origin(destination: String, token: String?): String? {
        LocalWebuiBootstrap.acceptedToken(destination, token) ?: return null
        val url = URI(destination)
        if (url.rawPath != "/webui/user/") return null
        return "${url.scheme}://${url.rawAuthority}"
    }

    fun permits(url: String?, origin: String, importing: Boolean): Boolean {
        val uri = runCatching { URI(url ?: return false) }.getOrNull() ?: return false
        if (uri.rawUserInfo != null || uri.rawFragment != null ||
            "${uri.scheme}://${uri.rawAuthority}" != origin) return false
        return uri.rawPath == "/webui/user/transfer" ||
            (!importing && uri.rawPath == "/webui/user/client_connection")
    }

    val header = Regex("""save:(backup_[0-9]+\.db|login_[0-9]+\.json):([1-9][0-9]*)""")
    const val BLOCK = 32768
}

/** An OS-selected document is the only destination. No keys, paths or URLs
 * cross the bridge. Each reply is scoped to the frame that sent the request. */
internal class AccountDocuments(
    private val resolver: ContentResolver,
    private val trusted: (WebView, Boolean) -> Boolean,
    private val create: (String) -> Unit,
) {
    private class Save(val page: WebView, val reply: JavaScriptReplyProxy, var remaining: Int) {
        // Only the serial worker touches the stream, including cancellation.
        var stream: OutputStream? = null
        var writing = false
    }

    private val worker = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var bound: WebView? = null
    private var active: Save? = null
    var awaitingResult = false

    fun bind(view: WebView, origin: String?) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        unbind()
        if (origin == null) return
        WebViewCompat.addWebMessageListener(view, "ElichikaAccountExport", setOf(origin)) { source, message, from, top, reply ->
            if (!top || message.type != WebMessageCompat.TYPE_STRING) return@addWebMessageListener
            if (source !== bound || "${from.scheme}://${from.encodedAuthority}" != origin || !trusted(source, false)) {
                reply.postMessage("failed")
                return@addWebMessageListener
            }
            receive(source, reply, message.data.orEmpty())
        }
        bound = view
    }

    private fun receive(view: WebView, reply: JavaScriptReplyProxy, text: String) {
        val save = active
        if (save == null) {
            val match = AccountPage.header.matchEntire(text)
            val size = match?.groupValues?.get(2)?.toIntOrNull()
            if (awaitingResult || match == null || size == null) return reply.postMessage("failed")
            active = Save(view, reply, size)
            awaitingResult = true
            try {
                create(match.groupValues[1])
            } catch (_: RuntimeException) {
                awaitingResult = false
                finish("failed")
            }
            return
        }
        if (save.page !== view || save.reply !== reply || awaitingResult || save.writing ||
            !text.startsWith("data:") || text.length > 5 + 4 * ((AccountPage.BLOCK + 2) / 3)) {
            finish("failed")
            return
        }
        val count = minOf(AccountPage.BLOCK, save.remaining)
        save.remaining -= count
        write(save) {
            val bytes = Base64.getDecoder().decode(text.substring(5))
            require(bytes.size == count)
            val stream = checkNotNull(save.stream)
            stream.write(bytes)
            if (save.remaining == 0) {
                stream.close()
                save.stream = null
            }
        }
    }

    fun deliver(uri: Uri?) {
        if (!awaitingResult) return
        awaitingResult = false
        val save = active ?: return // result from before recreation or navigation
        if (uri == null) return finish("cancel")
        if (uri.scheme != "content" || !trusted(save.page, false)) return finish("failed")
        write(save) { save.stream = checkNotNull(resolver.openOutputStream(uri, "wt")) }
    }

    private fun write(save: Save, operation: () -> Unit) {
        save.writing = true
        worker.execute {
            val ok = runCatching(operation).isSuccess
            main.post {
                if (active !== save) return@post
                save.writing = false
                when {
                    !ok || !trusted(save.page, false) -> finish("failed")
                    save.remaining == 0 -> finish("saved")
                    else -> save.reply.postMessage("next")
                }
            }
        }
    }

    private fun finish(status: String?) {
        val save = active ?: return
        active = null
        worker.execute { runCatching { save.stream?.close() } }
        if (status != null) save.reply.postMessage(status)
    }

    fun cancelFor(view: WebView) {
        if (active?.page === view) finish(null)
    }

    private fun unbind() {
        bound?.let {
            cancelFor(it)
            WebViewCompat.removeWebMessageListener(it, "ElichikaAccountExport")
        }
        bound = null
    }

    fun dispose() {
        unbind()
        worker.shutdown()
    }
}
