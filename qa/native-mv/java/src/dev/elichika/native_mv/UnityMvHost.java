package dev.elichika.native_mv;

import android.app.Activity;
import android.content.Context;
import android.content.res.Configuration;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Surface;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.FrameLayout;

import com.unity3d.player.UnityPlayer;

import java.lang.ref.WeakReference;
import java.util.Map;
import java.util.Objects;
import java.util.WeakHashMap;

/** Owns one native MV view inside an existing Activity. All host calls run on the UI thread. */
public final class UnityMvHost implements AutoCloseable {
    public enum Region { GL, JP }

    public record Selection(Region region, int liveId) {
        public Selection {
            Objects.requireNonNull(region, "region");
            if (liveId <= 0) throw new IllegalArgumentException("Live ID must be positive");
        }
    }

    public record PresentedFrame(Selection selection, long frameNumber, int width, int height) {
        public PresentedFrame {
            Objects.requireNonNull(selection, "selection");
            if (frameNumber < 0 || width <= 0 || height <= 0) {
                throw new IllegalArgumentException("Invalid presented frame");
            }
        }
    }

    public enum Event {
        PLAYER_CREATED, VIEW_ATTACHED, SURFACE_BOUND, SURFACE_RESTORED,
        SCENE_READY, FIRST_FRAME, FAILED, CLOSED
    }

    public interface Observer {
        void onEvent(Event event, String detail);
    }

    /** Implemented by the licensed Unity Library's original MV scene bootstrap. */
    public interface SceneDriver {
        /** Publish the request and callbacks before construction can start Unity. */
        void prepare(Selection selection, SceneSignals signals);

        /** Cancel/stop this scene using the supplier's engine-safe lifecycle. */
        void stop();
    }

    /** Callbacks may come from the Unity thread and must identify the scene actually loaded. */
    public interface SceneSignals {
        void sceneReady(Selection observed);
        void framePresented(PresentedFrame frame);
        void failed(String reason);
    }

    private static boolean playerClaimed;
    private static final Map<Window, WeakReference<View>> editorWindows = new WeakHashMap<>();
    private static native boolean preserveNativeWindowPolicy();

    public static void preserveEditorWindow(Activity activity) {
        requireMain();
        final Window window = activity.getWindow();
        synchronized (editorWindows) {
            // Keep guarding this specific window while any queued Unity work
            // can reach it, including after the inline view is hidden.
            editorWindows.put(window, new WeakReference<>(window.getDecorView()));
        }
    }

    /** Called only by the original UnityPlayer's pinned full-screen request. */
    @SuppressWarnings("deprecation")
    public static void setUnityWindowFlags(Window window, int flags, int mask) {
        synchronized (editorWindows) {
            if (editorWindows.containsKey(window)) mask &= ~WindowManager.LayoutParams.FLAG_FULLSCREEN;
        }
        if (mask != 0) window.setFlags(flags, mask);
    }

    /** Called only by the original UnityPlayer's pinned decor-view request. */
    @SuppressWarnings("deprecation")
    public static void setUnityDecorVisibility(View decor, int visibility) {
        synchronized (editorWindows) {
            for (WeakReference<View> editorDecor : editorWindows.values()) {
                if (editorDecor.get() == decor) return;
            }
        }
        decor.setSystemUiVisibility(visibility);
    }

    /** Called after loading the pinned engine, before its first initJni. */
    public static void prepareUnityWindowPolicy(Context context) {
        if (!(context instanceof Activity owner)) return;
        synchronized (editorWindows) {
            if (!editorWindows.containsKey(owner.getWindow())) return;
        }
        requireMain();
        if (!preserveNativeWindowPolicy()) {
            Log.w("ElichikaNativeMV", "MV_EDITOR original Unity window policy could not be readied");
        }
    }

    private final Activity activity;
    private final FrameLayout container;
    private final SceneDriver driver;
    private final Observer observer;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final long deadlineMillis;

    private UnityPlayer player;
    private Selection selection;
    private boolean started;
    private boolean terminal;
    private boolean claim;
    private boolean playerConstructionAttempted;
    private boolean driverPrepared;
    private boolean resumed;
    private boolean surfaceOverride;
    private boolean sceneReady;
    private boolean firstFrame;

    private final Runnable timeout = () -> fail("Original MV did not present a frame before the startup deadline");

    public UnityMvHost(Activity activity, FrameLayout container, SceneDriver driver, Observer observer,
                       long startupTimeoutMillis) {
        requireMain();
        this.activity = Objects.requireNonNull(activity, "activity");
        this.container = Objects.requireNonNull(container, "container");
        this.driver = Objects.requireNonNull(driver, "driver");
        this.observer = Objects.requireNonNull(observer, "observer");
        if (startupTimeoutMillis <= 0) throw new IllegalArgumentException("Startup timeout must be positive");
        deadlineMillis = startupTimeoutMillis;
    }

