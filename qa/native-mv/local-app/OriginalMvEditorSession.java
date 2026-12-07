package com.tagundo.elichika.mv;

import android.app.Activity;
import android.content.res.Configuration;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteException;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.PixelCopy;
import android.view.Surface;
import android.view.SurfaceView;
import android.view.View;
import android.view.ViewTreeObserver;
import android.widget.FrameLayout;

import com.klab.lovelive.allstars.fovmod.FovMod;

import java.io.DataInputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Arrays;
import java.util.function.BooleanSupplier;

import dev.elichika.native_mv.UnityMvHost;

/** A single original Unity view and its render-thread controller. */
final class OriginalMvEditorSession implements OriginalMvEditorTransport {
    private static final String TAG = "ElichikaNativeMV";
    private static final int FRAME_WIDTH = 48;
    private static final int FRAME_HEIGHT = 27;
    private static final int MAX_STAGE_MOTION_BYTES = 5 * 1024 * 1024;

    record Snapshot(double time, double duration, long completed, boolean ready, boolean playing, int result,
                    int editCapabilities, int qualityMode, int stageControl) {}

    record TimelineEdit(int kind, int track, double sourceStart, double sourceDuration,
                        double start, double duration, double value) {}

    record CameraSnapshot(float[] pose, long completedRequestId, boolean active, int commandResult) {}

    interface Observer { void stateChanged(boolean ready, boolean failed); }

    private static native boolean selectOriginalTarget(int live, int difficulty, int stage, int asset, int deckType);
    private static native boolean nativePreviewQualityAvailable();
    private static native boolean configureOriginalQuality(int qualityMode);
    private static native boolean configureOriginalStageMotion(byte[] payload);
    private static native boolean sendOriginalCommand(int action, long id, double seconds);
    private static native boolean sendOriginalEdits(long id, int[] kindsAndTracks, double[] values);
    private static native Snapshot readOriginalSnapshot();
    private static native CameraSnapshot readOriginalCamera();
    private static native boolean sendOriginalCamera(long id, float[] pose);

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Activity activity;
    private final boolean worker;
    private final FrameLayout parent;
    private final FrameLayout overlay;
    private final FrameLayout mount;
    private final View startupCover;
    private final Observer observer;
    private final BooleanSupplier activeEditor;
    private final BooleanSupplier inlineVisible = this::canResumeWithVisiblePreview;
    private final Runnable renderTick = this::tickOnUnityThread;
    private final Runnable startMeasured = this::startMeasured;
    private final ViewTreeObserver.OnWindowFocusChangeListener focusListener = this::forwardWindowFocus;
    private final Runnable resumeMeasured = this::resumeMeasured;
    private final boolean ownsPreviewServer;
    private NativeMvPreviewServer previewServer;
    private UnityMvHost host;
    private Surface externalOutput;
    private UnityMvHost.Selection selection;
    private volatile UnityMvHost.SceneSignals signals;
    private int difficulty, stage, asset, deckType, qualityMode;
    private boolean stockStage;
    private boolean resumed;
    private boolean previewVisible;
    private boolean started;
    private boolean closed;
    private boolean ready;
    private boolean packsReady;
    private int lastStage;
    private int[] previous;
    private long measureDeadline;
    private String lastMeasurement;

