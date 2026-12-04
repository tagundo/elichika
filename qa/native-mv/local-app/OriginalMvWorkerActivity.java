package com.tagundo.elichika.mv;

import android.app.Activity;
import android.app.Application;
import android.content.res.Configuration;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.os.RemoteException;
import android.util.Log;
import android.view.Display;
import android.view.WindowManager;
import android.widget.FrameLayout;

import static com.tagundo.elichika.mv.OriginalMvWorkerMessages.*;

/** A stock Unity window on the editor's private display, in its own APK process. */
public final class OriginalMvWorkerActivity extends Activity {
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger incoming = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private final IBinder.DeathRecipient ownerLost = () -> main.post(this::finishAndRemoveTask);
    private final Runnable poll = this::poll;
    private FrameLayout frame;
    private OriginalMvEditorSession engine;
    private Messenger owner;
    private String token;
    private int displayId;
    private long latestCommand, rejectedCommand;
    private boolean workerProcess, ownerLinked, resumed, requested, finished;

    @SuppressWarnings("deprecation")
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        workerProcess = (getPackageName() + ":original_mv").equals(Application.getProcessName());
        final Bundle inputs = getIntent().getExtras();
        if (!workerProcess || inputs == null) { finishAndRemoveTask(); return; }
        token = inputs.getString(SESSION);
        displayId = inputs.getInt(DISPLAY, Display.INVALID_DISPLAY);
        final int[] target = inputs.getIntArray(TARGET);
        final IBinder endpoint = inputs.getBinder(OWNER);
        if (!ownsDisplay() || token == null || token.length() != 36 || endpoint == null ||
                target == null || target.length != 4 || target[0] <= 0 ||
                target[1] <= 0 || target[2] <= 0 || target[3] <= 0) {
            finishAndRemoveTask();
            return;
        }
        owner = new Messenger(endpoint);
        try {
            endpoint.linkToDeath(ownerLost, 0);
            ownerLinked = true;
        } catch (RemoteException gone) {
            finishAndRemoveTask();
            return;
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
        frame = new FrameLayout(this);
        frame.setBackgroundColor(Color.BLACK);
        frame.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) -> place());
        setContentView(frame);
        engine = new OriginalMvEditorSession(this, frame, this::visible, this::engineStateChanged);
        engine.prepare(target[0], target[1], target[2], target[3], false);
        final Bundle connected = new Bundle();
        connected.putInt("pid", Process.myPid());
        if (!send(owner, token, CONNECTED, connected, incoming)) { finishAndRemoveTask(); return; }
        Log.i(TAG, "MV_WORKER CONNECTED pid=" + Process.myPid() + " display=" + displayId);
    }

    private boolean receive(Message message) {
        if (!isOwner(message, token) || engine == null || finished) return true;
        final Bundle data = message.getData();
        switch (message.what) {
            case RESUME -> {
                requested = true;
                if (visible()) {
                    place();
                    engine.resume();
                }
                main.removeCallbacks(poll);
                main.post(poll);
            }
            case PAUSE -> pausePlayer();
            case COMMAND, EDITS -> command(message.what, data);
            case SUSPEND -> {
                Log.i(TAG, "MV_WORKER PLAYER_PAUSE_BEGIN");
                pausePlayer();
                Log.i(TAG, "MV_WORKER PLAYER_PAUSE_RETURNED");
                send(owner, token, SUSPENDED, null, null);
            }
            case FINISH -> finishAndRemoveTask();
            default -> { }
        }
        return true;
    }

    private void command(int operation, Bundle data) {
        final long id = data.getLong("request");
        if (id <= latestCommand) return;
        latestCommand = id;
        boolean accepted = false;
        if (operation == COMMAND) {
            final int action = data.getInt("action");
            final double time = data.getDouble("time");
            accepted = action >= 1 && action <= 3 && Double.isFinite(time) && time >= 0 &&
                    engine.command(action, id, time);
        } else {
            final OriginalMvEditorSession.TimelineEdit[] edits = readEdits(data);
            accepted = edits != null && engine.previewEdits(id, edits);
        }
        if (!accepted) {
            rejectedCommand = id;
            send(owner, token, SNAPSHOT, snapshot(engine.snapshot(), rejectedCommand), null);
        }
    }

    private void poll() {
        if (finished || engine == null || !requested) return;
        if (!send(owner, token, SNAPSHOT, snapshot(engine.snapshot(), rejectedCommand), null)) {
            finishAndRemoveTask();
            return;
        }
        main.postDelayed(poll, 80);
    }

    private void engineStateChanged(boolean ready, boolean failed) {
        if (finished) return;
        if (ready) {
            Log.i(TAG, "MV_WORKER ORIGINAL_FIRST_FRAME pid=" + Process.myPid());
            send(owner, token, FRAME, snapshot(engine.snapshot(), rejectedCommand), null);
        } else if (failed) send(owner, token, FAILED, null, null);
    }

    @SuppressWarnings("deprecation")
    private boolean ownsDisplay() {
        final Display display = getWindowManager().getDefaultDisplay();
        return display != null && displayId > Display.DEFAULT_DISPLAY && displayId == display.getDisplayId() &&
                (display.getFlags() & Display.FLAG_PRIVATE) != 0;
    }

    private boolean visible() { return requested && resumed && !finished && ownsDisplay(); }

    private void place() {
        if (engine != null && visible()) engine.place(0, 0, frame.getWidth(), frame.getHeight());
    }

    private void pausePlayer() {
        requested = false;
        if (engine != null) engine.pause();
        main.removeCallbacks(poll);
    }

    @Override protected void onResume() {
        super.onResume();
        if (!ownsDisplay()) { finishAndRemoveTask(); return; }
        resumed = true;
        if (engine != null && requested) {
            place();
            engine.resume();
        }
    }

    @Override protected void onPause() {
        resumed = false;
        if (engine != null) engine.pause();
        super.onPause();
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        if (!ownsDisplay()) { finishAndRemoveTask(); return; }
        if (engine != null) engine.setConfiguration(configuration);
    }

    @Override public void onLowMemory() {
        super.onLowMemory();
        if (engine != null) engine.onLowMemory();
    }

    @Override protected void onDestroy() {
        finished = true;
        main.removeCallbacksAndMessages(null);
        if (engine != null) engine.close();
        if (owner != null) {
            if (ownerLinked) owner.getBinder().unlinkToDeath(ownerLost, 0);
            send(owner, token, FINISHED, null, null);
        }
        super.onDestroy();
        // Unity's stock player can only be constructed once in this process.
        if (workerProcess) Process.killProcess(Process.myPid());
    }
}
