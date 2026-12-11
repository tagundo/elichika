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
import android.util.Log;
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
import java.util.function.IntConsumer;

/** Hosts the original MV preview only in the app-owned MV Studio document. */
public final class OriginalMvEditorBridge implements Application.ActivityLifecycleCallbacks, ComponentCallbacks {
    private static final String TAG = "ElichikaNativeMV";
    private static final String NAME = "ElichikaOriginalMvNative";
    private static final String ORIGIN = "http://127.0.0.1:8770";
    private static final long MAX_ID = 9_007_199_254_740_991L;
    private static final int MAX_REQUEST_LENGTH = 4096;
    private static final int MAX_PREVIEW_EDITS = 8;
    private static final int MAX_3D_QUALITY = 10;
    private static final double ORIGINAL_SPAN_TOLERANCE = 0.02;
    private static final OriginalMvEditorSession.TimelineEdit[] CLEAR_PREVIEW =
            new OriginalMvEditorSession.TimelineEdit[0];
    private static final Map<WebView, OriginalMvEditorBridge> ATTACHED = new HashMap<>();

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Activity activity;
    private final WebView web;
    private final boolean workerAvailable;
    private final boolean previewQualityAvailable;
    private final boolean stockCatalogAvailable;
    private OriginalMvEditorTransport engine;
    private Target target;
    private int qualityMode;
    private Viewport viewport;
    private String phase = "idle";
    private long nextGeneration;
    private String generation;
    private long nextCommand;
    private long nextCameraCommand;
    private Pending pending;
    private boolean editorSelected;
    private boolean resumeKnown;
    private boolean resumed;
    private boolean pauseWhenIdle;
    private boolean previewMayBeEdited;
    private int previewTrack;
    private Closing closing;
    private boolean suspendingForClose;
    private final Runnable pollCommand = this::poll;
    private final Runnable retryClose = this::closeWhenIdle;

    private record Target(int live, int difficulty, int stage, int asset, int deckType, boolean stockCatalog,
                          String lineup) {}
    private record Viewport(double x, double y, double width, double height,
                            double viewportWidth, double viewportHeight, boolean visible) {}
    private record Pending(long command, long expires, IntConsumer completed) {}
    private record Closing(long id, long expires, JavaScriptReplyProxy reply) {}

    private OriginalMvEditorBridge(Activity activity, WebView web) {
        this.activity = activity;
        this.web = web;
        workerAvailable = OriginalMvWorkerTransport.isConfigured(activity);
        previewQualityAvailable = workerAvailable && OriginalMvEditorSession.supportsPreviewQuality();
        stockCatalogAvailable = workerAvailable && OriginalMvWorkerTransport.supportsStockCatalog(activity);
    }

    public static int stageMotionFormatVersion() {
        // 6: MVSTG06 stored SIFAC stage takes (mv_stage_takes.h, mv_stage_stored_motion.inc).
        return 6;
    }