    public void start(Selection request, boolean activityAlreadyResumed) {
        requireMain();
        if (started || terminal) throw new IllegalStateException("MV host is already used");
        selection = Objects.requireNonNull(request, "request");
        started = true;

        if (playerClaimed || activity.isFinishing() || activity.isDestroyed() || container.getChildCount() != 0) {
            fail("A live Activity and an empty MV view with no existing Unity player are required");
            return;
        }

        playerClaimed = true;
        claim = true;
        try {
            driverPrepared = true;
            driver.prepare(selection, new SceneSignals() {
                @Override public void sceneReady(Selection observed) {
                    main.post(() -> acceptScene(observed));
                }
                @Override public void framePresented(PresentedFrame frame) {
                    main.post(() -> acceptFrame(frame));
                }
                @Override public void failed(String reason) {
                    main.post(() -> fail(reason == null ? "Original MV startup failed" : reason));
                }
            });
            playerConstructionAttempted = true;
            player = new UnityPlayer(activity);
            emit(Event.PLAYER_CREATED, "UnityPlayer constructed");
            container.addView(player, new FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
            emit(Event.VIEW_ATTACHED, "Unity view attached to the existing Activity");
            main.postDelayed(timeout, deadlineMillis);
            if (activityAlreadyResumed) onResume();
        } catch (RuntimeException | LinkageError error) {
            final StringBuilder detail = new StringBuilder("Unity initialization failed (")
                    .append(error.getClass().getSimpleName()).append(')');
            if (error.getMessage() != null) detail.append(' ').append(error.getMessage());
            final StackTraceElement[] frames = error.getStackTrace();
            for (int i = 0; i < Math.min(frames.length, 5); i++) detail.append("\n  at ").append(frames[i]);
            fail(detail.toString());
        }
    }

    public void onResume() {
        requireMain();
        if (terminal || player == null || resumed) return;
        resumed = true;
        forward(() -> player.resume(), "resume");
    }

    public void onPause() {
        requireMain();
        if (terminal || player == null || !resumed) return;
        resumed = false;
        forward(() -> player.pause(), "pause");
    }

    public void onWindowFocusChanged(boolean focused) {
        requireMain();
        forward(() -> player.windowFocusChanged(focused), "change window focus");
    }

    public void onConfigurationChanged(Configuration configuration) {
        requireMain();
        Objects.requireNonNull(configuration, "configuration");
        forward(() -> player.configurationChanged(configuration), "change configuration");
    }

    public void onLowMemory() {
        requireMain();
        forward(() -> player.lowMemory(), "notify low memory");
    }

    /** Pass null when the caller's Surface is destroyed to restore Unity's own display. */
    public boolean setOutputSurface(Surface surface) {
        requireMain();
        if (terminal || player == null || (surface != null && !surface.isValid())) return false;
        if (surface == null && !surfaceOverride) return true;
        try {
            if (!player.displayChanged(0, surface)) return false;
            surfaceOverride = surface != null;
            emit(surfaceOverride ? Event.SURFACE_BOUND : Event.SURFACE_RESTORED,
                    "Unity accepted the output target");
            return true;
        } catch (RuntimeException | LinkageError error) {
            fail("Unity output target could not be changed (" + error.getClass().getSimpleName() + ")");
            return false;
        }
    }

    private void acceptScene(Selection observed) {
        if (terminal) return;
        if (!selection.equals(observed) || player == null) {
            fail("Original MV reported a scene that did not match the request");
            return;
        }
        if (sceneReady) return;
        sceneReady = true;
        emit(Event.SCENE_READY, observed.region() + " live " + observed.liveId());
    }

    private void acceptFrame(PresentedFrame frame) {
        if (terminal) return;
        if (!sceneReady || frame == null || !selection.equals(frame.selection())) {
            fail("First presented frame could not be tied to the requested scene");
            return;
        }
        if (firstFrame) return;
        firstFrame = true;
        main.removeCallbacks(timeout);
        emit(Event.FIRST_FRAME, frame.width() + "x" + frame.height() + " frame " + frame.frameNumber());
    }

    private void forward(Runnable action, String description) {
        if (terminal || player == null) return;
        try {
            action.run();
        } catch (RuntimeException | LinkageError error) {
            fail("Unity could not " + description + " (" + error.getClass().getSimpleName() + ")");
        }
    }

    private void fail(String reason) {
        if (!terminal) finish(Event.FAILED, reason);
    }

    @Override public void close() {
        requireMain();
        if (!terminal) finish(Event.CLOSED, "MV view closed");
    }

    private void finish(Event event, String detail) {
        terminal = true;
        main.removeCallbacks(timeout);
        try {
            if (player != null && resumed) player.pause();
        } catch (RuntimeException | LinkageError error) {
            detail += " (pause failed)";
        }
        try {
            if (player != null && surfaceOverride && !player.displayChanged(0, null)) {
                detail += " (output reset rejected)";
            }
        } catch (RuntimeException | LinkageError error) {
            detail += " (output reset failed)";
        }
        try {
            if (driverPrepared) driver.stop();
        } catch (RuntimeException | LinkageError error) {
            detail += " (scene cleanup failed)";
        }
        try {
            if (player != null) container.removeView(player);
        } finally {
            player = null;
            if (claim && !playerConstructionAttempted) playerClaimed = false;
        }
        // Older UnityPlayer.destroy/quit paths may terminate the app process.
        // The claim stays acquired once native player construction has been attempted.
        emit(event, detail);
    }

    private void emit(Event event, String detail) {
        main.post(() -> observer.onEvent(event, detail));
    }

    private static void requireMain() {
        if (Looper.myLooper() != Looper.getMainLooper()) {
            throw new IllegalStateException("Unity MV host requires the Android main thread");
        }
    }
}
