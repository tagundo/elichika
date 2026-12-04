package com.tagundo.elichika.mv;

import android.app.Activity;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.SurfaceTexture;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.Surface;
import android.view.TextureView;
import android.view.View;
import android.view.ViewTreeObserver;
import android.widget.FrameLayout;

import java.io.IOException;

import dev.elichika.native_mv.UnityMvHost;

/** A single original Unity view and its render-thread controller. */
final class OriginalMvEditorSession implements TextureView.SurfaceTextureListener {
    private static final String TAG = "ElichikaNativeMV";
    private static final int FRAME_WIDTH = 48;
    private static final int FRAME_HEIGHT = 27;

    record Snapshot(double time, double duration, long completed, boolean ready, boolean playing, int result,
                    int editCapabilities) {}

    record TimelineEdit(int kind, int track, double sourceStart, double sourceDuration,
                        double start, double duration, double value) {}

    interface Observer { void stateChanged(boolean ready, boolean failed); }

    private static native boolean selectOriginalTarget(int live, int difficulty, int stage, int asset);
    private static native boolean sendOriginalCommand(int action, long id, double seconds);
    private static native boolean sendOriginalEdits(long id, int[] kindsAndTracks, double[] values);
    private static native Snapshot readOriginalSnapshot();

    private final Handler main = new Handler(Looper.getMainLooper());
    private final Activity activity;
    private final FrameLayout parent;
    private final FrameLayout overlay;
    private final FrameLayout mount;
    private final TextureView output;
    private final Observer observer;
    private final Runnable renderTick = this::tickOnUnityThread;
    private final ViewTreeObserver.OnWindowFocusChangeListener focusListener;
    private UnityMvHost host;
    private UnityMvHost.Selection selection;
    private Surface surface;
    private volatile UnityMvHost.SceneSignals signals;
    private boolean closed;
    private boolean ready;
    private boolean originalSceneReady;
    private int lastStage;
    private int[] previous;

    OriginalMvEditorSession(Activity activity, FrameLayout parent, Observer observer) {
        this.activity = activity;
        this.parent = parent;
        this.observer = observer;
        overlay = new FrameLayout(activity) {
            @Override public boolean dispatchTouchEvent(MotionEvent event) {
                return false; // The preview stays under the editor's input controls.
            }
        };
        overlay.setVisibility(View.INVISIBLE);
        overlay.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        mount = new FrameLayout(activity);
        overlay.addView(mount, new FrameLayout.LayoutParams(-1, -1));
        output = new TextureView(activity);
        output.setSurfaceTextureListener(this);
        overlay.addView(output, new FrameLayout.LayoutParams(-1, -1));
        focusListener = focused -> {
            if (host != null) host.onWindowFocusChanged(focused);
        };
    }

    void start(int live, int difficulty, int stage, int asset, boolean resumed) throws IOException {
        System.loadLibrary("elichika_mv_host");
        if (!selectOriginalTarget(live, difficulty, stage, asset)) {
            throw new IOException("The original MV target is unavailable");
        }
        NativeMvActivity.loadPrivateFixtureAccount(activity);
        NativeMvActivity.loadPrivateStockCache(activity);
        selection = new UnityMvHost.Selection(UnityMvHost.Region.GL, live);
        parent.addView(overlay, new FrameLayout.LayoutParams(1, 1, Gravity.TOP | Gravity.LEFT));
        parent.getViewTreeObserver().addOnWindowFocusChangeListener(focusListener);
        host = new UnityMvHost(activity, mount, new UnityMvHost.SceneDriver() {
            @Override public void prepare(UnityMvHost.Selection requested, UnityMvHost.SceneSignals sink) {
                signals = sink;
                NativeMvActivity.useEditorTick(renderTick);
            }

            @Override public void stop() {
                signals = null;
                NativeMvActivity.removeEditorTick(renderTick);
            }
        }, this::onHostEvent, 600_000);
        host.start(selection, resumed);
        host.onWindowFocusChanged(activity.hasWindowFocus());
        if (output.isAvailable()) bind(output.getSurfaceTexture());
    }

