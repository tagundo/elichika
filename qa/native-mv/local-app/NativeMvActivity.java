package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.Application;
import android.content.Context;
import android.content.pm.ApplicationInfo;
import android.content.pm.ActivityInfo;
import android.content.res.Configuration;
import android.content.res.Resources;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Gravity;
import android.view.PixelCopy;
import android.view.SurfaceView;
import android.view.View;
import android.view.ViewGroup;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.util.Arrays;

import dev.elichika.native_mv.UnityMvHost;

/** Local Android test of the original runtime, launched in the Elichika process. */
public final class NativeMvActivity extends Activity {
    private static final String TAG = "ElichikaNativeMV";
    static final long PREVIEW_PROFILE_MAGIC = 0x454c4d5630303031L;
    static final int PREVIEW_PROFILE_SIZE = 52;
    private static final UnityMvHost.Selection SELECTION =
            new UnityMvHost.Selection(UnityMvHost.Region.GL, 12035);

    private static volatile OriginalDriver activeDriver;
    private static volatile Runnable editorTick;
    static native int tickOriginalUnity();
    private static native boolean configureLocalAccount(int id, int authorizationCount, byte[] key, boolean worker);
    private static native boolean configurePrivatePreview(int port, int id, int authorizationCount, byte[] key,
                                                           boolean worker);
    private static native boolean configureCameraClipProof(byte[] clip);
    private static native boolean verifyExceptionRecovery();

    private UnityMvHost host;
    private TextView cover;

    public static void onUnityTick() {
        final OriginalDriver driver = activeDriver;
        if (driver != null) driver.tick();
        else {
            final Runnable editor = editorTick;
            if (editor != null) editor.run();
        }
    }

    static void useEditorTick(Runnable callback) { editorTick = callback; }

    static void removeEditorTick(Runnable callback) {
        if (editorTick == callback) editorTick = null;
    }

