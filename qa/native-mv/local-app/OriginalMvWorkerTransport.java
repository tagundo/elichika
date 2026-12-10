package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.ActivityOptions;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Rect;
import android.graphics.drawable.ColorDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.os.RemoteException;
import android.util.Log;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.PixelCopy;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.webkit.WebView;
import android.widget.FrameLayout;

import java.io.IOException;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;
import java.util.function.IntConsumer;

import static com.tagundo.elichika.mv.OriginalMvWorkerMessages.*;

/** Hosts Unity's external output in MainActivity after the private Activity bootstraps the player. */
final class OriginalMvWorkerTransport implements OriginalMvEditorTransport, SurfaceHolder.Callback {
    private static final int PROOF_WIDTH = 48, PROOF_HEIGHT = 27;
    private static final String PACK_PREPARER = "com.tagundo.elichika.NativeMvPackPreparation";
    private final Activity activity;
    private final FrameLayout parent;
    private final WebView editor;
    private final int editorBackground;
    private final SurfaceView output;
    private final OriginalMvEditorSession.Observer observer;
    private final Runnable unexpectedExit;
    private final String stockCatalogToken;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger incoming = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private final Runnable closeTimeout = () -> completeClose(0);
    private final Runnable startTimeout = () -> fail("worker startup timed out");
    private final Runnable sampleOutput = this::sampleOutput;
    private final AtomicBoolean preparationCancelled = new AtomicBoolean();
    private final Rect viewport = new Rect();
    private final int[] editorPosition = new int[2];
    private Messenger worker;
    private IBinder.DeathRecipient workerDeath;
    private String token;
    private String lineup;
    private int[] target;
    private int qualityMode;
    private int workerPid, frameWidth, frameHeight;
    private int outputGeneration, sentOutputGeneration = -1, attachedOutputGeneration = -1;
    private int raisedOutputGeneration = -1;
    private int[] previousOutput;
    private boolean resumed, closed, failed, presented, playerResumed;
    private boolean editorResumed;
    private boolean preparingPacks, packsReady, packsReported;
    private boolean stockCatalogReady, stockCleanupScheduled;
    private Rect sentViewport;
    private OriginalMvEditorSession.Snapshot snapshot;
    private OriginalMvEditorSession.CameraSnapshot cameraSnapshot;
    private IntConsumer closeCompletion;

    static boolean isConfigured(Activity activity) {
        try {
            final ActivityInfo worker = activity.getPackageManager().getActivityInfo(
                    new ComponentName(activity, OriginalMvWorkerActivity.class), 0);
            return worker.enabled && !worker.exported &&
                    (activity.getPackageName() + ":original_mv").equals(worker.processName);
        } catch (PackageManager.NameNotFoundException unavailable) {
            return false;
        }
    }

    private static Method stockPreparer(Class<?> type) throws NoSuchMethodException {
        return type.getMethod("prepareStock", Context.class, int.class, int.class, int.class, int.class,
                String.class, String.class, Runnable.class, BooleanSupplier.class);
    }

    static boolean supportsStockCatalog(Activity activity) {
        if (NativeMvActivity.hasPrivateFixture(activity)) return false;
        try {
            final Class<?> type = Class.forName(PACK_PREPARER, false, activity.getClassLoader());
            stockPreparer(type);
            type.getMethod("releaseStockCatalog", Context.class, String.class);
            return true;
        } catch (ReflectiveOperationException | LinkageError unavailable) {
            return false;
        }
    }

