package com.tagundo.elichika

import android.app.Activity
import android.graphics.Rect
import android.net.Uri
import android.os.Build
import android.view.View
import android.webkit.WebResourceRequest
import android.webkit.WebView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebMessageCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import java.util.UUID

/** Asset tools, the model viewer, and MV Studio share one live tool document. */
internal class AssetNavigationBridge(
    private val activity: Activity,
    private val viewportScale: () -> Float,
    private val onSection: (WebView, String, Boolean) -> Unit,
) {
    private data class Viewport(val visibleFraction: Double, val imeVisible: Boolean)

    private val attached = HashSet<WebView>()
    private val legacyTokens = HashMap<WebView, String>()
    private val sentViewports = HashMap<WebView, Viewport>()
    private val pendingViewports = HashSet<WebView>()
    private val onViewLayout = View.OnLayoutChangeListener { view, _, _, _, _, _, _, _, _ ->
        scheduleViewport(view as WebView)
    }
    private var disposed = false

    fun attach(view: WebView) {
        if (disposed || !attached.add(view)) return
        view.addOnLayoutChangeListener(onViewLayout)
        OriginalMvEditorHooks.attach(view)
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            WebViewCompat.addWebMessageListener(view, BRIDGE, setOf(ORIGIN)) { source, message, origin, mainFrame, _ ->
                if (mainFrame && trustedOrigin(origin) && message.type == WebMessageCompat.TYPE_STRING) {
                    receive(source, message.data)
                }
            }
        }
    }

    fun onPageStarted(view: WebView) {
        OriginalMvEditorHooks.pageStarted(view)
        legacyTokens.remove(view)
        sentViewports.remove(view)
    }

    fun onPageFinished(view: WebView) {
        if (!trustedView(view)) return
        sentViewports.remove(view)
        publishViewport(view)
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            // Older providers get the same fixed section messages through a
            // capability URL scoped to this loaded document.
            val token = UUID.randomUUID().toString()
            legacyTokens[view] = token
            view.evaluateJavascript("""
                (function(){
                  if(location.origin!=="$ORIGIN"||location.pathname!=="/")return;
                  var capability='$token';
                  window.$BRIDGE={postMessage:function(raw){
                    var value;try{value=JSON.parse(raw);}catch(e){return;}
                    if(!value||(value.section!=='tools'&&value.section!=='viewer'&&value.section!=='mv'))return;
                    if(value.event!=='ready'&&value.event!=='change')return;
                    location.href='$SCHEME://'+value.event+'/'+value.section+'?token='+capability;
                  }};
                })();
            """.trimIndent(), null)
        }
    }

    fun onViewportChanged() {
        attached.forEach(::scheduleViewport)
    }

    private fun scheduleViewport(view: WebView) {
        if (disposed || !pendingViewports.add(view)) return
        view.postOnAnimation {
            if (pendingViewports.remove(view)) publishViewport(view)
        }
    }

    private fun publishViewport(view: WebView) {
        if (!trustedView(view)) return
        if (!view.isAttachedToWindow || view.height <= 0 || !view.isShown) return
        val imeType = WindowInsetsCompat.Type.ime()
        val insets = ViewCompat.getRootWindowInsets(view)
        val imeBottom = insets?.getInsets(imeType)?.bottom ?: 0
        val imeVisible = insets?.isVisible(imeType) == true || imeBottom > 0
        val visibleFraction = if (imeVisible) visibleFraction(view, imeBottom) else 1.0
        val viewport = Viewport(visibleFraction, imeVisible)
        if (sentViewports.put(view, viewport) == viewport) return
        val payload = JSONObject().put("visibleFraction", visibleFraction).put("imeVisible", imeVisible)
        view.evaluateJavascript(
            "if(window.ModelViewer&&window.ModelViewer.setAndroidViewport)" +
                "window.ModelViewer.setAndroidViewport($payload);",
            null,
        )
    }

    private fun visibleFraction(view: WebView, imeBottom: Int): Double {
        val location = IntArray(2)
        view.getLocationOnScreen(location)
        // AppUiViewport uses an ancestor transform. Work in screen pixels on
        // both sides so Chromium's unscaled WebView inset cannot shrink twice.
        val viewHeight = view.height * viewportScale().toDouble()
        val keyboardTop = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            if (imeBottom == 0) return 1.0 // Floating keyboards do not inset the bottom edge.
            activity.windowManager.currentWindowMetrics.bounds.bottom - imeBottom
        } else {
            val visible = Rect()
            view.getWindowVisibleDisplayFrame(visible)
            if (visible.isEmpty) return 1.0
            visible.bottom
        }
        return ((keyboardTop - location[1]) / viewHeight).coerceIn(0.0, 1.0)
    }

    fun showSection(view: WebView, section: String) {
        if (section !in SECTIONS || !trustedView(view)) return
        OriginalMvEditorHooks.select(view, section)
        scheduleViewport(view)
        // Native already owns the selected tab. Suppressing its echo also
        // prevents a late acknowledgement of an earlier tap changing it back.
        view.evaluateJavascript(
            "if(window.ElichikaNavigation)window.ElichikaNavigation.showSection(${JSONObject.quote(section)},{notify:false});",
            null,
        )
    }

    fun suspendOriginalMv(view: WebView) = OriginalMvEditorHooks.select(view, "")

    fun shouldOverride(view: WebView, request: WebResourceRequest): Boolean {
        val uri = request.url
        if (uri.scheme != SCHEME) return false
        val token = legacyTokens[view]
        val section = uri.path?.removePrefix("/")
        if (token != null && request.isForMainFrame && uri.userInfo == null && uri.port == -1 &&
            uri.encodedQuery == "token=$token" && uri.fragment == null && section in SECTIONS &&
            uri.host in setOf("ready", "change")) {
            receive(view, JSONObject().put("event", uri.host).put("section", section).toString())
        }
        return true
    }

    private fun receive(view: WebView, raw: String?) {
        if (!trustedView(view) || raw == null || raw.length > 160) return
        val value = runCatching { JSONObject(raw) }.getOrNull() ?: return
        val event = value.optString("event")
        val section = value.optString("section")
        if (event !in setOf("ready", "change") || section !in SECTIONS) return
        onSection(view, section, event == "ready")
    }

    private fun trustedView(view: WebView): Boolean = !disposed && attached.contains(view) &&
        !activity.isFinishing && !activity.isDestroyed && runCatching {
            isEmbeddedDocument(Uri.parse(view.url ?: ""))
        }.getOrDefault(false)

    fun dispose() {
        disposed = true
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            attached.forEach { WebViewCompat.removeWebMessageListener(it, BRIDGE) }
        }
        attached.forEach { it.removeOnLayoutChangeListener(onViewLayout) }
        attached.clear()
        legacyTokens.clear()
        sentViewports.clear()
        pendingViewports.clear()
    }

    companion object {
        const val ORIGIN = "http://127.0.0.1:8770"
        private const val BRIDGE = "ElichikaNavigationNative"
        private const val SCHEME = "elichika-asset-navigation"
        private val SECTIONS = setOf("tools", "viewer", "mv")
        private val queries = Lang.SUPPORTED.map { "embedded=1&lang=$it" }.toSet()

        fun pageUrl(language: String): String {
            val safeLanguage = language.takeIf { it in Lang.SUPPORTED } ?: "en"
            return "$ORIGIN/?embedded=1&lang=$safeLanguage"
        }

        fun trustedOrigin(uri: Uri): Boolean = uri.scheme == "http" && uri.host == "127.0.0.1" &&
            uri.port == 8770 && uri.userInfo == null

        fun isEmbeddedDocument(uri: Uri): Boolean = trustedOrigin(uri) &&
            (uri.path == "/" || uri.path.isNullOrEmpty()) && uri.encodedQuery in queries

        /** Standalone pages remain compatible with the existing fullscreen bridge. */
        fun isToolDocument(uri: Uri): Boolean = trustedOrigin(uri) &&
            (uri.path == "/" || uri.path.isNullOrEmpty()) && (uri.query == null || uri.encodedQuery in queries)
    }
}

/** The normal APK can resolve these hooks when the optional Unity module is packaged. */
private object OriginalMvEditorHooks {
    private val module by lazy(LazyThreadSafetyMode.NONE) {
        runCatching { Class.forName("com.tagundo.elichika.mv.OriginalMvEditorBridge") }.getOrNull()
    }

    fun attach(view: WebView) {
        runCatching { module?.getMethod("attach", WebView::class.java)?.invoke(null, view) }
    }

    fun select(view: WebView, section: String) {
        runCatching {
            module?.getMethod("select", WebView::class.java, String::class.java)?.invoke(null, view, section)
        }
    }

    fun pageStarted(view: WebView) {
        runCatching { module?.getMethod("pageStarted", WebView::class.java)?.invoke(null, view) }
    }
}
