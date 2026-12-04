package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.ActivityOptions;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Bitmap;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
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
import android.widget.FrameLayout;

import java.util.UUID;
import java.util.function.IntConsumer;

import static com.tagundo.elichika.mv.OriginalMvWorkerMessages.*;

/** The editor owns only the display output and native command channel. */
final class OriginalMvWorkerTransport implements OriginalMvEditorTransport, SurfaceHolder.Callback {
    private static final int FRAME_WIDTH = 48, FRAME_HEIGHT = 27;
    private final Activity activity;
    private final FrameLayout parent;
    private final SurfaceView output;
    private final OriginalMvEditorSession.Observer observer;
    private final Runnable unexpectedExit;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger incoming = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private final Runnable closeTimeout = () -> completeClose(0);
    private final Runnable startTimeout = () -> fail("private display startup timed out");
    private final Runnable observeFrame = this::observeFrame;
    private final Runnable releaseDisplay = this::releaseDisplay;
    private VirtualDisplay display;
    private Surface displayedSurface;
    private Messenger worker;
    private IBinder.DeathRecipient workerDeath;
    private String token;
    private int[] target;
    private int width, height, workerPid;
    private boolean resumed, shown, closed, failed, workerFrame, presented, playerResumed;
    private int[] previous;
    private OriginalMvEditorSession.Snapshot snapshot;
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

    OriginalMvWorkerTransport(Activity activity, FrameLayout parent, OriginalMvEditorSession.Observer observer,
                              Runnable unexpectedExit) {
        this.activity = activity;
        this.parent = parent;
        this.observer = observer;
        this.unexpectedExit = unexpectedExit;
        output = new SurfaceView(activity) {
            @Override public boolean dispatchTouchEvent(MotionEvent event) { return false; }
        };
        output.setVisibility(View.INVISIBLE);
        output.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        output.getHolder().addCallback(this);
    }

    @Override public void prepare(int live, int difficulty, int stage, int asset, boolean resumed) {
        target = new int[]{live, difficulty, stage, asset};
        this.resumed = resumed;
    }

    @Override public void place(int x, int y, int width, int height) {
        if (closed || failed || width < 2 || height < 2) return;
        if (output.getParent() == null) {
            final FrameLayout.LayoutParams shape = new FrameLayout.LayoutParams(width, height, Gravity.TOP | Gravity.LEFT);
            shape.leftMargin = x;
            shape.topMargin = y;
            parent.addView(output, shape);
        } else {
            final FrameLayout.LayoutParams shape = (FrameLayout.LayoutParams) output.getLayoutParams();
            if (shape.width != width || shape.height != height || shape.leftMargin != x || shape.topMargin != y) {
                shape.width = width;
                shape.height = height;
                shape.leftMargin = x;
                shape.topMargin = y;
                output.setLayoutParams(shape);
            }
        }
        shown = true;
        output.setTranslationX(0);
        output.setVisibility(View.VISIBLE);
        output.bringToFront();
        attachOutput();
    }

    @Override public void hide() {
        shown = false;
        previous = null;
        if (output.getParent() == parent) {
            final FrameLayout.LayoutParams shape = (FrameLayout.LayoutParams) output.getLayoutParams();
            output.setTranslationX(-(Math.max(output.getRight(), shape.leftMargin + shape.width) + 1f));
        }
    }

    @Override public void surfaceCreated(SurfaceHolder holder) { }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {
        if (closed || failed || width < 2 || height < 2) return;
        try {
            if (display != null && (this.width != width || this.height != height)) {
                display.resize(width, height, density());
            }
        } catch (IllegalArgumentException | IllegalStateException unavailable) {
            fail("private display resize rejected: " + unavailable.getClass().getSimpleName());
            return;
        }
        this.width = width;
        this.height = height;
        attachOutput();
    }

    @Override public void surfaceDestroyed(SurfaceHolder holder) {
        width = height = 0;
        detachOutput();
    }