    public static boolean supportsVersionedStageMotion() {
        return true;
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
                raw == null || raw.length() > MAX_REQUEST_LENGTH) return;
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
                    final int mode = request.has("qualityMode") ? (int) integer(request, "qualityMode", MAX_3D_QUALITY, 40)
                            : (previewQualityAvailable ? MAX_3D_QUALITY : 0);
                    if (mode != 0 && (!previewQualityAvailable || !OriginalMvWorkerMessages.validQualityMode(mode))) {
                        throw new JSONException("Unsupported original MV preview quality");
                    }
                    open(readTarget(request.getJSONObject("target")), mode);
                    success(reply, id, status());
                }
                case "close" -> {
                    requireSession(request);
                    endSession(id, reply);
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
                case "previewEdits" -> {
                    requireSession(request);
                    previewEdits(request.getJSONArray("edits"), id, reply);
                }
                case "camera" -> {
                    requireSession(request);
                    final float[] pose = readCameraPose(request.get("pose"));
                    final long token = ++nextCameraCommand;
                    if (engine == null || !engine.camera(token, pose)) {
                        error(reply, id, "The original MV camera is unavailable.");
                    } else {
                        success(reply, id, new JSONObject().put("status", status()).put("cameraRequestId", token));
                    }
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
        if (!editorSelected || activity.isFinishing() || activity.isDestroyed()) return false;
        final String url = web.getUrl();
        if (url == null) return false;
        final Uri uri = Uri.parse(url);
        final String query = uri.getEncodedQuery();
        return isOrigin(uri) && "/".equals(uri.getPath()) && "mv".equals(uri.getFragment()) &&
                ("embedded=1&lang=en".equals(query) || "embedded=1&lang=ko".equals(query) ||
                        "embedded=1&lang=ja".equals(query));
    }

    private boolean foregroundEditor() {
        return !resumeKnown || resumed ||
                (engine instanceof OriginalMvWorkerTransport worker && worker.keepsEditorVisible());
    }

    private boolean workerOwnsStartup() {
        return engine instanceof OriginalMvWorkerTransport worker && worker.workerOwnsStartup();
    }

    private static boolean isOrigin(Uri uri) {
        return "http".equals(uri.getScheme()) && "127.0.0.1".equals(uri.getHost()) &&
                uri.getPort() == 8770 && uri.getUserInfo() == null;
    }

    private static Target readTarget(JSONObject target) throws JSONException {
        if (!"gl".equals(target.get("region"))) throw new JSONException("Unsupported title region");
        final Object source = target.has("stockCatalog") ? target.get("stockCatalog") : false;
        if (!(source instanceof Boolean stockCatalog)) throw new JSONException("Invalid original MV catalog request");
        return new Target((int) integer(target, "liveId", 1, Integer.MAX_VALUE),
                (int) integer(target, "nativeDifficultyId", 1, Integer.MAX_VALUE),
                (int) integer(target, "pickerStageId", 0, Integer.MAX_VALUE),
                (int) integer(target, "assetId", 1, Integer.MAX_VALUE),
                target.has("deckType") ? (int) integer(target, "deckType", 1, 2) : OriginalMvWorkerMessages.CUSTOM_DECK,
                stockCatalog, target.has(OriginalMvWorkerMessages.LINEUP)
                        ? OriginalMvWorkerMessages.validatedLineup(target.getJSONArray(OriginalMvWorkerMessages.LINEUP))
                        : null);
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

    private static float[] readCameraPose(Object raw) throws JSONException {
        if (raw == JSONObject.NULL) return null;
        if (!(raw instanceof JSONArray values) || values.length() != 8) throw new JSONException("Invalid camera pose");
        final float[] pose = new float[8];
        double rotation = 0;
        for (int i = 0; i < pose.length; i++) {
            final Object field = values.get(i);
            if (!(field instanceof Number value) || !Double.isFinite(value.doubleValue())) {
                throw new JSONException("Invalid camera pose");
            }
            final double scalar = value.doubleValue();
            if (i < 3 && Math.abs(scalar) > 10000) throw new JSONException("Invalid camera position");
            if (i >= 3 && i < 7) rotation += scalar * scalar;
            pose[i] = (float) scalar;
        }
        if (Math.abs(rotation - 1) > 0.01 || pose[7] < 1 || pose[7] > 179) throw new JSONException("Invalid camera pose");
        return pose;
    }

    private static long integer(JSONObject object, String key, long minimum, long maximum) throws JSONException {
        final double value = number(object, key);
        if (value < minimum || value > maximum || Math.rint(value) != value) throw new JSONException("Invalid integer");
        return (long) value;
    }

    private void requireSession(JSONObject request) throws JSONException {
        if (closing != null || generation == null || !generation.equals(request.get("session")) ||
                "closed".equals(phase)) throw new JSONException("Stale original MV session");
    }

    private void open(Target requested, int mode) throws IOException {
        if (requested.stockCatalog() && !stockCatalogAvailable) throw new IOException("Original stock MV catalog is unavailable");
        if (requested.lineup() != null && !supportsCostumes()) throw new IOException("Original MV outfit selection is unavailable");
        if (closing != null) throw new IOException("The original preview is still closing");
        if (engine != null) {
            if (!requested.equals(target) || (mode != 0 && mode != qualityMode) || "error".equals(phase)) {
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
        // The WebView can be attached after the Activity's initial onResume.
        final boolean focusedAtOpen = web.isShown() && activity.hasWindowFocus();
        final OriginalMvEditorSession.Observer observer = (ready, failed) -> {
            if ("closed".equals(phase)) return;
            if (failed) phase = "error";
            else if (ready) phase = "ready";
            layout();
        };
        final OriginalMvEditorTransport opened = workerAvailable
                ? new OriginalMvWorkerTransport(activity, parent, web, observer, this::workerExited, requested.stockCatalog())
                : new OriginalMvEditorSession(activity, parent, () ->
                        closing == null && ownsDocument() && web.isShown() && (resumeKnown ? resumed : focusedAtOpen), observer);
        target = requested;
        qualityMode = mode;
        generation = Long.toString(++nextGeneration);
        phase = "opening";
        engine = opened;
        opened.prepare(requested.live(), requested.difficulty(), requested.stage(), requested.asset(), requested.deckType(), mode,
                !resumeKnown || resumed, requested.lineup());
        layout();
    }

    private boolean supportsCostumes() {
        return workerAvailable && !NativeMvActivity.hasPrivateFixture(activity);
    }

    private JSONObject status() throws JSONException {
        final OriginalMvEditorSession.Snapshot snapshot = engine == null ? null : engine.snapshot();
        final boolean ready = closing == null && "ready".equals(phase) && snapshot != null && snapshot.ready();
        final boolean reopenable = ready && engine instanceof OriginalMvWorkerTransport;
        final JSONArray actions = new JSONArray();
        final JSONArray editKinds = new JSONArray();
        // The editor reopens an isolated worker by closing it before opening the next session.
        if (reopenable || engine == null || ("closed".equals(phase) && closing == null)) actions.put("open");
        if (closing == null && ("opening".equals(phase) || "ready".equals(phase))) {
            actions.put("close").put("viewport");
        }
        if (ready) {
            actions.put("play").put("pause").put("seek");
            for (int kind = 1; kind <= OriginalMvWorkerMessages.MAX_EDIT_KIND; ++kind) {
                if ((snapshot.editCapabilities() & (1 << (kind - 1))) != 0) editKinds.put(kind);
            }
            if (editKinds.length() > 0) actions.put("previewEdits");
        }
        final JSONObject status = new JSONObject().put("available", true).put("phase", phase).put("actions", actions)
                .put("previewEdits", editKinds)
                .put("platform", "android").put("region", "gl")
                .put("session", generation == null ? JSONObject.NULL : generation).put("playing", ready && snapshot.playing())
                .put("time", ready ? snapshot.time() : 0).put("duration", ready ? snapshot.duration() : 0);
        if (workerAvailable) status.put("preferredRenderer", "original").put("viewportComposited", true);
        if (supportsCostumes()) status.put("costumeSelection", true);
        if (stockCatalogAvailable) status.put("stockCatalogAvailable", true);
        final OriginalMvEditorSession.CameraSnapshot camera = ready ? engine.cameraSnapshot() : null;
        if (camera != null) {
            final JSONArray pose = new JSONArray();
            for (float component : camera.pose()) pose.put((double) component);
            actions.put("camera");
            status.put("freeCamera", new JSONObject().put("pose", pose).put("active", camera.active())
                    .put("completedRequestId", camera.completedRequestId()).put("commandResult", camera.commandResult()));
        }
        if (previewQualityAvailable && (engine == null || reopenable)) {
            status.put("qualityModes", new JSONArray().put(MAX_3D_QUALITY).put(20).put(30).put(40));
        }
        if (ready && OriginalMvWorkerMessages.validQualityMode(snapshot.qualityMode())) {
            status.put("qualityMode", snapshot.qualityMode());
            if (snapshot.stageControl() >= 0) status.put("stageControl", snapshot.stageControl() != 0);
        }
        if ("error".equals(phase)) status.put("error", "The original game could not start this MV.");
        return status;
    }

    private void command(int action, double seconds, long id, JavaScriptReplyProxy reply) throws JSONException {
        final OriginalMvEditorSession.Snapshot snapshot = readySnapshot(reply, id);
        if (snapshot == null) {
            Log.i(TAG, "MV_EDITOR TRANSPORT action=" + action + " ready=0");
            return;
        }
        if (action == 3 && seconds > snapshot.duration()) throw new JSONException("Invalid seek time");
        final long token = ++nextCommand;
        final boolean queued = pending == null && engine.command(action, token, seconds);
        Log.i(TAG, "MV_EDITOR TRANSPORT action=" + action + " token=" + token + " queued=" + queued);
        if (!queued) {
            error(reply, id, "An original MV command is already pending.");
            return;
        }
        awaitReply(token, id, reply, -1);
    }

    private void previewEdits(JSONArray updates, long id, JavaScriptReplyProxy reply) throws JSONException {
        final OriginalMvEditorSession.Snapshot snapshot = readySnapshot(reply, id);
        if (snapshot == null) return;
        if (updates.length() > MAX_PREVIEW_EDITS || snapshot.editCapabilities() == 0) {
            throw new JSONException("Unsupported original MV preview edits");
        }
        final OriginalMvEditorSession.TimelineEdit[] edits =
                new OriginalMvEditorSession.TimelineEdit[updates.length()];
        for (int i = 0; i < edits.length; ++i) {
            edits[i] = readEdit(updates.getJSONObject(i), snapshot);
            if (edits[i].track() != edits[0].track()) {
                error(reply, id, "Preview Camera1 and Floor separately. Undo the current preview before switching.");
                return;
            }
        }
        final int track = edits.length == 0 ? 0 : edits[0].track();
        if (track != 0 && previewTrack != 0 && track != previewTrack) {
            error(reply, id, "Undo the current preview before switching between Camera1 and Floor.");
            return;
        }
        final long token = ++nextCommand;
        if (pending != null || !engine.previewEdits(token, edits)) {
            error(reply, id, "An original MV command is already pending.");
            return;
        }
        if (edits.length > 0) previewMayBeEdited = true;
        awaitReply(token, id, reply, track);
    }

    private static OriginalMvEditorSession.TimelineEdit readEdit(JSONObject edit,
            OriginalMvEditorSession.Snapshot snapshot) throws JSONException {
        final int kind = (int) integer(edit, "kind", 1, OriginalMvWorkerMessages.MAX_EDIT_KIND);
        final int track = (int) integer(edit, "track", 1, 2);
        final double sourceStart = number(edit, "sourceStartSeconds");
        final double sourceDuration = number(edit, "sourceDurationSeconds");
        final double start = edit.has("startSeconds") ? number(edit, "startSeconds") : 0;
        final double duration = edit.has("durationSeconds") ? number(edit, "durationSeconds") : 0;
        final double value = edit.has("value") ? number(edit, "value") : 0;
        if ((snapshot.editCapabilities() & (1 << (kind - 1))) == 0 || track != (kind == 1 || kind == 5 ? 1 : 2) ||
                !validSpan(sourceStart, sourceDuration, snapshot.duration() + ORIGINAL_SPAN_TOLERANCE)) {
            throw new JSONException("Unsupported original MV source event");
        }
        if (kind == 1) {
            if (value < 1 || value > 179 || start != 0 || duration != 0) {
                throw new JSONException("Invalid original camera FOV");
            }
        } else if (kind == 2 || kind == 3) {
            if (value != 0 || !validSpan(start, duration, snapshot.duration())) {
                throw new JSONException("Invalid original effect span");
            }
        } else {
            // MV Studio echoes the deleted event's own span. Deletion has no
            // destination, so accept only that span or an omitted destination.
            final boolean omitted = start == 0 && duration == 0;
            final boolean sourceSpan = start == sourceStart && duration == sourceDuration;
            if (value != 0 || (!omitted && !sourceSpan)) throw new JSONException("Invalid original effect deletion");
            return new OriginalMvEditorSession.TimelineEdit(kind, track, sourceStart, sourceDuration, 0, 0, 0);
        }
        return new OriginalMvEditorSession.TimelineEdit(kind, track, sourceStart, sourceDuration,
                start, duration, value);
    }

    private static boolean validSpan(double start, double duration, double maximum) {
        return start >= 0 && duration > 0 && start <= maximum && duration <= maximum - start;
    }

    private OriginalMvEditorSession.Snapshot readySnapshot(JavaScriptReplyProxy reply, long id) {
        final OriginalMvEditorSession.Snapshot snapshot = engine == null ? null : engine.snapshot();
        if ("ready".equals(phase) && snapshot != null && snapshot.ready()) return snapshot;
        error(reply, id, "The original MV is still starting.");
        return null;
    }

    private void awaitReply(long token, long id, JavaScriptReplyProxy reply, int track) {
        final String owner = generation;
        awaitNative(token, result -> {
            Log.i(TAG, "MV_EDITOR COMMAND_ACK token=" + token + " result=" + result);
            if (result == 1 && track >= 0) {
                previewTrack = track;
                previewMayBeEdited = track != 0;
            }
            if (!ownsDocument() || !owner.equals(generation)) return;
            finishReply(reply, id, result);
        });
    }

    private void awaitNative(long token, IntConsumer completed) {
        pending = new Pending(token, SystemClock.uptimeMillis() + 5000, completed);
        main.removeCallbacks(pollCommand);
        main.post(pollCommand);
    }

    private void poll() {
        final Pending wait = pending;
        if (wait == null || !foregroundEditor()) return;
        final OriginalMvEditorSession.Snapshot snapshot = engine.snapshot();
        final boolean completed = snapshot != null && snapshot.completed() == wait.command();
        if (!completed && SystemClock.uptimeMillis() < wait.expires()) {
            main.postDelayed(pollCommand, 30);
            return;
        }
        pending = null;
        wait.completed().accept(completed ? snapshot.result() : 0);
        if (closing != null) closeWhenIdle();
        else if (pauseWhenIdle) requestPause();
    }

    private void finishReply(JavaScriptReplyProxy reply, long id, int result) {
        if (result <= 0) {
            error(reply, id, result == 0 ? "The original MV command timed out." :
                    "The original MV rejected this command.");
            return;
        }
        try {
            success(reply, id, status());
        } catch (JSONException invalid) {
            error(reply, id, "The original MV status is unavailable.");
        }
    }

    private void requestPause() {
        if (closing != null || engine == null || !engine.ready()) return;
        final long token = ++nextCommand;
        pauseWhenIdle = pending != null || !engine.command(1, token, 0);
        if (!pauseWhenIdle) awaitNative(token, ignored -> {});
    }

    private void endSession() { endSession(0, null); }

    private void endSession(long id, JavaScriptReplyProxy reply) {
        if (closing != null) return;
        if (engine == null) {
            if (reply != null) finishReply(reply, id, 1);
            return;
        }
        pauseWhenIdle = false;
        closing = new Closing(id, SystemClock.uptimeMillis() + 6500, reply);
        closeWhenIdle();
    }

    private void closeWhenIdle() {
        if (closing == null || suspendingForClose || pending != null || !foregroundEditor()) return;
        main.removeCallbacks(retryClose);
        if (engine instanceof OriginalMvWorkerTransport) {
            // Retirement discards this process's preview edits and waits for
            // its exit. A hidden viewport may no longer service Unity commands.
            finishClose(1);
            return;
        }
        final OriginalMvEditorSession.Snapshot snapshot = engine.snapshot();
        if (snapshot != null && !snapshot.ready()) {
            previewTrack = 0;
            previewMayBeEdited = false;
            finishClose(1);
            return;
        }
        if (previewMayBeEdited) {
            final long token = ++nextCommand;
            if (engine.previewEdits(token, CLEAR_PREVIEW)) {
                awaitNative(token, result -> {
                    if (result == 1) {
                        previewMayBeEdited = false;
                        previewTrack = 0;
                    } else finishClose(result);
                });
                return;
            }
        } else if (snapshot != null && snapshot.ready() && snapshot.playing()) {
            final long token = ++nextCommand;
            if (engine.command(1, token, 0)) {
                awaitNative(token, this::finishClose);
                return;
            }
        } else {
            finishClose(1);
            return;
        }
        if (SystemClock.uptimeMillis() < closing.expires()) main.postDelayed(retryClose, 50);
        else finishClose(0);
    }

    private void finishClose(int result) {
        suspendingForClose = true;
        engine.suspendForClose(suspended -> finishHandoff(result <= 0 ? result : suspended));
    }

    private void finishHandoff(int result) {
        final Closing finished = closing;
        closing = null;
        suspendingForClose = false;
        generation = null;
        viewport = null;
        if (result <= 0) phase = "error";
        else if (engine instanceof OriginalMvWorkerTransport || !"error".equals(phase)) {
            phase = "closed";
            discardRetiredWorker();
        }
        // The editor resumes its WebGL preview after receiving this reply.
        if (finished.reply() != null && ownsDocument()) {
            Log.i(TAG, "MV_EDITOR CLOSE_REPLY_BEGIN");
            finishReply(finished.reply(), finished.id(), result);
            Log.i(TAG, "MV_EDITOR CLOSE_REPLY_SENT");
        }
    }

    private void discardRetiredWorker() {
        if (!(engine instanceof OriginalMvWorkerTransport worker) || !worker.retired()) return;
        worker.close();
        engine = null;
        target = null;
        qualityMode = 0;
        previewTrack = 0;
        previewMayBeEdited = false;
    }

    private void workerExited() {
        previewMayBeEdited = false;
        previewTrack = 0;
        pauseWhenIdle = false;
        pending = null;
        main.removeCallbacks(pollCommand);
        main.removeCallbacks(retryClose);
        if (closing != null) finishHandoff(1);
        generation = null;
        phase = "closed";
        viewport = null;
        discardRetiredWorker();
        layout();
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
        final boolean visible = web.isShown() && foregroundEditor();
        // While the worker Activity is on top it owns pause and resume. Keep
        // its last viewport while the whole task is away from the foreground.
        if (!visible && editorSelected && workerOwnsStartup() && closing == null) return;
        final Viewport rect = viewport;
        if (!ownsDocument() || !visible || ("closed".equals(phase) && closing == null) ||
                "error".equals(phase) || rect == null || !rect.visible()) {
            engine.hide();
            return;
        }
        final double sx = web.getWidth() / rect.viewportWidth(), sy = web.getHeight() / rect.viewportHeight();
        final int left = clip(rect.x() * sx, web.getWidth());
        final int top = clip(rect.y() * sy, web.getHeight());
        final int right = clip((rect.x() + rect.width()) * sx, web.getWidth());
        final int bottom = clip((rect.y() + rect.height()) * sy, web.getHeight());
        if (right - left < 2 || bottom - top < 2) engine.hide();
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
        if (engine instanceof OriginalMvWorkerTransport worker) worker.editorResumed();
        if (engine != null && (closing != null || (editorSelected && !"closed".equals(phase)))) {
            engine.resume();
            layout();
        }
        if (closing != null) closing = new Closing(closing.id(), SystemClock.uptimeMillis() + 6500, closing.reply());
        if (pending != null) awaitNative(pending.command(), pending.completed());
        else if (closing != null) closeWhenIdle();
    }

    @Override public void onActivityPaused(Activity owner) {
        if (owner != activity) return;
        resumeKnown = true;
        resumed = false;
        if (engine != null && !workerOwnsStartup() && !foregroundEditor()) {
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
    @Override public void onActivityStopped(Activity owner) {
        if (owner == activity && engine instanceof OriginalMvWorkerTransport worker && !worker.workerOwnsStartup()) {
            engine.hide();
            engine.pause();
        }
    }
    @Override public void onActivitySaveInstanceState(Activity owner, Bundle out) {}
}