    OriginalMvEditorSession(Activity activity, FrameLayout parent, BooleanSupplier activeEditor, Observer observer) {
        this.activity = activity;
        worker = NativeMvActivity.isPreviewWorker(activity);
        this.parent = parent;
        this.activeEditor = activeEditor;
        this.observer = observer;
        ownsPreviewServer = worker && !NativeMvActivity.hasPrivateFixture(activity);
        packsReady = !ownsPreviewServer;
        overlay = new FrameLayout(activity) {
            @Override protected void onAttachedToWindow() {
                super.onAttachedToWindow();
                if (worker) scheduleMeasuredStartup();
            }

            @Override protected void onWindowVisibilityChanged(int visibility) {
                super.onWindowVisibilityChanged(visibility);
                if (worker && visibility == View.VISIBLE) scheduleMeasuredStartup();
            }

            @Override public void setVisibility(int visibility) {
                // MainActivity also hides sibling views when selecting another tab.
                if (started && !closed && visibility != View.VISIBLE) hide();
                else super.setVisibility(visibility);
            }

            @Override public boolean dispatchTouchEvent(MotionEvent event) {
                return false; // The preview stays under the editor's input controls.
            }
        };
        overlay.setVisibility(View.INVISIBLE);
        overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        mount = new FrameLayout(activity);
        overlay.addView(mount, new FrameLayout.LayoutParams(-1, -1));
        // Leave the producer SurfaceView visible to Unity and direct PixelCopy.
        // Only cover its on-screen presentation while the original game starts.
        startupCover = worker ? null : new View(activity);
        if (startupCover != null) {
            startupCover.setBackgroundColor(Color.BLACK);
            overlay.addView(startupCover, new FrameLayout.LayoutParams(-1, -1));
        }
        overlay.addOnLayoutChangeListener((view, left, top, right, bottom, oldLeft, oldTop, oldRight, oldBottom) -> {
            if (started && !previewVisible) parkOverlay();
            else scheduleMeasuredStartup();
        });
    }

    static boolean supportsPreviewQuality() {
        try {
            System.loadLibrary("elichika_mv_host");
            return nativePreviewQualityAvailable();
        } catch (LinkageError unavailable) {
            return false;
        }
    }

    @Override public void prepare(int live, int difficulty, int stage, int asset, int deckType, int qualityMode,
                                  boolean resumed, String lineup) {
        prepare(live, difficulty, stage, asset, deckType, qualityMode, resumed, null, lineup);
    }

    void prepare(int live, int difficulty, int stage, int asset, int deckType, int qualityMode, boolean resumed,
                 String stockCatalogToken, String lineup) {
        selection = new UnityMvHost.Selection(UnityMvHost.Region.GL, live);
        this.difficulty = difficulty;
        this.stage = stage;
        this.asset = asset;
        this.deckType = deckType;
        this.qualityMode = qualityMode;
        stockStage = stockCatalogToken != null;
        this.resumed = resumed;
        if (ownsPreviewServer) {
            previewServer = new NativeMvPreviewServer(activity.getApplicationContext(), stockCatalogToken, live, deckType, lineup);
            Log.i(TAG, "MV_EDITOR private preview server starting");
            previewServer.start(() -> main.post(this::scheduleMeasuredStartup),
                    () -> main.post(this::previewServerStopped));
        }
    }

    void packsReady() {
        packsReady = true;
        scheduleMeasuredStartup();
    }

    private void scheduleMeasuredStartup() {
        if (!started && !closed) {
            main.removeCallbacks(startMeasured);
            main.post(startMeasured);
        }
    }