    private void onHostEvent(UnityMvHost.Event event, String detail) {
        Log.i(TAG, "MV_EDITOR " + event + " " + detail);
        if (event == UnityMvHost.Event.FIRST_FRAME) {
            ready = true;
            observer.stateChanged(true, false);
        } else if (event == UnityMvHost.Event.FAILED) {
            ready = false;
            observer.stateChanged(false, true);
        }
    }

    private void tickOnUnityThread() {
        final UnityMvHost.SceneSignals sink = signals;
        if (sink == null) return;
        final int stage = NativeMvActivity.tickOriginalUnity();
        if (stage == lastStage) return;
        lastStage = stage;
        if (stage == 3) {
            sink.sceneReady(selection);
            main.post(() -> originalSceneReady = true);
        } else if (stage < 0) {
            sink.failed("The original game rejected MV startup.");
        }
    }

    boolean ready() { return ready; }

    Snapshot snapshot() { return host == null || closed ? null : readOriginalSnapshot(); }

    boolean command(int command, long id, double seconds) {
        return host != null && !closed && sendOriginalCommand(command, id, seconds);
    }

    boolean previewEdits(long id, TimelineEdit[] edits) {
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

    void place(int x, int y, int width, int height) {
        if (closed || overlay.getParent() != parent) return;
        final FrameLayout.LayoutParams shape = (FrameLayout.LayoutParams) overlay.getLayoutParams();
        if (shape.width != width || shape.height != height || shape.leftMargin != x || shape.topMargin != y) {
            shape.width = width;
            shape.height = height;
            shape.leftMargin = x;
            shape.topMargin = y;
            overlay.setLayoutParams(shape);
        }
        overlay.setVisibility(View.VISIBLE);
        overlay.bringToFront();
    }

    void hide() { overlay.setVisibility(View.INVISIBLE); }

    void resume() {
        if (host == null) return;
        host.onResume();
        host.onWindowFocusChanged(activity.hasWindowFocus());
    }

    void pause() {
        if (host != null) {
            host.onWindowFocusChanged(false);
            host.onPause();
        }
    }

    void setConfiguration(Configuration configuration) {
        if (host != null) host.onConfigurationChanged(configuration);
    }

    void onLowMemory() {
        if (host != null) host.onLowMemory();
    }

    void close() {
        if (closed) return;
        closed = true;
        parent.getViewTreeObserver().removeOnWindowFocusChangeListener(focusListener);
        if (host != null) host.close();
        release();
        if (overlay.getParent() == parent) parent.removeView(overlay);
        main.removeCallbacksAndMessages(null);
    }

    @Override public void onSurfaceTextureAvailable(SurfaceTexture texture, int width, int height) { bind(texture); }

    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture texture, int width, int height) { }

    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture texture) {
        if (host != null && !closed) host.setOutputSurface(null);
        release();
        return true;
    }

    @Override public void onSurfaceTextureUpdated(SurfaceTexture texture) {
        if (!originalSceneReady || ready || closed || output.getWidth() < 2 || output.getHeight() < 2) return;
        final Bitmap frame = output.getBitmap(FRAME_WIDTH, FRAME_HEIGHT);
        if (frame == null) return;
        final int[] pixels = new int[FRAME_WIDTH * FRAME_HEIGHT];
        try {
            frame.getPixels(pixels, 0, FRAME_WIDTH, 0, 0, FRAME_WIDTH, FRAME_HEIGHT);
        } finally {
            frame.recycle();
        }
        final int[] before = previous;
        previous = pixels;
        final UnityMvHost.SceneSignals sink = signals;
        if (sink != null && NativeMvActivity.changingFrame(before, pixels)) {
            originalSceneReady = false;
            previous = null;
            sink.framePresented(new UnityMvHost.PresentedFrame(selection, 1, output.getWidth(), output.getHeight()));
        }
    }

    private void bind(SurfaceTexture texture) {
        if (host == null || closed || texture == null || surface != null) return;
        final Surface next = new Surface(texture);
        if (next.isValid() && host.setOutputSurface(next)) surface = next;
        else next.release();
    }

    private void release() {
        if (surface != null) surface.release();
        surface = null;
    }
}
