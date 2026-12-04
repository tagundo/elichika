package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.ActivityOptions;
import android.content.ComponentName;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Rect;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.os.RemoteException;
import android.util.Log;
import android.view.View;
import android.widget.FrameLayout;

import java.util.UUID;
import java.util.function.IntConsumer;

import static com.tagundo.elichika.mv.OriginalMvWorkerMessages.*;

/** Carries editor controls to the same task's touch-through stock Unity window. */
final class OriginalMvWorkerTransport implements OriginalMvEditorTransport {
    private final Activity activity;
    private final FrameLayout parent;
    private final OriginalMvEditorSession.Observer observer;
    private final Runnable unexpectedExit;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger incoming = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private final Runnable closeTimeout = () -> completeClose(0);
    private final Runnable startTimeout = () -> fail("worker startup timed out");
    private final Rect viewport = new Rect();
    private final int[] editorPosition = new int[2];
    private Messenger worker;
    private IBinder.DeathRecipient workerDeath;
    private String token;
    private int[] target;
    private int qualityMode;
    private int workerPid, frameWidth, frameHeight;
    private boolean resumed, closed, failed, presented, playerResumed;
    private Rect sentViewport;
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
    }

    @Override public void prepare(int live, int difficulty, int stage, int asset, int qualityMode, boolean resumed) {
        target = new int[]{live, difficulty, stage, asset};
        this.qualityMode = qualityMode;
        this.resumed = resumed;
    }

    boolean keepsEditorVisible() {
        return token != null && !closed && !failed && parent.isShown() &&
                parent.getWindowVisibility() == View.VISIBLE && !activity.isFinishing();
    }

    @Override public void place(int x, int y, int width, int height) {
        if (closed || failed || width < 2 || height < 2) return;
        parent.getLocationOnScreen(editorPosition);
        final int left = editorPosition[0] + x, top = editorPosition[1] + y;
        viewport.set(left, top, left + width, top + height);
        if (resumed && closeCompletion == null) {
            if (token == null) launch();
            updateWorker();
        }
    }

    @Override public void hide() {
        viewport.setEmpty();
        updateViewport();
    }

    @SuppressWarnings("deprecation")
    private void launch() {
        if (target == null || activity.isFinishing()) return;
        token = UUID.randomUUID().toString();
        final Bundle inputs = new Bundle();
        inputs.putString(SESSION, token);
        inputs.putBinder(OWNER, incoming.getBinder());
        inputs.putInt(DISPLAY, activity.getWindowManager().getDefaultDisplay().getDisplayId());
        inputs.putInt(TASK, activity.getTaskId());
        inputs.putIntArray(TARGET, target);
        if (qualityMode != 0) inputs.putInt(QUALITY_MODE, qualityMode);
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

    private void updateWorker() {
        if (worker == null || !resumed || viewport.isEmpty() || closeCompletion != null) return;
        updateViewport();
        if (!playerResumed) playerResumed = send(worker, token, RESUME, null, null);
        publishFrame();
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
            case SNAPSHOT -> snapshot = readSnapshot(data);
            case FRAME -> {
                snapshot = readSnapshot(data);
                frameWidth = data.getInt("width");
                frameHeight = data.getInt("height");
                publishFrame();
            }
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
                " " + frameWidth + "x" + frameHeight);
        observer.stateChanged(true, false);
    }

    private void connect(Messenger remote, int pid) {
        if (remote == null || pid <= 0 || pid == Process.myPid() || worker != null) return;
        if (failed) { send(remote, token, FINISH, null, null); return; }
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
        if (closeCompletion != null) send(worker, token, SUSPEND, null, null);
        else updateWorker();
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
        closeCompletion = completion;
        if (token == null) { completeClose(1); return; }
        if (worker != null) send(worker, token, SUSPEND, null, null);
        main.postDelayed(closeTimeout, 5000);
    }

    private void completeClose(int result) {
        if (closeCompletion == null) return;
        final IntConsumer completion = closeCompletion;
        closeCompletion = null;
        main.removeCallbacks(closeTimeout);
        viewport.setEmpty();
        Log.i(TAG, "MV_EDITOR WORKER_WINDOW_HIDDEN hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        completion.accept(result);
    }

    private void fail(String reason) {
        if (failed || closed) return;
        failed = true;
        Log.e(TAG, "MV_EDITOR private Unity worker failed: " + reason);
        if (worker != null) send(worker, token, FINISH, null, null);
        observer.stateChanged(false, true);
    }

    private void workerExited() {
        if (worker != null && workerDeath != null) worker.getBinder().unlinkToDeath(workerDeath, 0);
        worker = null;
        workerDeath = null;
        token = null;
        sentViewport = null;
        playerResumed = presented = false;
        frameWidth = frameHeight = 0;
        snapshot = null;
        main.removeCallbacks(startTimeout);
        Log.i(TAG, "MV_EDITOR WORKER_EXIT hostPid=" + Process.myPid() + " workerPid=" + workerPid);
        if (closeCompletion != null) completeClose(1);
        else if (!closed && !failed) unexpectedExit.run();
    }

    @Override public void setConfiguration(Configuration configuration) { }

    @Override public void onLowMemory() { }

    @Override public void close() {
        if (closed) return;
        closed = true;
        main.removeCallbacksAndMessages(null);
        closeCompletion = null;
        send(worker, token, FINISH, null, null);
    }
}
