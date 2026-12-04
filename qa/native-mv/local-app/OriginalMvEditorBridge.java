package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.Application;
import android.content.ComponentCallbacks;
import android.content.res.Configuration;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.View;
import android.webkit.WebView;
import android.widget.FrameLayout;

import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebMessageCompat;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.util.HashMap;
import java.util.Map;

/** Hosts the original MV preview only in the app-owned MV Studio document. */
public final class OriginalMvEditorBridge implements Application.ActivityLifecycleCallbacks, ComponentCallbacks {
    private static final String NAME = "ElichikaOriginalMvNative";
    private static final String ORIGIN = "http://127.0.0.1:8770";
    private static final long MAX_ID = 9_007_199_254_740_991L;
    private static final Map<WebView, OriginalMvEditorBridge> ATTACHED = new HashMap<>();

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Activity activity;
    private final WebView web;
    private OriginalMvEditorSession engine;
    private Target target;
    private Viewport viewport;
    private String phase = "idle";
    private long nextGeneration;
    private String generation;
    private long nextCommand;
    private Pending pending;
    private boolean editorSelected;
    private boolean resumeKnown;
    private boolean resumed;
    private boolean pauseWhenIdle;

    private record Target(int live, int difficulty, int stage, int asset) {}
    private record Viewport(double x, double y, double width, double height,
                            double viewportWidth, double viewportHeight, boolean visible) {}
    private record Pending(long id, long command, long expires, JavaScriptReplyProxy reply) {}

    private OriginalMvEditorBridge(Activity activity, WebView web) {
        this.activity = activity;
        this.web = web;
    }