    public static String unityContentDescription(Resources resources, int resourceId) {
        return resourceId == 0 ? "3D MV" : resources.getString(resourceId);
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
        final FrameLayout root = new FrameLayout(this);
        final FrameLayout surface = new FrameLayout(this);
        root.addView(surface, new FrameLayout.LayoutParams(-1, -1));
        cover = new TextView(this);
        cover.setBackgroundColor(Color.BLACK);
        cover.setTextColor(Color.WHITE);
        cover.setTextSize(19);
        cover.setGravity(Gravity.CENTER);
        cover.setClickable(true);
        report("Starting the original MV runtime");
        root.addView(cover, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        try {
            System.loadLibrary("elichika_mv_host");
            if (getIntent().getBooleanExtra("verify_unwind", false)) {
                if (!verifyExceptionRecovery()) {
                    Log.e(TAG, "FAILED Native exception recovery check");
                    report("Native exception recovery check failed");
                    return;
                }
                Log.i(TAG, "Native exception recovery passed");
            }
            loadPrivateFixtureAccount(this);
        } catch (IOException error) {
            report("The local MV test account could not be loaded");
            Log.e(TAG, "Invalid private MV test account", error);
            return;
        } catch (LinkageError error) {
            report("Runtime bridge could not be loaded");
            Log.e(TAG, "Original Unity bridge load failed", error);
            return;
        }
        try {
            loadPrivateStockCache(this);
            if (getIntent().getBooleanExtra("verify_edited_timeline", false)) {
                final Path cacheRoot = originalPackRoot(this);
                StockMvFixtureCache.installEditedTimeline(getFilesDir().toPath().resolve("mv-lab-edited-pack"), cacheRoot);
                Log.i(TAG, "Private edited MV timeline pack verified");
            }
            if (getIntent().getBooleanExtra("verify_camera_clip", false)) {
                final Path input = getFilesDir().toPath().resolve("mv-lab-camera-clip.unity");
                if (!Files.isRegularFile(input, LinkOption.NOFOLLOW_LINKS) || Files.size(input) > 256 * 1024 ||
                        !configureCameraClipProof(Files.readAllBytes(input))) {
                    throw new IOException("The temporary camera clip could not be staged");
                }
            }
        } catch (IOException error) {
            report("The private stock MV cache could not be loaded");
            Log.e(TAG, "FAILED Private stock MV cache verification or installation");
            return;
        }
        host = new UnityMvHost(this, surface, new OriginalDriver(surface), this::onHostEvent, 600000);
        host.start(SELECTION, false);
    }

    static void loadPrivateFixtureAccount(Activity activity) throws IOException {
        final Path input = activity.getFilesDir().toPath().resolve("mv-lab-account.bin");
        if (!Files.isRegularFile(input, LinkOption.NOFOLLOW_LINKS)) return;
        final long size = Files.size(input);
        if (size != 40 && size != PREVIEW_PROFILE_SIZE) throw new IOException("Invalid local account input size");
        final byte[] packed = Files.readAllBytes(input);
        try {
            if (packed.length != size) throw new IOException("Local account input changed");
            configurePreviewAccount(packed, isPreviewWorker(activity));
        } finally {
            Arrays.fill(packed, (byte) 0);
        }
    }

    static boolean hasPrivateFixture(Activity activity) {
        return (activity.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0 &&
                Files.isRegularFile(activity.getFilesDir().toPath().resolve("mv-lab-account.bin"),
                        LinkOption.NOFOLLOW_LINKS);
    }

    static boolean isPreviewWorker(Activity activity) {
        return "com.tagundo.elichika.mv.OriginalMvWorkerActivity".equals(activity.getClass().getName()) &&
                (activity.getPackageName() + ":original_mv").equals(Application.getProcessName());
    }

    static void configurePreviewAccount(byte[] packed, boolean worker) throws IOException {
        byte[] key = null;
        try {
            final ByteBuffer inputHeader = ByteBuffer.wrap(packed);
            int port = 0;
            if (packed.length == PREVIEW_PROFILE_SIZE) {
                if (inputHeader.getLong() != PREVIEW_PROFILE_MAGIC) throw new IOException("Unknown preview profile format");
                port = inputHeader.getInt();
                if (port < 1024 || port > 65535) throw new IOException("Invalid preview profile port");
            } else if (packed.length != 40) throw new IOException("Invalid local account input size");
            final int user = inputHeader.getInt(), count = inputHeader.getInt();
            key = Arrays.copyOfRange(packed, inputHeader.position(), packed.length);
            final boolean accepted = user > 0 && count >= 0 && (port == 0
                    ? configureLocalAccount(user, count, key, worker)
                    : configurePrivatePreview(port, user, count, key, worker));
            if (!accepted) {
                throw new IOException("Original account input rejected");
            }
        } finally {
            if (key != null) Arrays.fill(key, (byte) 0);
        }
    }

    static void loadPrivateStockCache(Activity activity) throws IOException {
        final Path privateFiles = activity.getFilesDir().toPath();
        final Path archive = privateFiles.resolve("mv-lab-stock-cache.zip");
        if (!Files.exists(archive, LinkOption.NOFOLLOW_LINKS)) return;
        if (!Files.isRegularFile(privateFiles.resolve("mv-lab-account.bin"), LinkOption.NOFOLLOW_LINKS)) {
            throw new IOException("The stock MV cache requires a private test account");
        }
        final Path root = originalPackRoot(activity);
        final int installed = StockMvFixtureCache.install(archive, root);
        Log.i(TAG, "Private original MV stock cache verified, installed files=" + installed);
    }

    static Path originalPackRoot(Context context) throws IOException {
        Path base = context.getFilesDir().toPath();
        final File external = context.getExternalFilesDir(null);
        if (external != null && Files.isDirectory(external.toPath()) && Files.isWritable(external.toPath())) {
            base = external.toPath();
        }
        // The original Android PathResolver appends /files to the selected Context directory.
        final Path root = base.toRealPath().resolve("files");
        Files.createDirectories(root);
        if (!Files.isDirectory(root, LinkOption.NOFOLLOW_LINKS)) throw new IOException("Invalid original MV cache folder");
        return root;
    }

    private void onHostEvent(UnityMvHost.Event event, String detail) {
        Log.i(TAG, event + " " + detail);
        if (event == UnityMvHost.Event.FIRST_FRAME) cover.setVisibility(View.GONE);
        if (event == UnityMvHost.Event.FAILED) report(detail);
    }

    private void report(String detail) {
        cover.setText(detail);
        cover.setVisibility(View.VISIBLE);
    }

    @Override protected void onResume() {
        super.onResume();
        if (host != null) host.onResume();
    }

    @Override protected void onPause() {
        if (host != null) host.onPause();
        super.onPause();
    }

    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        if (host != null) host.onWindowFocusChanged(focused);
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if (host != null) host.onConfigurationChanged(configuration);
    }

    @Override public void onLowMemory() {
        super.onLowMemory();
        if (host != null) host.onLowMemory();
    }

    @Override protected void onDestroy() {
        if (host != null) host.close();
        super.onDestroy();
    }

    private static final class OriginalDriver implements UnityMvHost.SceneDriver {
        private final Handler main = new Handler(Looper.getMainLooper());
        private final FrameLayout container;
        private UnityMvHost.SceneSignals signals;
        private int[] previous;
        private boolean sceneReported;
        private int lastTickState;

        OriginalDriver(FrameLayout container) { this.container = container; }

        @Override public void prepare(UnityMvHost.Selection selection, UnityMvHost.SceneSignals callbacks) {
            if (!SELECTION.equals(selection)) throw new IllegalArgumentException("Unsupported local MV fixture");
            signals = callbacks;
            activeDriver = this;
        }

        void tick() {
            final int state = tickOriginalUnity();
            if (state == lastTickState) return;
            lastTickState = state;
            if (state == 3) main.post(this::observeScene);
            if (state < 0) signals.failed("The original MV engine rejected startup. Check the Android log.");
        }

        private void observeScene() {
            if (activeDriver != this || sceneReported) return;
            sceneReported = true;
            signals.sceneReady(SELECTION);
            observeSurface();
        }

        private void observeSurface() {
            if (activeDriver != this) return;
            final SurfaceView surface = findSurface(container);
            if (surface == null || surface.getWidth() == 0 || surface.getHeight() == 0 ||
                    !surface.getHolder().getSurface().isValid()) {
                main.postDelayed(this::observeSurface, 125);
                return;
            }
            final int width = surface.getWidth(), height = surface.getHeight();
            final Bitmap image = Bitmap.createBitmap(48, 27, Bitmap.Config.ARGB_8888);
            try {
                PixelCopy.request(surface, image, result -> receiveBuffer(image, result, width, height), main);
            } catch (IllegalArgumentException | IllegalStateException staleSurface) {
                image.recycle();
                main.postDelayed(this::observeSurface, 125);
            }
        }

        private void receiveBuffer(Bitmap image, int result, int width, int height) {
            final int[] next = new int[image.getWidth() * image.getHeight()];
            if (result == PixelCopy.SUCCESS) {
                image.getPixels(next, 0, image.getWidth(), 0, 0, image.getWidth(), image.getHeight());
            }
            image.recycle();
            if (activeDriver != this) return;
            final int[] before = previous;
            previous = next;
            if (result == PixelCopy.SUCCESS && changingFrame(before, next)) {
                // Two different buffers came from the original Unity SurfaceView.
                // The native callback has independently confirmed the MV timeline.
                signals.framePresented(new UnityMvHost.PresentedFrame(SELECTION, 1, width, height));
            } else {
                main.postDelayed(this::observeSurface, 125);
            }
        }

        @Override public void stop() {
            if (activeDriver == this) activeDriver = null;
            main.removeCallbacksAndMessages(null);
        }
    }

    static SurfaceView findSurface(View view) {
        if (view instanceof SurfaceView surface && surface.getHolder().getSurface().isValid()) return surface;
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                final SurfaceView surface = findSurface(group.getChildAt(i));
                if (surface != null) return surface;
            }
        }
        return null;
    }

    static boolean changingFrame(int[] before, int[] next) {
        if (before == null || before.length != next.length) return false;
        int changed = 0, visible = 0, previouslyVisible = 0;
        for (int i = 0; i < next.length; i++) {
            final int a = next[i] & 0xFFFFFF, b = before[i] & 0xFFFFFF;
            if (a != b) changed++;
            if (a != 0) visible++;
            if (b != 0) previouslyVisible++;
        }
        return changed > 16 && visible > 32 && previouslyVisible > 32;
    }

}