    private void startMeasured() {
        if (started || closed || !packsReady || !resumed || !previewVisible || selection == null) return;
        final int width = mount.getWidth(), height = mount.getHeight();
        if (!(overlay.getLayoutParams() instanceof FrameLayout.LayoutParams shape)) return;
        if (!overlay.isShown() || !overlay.isAttachedToWindow() || overlay.getParent() != parent ||
                width < 2 || height < 2 || width != shape.width || height != shape.height) {
            if (worker && activeEditor.getAsBoolean()) waitForWorkerLayout(shape, width, height);
            return;
        }
        measureDeadline = 0;
        final byte[] previewProfile = ownsPreviewServer ? previewServer.takeProfile() : null;
        if (ownsPreviewServer && previewProfile == null) return;
        started = true;
        Log.i(TAG, "MV_EDITOR VIEWPORT_READY " + width + "x" + height);
        try {
            System.loadLibrary("elichika_mv_host");
            if (!selectOriginalTarget(selection.liveId(), difficulty, stage, asset, deckType)) {
                throw new IOException("The original MV target is unavailable");
            }
            if (qualityMode != 0 && !configureOriginalQuality(qualityMode)) {
                throw new IOException("The original MV preview quality is unavailable");
            }
            if (!stockStage) configureInstalledStageMotion();
            if (ownsPreviewServer) {
                if (!previewServer.isAlive()) throw new IOException("Private preview process exited");
                NativeMvActivity.configurePreviewAccount(previewProfile, true);
                Log.i(TAG, "MV_EDITOR private preview server ready");
            } else {
                NativeMvActivity.loadPrivateFixtureAccount(activity);
                NativeMvActivity.loadPrivateStockCache(activity);
            }
            UnityMvHost.preserveEditorWindow(activity);
            FovMod.setInlinePreview(activity, inlineVisible);
            host = new UnityMvHost(activity, mount, new UnityMvHost.SceneDriver() {
                @Override public void prepare(UnityMvHost.Selection request, UnityMvHost.SceneSignals sink) {
                    signals = sink;
                    NativeMvActivity.useEditorTick(renderTick);
                }

                @Override public void stop() {
                    signals = null;
                    NativeMvActivity.removeEditorTick(renderTick);
                }
            }, this::onHostEvent, 600_000);
            host.start(selection, false);
            resumeMeasured();
        } catch (IOException | RuntimeException | LinkageError failure) {
            Log.e(TAG, "MV_EDITOR FAILED original viewport startup: " + failure.getClass().getSimpleName());
            if (previewServer != null) previewServer.close();
            observer.stateChanged(false, true);
        } finally {
            if (previewProfile != null) Arrays.fill(previewProfile, (byte) 0);
        }
    }