    public static void attach(WebView view) {
        if (ATTACHED.containsKey(view) || !(view.getContext() instanceof Activity activity) ||
                !WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER) ||
                !hasRuntime(activity)) return;
        final OriginalMvEditorBridge bridge = new OriginalMvEditorBridge(activity, view);
        ATTACHED.put(view, bridge);
        WebViewCompat.addWebMessageListener(view, NAME, java.util.Collections.singleton(ORIGIN),
                bridge::receive);
        activity.getApplication().registerActivityLifecycleCallbacks(bridge);
        activity.registerComponentCallbacks(bridge);
        view.addOnLayoutChangeListener(bridge::onLayout);
    }

    public static void select(WebView view, String section) {
        final OriginalMvEditorBridge bridge = ATTACHED.get(view);
        if (bridge == null) return;
        bridge.editorSelected = "mv".equals(section);
        if (!bridge.editorSelected) bridge.suspend();
        else {
            if (bridge.engine != null && !"closed".equals(bridge.phase)) bridge.engine.resume();
            view.post(bridge::layout);
        }
    }

    public static void pageStarted(WebView view) {
        final OriginalMvEditorBridge bridge = ATTACHED.get(view);
        if (bridge == null) return;
        bridge.editorSelected = false;
        bridge.viewport = null;
        bridge.endSession();
    }

    private static boolean hasRuntime(Activity activity) {
        final File path = new File(activity.getApplicationInfo().nativeLibraryDir);
        return new File(path, "libunity.so").isFile() &&
                new File(path, "libil2cpp.so").isFile() &&
                new File(path, "libelichika_mv_host.so").isFile();
    }

    private void receive(WebView view, WebMessageCompat message, Uri origin, boolean mainFrame,
                         JavaScriptReplyProxy reply) {
        final String raw = message.getType() == WebMessageCompat.TYPE_STRING ? message.getData() : null;
        if (view != web || !mainFrame || !isOrigin(origin) || !ownsDocument() ||
                raw == null || raw.length() > 2048) return;
        long id = 0;
        try {
            final JSONObject request = new JSONObject(raw);
            id = integer(request, "id", 1, MAX_ID);
            if (integer(request, "version", 1, 1) != 1) return;
            final Object command = request.get("command");
            if (!(command instanceof String)) throw new JSONException("Invalid command");
            switch ((String) command) {
                case "status" -> success(reply, id, status());
                case "open" -> {
                    open(readTarget(request.getJSONObject("target")));
                    success(reply, id, status());
                }
                case "close" -> {
                    requireSession(request);
                    endSession();
                    success(reply, id, status());
                }
                case "viewport" -> {
                    requireSession(request);
                    viewport = readViewport(request.getJSONObject("viewport"));
                    layout();
                    success(reply, id, status());
                }
                case "play", "pause", "seek" -> {
                    requireSession(request);
                    final int action = "pause".equals(command) ? 1 : "play".equals(command) ? 2 : 3;
                    final double seconds = action == 3 ? number(request, "time") : 0;
                    if (seconds < 0) throw new JSONException("Invalid time");
                    command(action, seconds, id, reply);
                }
                default -> error(reply, id, "Unsupported original MV command.");
            }
        } catch (JSONException invalid) {
            if (id > 0) error(reply, id, "Invalid original MV request.");
        } catch (IOException | IllegalStateException | LinkageError failure) {
            if (id > 0) error(reply, id, "The original MV runtime could not complete the request.");
        }
    }

    private boolean ownsDocument() {
        if (!editorSelected || !web.isShown() || activity.isFinishing() || activity.isDestroyed()) return false;
        final String url = web.getUrl();
        if (url == null) return false;
        final Uri uri = Uri.parse(url);
        final String query = uri.getEncodedQuery();
        return isOrigin(uri) && "/".equals(uri.getPath()) && "mv".equals(uri.getFragment()) &&
                ("embedded=1&lang=en".equals(query) || "embedded=1&lang=ko".equals(query) ||
                        "embedded=1&lang=ja".equals(query));
    }

    private static boolean isOrigin(Uri uri) {
        return "http".equals(uri.getScheme()) && "127.0.0.1".equals(uri.getHost()) &&
                uri.getPort() == 8770 && uri.getUserInfo() == null;
    }

    private static Target readTarget(JSONObject target) throws JSONException {
        if (!"gl".equals(target.get("region"))) throw new JSONException("Unsupported title region");
        return new Target((int) integer(target, "liveId", 1, Integer.MAX_VALUE),
                (int) integer(target, "nativeDifficultyId", 1, Integer.MAX_VALUE),
                (int) integer(target, "pickerStageId", 0, Integer.MAX_VALUE),
                (int) integer(target, "assetId", 1, Integer.MAX_VALUE));
    }

    private static Viewport readViewport(JSONObject rect) throws JSONException {
        final double x = number(rect, "x"), y = number(rect, "y");
        final double width = number(rect, "width"), height = number(rect, "height");
        final double viewportWidth = number(rect, "viewportWidth"), viewportHeight = number(rect, "viewportHeight");
        final Object visible = rect.get("visible");
        if (!(visible instanceof Boolean) || viewportWidth <= 0 || viewportHeight <= 0 ||
                width < 0 || height < 0 || Math.abs(x) > 100_000 || Math.abs(y) > 100_000 ||
                Math.max(Math.max(width, height), Math.max(viewportWidth, viewportHeight)) > 100_000) {
            throw new JSONException("Invalid viewport");
        }
        return new Viewport(x, y, width, height, viewportWidth, viewportHeight, (Boolean) visible);
    }

    private static double number(JSONObject object, String key) throws JSONException {
        final Object raw = object.get(key);
        if (!(raw instanceof Number value) || !Double.isFinite(value.doubleValue())) {
            throw new JSONException("Invalid number");
        }
        return value.doubleValue();
    }

    private static long integer(JSONObject object, String key, long minimum, long maximum) throws JSONException {
        final double value = number(object, key);
        if (value < minimum || value > maximum || Math.rint(value) != value) throw new JSONException("Invalid integer");
        return (long) value;
    }

    private void requireSession(JSONObject request) throws JSONException {
        if (generation == null || !generation.equals(request.get("session")) ||
                "closed".equals(phase)) throw new JSONException("Stale original MV session");
    }

    private void open(Target requested) throws IOException {
        if (engine != null) {
            if (!requested.equals(target) || "error".equals(phase)) {
                throw new IOException("The loaded runtime cannot replace this session yet");
            }
            if ("closed".equals(phase)) {
                generation = Long.toString(++nextGeneration);
                phase = engine.ready() ? "ready" : "opening";
            }
            if (!resumeKnown || resumed) engine.resume();
            layout();
            return;
        }
        if (!(web.getParent() instanceof FrameLayout parent)) throw new IOException("Original MV preview is unavailable");
        final OriginalMvEditorSession opened = new OriginalMvEditorSession(activity, parent, (ready, failed) -> {
            if ("closed".equals(phase)) return;
            if (failed) phase = "error";
            else if (ready) phase = "ready";
            layout();
        });
        target = requested;
        generation = Long.toString(++nextGeneration);
        phase = "opening";
        engine = opened;
        try {
            opened.start(requested.live(), requested.difficulty(), requested.stage(), requested.asset(),
                    !resumeKnown || resumed);
            layout();
        } catch (IOException | RuntimeException | LinkageError failure) {
            phase = "error";
            opened.close();
            throw failure;
        }
    }

    private JSONObject status() throws JSONException {
        final OriginalMvEditorSession.Snapshot snapshot = engine == null ? null : engine.snapshot();
        final boolean ready = "ready".equals(phase) && snapshot != null && snapshot.ready();
        final JSONArray actions = new JSONArray();
        if (engine == null || "closed".equals(phase)) actions.put("open");
        if ("opening".equals(phase) || "ready".equals(phase)) actions.put("close").put("viewport");
        if (ready) actions.put("play").put("pause").put("seek");
        final JSONObject status = new JSONObject().put("available", true).put("phase", phase).put("actions", actions)
                .put("platform", "android").put("region", "gl")
                .put("session", generation == null ? JSONObject.NULL : generation).put("playing", ready && snapshot.playing())
                .put("time", ready ? snapshot.time() : 0).put("duration", ready ? snapshot.duration() : 0);
        if ("error".equals(phase)) status.put("error", "The original game could not start this MV.");
        return status;
    }

    private void command(int action, double seconds, long id, JavaScriptReplyProxy reply) throws JSONException {
        final OriginalMvEditorSession.Snapshot snapshot = engine == null ? null : engine.snapshot();
        if (!"ready".equals(phase) || snapshot == null || !snapshot.ready()) {
            error(reply, id, "The original MV is still starting.");
            return;
        }
        if (action == 3 && seconds > snapshot.duration()) throw new JSONException("Invalid seek time");
        final long token = ++nextCommand;
        if (pending != null || !engine.command(action, token, seconds)) {
            error(reply, id, "An original MV command is already pending.");
            return;
        }
        pending = new Pending(id, token, SystemClock.uptimeMillis() + 5000, reply);
        main.post(this::poll);
    }

    private void poll() {
        final Pending wait = pending;
        if (wait == null) return;
        final OriginalMvEditorSession.Snapshot snapshot = engine.snapshot();
        if (snapshot != null && snapshot.completed() == wait.command()) {
            pending = null;
            if (ownsDocument()) {
                try {
                    if (snapshot.result() > 0) success(wait.reply(), wait.id(), status());
                    else error(wait.reply(), wait.id(), "The original MV rejected this command.");
                } catch (JSONException failed) {
                    error(wait.reply(), wait.id(), "The original MV status is unavailable.");
                }
            }
        } else if (SystemClock.uptimeMillis() < wait.expires()) {
            main.postDelayed(this::poll, 30);
            return;
        } else {
            pending = null;
            if (ownsDocument()) error(wait.reply(), wait.id(), "The original MV command timed out.");
        }
        if (pauseWhenIdle) requestPause();
    }

    private void requestPause() {
        if (engine == null || !engine.ready()) return;
        if (pending != null || !engine.command(1, ++nextCommand, 0)) pauseWhenIdle = true;
        else pauseWhenIdle = false;
    }

    private void endSession() {
        if (engine != null && !"error".equals(phase)) phase = "closed";
        generation = null;
        suspend();
    }

    private void suspend() {
        if (engine != null) {
            engine.hide();
            if (engine.ready()) requestPause();
            else engine.pause();
        }
    }

    private void onLayout(View ignored, int x, int y, int right, int bottom,
                          int oldX, int oldY, int oldRight, int oldBottom) {
        layout();
    }

    private void layout() {
        if (engine == null) return;
        final Viewport rect = viewport;
        if (!ownsDocument() || (resumeKnown && !resumed) || "closed".equals(phase) || "error".equals(phase) ||
                (rect != null && !rect.visible())) {
            engine.hide();
            return;
        }
        if (rect == null) { engine.place(web.getLeft(), web.getTop(), 1, 1); return; }
        final double sx = web.getWidth() / rect.viewportWidth(), sy = web.getHeight() / rect.viewportHeight();
        final int left = clip(rect.x() * sx, web.getWidth());
        final int top = clip(rect.y() * sy, web.getHeight());
        final int right = clip((rect.x() + rect.width()) * sx, web.getWidth());
        final int bottom = clip((rect.y() + rect.height()) * sy, web.getHeight());
        if (right <= left || bottom <= top) engine.hide();
        else engine.place(web.getLeft() + left, web.getTop() + top, right - left, bottom - top);
    }

    private static int clip(double pixel, int maximum) {
        return (int) Math.round(Math.max(0, Math.min(maximum, pixel)));
    }

    private static void success(JavaScriptReplyProxy reply, long id, JSONObject result) {
        send(reply, id, result, null);
    }

    private static void error(JavaScriptReplyProxy reply, long id, String error) {
        send(reply, id, null, error);
    }

    private static void send(JavaScriptReplyProxy reply, long id, JSONObject result, String error) {
        try {
            final JSONObject response = new JSONObject().put("version", 1).put("id", id).put("ok", error == null);
            if (error == null) response.put("result", result);
            else response.put("error", error);
            reply.postMessage(response.toString());
        } catch (JSONException | IllegalStateException ignored) {
            // The source document may have gone away during a Unity command.
        }
    }

    @Override public void onActivityResumed(Activity owner) {
        if (owner != activity) return;
        resumeKnown = resumed = true;
        if (engine != null && editorSelected && !"closed".equals(phase)) { engine.resume(); layout(); }
    }

    @Override public void onActivityPaused(Activity owner) {
        if (owner != activity) return;
        resumeKnown = true;
        resumed = false;
        if (engine != null) {
            suspend();
            engine.pause();
        }
    }

    @Override public void onActivityDestroyed(Activity owner) {
        if (owner != activity) return;
        activity.getApplication().unregisterActivityLifecycleCallbacks(this);
        activity.unregisterComponentCallbacks(this);
        ATTACHED.remove(web);
        main.removeCallbacksAndMessages(null);
        if (engine != null) engine.close();
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        if (engine != null) engine.setConfiguration(configuration);
    }

    @Override public void onLowMemory() {
        if (engine != null) engine.onLowMemory();
    }

    @Override public void onActivityCreated(Activity owner, Bundle saved) {}
    @Override public void onActivityStarted(Activity owner) {}
    @Override public void onActivityStopped(Activity owner) {}
    @Override public void onActivitySaveInstanceState(Activity owner, Bundle out) {}
}