    private int density() { return activity.getResources().getDisplayMetrics().densityDpi; }

    private void attachOutput() {
        if (!resumed || !shown || closed || failed || target == null || width < 2 || height < 2 ||
                closeCompletion != null || !output.isShown()) return;
        final Surface surface = output.getHolder().getSurface();
        if (surface == null || !surface.isValid()) return;
        try {
            if (display == null) launch(surface);
            else if (displayedSurface != surface) {
                display.setSurface(surface);
                displayedSurface = surface;
            }
            startWorker();
        } catch (IllegalArgumentException | IllegalStateException | SecurityException unavailable) {
            fail("private display rejected: " + unavailable.getClass().getSimpleName());
        }
    }

    private void launch(Surface surface) {
        final DisplayManager manager = activity.getSystemService(DisplayManager.class);
        if (manager == null) { fail("display service unavailable"); return; }
        display = manager.createVirtualDisplay("Elichika Original MV", width, height, density(), surface,
                DisplayManager.VIRTUAL_DISPLAY_FLAG_OWN_CONTENT_ONLY | DisplayManager.VIRTUAL_DISPLAY_FLAG_PRESENTATION);
        if (display == null) { fail("private display unavailable"); return; }
        displayedSurface = surface;
        token = UUID.randomUUID().toString();
        final int id = display.getDisplay().getDisplayId();
        final Bundle inputs = new Bundle();
        inputs.putString(SESSION, token);
        inputs.putBinder(OWNER, incoming.getBinder());
        inputs.putInt(DISPLAY, id);
        inputs.putIntArray(TARGET, target);
        final Intent intent = new Intent(activity, OriginalMvWorkerActivity.class).putExtras(inputs)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_MULTIPLE_TASK |
                        Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS);
        final ActivityManager activities = activity.getSystemService(ActivityManager.class);
        if (activities == null || !activities.isActivityStartAllowedOnDisplay(activity, id, intent)) {
            fail("worker is unavailable on this private display");
            return;
        }
        final ActivityOptions options = ActivityOptions.makeBasic().setLaunchDisplayId(id);
        Log.i(TAG, "MV_EDITOR PRIVATE_DISPLAY id=" + id + " hostPid=" + Process.myPid() + " " + width + "x" + height);
        activity.startActivity(intent, options.toBundle());
        main.postDelayed(startTimeout, 600_000);
    }

    private void startWorker() {
        if (worker != null && !playerResumed && resumed && displayedSurface != null && shown && closeCompletion == null) {
            playerResumed = send(worker, token, RESUME, null, null);
        }
        if (workerFrame && !presented) main.post(observeFrame);
    }

    private boolean receive(Message message) {
        if (!isOwner(message, token)) return true;
        if (closed && message.what != FINISHED && message.what != CONNECTED) return true;
        final Bundle data = message.getData();
        switch (message.what) {
            case CONNECTED -> connect(message.replyTo, data.getInt("pid"));
            case SNAPSHOT -> snapshot = readSnapshot(data);
            case FRAME -> {
                snapshot = readSnapshot(data);
                workerFrame = true;
                observeFrame();
            }
            case FAILED -> fail("Unity could not render on the private display");
            case SUSPENDED -> completeClose(1);
            case FINISHED -> workerExited();
            default -> { }
        }
        return true;
    }

    private void connect(Messenger remote, int pid) {
        if (remote == null || pid <= 0 || pid == Process.myPid() || worker != null) return;
        if (closed || failed) { send(remote, token, FINISH, null, null); return; }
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
        startWorker();
    }

    private void observeFrame() {
        if (closed || failed || presented || !shown || !workerFrame || displayedSurface == null || !output.isShown()) return;
        main.removeCallbacks(observeFrame);
        final Bitmap frame = Bitmap.createBitmap(FRAME_WIDTH, FRAME_HEIGHT, Bitmap.Config.ARGB_8888);
        try {
            PixelCopy.request(output, frame, result -> receiveFrame(frame, result), main);
        } catch (IllegalArgumentException | IllegalStateException unavailable) {
            frame.recycle();
            main.postDelayed(observeFrame, 125);
        }
    }

    private void receiveFrame(Bitmap bitmap, int result) {
        final int[] pixels = new int[FRAME_WIDTH * FRAME_HEIGHT];
        if (result == PixelCopy.SUCCESS) bitmap.getPixels(pixels, 0, FRAME_WIDTH, 0, 0, FRAME_WIDTH, FRAME_HEIGHT);
        bitmap.recycle();
        if (closed || failed || presented || !shown || displayedSurface == null || !output.isShown()) return;
        if (result == PixelCopy.SUCCESS && NativeMvActivity.changingFrame(previous, pixels)) {
            presented = true;
            previous = null;
            main.removeCallbacks(startTimeout);
            Log.i(TAG, "MV_EDITOR VIRTUAL_FIRST_FRAME hostPid=" + Process.myPid() + " workerPid=" + workerPid +
                    " " + width + "x" + height);
            observer.stateChanged(true, false);
        } else {
            previous = pixels;
            main.postDelayed(observeFrame, 125);
        }
    }

    @Override public boolean ready() { return presented && snapshot != null && snapshot.ready(); }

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

    @Override public void resume() {
        resumed = true;
        attachOutput();
    }

    @Override public void pause() {
        resumed = false;
        if (playerResumed) send(worker, token, PAUSE, null, null);
        playerResumed = false;
    }

    @Override public void suspendForClose(IntConsumer completion) {
        resumed = false;
        closeCompletion = completion;
        if (worker == null || !send(worker, token, SUSPEND, null, null)) { completeClose(1); return; }
        main.postDelayed(closeTimeout, 5000);
    }

    private void completeClose(int result) {
        if (closeCompletion == null) return;
        final IntConsumer completion = closeCompletion;
        closeCompletion = null;
        main.removeCallbacks(closeTimeout);
        playerResumed = false;
        hide();
        detachOutput();
        output.setVisibility(View.INVISIBLE);
        Log.i(TAG, "MV_EDITOR PRIVATE_DISPLAY_HIDDEN hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        completion.accept(result);
    }

    private void detachOutput() {
        previous = null;
        if (display != null && displayedSurface != null) display.setSurface(null);
        displayedSurface = null;
    }

    private void fail(String reason) {
        if (failed || closed) return;
        failed = true;
        Log.e(TAG, "MV_EDITOR private Unity worker failed: " + reason);
        hide();
        detachOutput();
        output.setVisibility(View.INVISIBLE);
        observer.stateChanged(false, true);
        if (!send(worker, token, FINISH, null, null)) releaseDisplay();
        else main.postDelayed(releaseDisplay, 1500);
    }

    private void workerExited() {
        final boolean wasActive = worker != null;
        if (worker != null && workerDeath != null) worker.getBinder().unlinkToDeath(workerDeath, 0);
        worker = null;
        workerDeath = null;
        token = null;
        playerResumed = workerFrame = presented = false;
        snapshot = null;
        main.removeCallbacks(startTimeout);
        if (wasActive) Log.i(TAG, "MV_EDITOR WORKER_EXIT hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        if (closeCompletion != null) completeClose(1);
        releaseDisplay();
        if (wasActive && !closed && !failed) unexpectedExit.run();
    }

    private void releaseDisplay() {
        main.removeCallbacks(releaseDisplay);
        if (display != null) display.release();
        display = null;
        displayedSurface = null;
    }

    @Override public void setConfiguration(Configuration configuration) { }

    @Override public void onLowMemory() { }

    @Override public void close() {
        if (closed) return;
        closed = true;
        main.removeCallbacksAndMessages(null);
        closeCompletion = null;
        send(worker, token, FINISH, null, null);
        if (output.getParent() == parent) parent.removeView(output);
        if (worker == null) releaseDisplay();
        else main.postDelayed(releaseDisplay, 1500);
    }
}