    private void configureInstalledStageMotion() throws IOException {
        final Path root = activity.getFilesDir().toPath();
        final String digest = selection.region() == UnityMvHost.Region.GL
                ? installedStageMotionDigest(root.resolve("assets/db/gl/masterdata.db"), selection.liveId())
                : null;
        if ("".equals(digest)) return;

        final Path folder = root.resolve("native-stage-motion");
        if (digest == null && Files.notExists(folder, LinkOption.NOFOLLOW_LINKS)) return;
        if (!Files.isDirectory(folder, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid installed stage motion folder");
        final Path input;
        if (digest == null) {
            input = folder.resolve(asset + ".bin");
            if (Files.notExists(input, LinkOption.NOFOLLOW_LINKS)) return;
        } else {
            final Path assetFolder = folder.resolve(Integer.toString(asset));
            if (!Files.isDirectory(assetFolder, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid installed stage motion asset folder");
            input = assetFolder.resolve(digest + ".bin");
        }
        if (!Files.isRegularFile(input, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid installed stage motion file");
        final long bytes = Files.size(input);
        if (bytes <= 0 || bytes > MAX_STAGE_MOTION_BYTES) throw new IOException("Invalid installed stage motion size");
        final byte[] payload = new byte[(int) bytes];
        try (var stream = new DataInputStream(Files.newInputStream(input, StandardOpenOption.READ, LinkOption.NOFOLLOW_LINKS))) {
            stream.readFully(payload);
            if (stream.read() != -1) throw new IOException("Installed stage motion changed while reading");
        }
        if (digest != null) verifyInstalledStageMotion(payload, digest);
        if (!configureOriginalStageMotion(payload)) {
            throw new IOException("Installed stage motion is incompatible with the selected MV");
        }
    }

    private static String installedStageMotionDigest(Path catalog, int live) throws IOException {
        if (Files.notExists(catalog, LinkOption.NOFOLLOW_LINKS)) return null;
        if (!Files.isRegularFile(catalog, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid installed MV catalog");
        try (SQLiteDatabase db = SQLiteDatabase.openDatabase(catalog.toString(), null, SQLiteDatabase.OPEN_READONLY)) {
            boolean hasMotionColumn = false;
            try (Cursor columns = db.rawQuery("PRAGMA table_info(_elichika_mv_song_pack_receipt)", null)) {
                final int name = columns.getColumnIndexOrThrow("name");
                while (columns.moveToNext()) {
                    if ("stage_motion_sha256".equals(columns.getString(name))) {
                        hasMotionColumn = true;
                        break;
                    }
                }
            }
            if (!hasMotionColumn) return null;
            try (Cursor receipt = db.rawQuery(
                    "SELECT stage_motion_sha256 FROM _elichika_mv_song_pack_receipt WHERE live_id = ?",
                    new String[]{Integer.toString(live)})) {
                if (!receipt.moveToFirst() || receipt.isNull(0)) return null;
                final String digest = receipt.getString(0);
                if (!digest.isEmpty() && !digest.matches("[0-9a-f]{64}")) {
                    throw new IOException("Invalid installed stage motion digest");
                }
                return digest;
            }
        } catch (SQLiteException failure) {
            throw new IOException("Could not read the installed MV catalog", failure);
        }
    }

    private static void verifyInstalledStageMotion(byte[] payload, String digest) throws IOException {
        final byte[] actual;
        try {
            actual = MessageDigest.getInstance("SHA-256").digest(payload);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IOException("SHA-256 is unavailable", unavailable);
        }
        final byte[] expected = new byte[actual.length];
        for (int i = 0; i < expected.length; ++i) {
            expected[i] = (byte) Integer.parseInt(digest.substring(2 * i, 2 * i + 2), 16);
        }
        if (!MessageDigest.isEqual(actual, expected)) {
            throw new IOException("Installed stage motion failed digest verification");
        }
    }

    private void previewServerStopped() {
        if (closed) return;
        previewServer.close();
        started = true;
        ready = false;
        Log.e(TAG, "MV_EDITOR FAILED private preview server stopped");
        observer.stateChanged(false, true);
    }

    private void waitForWorkerLayout(FrameLayout.LayoutParams shape, int width, int height) {
        final long now = SystemClock.uptimeMillis();
        if (measureDeadline == 0) {
            measureDeadline = now + 12_000;
            overlay.requestLayout();
        }
        final String measurement = "attached=" + overlay.isAttachedToWindow() + " shown=" + overlay.isShown() +
                " window=" + overlay.getWindowVisibility() + " measured=" + width + "x" + height +
                " requested=" + shape.width + "x" + shape.height;
        if (!measurement.equals(lastMeasurement)) {
            lastMeasurement = measurement;
            Log.i(TAG, "MV_WORKER MEASURING " + measurement);
        }
        if (now < measureDeadline) main.postDelayed(startMeasured, 125);
        else {
            Log.e(TAG, "MV_WORKER viewport could not be measured");
            observer.stateChanged(false, true);
        }
    }

    boolean setExternalOutput(Surface output) {
        if (host == null || !host.setOutputSurface(output)) return false;
        externalOutput = output;
        return true;
    }

    private boolean canResumeWithVisiblePreview() {
        if (externalOutput != null) return started && !closed && resumed && activeEditor.getAsBoolean() &&
                externalOutput.isValid();
        return started && !closed && resumed && previewVisible && activeEditor.getAsBoolean() &&
                overlay.getParent() == parent && overlay.isAttachedToWindow() && overlay.isShown() &&
                overlay.getWindowVisibility() == View.VISIBLE &&
                mount.getWidth() >= 2 && mount.getHeight() >= 2 && mount.getChildCount() == 1 &&
                mount.getChildAt(0).isAttachedToWindow() &&
                (worker || overlay.getTranslationX() == 0 && overlay.getGlobalVisibleRect(new Rect()));
    }

    private void forwardWindowFocus(boolean focused) {
        if (host == null) return;
        Log.i(TAG, "MV_EDITOR WINDOW_FOCUS focused=" + focused + " resumed=" + resumed +
                " previewVisible=" + previewVisible + " shown=" + overlay.isShown());
        host.onWindowFocusChanged(focused);
    }

    private void onHostEvent(UnityMvHost.Event event, String detail) {
        Log.i(TAG, "MV_EDITOR " + event + " " + detail);
        if (event == UnityMvHost.Event.FIRST_FRAME) {
            ready = true;
            // An isolated worker uses this surface only for bootstrap. The
            // editor shows the separate owner surface after its own frame proof.
            if (startupCover != null) startupCover.setVisibility(View.GONE);
            observer.stateChanged(true, false);
        } else if (event == UnityMvHost.Event.FAILED) {
            ready = false;
            observer.stateChanged(false, true);
        }
    }

    private void tickOnUnityThread() {
        final UnityMvHost.SceneSignals sink = signals;
        if (sink == null) return;
        if (worker) FovMod.bindOriginalMvDiffusion();
        final int stage = NativeMvActivity.tickOriginalUnity();
        if (stage == lastStage) return;
        lastStage = stage;
        if (stage == 3) {
            sink.sceneReady(selection);
            main.post(this::observeSurface);
        } else if (stage < 0) {
            sink.failed("The original game rejected MV startup.");
        }
    }

    @Override public boolean ready() { return ready; }

    @Override public Snapshot snapshot() { return host == null || closed ? null : readOriginalSnapshot(); }

    @Override public boolean command(int command, long id, double seconds) {
        return host != null && !closed && sendOriginalCommand(command, id, seconds);
    }

    @Override public boolean previewEdits(long id, TimelineEdit[] edits) {
        if (host == null || closed) return false;
        final int[] kindsAndTracks = new int[2 * edits.length];
        final double[] values = new double[5 * edits.length];
        for (int i = 0; i < edits.length; ++i) {
            final TimelineEdit edit = edits[i];
            kindsAndTracks[2 * i] = edit.kind();
            kindsAndTracks[2 * i + 1] = edit.track();
            values[5 * i] = edit.sourceStart();
            values[5 * i + 1] = edit.sourceDuration();
            values[5 * i + 2] = edit.start();
            values[5 * i + 3] = edit.duration();
            values[5 * i + 4] = edit.value();
        }
        return sendOriginalEdits(id, kindsAndTracks, values);
    }

    @Override public CameraSnapshot cameraSnapshot() { return ready && !closed ? readOriginalCamera() : null; }

    @Override public boolean camera(long id, float[] pose) {
        return ready && !closed && sendOriginalCamera(id, pose);
    }

    @Override public void place(int x, int y, int width, int height) {
        if (closed || width < 2 || height < 2) return;
        final boolean wasVisible = previewVisible;
        if (overlay.getParent() == null) {
            final FrameLayout.LayoutParams shape = new FrameLayout.LayoutParams(width, height, Gravity.TOP | Gravity.LEFT);
            shape.leftMargin = x;
            shape.topMargin = y;
            parent.addView(overlay, shape);
            parent.getViewTreeObserver().addOnWindowFocusChangeListener(focusListener);
        } else if (overlay.getParent() == parent) {
            final FrameLayout.LayoutParams shape = (FrameLayout.LayoutParams) overlay.getLayoutParams();
            if (shape.width != width || shape.height != height || shape.leftMargin != x || shape.topMargin != y) {
                shape.width = width;
                shape.height = height;
                shape.leftMargin = x;
                shape.topMargin = y;
                overlay.setLayoutParams(shape);
            }
        }
        previewVisible = true;
        // The private Activity needs a measured producer, but it must not
        // paint atop the existing editor while waiting for the owner surface.
        if (worker) parkOverlay();
        else overlay.setTranslationX(0);
        overlay.setVisibility(View.VISIBLE);
        overlay.bringToFront();
        if (!wasVisible && resumed) forwardWindowFocus(activity.hasWindowFocus());
        scheduleMeasuredStartup();
    }

    @Override public void hide() {
        previewVisible = false;
        previous = null;
        measureDeadline = 0;
        lastMeasurement = null;
        if (started) parkOverlay();
        else overlay.setVisibility(View.INVISIBLE);
    }

    private void parkOverlay() {
        if (overlay.getParent() != parent) return;
        // Keep Unity's SurfaceView attached and its current buffer size intact.
        final FrameLayout.LayoutParams shape = (FrameLayout.LayoutParams) overlay.getLayoutParams();
        final int right = Math.max(overlay.getRight(), shape.leftMargin + shape.width);
        overlay.setTranslationX(-(right + 1f));
    }

    @Override public void resume() {
        resumed = true;
        if (host == null) {
            scheduleMeasuredStartup();
            return;
        }
        main.removeCallbacks(resumeMeasured);
        main.post(resumeMeasured);
    }

    private void resumeMeasured() {
        if (closed || !resumed || host == null) return;
        if (!canResumeWithVisiblePreview()) {
            // Android resumes the Activity before recreating its view surface.
            // A focusless Unity window can resume only after that surface is visible.
            if (previewVisible || externalOutput != null) main.postDelayed(resumeMeasured, 50);
            return;
        }
        forwardWindowFocus(activity.hasWindowFocus());
        host.onResume();
    }

    @Override public void pause() {
        resumed = false;
        main.removeCallbacks(resumeMeasured);
        if (host != null) {
            host.onWindowFocusChanged(false);
            host.onPause();
        }
    }

    @Override public void setConfiguration(Configuration configuration) {
        if (host != null) host.onConfigurationChanged(configuration);
    }

    @Override public void onLowMemory() {
        if (host != null) host.onLowMemory();
    }

    @Override public void close() {
        if (closed) return;
        closed = true;
        if (previewServer != null) previewServer.close();
        FovMod.setInlinePreview(activity, null);
        if (host != null) host.close();
        if (overlay.getParent() == parent) {
            parent.getViewTreeObserver().removeOnWindowFocusChangeListener(focusListener);
            parent.removeView(overlay);
        }
        main.removeCallbacksAndMessages(null);
    }

    private void observeSurface() {
        if (closed || ready || signals == null) return;
        final SurfaceView surface = NativeMvActivity.findSurface(mount);
        if (!previewVisible || !overlay.isShown() || surface == null || surface.getWidth() == 0 || surface.getHeight() == 0 ||
                !surface.getHolder().getSurface().isValid()) {
            main.postDelayed(this::observeSurface, 125);
            return;
        }
        final int width = surface.getWidth(), height = surface.getHeight();
        final Bitmap frame = Bitmap.createBitmap(FRAME_WIDTH, FRAME_HEIGHT, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(surface, frame, result -> observeFrame(frame, result, width, height), main);
        } catch (IllegalArgumentException | IllegalStateException staleSurface) {
            frame.recycle();
            main.postDelayed(this::observeSurface, 125);
        }
    }

    private void observeFrame(Bitmap frame, int result, int width, int height) {
        final int[] pixels = new int[FRAME_WIDTH * FRAME_HEIGHT];
        try {
            if (result == PixelCopy.SUCCESS) frame.getPixels(pixels, 0, FRAME_WIDTH, 0, 0, FRAME_WIDTH, FRAME_HEIGHT);
        } finally {
            frame.recycle();
        }
        final UnityMvHost.SceneSignals sink = signals;
        if (closed || ready || sink == null) return;
        if (!previewVisible || !overlay.isShown()) {
            previous = null;
            main.postDelayed(this::observeSurface, 125);
            return;
        }
        final int[] before = previous;
        previous = pixels;
        if (result == PixelCopy.SUCCESS && NativeMvActivity.changingFrame(before, pixels)) {
            previous = null;
            sink.framePresented(new UnityMvHost.PresentedFrame(selection, 1, width, height));
        } else {
            main.postDelayed(this::observeSurface, 125);
        }
    }
}