    OriginalMvWorkerTransport(Activity activity, FrameLayout parent, WebView editor, OriginalMvEditorSession.Observer observer,
                              Runnable unexpectedExit, boolean stockCatalog) {
        this.activity = activity;
        this.parent = parent;
        this.editor = editor;
        editorBackground = editor.getBackground() instanceof ColorDrawable color ? color.getColor() : Color.WHITE;
        editor.setBackgroundColor(Color.TRANSPARENT);
        this.observer = observer;
        this.unexpectedExit = unexpectedExit;
        stockCatalogToken = stockCatalog ? UUID.randomUUID().toString().replace("-", "") : null;
        packsReady = stockCatalogToken == null && NativeMvActivity.hasPrivateFixture(activity);
        output = new SurfaceView(activity) {
            @Override public boolean dispatchTouchEvent(MotionEvent event) { return false; }
        };
        output.setVisibility(View.INVISIBLE);
        output.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        output.getHolder().addCallback(this);
    }

    @Override public void prepare(int live, int difficulty, int stage, int asset, int deckType, int qualityMode,
                                  boolean resumed, String lineup) {
        target = new int[]{live, difficulty, stage, asset, deckType};
        this.qualityMode = qualityMode;
        this.resumed = resumed;
        this.lineup = lineup;
    }

    boolean keepsEditorVisible() {
        return token != null && !closed && !failed && parent.isShown() &&
                parent.getWindowVisibility() == View.VISIBLE && !activity.isFinishing();
    }

    boolean workerOwnsStartup() {
        return token != null && !editorResumed && !closed && !failed;
    }

    void editorResumed() {
        if (raisedOutputGeneration >= 0) editorResumed = true;
    }

    @Override public void place(int x, int y, int width, int height) {
        if (closed || failed || width < 2 || height < 2) return;
        final FrameLayout.LayoutParams shape = output.getParent() == null
                ? new FrameLayout.LayoutParams(width, height, Gravity.TOP | Gravity.LEFT)
                : (FrameLayout.LayoutParams) output.getLayoutParams();
        if (output.getParent() == null) {
            shape.leftMargin = x;
            shape.topMargin = y;
            // An ordinary SurfaceView composites below the window. Have it
            // clear its rectangle before the WebView paints the editor over it.
            parent.addView(output, parent.indexOfChild(editor), shape);
        } else if (shape.width != width || shape.height != height || shape.leftMargin != x || shape.topMargin != y) {
            shape.width = width;
            shape.height = height;
            shape.leftMargin = x;
            shape.topMargin = y;
            output.setLayoutParams(shape);
        }
        output.setVisibility(View.VISIBLE);
        parent.getLocationOnScreen(editorPosition);
        final int left = editorPosition[0] + x, top = editorPosition[1] + y;
        viewport.set(left, top, left + width, top + height);
        if (resumed && closeCompletion == null) {
            if (token == null) launch();
            updateWorker();
        }
    }

    @Override public void hide() {
        output.setVisibility(View.INVISIBLE);
        if (workerOwnsStartup()) return;
        viewport.setEmpty();
        updateViewport();
    }

    @Override public void surfaceCreated(SurfaceHolder holder) { }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
        outputGeneration++;
        shareOutput();
    }

    @Override public void surfaceDestroyed(SurfaceHolder holder) {
        outputGeneration++;
        attachedOutputGeneration = -1;
        previousOutput = null;
        if (sentOutputGeneration < 0 || worker == null || closed) return;
        sentOutputGeneration = -1;
        send(worker, token, OUTPUT_SURFACE, null, null);
    }

    private void shareOutput() {
        if (worker == null || frameWidth < 2 || frameHeight < 2 || viewport.isEmpty() ||
                closeCompletion != null || outputGeneration == sentOutputGeneration) return;
        final Surface surface = output.getHolder().getSurface();
        if (!output.isShown() || !surface.isValid()) return;
        final Bundle data = new Bundle();
        data.putParcelable("surface", surface);
        data.putInt("generation", outputGeneration);
        if (send(worker, token, OUTPUT_SURFACE, data, null)) sentOutputGeneration = outputGeneration;
    }

    private void outputAttached(int generation) {
        if (closed || failed || closeCompletion != null || viewport.isEmpty() ||
                generation != outputGeneration || generation != sentOutputGeneration) return;
        attachedOutputGeneration = generation;
        previousOutput = null;
        main.removeCallbacks(sampleOutput);
        if (!presented) main.post(sampleOutput);
    }

    @SuppressWarnings("deprecation")
    private void raiseEditor() {
        if (editorResumed || outputGeneration == raisedOutputGeneration) return;
        raisedOutputGeneration = outputGeneration;
        final Intent intent = new Intent(activity, activity.getClass())
                .addFlags(Intent.FLAG_ACTIVITY_REORDER_TO_FRONT | Intent.FLAG_ACTIVITY_NO_ANIMATION);
        try {
            activity.startActivity(intent, ActivityOptions.makeCustomAnimation(activity, 0, 0).toBundle());
            Log.i(TAG, "MV_EDITOR OWNER_WINDOW_REORDERED hostPid=" + Process.myPid() + " task=" + activity.getTaskId());
        } catch (IllegalArgumentException | IllegalStateException | SecurityException unavailable) {
            fail("the existing editor could not return above the Unity bootstrap Activity");
        }
    }

    private void sampleOutput() {
        if (closed || failed || presented || closeCompletion != null) return;
        if (attachedOutputGeneration != outputGeneration || !output.isShown() || output.getWindowVisibility() != View.VISIBLE ||
                !output.getHolder().getSurface().isValid()) {
            main.postDelayed(sampleOutput, 125);
            return;
        }
        raiseEditor();
        if (failed) return;
        if (!activity.hasWindowFocus() || !editorResumed) {
            main.postDelayed(sampleOutput, 125);
            return;
        }
        final int generation = outputGeneration;
        final Bitmap bitmap = Bitmap.createBitmap(PROOF_WIDTH, PROOF_HEIGHT, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(output, bitmap, result -> consumeOutput(bitmap, result, generation), main);
        } catch (IllegalArgumentException | IllegalStateException unavailable) {
            bitmap.recycle();
            main.postDelayed(sampleOutput, 125);
        }
    }

    private void consumeOutput(Bitmap bitmap, int result, int generation) {
        final int[] pixels = new int[PROOF_WIDTH * PROOF_HEIGHT];
        if (result == PixelCopy.SUCCESS) bitmap.getPixels(pixels, 0, PROOF_WIDTH, 0, 0, PROOF_WIDTH, PROOF_HEIGHT);
        bitmap.recycle();
        if (closed || failed || presented || closeCompletion != null) return;
        if (result == PixelCopy.SUCCESS && generation == outputGeneration && output.isShown() && activity.hasWindowFocus()) {
            final int[] previous = previousOutput;
            previousOutput = pixels;
            if (previous != null && NativeMvActivity.changingFrame(previous, pixels)) {
                Log.i(TAG, "MV_EDITOR OWNER_SURFACE_FRAME hostPid=" + Process.myPid() + " workerPid=" + workerPid);
                publishFrame();
                return;
            }
        }
        main.postDelayed(sampleOutput, 125);
    }

    @SuppressWarnings("deprecation")
    private void launch() {
        if (target == null || token != null || closed || failed || !resumed || viewport.isEmpty() ||
                closeCompletion != null || activity.isFinishing() || activity.isDestroyed()) return;
        if (!packsReady && !preparingPacks) preparePacks();
        if (stockCatalogToken != null && !stockCatalogReady) return;
        token = UUID.randomUUID().toString();
        final Bundle inputs = new Bundle();
        inputs.putString(SESSION, token);
        inputs.putBinder(OWNER, incoming.getBinder());
        inputs.putInt(DISPLAY, activity.getWindowManager().getDefaultDisplay().getDisplayId());
        inputs.putInt(TASK, activity.getTaskId());
        inputs.putIntArray(TARGET, target);
        if (lineup != null) inputs.putString(LINEUP, lineup);
        if (qualityMode != 0) inputs.putInt(QUALITY_MODE, qualityMode);
        if (stockCatalogToken != null) inputs.putString(STOCK_CATALOG_TOKEN, stockCatalogToken);
        final Intent intent = new Intent(activity, OriginalMvWorkerActivity.class).putExtras(inputs)
                .addFlags(Intent.FLAG_ACTIVITY_NO_ANIMATION);
        try {
            final ActivityOptions options = ActivityOptions.makeCustomAnimation(activity, 0, 0);
            activity.startActivity(intent, options.toBundle());
            main.postDelayed(startTimeout, 600_000);
            Log.i(TAG, "MV_EDITOR WORKER_WINDOW_STARTED hostPid=" + Process.myPid() + " task=" + activity.getTaskId());
        } catch (IllegalArgumentException | IllegalStateException | SecurityException unavailable) {
            fail("worker launch rejected: " + unavailable.getClass().getSimpleName());
        }
    }

    private void preparePacks() {
        preparingPacks = true;
        final Context context = activity.getApplicationContext();
        final int live = target[0], stage = target[2], asset = target[3], deckType = target[4];
        final BooleanSupplier cancelled = preparationCancelled::get;
        Log.i(TAG, "MV_EDITOR native preview pack preparation started");
        new Thread(() -> {
            try {
                if (cancelled.getAsBoolean()) return;
                final String cache = NativeMvActivity.originalPackRoot(context).toString();
                // This QA bridge is compiled separately from the APK that supplies Chaquopy.
                final Class<?> preparer = Class.forName(PACK_PREPARER);
                final Object result;
                if (stockCatalogToken == null) {
                    if (lineup == null) {
                        result = preparer.getMethod("prepare", Context.class, int.class, int.class, int.class,
                                        int.class, String.class, BooleanSupplier.class)
                                .invoke(null, context, live, asset, stage, deckType, cache, cancelled);
                    } else {
                        result = preparer.getMethod("prepareLineup", Context.class, int.class, int.class, int.class,
                                        int.class, String.class, String.class, BooleanSupplier.class)
                                .invoke(null, context, live, asset, stage, deckType, cache, lineup, cancelled);
                    }
                } else {
                    final Runnable catalogReady = () -> main.post(() -> {
                        if (closed || failed || cancelled.getAsBoolean()) return;
                        stockCatalogReady = true;
                        Log.i(TAG, "MV_EDITOR stock preview catalog prepared asset=" + asset + " stage=" + stage);
                        launch();
                    });
                    if (lineup == null) {
                        result = stockPreparer(preparer)
                                .invoke(null, context, live, asset, stage, deckType, cache, stockCatalogToken, catalogReady, cancelled);
                    } else {
                        result = preparer.getMethod("prepareStockLineup", Context.class, int.class, int.class,
                                        int.class, int.class, String.class, String.class, Runnable.class,
                                        String.class, BooleanSupplier.class)
                                .invoke(null, context, live, asset, stage, deckType, cache, stockCatalogToken,
                                        catalogReady, lineup, cancelled);
                    }
                }
                if (!(result instanceof Integer count) || count <= 0) throw new IOException("Empty Unity pack plan");
                main.post(() -> {
                    if (closed || cancelled.getAsBoolean()) return;
                    packsReady = true;
                    Log.i(TAG, "MV_EDITOR native preview packs prepared count=" + count);
                    reportPacksReady();
                });
            } catch (ReflectiveOperationException | IOException | RuntimeException | LinkageError failure) {
                final Throwable cause = failure instanceof InvocationTargetException invocation && invocation.getCause() != null
                        ? invocation.getCause() : failure;
                main.post(() -> {
                    if (closed || cancelled.getAsBoolean()) return;
                    fail("native preview pack preparation failed (" + cause.getClass().getSimpleName() + ")");
                });
            }
        }, "Original MV pack preparation").start();
    }

    private void retireStockCatalog() {
        if (stockCatalogToken == null || stockCleanupScheduled) return;
        stockCleanupScheduled = true;
        final Context context = activity.getApplicationContext();
        new Thread(() -> {
            try {
                final Method release = Class.forName(PACK_PREPARER).getMethod("releaseStockCatalog", Context.class, String.class);
                for (int attempt = 0; attempt < 20; attempt++) {
                    if (Boolean.TRUE.equals(release.invoke(null, context, stockCatalogToken))) return;
                    Thread.sleep(500);
                }
            } catch (InterruptedException stopped) {
                Thread.currentThread().interrupt();
            } catch (ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
                // Future stock opens prune generations left by a failed worker.
            }
        }, "Original MV stock catalog cleanup").start();
    }

    private void reportPacksReady() {
        if (!packsReady || packsReported || worker == null || closed || failed || closeCompletion != null) return;
        if (send(worker, token, PACKS_READY, null, null)) {
            packsReported = true;
            main.removeCallbacks(startTimeout);
            main.postDelayed(startTimeout, 600_000);
        }
    }

    private void updateWorker() {
        if (worker == null || !resumed || viewport.isEmpty() || closeCompletion != null) return;
        updateViewport();
        if (!playerResumed) playerResumed = send(worker, token, RESUME, null, null);
        shareOutput();
    }

    private void updateViewport() {
        if (worker == null || viewport.equals(sentViewport) || closeCompletion != null) return;
        final Bundle data = new Bundle();
        data.putIntArray("bounds", new int[]{viewport.left, viewport.top, viewport.right, viewport.bottom});
        if (send(worker, token, VIEWPORT, data, null)) sentViewport = new Rect(viewport);
    }

    private boolean receive(Message message) {
        if (!isOwner(message, token) || closed) return true;
        final Bundle data = message.getData();
        switch (message.what) {
            case CONNECTED -> connect(message.replyTo, data.getInt("pid"));
            case SNAPSHOT -> {
                snapshot = readSnapshot(data);
                cameraSnapshot = readCameraSnapshot(data);
            }
            case FRAME -> {
                snapshot = readSnapshot(data);
                frameWidth = data.getInt("width");
                frameHeight = data.getInt("height");
                shareOutput();
            }
            case OUTPUT_ATTACHED -> outputAttached(data.getInt("generation", -1));
            case FAILED -> fail("Unity could not render in its private worker window");
            case SUSPENDED -> Log.i(TAG, "MV_EDITOR WORKER_SUSPENDED workerPid=" + workerPid);
            default -> { }
        }
        return true;
    }

    private void publishFrame() {
        if (presented || frameWidth < 2 || frameHeight < 2 || viewport.isEmpty() || closeCompletion != null) return;
        presented = true;
        main.removeCallbacks(startTimeout);
        Log.i(TAG, "MV_EDITOR WORKER_FIRST_FRAME hostPid=" + Process.myPid() + " workerPid=" + workerPid +
                " " + output.getWidth() + "x" + output.getHeight());
        observer.stateChanged(true, false);
    }

    private void connect(Messenger remote, int pid) {
        if (remote == null || pid <= 0 || pid == Process.myPid() || worker != null) return;
        worker = remote;
        workerPid = pid;
        final IBinder.DeathRecipient died = () -> main.post(() -> { if (worker == remote) workerExited(); });
        try {
            remote.getBinder().linkToDeath(died, 0);
            workerDeath = died;
        } catch (RemoteException gone) {
            workerExited();
            return;
        }
        Log.i(TAG, "MV_EDITOR WORKER_CONNECTED hostPid=" + Process.myPid() + " workerPid=" + pid);
        if (failed) send(worker, token, FINISH, null, null);
        else if (closeCompletion != null) send(worker, token, SUSPEND, null, null);
        else {
            // Once IPC is connected the pack downloader owns its own deadline.
            main.removeCallbacks(startTimeout);
            reportPacksReady();
            updateWorker();
        }
    }

    @Override public boolean ready() { return presented && snapshot != null && snapshot.ready(); }

    boolean retired() { return token == null; }

    @Override public OriginalMvEditorSession.Snapshot snapshot() { return ready() ? snapshot : null; }

    @Override public boolean command(int command, long id, double seconds) {
        final Bundle data = new Bundle();
        data.putInt("action", command);
        data.putLong("request", id);
        data.putDouble("time", seconds);
        return ready() && send(worker, token, COMMAND, data, null);
    }

    @Override public boolean previewEdits(long id, OriginalMvEditorSession.TimelineEdit[] edits) {
        return ready() && edits.length <= EDIT_LIMIT && send(worker, token, EDITS, edits(id, edits), null);
    }

    @Override public OriginalMvEditorSession.CameraSnapshot cameraSnapshot() { return ready() ? cameraSnapshot : null; }

    @Override public boolean camera(long id, float[] pose) {
        if (cameraSnapshot() == null) return false;
        final Bundle data = new Bundle();
        data.putLong("request", id);
        data.putFloatArray("pose", pose);
        return send(worker, token, CAMERA, data, null);
    }

    @Override public void resume() {
        resumed = true;
        updateWorker();
    }

    @Override public void pause() {
        resumed = false;
        if (playerResumed && closeCompletion == null) send(worker, token, PAUSE, null, null);
        playerResumed = false;
    }

    @Override public void suspendForClose(IntConsumer completion) {
        resumed = false;
        preparationCancelled.set(true);
        closeCompletion = completion;
        if (token == null) { retireStockCatalog(); completeClose(1); return; }
        if (worker != null) send(worker, token, SUSPEND, null, null);
        main.postDelayed(closeTimeout, 5000);
    }

    private void completeClose(int result) {
        if (closeCompletion == null) return;
        final IntConsumer completion = closeCompletion;
        closeCompletion = null;
        main.removeCallbacks(closeTimeout);
        viewport.setEmpty();
        output.setVisibility(View.INVISIBLE);
        Log.i(TAG, "MV_EDITOR WORKER_WINDOW_HIDDEN hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        completion.accept(result);
    }

    private void fail(String reason) {
        if (failed || closed) return;
        failed = true;
        preparationCancelled.set(true);
        retireStockCatalog();
        Log.e(TAG, "MV_EDITOR private Unity worker failed: " + reason);
        output.setVisibility(View.INVISIBLE);
        if (worker != null) send(worker, token, FINISH, null, null);
        observer.stateChanged(false, true);
        if (worker == null) {
            // A late Activity that never attached to the editor has its own
            // startup watchdog. Release the failed transport so Open can retry.
            token = null;
            unexpectedExit.run();
        }
    }

    private void workerExited() {
        if (stockCatalogToken != null) preparationCancelled.set(true);
        retireStockCatalog();
        if (worker != null && workerDeath != null) worker.getBinder().unlinkToDeath(workerDeath, 0);
        worker = null;
        workerDeath = null;
        token = null;
        sentViewport = null;
        playerResumed = presented = false;
        frameWidth = frameHeight = 0;
        snapshot = null;
        cameraSnapshot = null;
        main.removeCallbacks(startTimeout);
        main.removeCallbacks(sampleOutput);
        output.setVisibility(View.INVISIBLE);
        Log.i(TAG, "MV_EDITOR WORKER_EXIT hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        if (closeCompletion != null) completeClose(1);
        else if (!closed) unexpectedExit.run();
    }

    @Override public void setConfiguration(Configuration configuration) { }

    @Override public void onLowMemory() { }

    @Override public void close() {
        if (closed) return;
        closed = true;
        preparationCancelled.set(true);
        retireStockCatalog();
        main.removeCallbacksAndMessages(null);
        closeCompletion = null;
        output.getHolder().removeCallback(this);
        if (output.getParent() == parent) parent.removeView(output);
        editor.setBackgroundColor(editorBackground);
        send(worker, token, FINISH, null, null);
    }
}
